"""Smoke test of a running server: auth, discovery, both languages, real WAV output."""

import argparse
import sys
import time

from client import Client, inspect_wav

SENTENCES = {
    "de": "Der Termin ist am 12. Oktober um 14:30 Uhr.",
    "en": "The appointment is on October 12th at half past two.",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--tokens", default="/run/secrets/sonora_tokens")
    parser.add_argument("--expect", nargs="+", default=["neutts-mini-1", "pokka-mini"], help="models that must work")
    parser.add_argument("--all-voices", action="store_true", help="every preset, not one per language")
    args = parser.parse_args()
    client = Client(args.url, args.tokens)

    assert client.request("/health")[0] == 200, "not ready"
    assert client.request("/v1/models", token="wrong-wrong-wrong-wrong-wrong")[0] == 401, "bad token accepted"
    models = {model["id"]: model["languages"] for model in client.data("/v1/models")}
    missing = set(args.expect) - set(models)
    assert not missing, f"models missing: {sorted(missing)}"

    for model, languages in models.items():
        assert set(languages) == {"de", "en"}, f"{model} offers {languages}"
        voices = client.data(f"/v1/voices?model={model}")
        for language in languages:
            matching = [voice["id"] for voice in voices if language in voice["languages"]]
            for voice in matching if args.all_voices else matching[:1]:
                started = time.monotonic()
                seconds, rms = inspect_wav(client.speak(model, voice, language, SENTENCES[language]))
                elapsed = time.monotonic() - started
                assert 1.0 < seconds < 15 and rms > 200, f"{model}/{voice}: {seconds:.2f}s rms {rms:.0f}"
                print(f"ok {model} {language} {voice}: {seconds:.2f}s audio, rms {rms:.0f}, {elapsed:.2f}s request")
    print(f"smoke ok: {', '.join(models)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
