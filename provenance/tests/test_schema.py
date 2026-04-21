from pathlib import Path

from provenance import (
    LLMCall,
    ProvenanceRecord,
    RemoteExecution,
    ToolCall,
    ValidationStatus,
    dump_yaml,
    load_yaml,
)


def test_minimal_record_roundtrip(tmp_path: Path) -> None:
    record = ProvenanceRecord(
        user_id="devuser",
        intent="hello world",
    )
    target = tmp_path / "run.yaml"
    dump_yaml(record, target)

    loaded = load_yaml(target)
    assert loaded.user_id == "devuser"
    assert loaded.intent == "hello world"
    assert loaded.validation_status is ValidationStatus.PENDING
    assert loaded.run_id == record.run_id


def test_full_record_roundtrip(tmp_path: Path) -> None:
    record = ProvenanceRecord(
        user_id="devuser",
        session_id="sess-1",
        intent="atomization energy of H2O",
        llm_calls=[
            LLMCall(
                provider="anthropic",
                model="claude-opus-4-7",
                prompt_hash="sha256:deadbeef",
                input_tokens=1200,
                output_tokens=400,
            )
        ],
        tool_calls=[
            ToolCall(
                name="create_campaign",
                arguments_hash="sha256:abc",
                mcp_server="remotemanager-mcp",
            )
        ],
        remote_executions=[
            RemoteExecution(
                backend="remotemanager-mcp",
                url="jean-zay-cpu",
                scheduler="slurm",
                job_id="12345",
            )
        ],
        code_artifact_hash="sha256:feed",
        validation_status=ValidationStatus.APPROVED,
        validator_user_id="devuser",
    )
    target = tmp_path / "run.yaml"
    dump_yaml(record, target)
    loaded = load_yaml(target)

    assert loaded.llm_calls[0].provider == "anthropic"
    assert loaded.remote_executions[0].scheduler == "slurm"
    assert loaded.validation_status is ValidationStatus.APPROVED
