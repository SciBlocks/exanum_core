from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from platform_backend.auth import AuthenticatedUser, require_user

router = APIRouter(prefix="/chat", tags=["chat"])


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
) -> ChatResponse:
    session_id = request.session_id or f"sess-{user.user_id}-0001"
    reply = (
        f"[stub] Bonjour {user.name or user.user_id}. "
        f"Je brancherai agent-slapsci ici. Tu as dit : {request.message!r}."
    )
    return ChatResponse(session_id=session_id, reply=reply)
