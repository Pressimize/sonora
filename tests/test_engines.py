"""Adapter logic without weights: the SDK modules are replaced by small fakes."""

import json
import sys
import types
import warnings

import numpy as np
import pytest

from sonora.config import Settings
from sonora.engines import InvalidText, SynthesisError, load_engines
from sonora.engines.text import split_text


def test_split_keeps_every_word_within_the_limit():
    text = ("Der Termin ist am 12. Oktober um 14:30 Uhr. Danach folgt Version 3.12.1! "
            + "Wort, " * 100 + "a" * 300)
    chunks = split_text(text, 240)
    assert all(0 < len(chunk) <= 240 for chunk in chunks)
    assert "".join(chunks).replace(" ", "") == text.replace(" ", "")
    assert split_text(text[:60], 40)[0] == "Der Termin ist am 12. Oktober um 14:30"


class FakeMini:
    BACKBONE_FILE, DECODER_FILE = "backbone.gguf", "decoder.gguf"
    SPEAKERS = ("lena", "nora", "louis", "ghost")
    sample_rate = 24000

    def __init__(self, folder, **options):
        FakeMini.options = options
        FakeMini.texts = []
        FakeMini.mode = "ok"

    def infer(self, text, speaker=None, language=None):
        FakeMini.texts.append(text)
        if FakeMini.mode == "refuse":
            raise ValueError("too long")
        if FakeMini.mode == "cut-always" or (FakeMini.mode == "cut-long" and len(text) > 120):
            warnings.warn("the audio stopped at the 30 s limit before the end of the text")
        return np.full(100, 0.5, dtype=np.float32)


@pytest.fixture
def neutts(tmp_path, monkeypatch):
    package = tmp_path / "package"
    (package / "voices").mkdir(parents=True)
    catalog = {"lena": "de", "nora": "en", "louis": "fr", "ghost": "de"}
    (package / "voices" / "voices.json").write_text(json.dumps({k: {"language": v} for k, v in catalog.items()}))
    for name in ("lena", "nora", "louis"):
        (package / "voices" / f"{name}.mtv").write_bytes(b"x")
    module = types.ModuleType("neutts")
    module.__file__, module.NeuTTSMini = str(package / "__init__.py"), FakeMini
    monkeypatch.setitem(sys.modules, "neutts", module)
    model = tmp_path / "model"
    model.mkdir()
    for name in ("backbone.gguf", "decoder.gguf"):
        (model / name).write_bytes(b"x")
    return load_engines(Settings(neutts_dir=str(model), warmup=False))["neutts-mini-1"]


def test_neutts_offers_only_installed_german_and_english_presets(neutts):
    assert {v.id: v.languages for v in neutts.voices.values()} == {"lena": ("de",), "nora": ("en",)}
    assert FakeMini.options["n_threads"] == 2
    assert FakeMini.options["telemetry"] is False and FakeMini.options["watermark"] is False


def test_neutts_splits_long_and_cut_off_text(neutts):
    audio = neutts.synthesize("Ein ganzer Satz steht hier. " * 30, "lena", "de")
    assert len(FakeMini.texts) > 1 and max(map(len, FakeMini.texts)) <= 240
    assert len(audio.pcm) > len(FakeMini.texts) * 200
    FakeMini.mode, FakeMini.texts = "cut-long", []
    neutts.synthesize("wort " * 45, "lena", "de")
    assert len(FakeMini.texts) == 3


def test_neutts_refusal_and_persistent_cut_off(neutts):
    FakeMini.mode = "refuse"
    with pytest.raises(InvalidText):
        neutts.synthesize("!!!", "lena", "de")
    FakeMini.mode = "cut-always"
    with pytest.raises(SynthesisError):
        neutts.synthesize("Kurz.", "lena", "de")


class FakePokka:
    SAMPLE_RATE = 24000
    cap_above = None  # chunk sizes above this hit the SDK's 24 second limit
    tokens = 80

    @classmethod
    def from_pretrained(cls, folder, **options):
        cls.options = options
        return cls()

    def list_voices(self):
        return ["de", "en-gb-m", "fr", "missing"]

    def load_voice(self, name):
        return f"latents:{name}"

    def generate(self, text, **options):
        FakePokka.generated = options
        cut = FakePokka.cap_above is not None and options["max_tokens_per_chunk"] > FakePokka.cap_above
        return np.zeros(10, dtype=np.float32), {"chunks": [{"hit_cap": False, "tokens": 90},
                                                           {"hit_cap": cut, "tokens": FakePokka.tokens}]}


@pytest.fixture
def pokka_dir(tmp_path, monkeypatch):
    module = types.ModuleType("pokka")
    module.PokkaTTS = FakePokka
    monkeypatch.setitem(sys.modules, "pokka", module)
    (tmp_path / "voices").mkdir()
    for name in ("config.json", "model.safetensors", "tokenizer-v5.json", "de.bin", "gb.bin", "fr.bin"):
        (tmp_path / name if "." in name and not name.endswith(".bin") else tmp_path / "voices" / name).write_bytes(b"x")
    mini = ["pokka-mini"]
    entries = [("de", "de", "de", "de.bin", mini), ("en-gb-m", "en", "en-GB", "gb.bin", mini),
               ("fr", "fr", "fr", "fr.bin", mini), ("missing", "de", "de", "none.bin", mini),
               ("flagship", "de", "de", "de.bin", ["pokka"])]
    voices = [{"id": i, "lang": lang, "variety": v, "preset_file": f, "models": m, "name": i.upper()}
              for i, lang, v, f, m in entries]
    (tmp_path / "voices" / "voices.json").write_text(json.dumps({"voices": voices}))
    return str(tmp_path)


def test_pokka_offers_real_presets_and_passes_the_british_variety(pokka_dir):
    engine = load_engines(Settings(pokka_dir=pokka_dir))["pokka-mini"]
    assert list(engine.voices) == ["de", "en-gb-m"]
    assert FakePokka.options == {"variant": "pokka-mini", "backend": "cpu"}
    engine.synthesize("Hello.", "en-gb-m", "en")
    assert FakePokka.generated == {"lang": "en", "voice": "latents:en-gb-m", "variety": "en-GB",
                                   "max_tokens_per_chunk": 100}


def test_pokka_never_returns_truncated_audio(pokka_dir, monkeypatch):
    engine = load_engines(Settings(pokka_dir=pokka_dir, warmup=False))["pokka-mini"]
    monkeypatch.setattr(FakePokka, "cap_above", 50)
    engine.synthesize("Hallo.", "de", "de")
    assert FakePokka.generated["max_tokens_per_chunk"] == 50
    monkeypatch.setattr(FakePokka, "cap_above", 0)
    with pytest.raises(SynthesisError):
        engine.synthesize("Hallo.", "de", "de")
    monkeypatch.setattr(FakePokka, "tokens", 2)
    engine.synthesize("a", "de", "de")


def test_missing_weights_disable_only_that_engine(tmp_path, pokka_dir, caplog, monkeypatch):
    module = types.ModuleType("neutts")
    module.NeuTTSMini = FakeMini
    monkeypatch.setitem(sys.modules, "neutts", module)
    engines = load_engines(Settings(neutts_dir=str(tmp_path / "absent"), pokka_dir=pokka_dir))
    assert list(engines) == ["pokka-mini"]
    assert "neutts-mini-1 unavailable" in caplog.text
