from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml
from pydantic import BaseModel, Field


SCHEMA_VERSION = "0.1.0"


class ValidationStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    AUTO = "auto"


class LLMCall(BaseModel):
    provider: str
    model: str
    model_version: str | None = None
    prompt_hash: str
    response_hash: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None


class ToolCall(BaseModel):
    name: str
    arguments_hash: str
    result_hash: str | None = None
    mcp_server: str | None = None
    duration_ms: int | None = None
    error: str | None = None


class RemoteExecution(BaseModel):
    backend: str = Field(description="e.g. 'remotemanager-mcp'")
    url: str = Field(description="remote host identifier")
    dataset_id: str | None = None
    scheduler: str | None = Field(default=None, description="slurm, pbs, ...")
    job_id: str | None = None
    script_hash: str | None = None
    stdout_hash: str | None = None
    stderr_hash: str | None = None


class ProvenanceRecord(BaseModel):
    schema_version: str = SCHEMA_VERSION
    run_id: str = Field(default_factory=lambda: str(uuid4()))
    parent_run_id: str | None = None

    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    user_id: str
    session_id: str | None = None

    intent: str = Field(description="human-readable description of what was asked")
    llm_calls: list[LLMCall] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    remote_executions: list[RemoteExecution] = Field(default_factory=list)

    code_artifact_hash: str | None = None
    result_hash: str | None = None
    result_path: str | None = None

    validation_status: ValidationStatus = ValidationStatus.PENDING
    validator_user_id: str | None = None
    validation_comment: str | None = None

    extra: dict[str, Any] = Field(default_factory=dict)


def dump_yaml(record: ProvenanceRecord, path: Path | str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            record.model_dump(mode="json"),
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )


def load_yaml(path: Path | str) -> ProvenanceRecord:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return ProvenanceRecord.model_validate(data)
