from fastapi.testclient import TestClient

from platform_backend.main import create_app


def test_dev_token_roundtrip() -> None:
    app = create_app()
    client = TestClient(app)

    token_resp = client.get("/auth/dev-token")
    assert token_resp.status_code == 200
    token = token_resp.json()["token"]

    me_resp = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert me_resp.status_code == 200
    body = me_resp.json()
    assert body["user_id"] == "devuser"
    assert "numerician" in body["roles"]


def test_me_requires_token() -> None:
    app = create_app()
    client = TestClient(app)
    resp = client.get("/me")
    assert resp.status_code == 401


def test_chat_stub() -> None:
    app = create_app()
    client = TestClient(app)
    token = client.get("/auth/dev-token").json()["token"]
    resp = client.post(
        "/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "bonjour"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "bonjour" in body["reply"]
    assert body["session_id"].startswith("sess-devuser")
