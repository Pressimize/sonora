"""Pokka Mini through its Rust CPU runtime (pokka-tts 1.2)."""

import json
from pathlib import Path

from . import LANGUAGES, POKKA_ID, Audio, InvalidText, SynthesisError, Voice
from .pcm import to_audio

VARIANT = "pokka-mini"
# The SDK stops a chunk after 24 seconds of audio and drops the rest. Its default of 280 tokens per chunk
# runs into that; up to 100 stayed below it for German and English. Smaller sizes are the fallback.
CHUNK_TOKENS = (100, 50, 25)
# A chunk of a few tokens ("a") may reach its own small step limit without anything being lost.
SHORT_CHUNK_TOKENS = 5


class PokkaEngine:
    id = POKKA_ID

    def __init__(self, model_dir: str):
        folder = Path(model_dir)
        # The SDK treats a missing path as a Hugging Face repo, so only a complete folder reaches it.
        for name in ("config.json", "model.safetensors", "tokenizer-v5.json", "voices/voices.json"):
            if not (folder / name).is_file():
                raise FileNotFoundError(f"missing model file {name} in {folder}")
        from pokka import PokkaTTS

        self._tts = PokkaTTS.from_pretrained(folder, variant=VARIANT, backend="cpu")
        entries = read_presets(folder / "voices", set(self._tts.list_voices()))
        self.voices = {key: Voice(key, entry.get("name", key), (entry["lang"],)) for key, entry in entries.items()}
        self._presets = {key: (self._tts.load_voice(key), _variety(entry)) for key, entry in entries.items()}

    def synthesize(self, text: str, voice: str, language: str) -> Audio:
        latents, variety = self._presets[voice]
        for tokens in CHUNK_TOKENS:
            samples, info = self._tts.generate(text, lang=language, voice=latents, variety=variety,
                                               max_tokens_per_chunk=tokens)
            if not any(_cut_short(chunk) for chunk in info.get("chunks", ())):
                break
        else:
            raise SynthesisError("audio was cut short")
        if len(samples) == 0:
            raise InvalidText()
        return to_audio(samples, self._tts.SAMPLE_RATE)


def _cut_short(chunk: dict) -> bool:
    return bool(chunk.get("hit_cap")) and chunk.get("tokens", SHORT_CHUNK_TOKENS + 1) > SHORT_CHUNK_TOKENS


def read_presets(folder: Path, known: set[str]) -> dict[str, dict]:
    """German and English presets of the mini model whose files are present."""
    catalog = json.loads((folder / "voices.json").read_text(encoding="utf-8"))
    presets = {}
    for entry in catalog["voices"]:
        if (entry.get("lang") in LANGUAGES and VARIANT in entry.get("models", ())
                and entry.get("id") in known and (folder / entry.get("preset_file", "")).is_file()):
            presets[entry["id"]] = entry
    return presets


def _variety(entry: dict) -> str | None:
    """British and Australian presets read text their way; other presets use the SDK default."""
    variety = entry.get("variety")
    return variety if isinstance(variety, str) and variety.startswith("en-") else None
