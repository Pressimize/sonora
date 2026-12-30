"""Latency against a running server: first request, then 1/2/4/7 parallel requests (time to the last one)."""

import argparse
import time
from concurrent.futures import ThreadPoolExecutor

from client import Client, inspect_wav

SENTENCE = "Der Termin ist am zwölften Oktober."


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--tokens", default="/run/secrets/sonora_tokens")
    args = parser.parse_args()
    client = Client(args.url, args.tokens)

    print("| model | voice | first | 1 | 2 | 4 | 7 | audio per request | compute per audio second |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for model in (entry["id"] for entry in client.data("/v1/models")):
        voice = next(v["id"] for v in client.data(f"/v1/voices?model={model}") if "de" in v["languages"])
        call = lambda _=None: client.speak(model, voice, "de", SENTENCE)
        started = time.monotonic()
        seconds, _ = inspect_wav(call())
        first = time.monotonic() - started
        walls = []
        for parallel in (1, 2, 4, 7):
            with ThreadPoolExecutor(parallel) as pool:
                started = time.monotonic()
                list(pool.map(call, range(parallel)))
                walls.append(time.monotonic() - started)
        row = " | ".join(f"{value:.2f}" for value in (first, *walls))
        print(f"| {model} | {voice} | {row} | {seconds:.2f}s | {walls[0] / seconds:.2f} |")


if __name__ == "__main__":
    main()
