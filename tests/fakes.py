"""Deterministic test double for the engine interface: events instead of sleeps."""

import threading

from sonora.engines import Audio, Voice

TOKEN_A = "test-token-alpha-0123456789abcdef"
TOKEN_B = "test-token-bravo-0123456789abcdef"


class Gate:
    """Holds every synthesis call until the test releases it, and records order and overlap."""

    def __init__(self):
        self.calls: list[str] = []
        self.running = 0
        self.max_running = 0
        self.release = threading.Semaphore(0)
        self.entered = threading.Semaphore(0)
        self.open = True
        self._lock = threading.Lock()

    def run(self, label: str) -> None:
        with self._lock:
            self.calls.append(label)
            self.running += 1
            self.max_running = max(self.max_running, self.running)
        self.entered.release()
        try:
            if not self.open:
                assert self.release.acquire(timeout=10), "test never released the fake engine"
        finally:
            with self._lock:
                self.running -= 1


class FakeEngine:
    def __init__(self, model: str, voices: dict[str, str], gate: Gate | None = None, error=None):
        self.id = model
        self.voices = {name: Voice(name, name.title(), (language,)) for name, language in voices.items()}
        self.gate = gate or Gate()
        self.error = error

    def synthesize(self, text: str, voice: str, language: str) -> Audio:
        self.gate.run(f"{self.id}:{text}")
        if self.error:
            raise self.error
        return Audio(b"\x01\x00" * 2400, 24000)


def fake_engines(gate: Gate | None = None):
    gate = gate or Gate()
    return {
        "neutts-mini-1": FakeEngine("neutts-mini-1", {"lena": "de", "nora": "en"}, gate),
        "pokka-mini": FakeEngine("pokka-mini", {"de": "de", "en-us-f": "en"}, gate),
    }
