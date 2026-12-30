# Sonora

CPU speech synthesis (German and English) for Hermes with NeuTTS Mini 1 and Pokka Mini.
No speech recognition, voice cloning, cloud request or model download. Plan and acceptance: [SPEC.md](SPEC.md).

## Quickstart (local build only)

Needs Linux x86-64, rootless Podman, the Hugging Face CLI (hf), curl and OpenSSL. NeuTTS requires AVX2 and FMA. Download weights separately (see
[Configuration](#configuration)). Pokka Mini alone is enough for a first run; an engine without weights is
simply not offered.

**Build the image on the machine that runs it. Do not push, save, export or copy the image:** it contains
voice presets of third parties ([NOTICE.md](NOTICE.md)).

```sh
# 1. In this folder, with model files outside the build context
set -eu
MODELS="$HOME/.local/share/sonora-models"
hf download bgub/pokka --revision 1d01f1defb43f71f35869675f0dd00be3a366ed1 --include "pokka-mini-q8/*" --local-dir "$MODELS/pokka"
test -r "$MODELS/pokka/pokka-mini-q8/model.safetensors"
podman build -t localhost/sonora:dev .

# 2. Save TOKEN in your client secret store before closing this shell.
TOKEN=$(openssl rand -hex 24)
printf 'example-client:%s\n' "$TOKEN" | podman secret create sonora_tokens -

# 3. start, reachable from this machine only (adjust the model path)
podman run -d --name sonora --read-only --tmpfs /tmp --cap-drop all --security-opt no-new-privileges \
  --cpus 2 --memory 2g --secret sonora_tokens,uid=10001,gid=10001,mode=0400 \
  -v "$MODELS/pokka/pokka-mini-q8":/models/pokka-mini:ro,Z \
  -e SONORA_HOST=0.0.0.0 -p 127.0.0.1:8765:8765 localhost/sonora:dev

# 4. Wait for readiness and try an English preset.
wait_for_sonora() {
  for i in $(seq 1 90); do
    curl -fs --max-time 2 http://127.0.0.1:8765/health >/dev/null && return 0
    sleep 1
  done
  podman logs sonora
  return 1
}
wait_for_sonora
curl -fsS -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8765/v1/voices?model=pokka-mini"
curl -fsS -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"model":"pokka-mini","voice":"en-us-f","language":"en","input":"Hello from Sonora."}' \
  -o hello.wav http://127.0.0.1:8765/v1/audio/speech
```

## HTTP API

Every route except `/health` needs `Authorization: Bearer <token>`.

| Route | Answer |
|---|---|
| `GET /health` | 200 `{"status":"ok"}`; 503 with no engine, or while an inference hangs far past its deadline |
| `GET /v1/models` | loaded models (`neutts-mini-1`, `pokka-mini`) with `languages` |
| `GET /v1/voices?model=…` | installed German and English presets: `id`, `name`, `languages` |
| `POST /v1/audio/speech` | 16-bit mono 24 kHz WAV |
| `GET /metrics` | Prometheus text: queue depth, outcomes, waiting and inference time; no per-client labels |

Supported subset of the OpenAI speech request (`Content-Type: application/json`, body up to 64 KiB):

| Field | Rule |
|---|---|
| `model`, `voice` | required; ids from the two discovery routes |
| `input` | 1–4000 characters, not blank, not punctuation only |
| `language` / `lang` | `de` or `en`, must match the voice; if both are absent the voice's language is used |
| `response_format` | `wav` or absent (the OpenAI default `mp3` is **not** produced) |
| `speed` | 1 or absent |
| `stream`, `stream_format` | only `false` / `audio` |
| other fields | ignored (for example `instructions`) |

Errors use `{"error":{"message","type","code"}}`: 400, 401, 404 unknown model, 413, 415, 429 with
`Retry-After` (queue full), 500, 503 (model not loaded or service unavailable), 504 (deadline).

## Queue

One FIFO for both engines, one inference at a time. Up to 16 requests wait. The deadline (default 180 s)
covers waiting and synthesis. A client that leaves or times out frees its queue place at once. A synthesis
that already runs cannot be interrupted: it finishes unheard, and the next one starts only afterwards.

## Configuration

| Variable | Default | |
|---|---|---|
| `SONORA_HOST` / `SONORA_PORT` | `127.0.0.1` / `8765` | loopback unless opened on purpose; no TLS |
| `SONORA_TOKENS_FILE` | `/run/secrets/sonora_tokens` | one `client:token` per line, token ≥ 24 characters |
| `SONORA_QUEUE_MAX` | `16` | waiting requests |
| `SONORA_DEADLINE_SECONDS` | `180` | |
| `SONORA_THREADS` | `2` | per engine; limit the CPUs of the container as well |
| `SONORA_WARMUP` | `1` | speak one word per language at start; a model that fails is not offered |
| `SONORA_NEUTTS_DIR` | image: `/models/neutts-mini-1` | `neutts-backbone-q8_0.gguf`, `neutts-decoder-q8_0.gguf` |
| `SONORA_POKKA_DIR` | image: `/models/pokka-mini` | the `pokka-mini-q8` folder of `bgub/pokka` |

Get the weights once, outside the service, and mount them read-only. NeuTTS is gated: accept its terms on
Hugging Face first. Tested revisions: NeuTTS `0d00c58515ae2063ef41a9781a64005a0bab6ed0`, Pokka `1d01f1defb43f71f35869675f0dd00be3a366ed1`.

## Run with both engines

Continue in the same shell after the quickstart. Accept the terms for
[NeuTTS Mini 1](https://huggingface.co/neuphonic/neutts-mini-1) and sign in with
`hf auth login` on the host. The following replaces only the disposable quickstart
container. It reuses the image and client secret. Stop here if you need to keep that container.

```sh
hf download neuphonic/neutts-mini-1 neutts-backbone-q8_0.gguf neutts-decoder-q8_0.gguf --revision 0d00c58515ae2063ef41a9781a64005a0bab6ed0 --local-dir "$MODELS/neutts-mini-1"
podman stop sonora
podman rm sonora
podman run -d --name sonora --read-only --tmpfs /tmp --cap-drop all --security-opt no-new-privileges \
  --cpus 2 --memory 2g --secret sonora_tokens,uid=10001,gid=10001,mode=0400 \
  -v "$MODELS/neutts-mini-1":/models/neutts-mini-1:ro,Z \
  -v "$MODELS/pokka/pokka-mini-q8":/models/pokka-mini:ro,Z \
  -e SONORA_HOST=0.0.0.0 -p 127.0.0.1:8765:8765 localhost/sonora:dev
wait_for_sonora
curl -fsS -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8765/v1/models
```

Check that both model IDs appear. Health requires only one engine. The model folders must be readable for uid 10001. Inside the container the server must listen on
`0.0.0.0` to be published; keep the published address on loopback until network access is wanted.

## Test

Use a fresh Python 3.12 virtual environment for pytest. Run the container checks after starting both engines.

```sh
pip install --require-hashes -r requirements-dev.lock && python -m pytest          # no SDK, no weights
podman exec -w /app/scripts sonora python -B smoke.py            # both models, both languages
podman exec -w /app/scripts sonora python -B smoke.py --expect pokka-mini --all-voices
podman exec -w /app/scripts sonora python -B bench.py
```

`requirements.lock` pins every package by hash; its header holds the command that rebuilds it. Refresh the test lock with
`uv pip compile --no-header --no-annotate --generate-hashes --universal --python-version 3.12 requirements-dev.txt -o requirements-dev.lock`.
The base image is pinned by digest.

## Measured (x86-64 Linux, 2026-12-30)

Container without network, read-only, two CPUs by affinity, Pokka Mini only, German preset, sentence
"Der Termin ist am zwölften Oktober." (2.3 s audio). Seconds until the last answer:

| start without warmup | first request | 1 | 2 | 4 | 7 |
|---:|---:|---:|---:|---:|---:|
| 0.8 s to ready | 0.41 | 0.37 | 0.74 | 1.47 | 2.63 |

0.16 s compute per second of audio, RSS 242 MiB, peak 465 MiB after 4000-character inputs (start with
warm page cache). The native SDK alone measured 0.13–0.16 and 223–228 MiB on the same machine. A 4000-character
input gives 6 to 12.5 minutes of audio and needs 57–103 s; behind others it can reach the deadline.

## Integration checks and limits

- Separate Linux container checks used two CPUs and a 1 GiB memory limit. Both engines
  produced German and English speech. A local recognizer recovered the date in the German
  sample and the update message in the English sample. These checks cover short prompts.
- The automated smoke test checks format, length and signal level. It cannot judge voice
  quality or guarantee that every word is spoken.
- Pokka's runtime cuts a chunk off after 24 s without an error. Sonora keeps chunks small, retries smaller
  ones and fails with 500 rather than return cut audio. Inputs of one or two characters may carry noise.
- Vox can call Sonora directly. Home Assistant via a Wyoming bridge remains unverified.

## License and authors

The code of this project is released under the [MIT License](LICENSE), Copyright (c) 2026 Pressimize.
Third-party software, models and voices are not covered and keep their own terms: see [NOTICE.md](NOTICE.md).
NeuTTS (NeuTTS Open License 1.1) allows commercial use only below a revenue limit.

Authors: Pressimize, with Claude (Anthropic) as co-author.
