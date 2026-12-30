"""The engine interface and the loader for the installed models."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from ..config import Settings

log = logging.getLogger("sonora")

LANGUAGES = ("de", "en")
NEUTTS_ID = "neutts-mini-1"
POKKA_ID = "pokka-mini"
KNOWN_MODELS = (NEUTTS_ID, POKKA_ID)


class InvalidText(Exception):
    """The engine has nothing to say for this input."""


class SynthesisError(Exception):
    """The engine returned incomplete or no audio."""


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    languages: tuple[str, ...]


@dataclass(frozen=True)
class Audio:
    """16-bit little-endian mono PCM."""

    pcm: bytes
    sample_rate: int


class Engine(Protocol):
    """`synthesize` runs on the single inference thread, never twice at once."""

    id: str
    voices: Mapping[str, Voice]

    def synthesize(self, text: str, voice: str, language: str) -> Audio: ...


def load_engines(settings: Settings) -> dict[str, Engine]:
    """Load what is configured. A model that fails is not advertised; the others still serve."""
    from .neutts import NeuTTSEngine
    from .pokka import PokkaEngine

    wanted = [
        (NEUTTS_ID, settings.neutts_dir, lambda path: NeuTTSEngine(path, threads=settings.threads)),
        (POKKA_ID, settings.pokka_dir, PokkaEngine),
    ]
    engines: dict[str, Engine] = {}
    for model, path, factory in wanted:
        if not path:
            continue
        try:
            engine = factory(path)
            if not engine.voices:
                raise SynthesisError("no German or English preset is installed")
            if settings.warmup:
                for language in sorted({code for voice in engine.voices.values() for code in voice.languages}):
                    voice = next(v.id for v in engine.voices.values() if language in v.languages)
                    engine.synthesize("Hallo." if language == "de" else "Hello.", voice, language)
        except Exception as error:  # nothing from a request is involved yet, so the message is safe
            log.error("engine %s unavailable: %s: %s", model, type(error).__name__, error)
            continue
        engines[model] = engine
    return engines
