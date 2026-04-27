from __future__ import annotations

import hashlib
import json
import time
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
from platform_backend.tools import AgenticToolset, get_toolset
from provenance import LLMCall, ProvenanceRecord, ToolCall, dump_yaml

router = APIRouter(prefix="/chat", tags=["chat"])

_histories: dict[str, ConversationHistory] = {}
_histories_lock = Lock()

_MAX_TOOL_CALL_DURATION_S = 60
_TOOL_RESULT_PREVIEW_CHARS = 500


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
    tool_calls: list[ToolCall] | None = None,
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
        tool_calls=tool_calls or [],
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


def _accumulate_tool_calls(delta_tool_calls, accumulator: dict[int, dict]) -> None:
    """Merge a chat.completions streaming delta's tool_calls into accumulator[index]."""
    for tc_delta in delta_tool_calls:
        idx = tc_delta.index
        bucket = accumulator.setdefault(
            idx,
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        if tc_delta.id:
            bucket["id"] = tc_delta.id
        fn_delta = getattr(tc_delta, "function", None)
        if fn_delta:
            if getattr(fn_delta, "name", None):
                bucket["function"]["name"] += fn_delta.name
            if getattr(fn_delta, "arguments", None):
                bucket["function"]["arguments"] += fn_delta.arguments


def _is_slapsci_error_result(result: object) -> bool:
    """ToolRegistry.execute swallows exceptions and returns {"error": str, "type": str}.
    Detect this pattern so we can flag it as a failed call rather than success."""
    return (
        isinstance(result, dict)
        and "error" in result
        and "type" in result
        and isinstance(result.get("error"), str)
    )


async def _execute_tool(
    toolset: AgenticToolset, name: str, raw_args: str
) -> tuple[bool, str, int]:
    """Run a single tool call. Returns (success, result_as_json_string, duration_ms)."""
    try:
        args = json.loads(raw_args) if raw_args else {}
    except json.JSONDecodeError as exc:
        return False, json.dumps({"error": f"invalid JSON args: {exc}"}), 0

    if not toolset.registry.has_tool(name):
        return False, json.dumps({"error": f"unknown tool: {name}"}), 0

    t0 = time.monotonic()
    try:
        result = await toolset.execute(name, args)
    except Exception as exc:  # noqa: BLE001 — we want to surface any failure to the LLM
        duration_ms = int((time.monotonic() - t0) * 1000)
        return False, json.dumps({"error": str(exc)}), duration_ms
    duration_ms = int((time.monotonic() - t0) * 1000)
    try:
        payload = json.dumps(result, ensure_ascii=False, default=str)
    except (TypeError, ValueError) as exc:
        payload = json.dumps({"error": f"result not JSON-serialisable: {exc}"})
        return False, payload, duration_ms
    success = not _is_slapsci_error_result(result)
    return success, payload, duration_ms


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
    toolset = get_toolset()

    async def sse_stream() -> AsyncGenerator[bytes, None]:
        yield _sse(
            "meta",
            session_id=session_id,
            model=cfg.slapsci_server.model,
            tools_enabled=toolset.enabled,
        )

        # Working message list starts from persistent history; tool messages
        # live only here (ConversationHistory only stores role/content strings).
        messages: list[dict] = list(history.get_messages_list())

        collected_text: list[str] = []
        tool_calls_log: list[ToolCall] = []
        usage_in: int | None = None
        usage_out: int | None = None

        tools_kwarg = {"tools": toolset.schemas} if toolset.enabled else {}

        try:
            for iteration in range(toolset.max_iterations + 1):
                stream = await client.chat.completions.create(
                    model=cfg.slapsci_server.model,
                    messages=messages,
                    stream=True,
                    stream_options={"include_usage": True},
                    **tools_kwarg,
                )

                content_parts: list[str] = []
                tc_accumulator: dict[int, dict] = {}

                async for chunk in stream:
                    if not chunk.choices:
                        if getattr(chunk, "usage", None):
                            usage_in = getattr(chunk.usage, "prompt_tokens", None)
                            usage_out = getattr(chunk.usage, "completion_tokens", None)
                        continue
                    delta = chunk.choices[0].delta
                    if getattr(delta, "content", None):
                        content_parts.append(delta.content)
                        yield _sse("chunk", text=delta.content)
                    if getattr(delta, "tool_calls", None):
                        _accumulate_tool_calls(delta.tool_calls, tc_accumulator)

                content = "".join(content_parts)
                tool_calls = [tc_accumulator[i] for i in sorted(tc_accumulator)]

                if not tool_calls:
                    if content:
                        collected_text.append(content)
                    break

                # Assistant turn with tool requests — record in working messages.
                messages.append(
                    {
                        "role": "assistant",
                        "content": content or None,
                        "tool_calls": tool_calls,
                    }
                )
                if content:
                    collected_text.append(content)

                if iteration >= toolset.max_iterations:
                    yield _sse(
                        "error",
                        message=f"Max tool iterations ({toolset.max_iterations}) reached.",
                    )
                    break

                for tc in tool_calls:
                    tc_id = tc["id"]
                    name = tc["function"]["name"]
                    raw_args = tc["function"]["arguments"] or "{}"
                    try:
                        preview_args = json.loads(raw_args)
                    except json.JSONDecodeError:
                        preview_args = {"_raw": raw_args}

                    yield _sse(
                        "tool_call_start",
                        id=tc_id,
                        name=name,
                        args=preview_args,
                    )

                    success, payload, duration_ms = await _execute_tool(
                        toolset, name, raw_args
                    )

                    preview = payload
                    if len(preview) > _TOOL_RESULT_PREVIEW_CHARS:
                        preview = preview[:_TOOL_RESULT_PREVIEW_CHARS] + "…"

                    yield _sse(
                        "tool_call_end",
                        id=tc_id,
                        name=name,
                        success=success,
                        duration_ms=duration_ms,
                        result_preview=preview,
                    )

                    tool_calls_log.append(
                        ToolCall(
                            name=name,
                            arguments_hash=_sha256(raw_args),
                            result_hash=_sha256(payload) if success else None,
                            duration_ms=duration_ms,
                            error=None if success else payload[:500],
                        )
                    )

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc_id,
                            "content": payload,
                        }
                    )
        except Exception as exc:
            yield _sse("error", message=str(exc))
            return

        reply = "".join(collected_text)
        # Persist the user↔assistant turn (text only; tool-calls stay in provenance).
        history.add_message("assistant", reply)

        record = _write_provenance(
            settings=settings,
            cfg=cfg,
            user_id=user.user_id,
            session_id=session_id,
            user_message=request.message,
            assistant_reply=reply,
            tool_calls=tool_calls_log,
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
