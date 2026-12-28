"""The live feed: the token is sent as the WebSocket's first message, never in the URL.

Runs the real app against the throwaway SQLite database set up in conftest.py.
Needs httpx for FastAPI's TestClient:  pip install pytest httpx
"""

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main  # noqa: E402
from routes import transaction as tx_routes  # noqa: E402

WS = "/api/v1/transactions/ws"


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app)


@pytest.fixture(scope="module")
def token(client):
    client.post("/api/v1/auth/register", json={
        "username": "ws_user", "email": "ws@example.com", "password": "WsPassword1"})
    r = client.post("/api/v1/auth/login", json={"username": "ws_user", "password": "WsPassword1"})
    assert r.status_code == 200
    return r.json()["access_token"]


def _wait_until_registered(timeout=5.0):
    deadline = time.monotonic() + timeout
    while not tx_routes.manager.active_connections:
        assert time.monotonic() < deadline, "socket was never registered"
        time.sleep(0.01)


def test_first_message_token_receives_new_transactions(client, token):
    with client.websocket_connect(WS) as ws:
        ws.send_text(token)
        _wait_until_registered()
        r = client.post("/api/v1/transactions/", headers={"Authorization": f"Bearer {token}"},
                        json={"amount": 150, "transaction_type": "debit", "location": "Online"})
        assert r.status_code == 201
        msg = ws.receive_json()
        assert msg["id"] == r.json()["id"]
        assert msg["status"] == "completed"


def test_bad_token_is_closed_with_1008(client):
    with client.websocket_connect(WS) as ws:
        ws.send_text("not-a-jwt")
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 1008


@pytest.mark.parametrize("path", [WS, None])
def test_no_first_message_times_out_and_url_token_is_ignored(client, token, monkeypatch, path):
    monkeypatch.setattr(tx_routes, "WS_AUTH_TIMEOUT_S", 0.2)
    url = path or f"{WS}?token={token}"  # a token in the query string is not used
    with client.websocket_connect(url) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 1008
