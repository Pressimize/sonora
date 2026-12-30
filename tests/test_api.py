import io
import logging
import threading
import wave

import pytest
from starlette.testclient import TestClient

from sonora.app import create_app
from sonora.auth import TokenStore
from tests.fakes import TOKEN_A, TOKEN_B, FakeEngine, Gate, fake_engines

AUTH = {"Authorization": f"Bearer {TOKEN_A}"}
GOOD = {"model": "neutts-mini-1", "input": "Guten Tag.", "voice": "lena", "language": "de"}
CANARY = "PRIVATE-CANARY-7311"


def make_app(engines=None, **options):
    return create_app(fake_engines() if engines is None else engines,
                      TokenStore({"vox": TOKEN_A, "verba": TOKEN_B}), **options)


@pytest.fixture
def client():
    with TestClient(make_app()) as test_client:
        yield test_client


def speak(client, headers=AUTH, **changes):
    payload = {key: value for key, value in {**GOOD, **changes}.items() if value is not ...}
    return client.post("/v1/audio/speech", json=payload, headers=headers)


def code(response):
    return response.json()["error"]["code"]


def test_health_is_public_and_minimal(client):
    response = client.get("/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}


@pytest.mark.parametrize("method,path", [("get", "/v1/models"), ("get", "/v1/voices?model=pokka-mini"),
                                         ("post", "/v1/audio/speech"), ("get", "/metrics")])
def test_protected_routes_need_a_token(client, method, path):
    for headers in ({}, {"Authorization": "Bearer wrong-token-wrong-token-wrong"}):
        response = getattr(client, method)(path, headers=headers)
        assert response.status_code == 401 and response.headers["WWW-Authenticate"] == "Bearer"


def test_discovery(client):
    models = client.get("/v1/models", headers=AUTH).json()["data"]
    assert [(m["id"], m["languages"]) for m in models] == [("neutts-mini-1", ["de", "en"]), ("pokka-mini", ["de", "en"])]
    voices = client.get("/v1/voices?model=neutts-mini-1", headers={"Authorization": f"Bearer {TOKEN_B}"}).json()
    assert voices["data"] == [{"id": "lena", "name": "Lena", "languages": ["de"]},
                              {"id": "nora", "name": "Nora", "languages": ["en"]}]
    assert client.get("/v1/voices", headers=AUTH).status_code == 400
    assert client.get("/v1/voices?model=../../etc", headers=AUTH).status_code == 404


@pytest.mark.parametrize("changes", [
    {}, {"language": ..., "lang": "de"}, {"lang": "de"}, {"language": ...}, {"response_format": "wav"},
    {"speed": 1}, {"speed": 1.0}, {"input": "x" * 4000}, {"instructions": "ignored"},
    {"model": "pokka-mini", "voice": "en-us-f", "language": "en"},
])
def test_speech_returns_pcm_wav(client, changes):
    response = speak(client, **changes)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/wav" and response.headers["cache-control"] == "no-store"
    with wave.open(io.BytesIO(response.content)) as audio:
        assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 24000)
        assert audio.getnframes() == 2400


@pytest.mark.parametrize("changes,status,expected", [
    ({"model": ...}, 400, "missing_model"), ({"model": "gpt-4o"}, 404, "model_not_found"),
    ({"input": ...}, 400, "invalid_input"), ({"input": "  \n "}, 400, "invalid_input"),
    ({"input": 7}, 400, "invalid_input"), ({"input": "... ?!"}, 400, "unspeakable_input"), ({"input": "a\u0000b"}, 400, "invalid_input"),
    ({"input": "x" * 4001}, 400, "input_too_long"),
    ({"voice": ...}, 400, "invalid_voice"), ({"voice": "../../etc/passwd"}, 400, "invalid_voice"),
    ({"voice": ["lena"]}, 400, "invalid_voice"), ({"voice": "en-us-f"}, 400, "invalid_voice"),
    ({"language": "fr"}, 400, "invalid_language"), ({"language": ["de"]}, 400, "invalid_language"),
    ({"language": "en"}, 400, "language_mismatch"), ({"lang": "en"}, 400, "ambiguous_language"),
    ({"response_format": "mp3"}, 400, "unsupported_response_format"),
    ({"speed": 1.5}, 400, "unsupported_speed"), ({"speed": True}, 400, "unsupported_speed"),
    ({"speed": "1"}, 400, "unsupported_speed"), ({"speed": 10**400}, 400, "unsupported_speed"), ({"stream": True}, 400, "unsupported_stream"),
    ({"stream_format": "sse"}, 400, "unsupported_stream"),
])
def test_invalid_requests(client, changes, status, expected):
    response = speak(client, **changes)
    assert (response.status_code, code(response)) == (status, expected)


