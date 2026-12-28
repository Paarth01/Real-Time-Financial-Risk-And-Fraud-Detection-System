"""The live feed: the token is sent as the WebSocket's first message, never in the URL.

Runs the real app against the throwaway SQLite database set up in conftest.py.
Needs httpx for FastAPI's TestClient:  pip install pytest httpx
"""

import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main  # noqa: E402
from config.database import engine  # noqa: E402
from routes import transaction as tx_routes  # noqa: E402

WS = "/api/v1/transactions/ws"
READY = {"type": "ready"}


def _recv(receive, timeout=5.0):
    """Call a blocking TestClient receive, failing (not hanging) after `timeout` s."""
    box = {}

    def run():
        try:
            box["value"] = receive()
        except BaseException as e:  # re-raised below in the test's thread
            box["error"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    assert box, f"nothing received within {timeout}s"
    if "error" in box:
        raise box["error"]
    return box["value"]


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


def test_first_message_token_gets_ready_then_new_transactions(client, token):
    with client.websocket_connect(WS) as ws:
        ws.send_text(token)
        assert _recv(ws.receive_json) == READY
        r = client.post("/api/v1/transactions/", headers={"Authorization": f"Bearer {token}"},
                        json={"amount": 150, "transaction_type": "debit", "location": "Online"})
        assert r.status_code == 201
        msg = _recv(ws.receive_json)
        assert msg["id"] == r.json()["id"]
        assert msg["status"] == "completed"


def test_open_socket_does_not_hold_a_db_connection(client, token):
    with client.websocket_connect(WS) as ws:
        ws.send_text(token)
        assert _recv(ws.receive_json) == READY
        assert engine.pool.checkedout() == 0


def test_bad_token_is_closed_with_1008(client):
    with client.websocket_connect(WS) as ws:
        ws.send_text("not-a-jwt")
        with pytest.raises(WebSocketDisconnect) as closed:
            _recv(ws.receive_text)
        assert closed.value.code == 1008


@pytest.mark.parametrize("path", [WS, None])
def test_no_first_message_times_out_and_url_token_is_ignored(client, token, monkeypatch, path):
    monkeypatch.setattr(tx_routes, "WS_AUTH_TIMEOUT_S", 0.2)
    url = path or f"{WS}?token={token}"  # a token in the query string is not used
    with client.websocket_connect(url) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            _recv(ws.receive_text)
        assert closed.value.code == 1008


def test_socket_is_unregistered_even_when_it_ends_with_an_error(client, token):
    with pytest.raises(Exception):
        with client.websocket_connect(WS) as ws:
            ws.send_text(token)
            assert _recv(ws.receive_json) == READY
            ws.send_bytes(b"\x00")  # the server only reads text, so this errors
            _recv(ws.receive_text)
    assert not tx_routes.manager.active_connections
