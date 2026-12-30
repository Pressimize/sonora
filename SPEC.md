# Sonora v1 – implementation and acceptance plan

Sonora serves German and English speech on Linux x86-64 CPU. Clients are Vox and later Home Assistant via a Wyoming bridge. Transcription stays in CrispASR with Cohere Transcribe 2 Nano Q8. No STT inside Sonora. No voice cloning, cloud requests or model downloads in the request path.

## HTTP contract

- GET /health returns minimal readiness without secrets. Protected routes use per-client bearer tokens from a mounted secret, constant-time comparison. Loopback default. No user text, audio, keys or sensitive request bodies in logs or metrics.
- GET /v1/models returns OpenAI-style data with id and languages. Stable ids neutts-mini-1 and pokka-mini. GET /v1/voices?model=... returns data with id, name, languages. Expose available engines and installed presets only. No fixed agent voice assignments.
- POST /v1/audio/speech accepts model, input (1–4000 nonblank characters), voice, language (de/en), response_format=wav, speed (1 default, reject unsupported values explicitly). Return PCM WAV, audio/wav. Validate model/voice/language pair. Reject invalid requests with safe 4xx. No arbitrary paths. Accept lang as alias when unambiguous. Document supported subset.
- One shared FIFO for both engines. One active inference, bounded waiting (default 16), configurable deadline, skip cancelled and expired jobs, 429 with Retry-After when full, 503 unavailable, 504 timeout. Never start overlapping work after a timeout. Protected metrics for queue depth, latency and errors without per-user labels.
- Native CPU SDKs, two threads, offline mounted weights. NeuTTSMini with telemetry disabled and PokkaTTS mini CPU. Never embed gated weights, tokens or caches in images. Document attribution and source/license requirements. No redistribution of voices or recordings.

## Delivery sequence

1. API, scheduler, deterministic fake-engine tests and CI. Verify auth, malformed input, overload, cancellation, timeout, FIFO and no persistence.
2. Native engines and reproducible non-root container. Offline smoke tests with real WAV output, model discovery and both languages. Measure cold/warm, RSS and 1/2/4/7 parallel requests. Compare with the original SDKs measured on the same machine.
3. Vox and Verba remote providers, local network opt-in, model discovery, timeouts and fallback. Never forward credentials across redirects. Keep existing clients working.
4. Isolated integration on a test machine with paired STT/TTS load. Prepare pinned rootless Quadlets with independent CPU limits, secrets, monitoring, rollback and backup. Pilot one client first. Preserve existing settings and providers. No wider rollout before pilot acceptance.
5. Periodic health, capacity, dependency and regression reviews. No automatic voice changes. Home Assistant is future scope. Keep Wyoming compatibility via OpenAI speech adapter. No activation now.