@pytest.mark.parametrize("body,content_type,status", [
    (b"{", "application/json", 400), (b"[1]", "application/json", 400), (b"\xff\xfe", "application/json", 400),
    (b"[" * 30000, "application/json", 400), (b'{"input":"\\ud800","model":"pokka-mini"}', "application/json", 400),
    (b"{}", "text/plain", 415), (b"x" * 70000, "application/json", 413),
])
def test_malformed_bodies(client, body, content_type, status):
    response = client.post("/v1/audio/speech", content=body, headers={**AUTH, "Content-Type": content_type})
    assert response.status_code == status


def test_unknown_route_and_method(client):
    assert client.get("/v1/audio/transcriptions", headers=AUTH).status_code == 404
    assert client.get("/v1/audio/speech", headers=AUTH).status_code == 405


def test_model_that_did_not_load_is_unavailable_and_not_listed():
    engines = fake_engines()
    del engines["neutts-mini-1"]
    with TestClient(make_app(engines)) as client:
        assert [m["id"] for m in client.get("/v1/models", headers=AUTH).json()["data"]] == ["pokka-mini"]
        response = speak(client)
        assert (response.status_code, code(response)) == (503, "model_unavailable")


def test_no_engine_at_all_is_not_ready():
    with TestClient(make_app({})) as client:
        assert client.get("/health").status_code == 503


def in_thread(function):
    results = []
    thread = threading.Thread(target=lambda: results.append(function()))
    thread.start()
    return thread, results


def test_overload_gives_429_with_retry_after():
    gate = Gate()
    gate.open = False
    with TestClient(make_app(fake_engines(gate), queue_max=0)) as client:
        thread, results = in_thread(lambda: speak(client))
        assert gate.entered.acquire(timeout=5)
        response = speak(client)
        assert (response.status_code, code(response)) == (429, "queue_full")
        assert int(response.headers["Retry-After"]) > 0
        gate.release.release()
        thread.join(5)
        assert results[0].status_code == 200


def test_slow_synthesis_gives_504():
    gate = Gate()
    gate.open = False
    with TestClient(make_app(fake_engines(gate), deadline_seconds=0.2)) as client:
        response = speak(client)
        assert (response.status_code, code(response)) == (504, "timeout")
        gate.release.release()


def test_nothing_private_reaches_logs_metrics_errors_or_disk(tmp_path, monkeypatch, caplog):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    engines = fake_engines()
    engines["pokka-mini"] = FakeEngine("pokka-mini", {"de": "de"}, error=RuntimeError(f"failed on {CANARY}"))
    with caplog.at_level(logging.DEBUG), TestClient(make_app(engines)) as client:
        assert speak(client, input=CANARY).status_code == 200
        failed = speak(client, model="pokka-mini", voice="de", input=CANARY)
        assert (failed.status_code, code(failed)) == (500, "synthesis_failed")
        speak(client, voice=CANARY)
        speak(client, model=CANARY)
        client.get(f"/v1/voices?model={CANARY}", headers=AUTH)
        metrics = client.get("/metrics", headers=AUTH).text
    # The test client logs its own request URLs; everything else is the server's.
    server_log = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    seen = server_log + metrics + failed.text
    for secret in (CANARY, TOKEN_A, TOKEN_B, "vox", "verba", "lena"):
        assert secret not in seen
    assert 'sonora_speech_total{engine="neutts-mini-1",outcome="ok"} 1' in metrics
    assert 'sonora_speech_total{engine="pokka-mini",outcome="error"} 1' in metrics
    assert "sonora_queue_depth 0" in metrics
    assert list(tmp_path.iterdir()) == []
