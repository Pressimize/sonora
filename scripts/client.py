"""Shared stdlib client for the smoke test and the benchmark."""

import io
import json
import urllib.error
import urllib.request
import wave
from array import array


class Client:
    def __init__(self, url: str, tokens_file: str):
        self.url = url.rstrip("/")
        with open(tokens_file, encoding="utf-8") as handle:
            line = next(x.strip() for x in handle if x.strip() and not x.startswith("#"))
        self.token = line.partition(":")[2]
        # Never go through a proxy: the token must reach only the server named here.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    def request(self, path: str, payload: dict | None = None, token: str | None = None) -> tuple[int, bytes]:
        headers = {"Authorization": f"Bearer {self.token if token is None else token}"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        try:
            with self.opener.open(urllib.request.Request(self.url + path, data, headers), timeout=180) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def data(self, path: str) -> list:
        status, body = self.request(path)
        assert status == 200, f"{path}: HTTP {status}"
        return json.loads(body)["data"]

    def speak(self, model: str, voice: str, language: str, text: str) -> bytes:
        status, body = self.request("/v1/audio/speech", {"model": model, "voice": voice, "language": language,
                                                         "input": text})
        assert status == 200, f"{model}/{voice}: HTTP {status} {body[:200]!r}"
        return body


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def inspect_wav(data: bytes) -> tuple[float, float]:
    """(seconds, RMS) of a 16-bit mono WAV; fails on any other format."""
    with wave.open(io.BytesIO(data)) as audio:
        assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 24000)
        samples = array("h", audio.readframes(audio.getnframes()))
    assert samples, "empty WAV"
    return len(samples) / 24000, (sum(s * s for s in samples) / len(samples)) ** 0.5
