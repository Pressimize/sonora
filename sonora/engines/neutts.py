"""NeuTTS Mini 1 through its native CPU runtime (neutts 2.1)."""

import json
import warnings
from pathlib import Path

import numpy as np

from . import LANGUAGES, NEUTTS_ID, Audio, InvalidText, SynthesisError, Voice
from .pcm import to_audio
from .text import halve, split_text

CHUNK_CHARS = 240  # well below the SDK's 30 seconds per call, also when numbers are read out
PAUSE_SECONDS = 0.2
SEED = 470  # the same request gives the same audio


class NeuTTSEngine:
    id = NEUTTS_ID

    def __init__(self, model_dir: str, *, threads: int = 2):
        folder = Path(model_dir)
        import neutts
        from neutts import NeuTTSMini

        # The SDK downloads anything that is not a folder, so only a complete folder reaches it.
        for name in (NeuTTSMini.BACKBONE_FILE, NeuTTSMini.DECODER_FILE):
            if not (folder / name).is_file():
                raise FileNotFoundError(f"missing model file {name} in {folder}")
        self._tts = NeuTTSMini(str(folder), language="en", seed=SEED, n_threads=threads,
                               neural_engine="off", watermark=False, telemetry=False)
        self.voices = read_voices(Path(neutts.__file__).parent / "voices", NeuTTSMini.SPEAKERS)

    def synthesize(self, text: str, voice: str, language: str) -> Audio:
        rate = self._tts.sample_rate
        pause = np.zeros(int(rate * PAUSE_SECONDS), dtype=np.float32)
        parts: list = []
        for chunk in split_text(text, CHUNK_CHARS):
            for samples in self._speak(chunk, voice, language):
                if parts:
                    parts.append(pause)
                parts.append(samples)
        if not parts:
            raise InvalidText()
        return to_audio(np.concatenate(parts), rate)

    def _speak(self, text: str, voice: str, language: str) -> list:
        """Audio for `text`, divided further if the engine refuses it or cuts it off."""
        refused = False
        with warnings.catch_warnings(record=True) as caught:  # safe: one inference thread
            warnings.simplefilter("always")
            try:
                samples = self._tts.infer(text, speaker=voice, language=language)
            except ValueError:
                refused = True
        if not refused and not any("limit" in str(warning.message) for warning in caught):
            return [samples]
        halves = halve(text)
        if halves is None:
            if refused:
                raise InvalidText()
            raise SynthesisError("audio was cut short")
        return [part for half in halves for part in self._speak(half, voice, language)]


def read_voices(folder: Path, speakers) -> dict[str, Voice]:
    """The German and English presets that the installed package ships."""
    catalog = json.loads((folder / "voices.json").read_text(encoding="utf-8"))
    voices = {}
    for name in speakers:
        language = catalog.get(name, {}).get("language")
        if language in LANGUAGES and (folder / f"{name}.mtv").is_file():
            voices[name] = Voice(name, name.title(), (language,))
    return voices
