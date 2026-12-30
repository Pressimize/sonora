"""Against a real uvicorn server: a client that leaves cancels its queued job."""

import json
import socket
import threading
import time
import urllib.request

import uvicorn

from tests.fakes import TOKEN_A, Gate, fake_engines
from tests.test_api import make_app


def wait_for(condition):
    end = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < end
        time.sleep(0.01)


def request_bytes(text):
    body = json.dumps({"model": "pokka-mini", "voice": "de", "input": text}).encode()
    head = (f"POST /v1/audio/speech HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {TOKEN_A}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n")
    return head.encode() + body


def test_disconnected_client_is_skipped():
    gate = Gate()
    gate.open = False
    app = make_app(fake_engines(gate))
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
    thread.start()
    try:
        wait_for(lambda: server.started)
        clients = [socket.create_connection(("127.0.0.1", port)) for _ in range(3)]
        clients[0].sendall(request_bytes("first"))
        assert gate.entered.acquire(timeout=5)
        clients[1].sendall(request_bytes("leaves"))
        wait_for(lambda: app.state.scheduler.depth == 1)
        clients[2].sendall(request_bytes("third"))
        wait_for(lambda: app.state.scheduler.depth == 2)
        clients[1].close()
        wait_for(lambda: app.state.scheduler.depth == 1)
        gate.release.release(2)
        for client in (clients[0], clients[2]):
            client.settimeout(5)
            assert client.recv(64).startswith(b"HTTP/1.1 200")
            client.close()
        assert gate.calls == ["pokka-mini:first", "pokka-mini:third"]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as health:
            assert health.status == 200
    finally:
        server.should_exit = True
        thread.join(10)
