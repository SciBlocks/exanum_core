from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncGenerator
from threading import Lock

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pydantic import BaseModel
from slapsci import ConversationHistory

from platform_backend.auth import AuthenticatedUser, require_user
from platform_backend.config import Settings, get_settings
from platform_backend.llm import get_chat_client
from platform_backend.server_config import ServerConfig, load_server_config
from provenance import LLMCall, ProvenanceRecord, dump_yaml

router = APIRouter(prefix="/chat", tags=["chat"])

_histories: dict[str, ConversationHistory] = {}
_histories_lock = Lock()


def _sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _history_for(key: str, cfg: ServerConfig) -> ConversationHistory:
    with _histories_lock:
        history = _histories.get(key)
        if history is None:
            history = ConversationHistory(max_messages=cfg.chat.max_history_messages)
            history.add_message("system", cfg.chat.system_prompt)
            _histories[key] = history
        return history


def _write_provenance(
    *,
    settings: Settings,
    cfg: ServerConfig,
    user_id: str,
    session_id: str,
    user_message: str,
    assistant_reply: str,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
) -> ProvenanceRecord:
    record = ProvenanceRecord(
        user_id=user_id,
        session_id=session_id,
        intent=user_message,
        llm_calls=[
            LLMCall(
                provider="slapsci-server",
                model=cfg.slapsci_server.model,
                prompt_hash=_sha256(user_message),
                response_hash=_sha256(assistant_reply),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        ],
    )
    dump_yaml(record, settings.provenance_root / user_id / f"{record.run_id}.yaml")
    return record


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str


class ChatResponse(BaseModel):
    session_id: str
    reply: str


@router.post("", response_model=ChatResponse)
async def send_message(
    request: ChatRequest,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
    client: AsyncOpenAI = Depends(get_chat_client),
) -> ChatResponse:
    cfg = load_server_config()
    session_id = request.session_id or f"sess-{user.user_id}-0001"
    key = f"{user.user_id}:{session_id}"
    history = _history_for(key, cfg)
    history.add_message("user", request.message)

    resp = await client.chat.completions.create(
        model=cfg.slapsci_server.model,
        messages=history.get_messages_list(),
        stream=False,
    )
    reply = resp.choices[0].message.content or ""
    history.add_message("assistant", reply)

    usage = getattr(resp, "usage", None)
    _write_provenance(
        settings=settings,
        cfg=cfg,
        user_id=user.user_id,
        session_id=session_id,
        user_message=request.message,
        assistant_reply=reply,
        input_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
        output_tokens=getattr(usage, "completion_tokens", None) if usage else None,
    )

    return ChatResponse(session_id=session_id, reply=reply)


def _sse(event_type: str, **payload) -> bytes:
    data = json.dumps({"type": event_type, **payload}, ensure_ascii=False)
    return f"data: {data}\n\n".encode("utf-8")


@router.post("/stream")
async def send_message_stream(
    request: ChatRequest,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
    client: AsyncOpenAI = Depends(get_chat_client),
) -> StreamingResponse:
    cfg = load_server_config()
    session_id = request.session_id or f"sess-{user.user_id}-0001"
    key = f"{user.user_id}:{session_id}"
    history = _history_for(key, cfg)
    history.add_message("user", request.message)

    async def sse_stream() -> AsyncGenerator[bytes, None]:
        yield _sse("meta", session_id=session_id, model=cfg.slapsci_server.model)
        collected: list[str] = []
        usage_in: int | None = None
        usage_out: int | None = None
        try:
            stream = await client.chat.completions.create(
                model=cfg.slapsci_server.model,
                messages=history.get_messages_list(),
                stream=True,
                stream_options={"include_usage": True},
            )
            async for chunk in stream:
                if not chunk.choices:
                    if getattr(chunk, "usage", None):
                        usage_in = getattr(chunk.usage, "prompt_tokens", None)
                        usage_out = getattr(chunk.usage, "completion_tokens", None)
                    continue
                delta = chunk.choices[0].delta
                text = getattr(delta, "content", None)
                if text:
                    collected.append(text)
                    yield _sse("chunk", text=text)
        except Exception as exc:
            yield _sse("error", message=str(exc))
            return

        reply = "".join(collected)
        history.add_message("assistant", reply)

        record = _write_provenance(
            settings=settings,
            cfg=cfg,
            user_id=user.user_id,
            session_id=session_id,
            user_message=request.message,
            assistant_reply=reply,
            input_tokens=usage_in,
            output_tokens=usage_out,
        )
        yield _sse("done", run_id=record.run_id)

    return StreamingResponse(
        sse_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
