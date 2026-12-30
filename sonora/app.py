"""The HTTP contract. Error messages are fixed texts: nothing a client sent is echoed or logged."""

import asyncio
import contextlib
import functools
import json
import logging
import time
import unicodedata

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from .audio import wav_bytes
from .auth import TokenStore
from .engines import KNOWN_MODELS, LANGUAGES, Engine, InvalidText
from .metrics import Metrics
from .scheduler import DeadlineExceeded, QueueFull, Scheduler, Unavailable, WorkFailed

log = logging.getLogger("sonora")

MAX_INPUT_CHARS = 4000
MAX_BODY_BYTES = 64 * 1024
BODY_TIMEOUT_SECONDS = 10.0
RETRY_AFTER_SECONDS = 5


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        super().__init__(code)
        self.status, self.code, self.message, self.headers = status, code, message, headers or {}

    def response(self) -> JSONResponse:
        kind = "server_error" if self.status >= 500 else "invalid_request_error"
        body = {"error": {"message": self.message, "type": kind, "code": self.code}}
        return JSONResponse(body, status_code=self.status, headers=self.headers)


def create_app(engines: dict[str, Engine], tokens: TokenStore, *, queue_max: int = 16,
               deadline_seconds: float = 180.0, stuck_after: float | None = None) -> Starlette:
    metrics = Metrics()
    scheduler: Scheduler | None = None

    def route(name: str, handler, *, protected: bool = True):
        @functools.wraps(handler)
        async def wrapped(request: Request) -> Response:
            try:
                if protected and tokens.authenticate(request.headers.get("authorization")) is None:
                    metrics.count("sonora_auth_failures_total")
                    raise ApiError(401, "unauthorized", "A valid bearer token is required.",
                                   {"WWW-Authenticate": "Bearer"})
                response = await handler(request)
            except ApiError as error:
                response = error.response()
            except ClientDisconnect:
                response = Response(status_code=499)
            except Exception as error:  # the message may quote the request: log the type only
                log.error("unhandled error route=%s type=%s", name, type(error).__name__)
                response = ApiError(500, "internal_error", "Internal error.").response()
            response.headers["Cache-Control"] = "no-store"
            metrics.count("sonora_http_requests_total", route=name, status=str(response.status_code))
            return response

        return wrapped

    def ready() -> bool:
        return bool(engines) and scheduler is not None and scheduler.available

    async def health(request: Request) -> Response:
        ok = ready()
        return JSONResponse({"status": "ok" if ok else "unavailable"}, status_code=200 if ok else 503)

    async def models(request: Request) -> Response:
        data = [{"id": engine.id, "object": "model", "owned_by": "sonora", "languages": languages_of(engine)}
                for engine in engines.values()]
        return JSONResponse({"object": "list", "data": data})

    def engine_for(model: object) -> Engine:
        if not isinstance(model, str) or not model:
            raise ApiError(400, "missing_model", "'model' is required.")
        if model in engines:
            return engines[model]
        if model in KNOWN_MODELS:
            raise ApiError(503, "model_unavailable", "This model is not installed or failed to load.")
        raise ApiError(404, "model_not_found", "Unknown model.")

    async def voices(request: Request) -> Response:
        engine = engine_for(request.query_params.get("model"))
        data = [{"id": voice.id, "name": voice.name, "languages": list(voice.languages)}
                for voice in engine.voices.values()]
        return JSONResponse({"object": "list", "data": data})

    async def read_json(request: Request) -> dict:
        media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if media_type != "application/json":
            raise ApiError(415, "unsupported_media_type", "Send application/json.")
        body = bytearray()
        try:
            async with asyncio.timeout(BODY_TIMEOUT_SECONDS):
                async for chunk in request.stream():
                    body += chunk
                    if len(body) > MAX_BODY_BYTES:
                        raise ApiError(413, "request_too_large", "The request body is too large.")
        except TimeoutError:
            raise ApiError(408, "request_timeout", "The request body arrived too slowly.") from None
        try:
            payload = json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            raise ApiError(400, "invalid_json", "The body is not valid JSON.") from None
        if not isinstance(payload, dict):
            raise ApiError(400, "invalid_json", "The body must be a JSON object.")
        return payload

    def parse_speech(payload: dict) -> tuple[Engine, str, str, str]:
        engine = engine_for(payload.get("model"))

        text = payload.get("input")
        if not isinstance(text, str) or not text.strip():
            raise ApiError(400, "invalid_input", "'input' must be a non-blank string.")
        if len(text) > MAX_INPUT_CHARS:
            raise ApiError(400, "input_too_long", f"'input' may have at most {MAX_INPUT_CHARS} characters.")
        if any((ord(c) < 32 and c not in "\t\n\r") or 0xD800 <= ord(c) <= 0xDFFF for c in text):
            raise ApiError(400, "invalid_input", "'input' contains control characters or invalid Unicode.")
        if all(c.isspace() or unicodedata.category(c).startswith("P") for c in text):
            raise ApiError(400, "unspeakable_input", "'input' holds nothing but punctuation.")

        voice_id = payload.get("voice")
        if not isinstance(voice_id, str) or voice_id not in engine.voices:
            raise ApiError(400, "invalid_voice", "'voice' must be a voice id listed for this model.")
        voice = engine.voices[voice_id]

        language, alias = payload.get("language"), payload.get("lang")
        if language is not None and alias is not None and language != alias:
            raise ApiError(400, "ambiguous_language", "'language' and 'lang' disagree.")
        language = alias if language is None else language
        if language is None and len(voice.languages) == 1:
            language = voice.languages[0]
        if not isinstance(language, str) or language not in LANGUAGES:
            raise ApiError(400, "invalid_language", "'language' must be 'de' or 'en'.")
        if language not in voice.languages:
            raise ApiError(400, "language_mismatch", "This voice does not speak the requested language.")

        if payload.get("response_format", "wav") != "wav":
            raise ApiError(400, "unsupported_response_format", "Only response_format 'wav' is supported.")
        speed = payload.get("speed", 1)
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or speed != 1:
            raise ApiError(400, "unsupported_speed", "Only speed 1 is supported.")
        if payload.get("stream", False) is not False or payload.get("stream_format", "audio") != "audio":
            raise ApiError(400, "unsupported_stream", "Streaming is not supported.")
        return engine, text, voice_id, language

    async def speech(request: Request) -> Response:
        engine, text, voice, language = parse_speech(await read_json(request))

        def work() -> bytes:
            return wav_bytes(engine.synthesize(text, voice, language))

        started = time.monotonic()
        outcome = "cancelled"
        job = asyncio.ensure_future(scheduler.submit(engine.id, work))
        gone = asyncio.ensure_future(_disconnected(request))
        try:
            await asyncio.wait({job, gone}, return_when=asyncio.FIRST_COMPLETED)
            if not job.done():
                return Response(status_code=499)
            try:
                wav = job.result()
            except QueueFull:
                outcome = "overloaded"
                raise ApiError(429, "queue_full", "The queue is full. Retry later.",
                               {"Retry-After": str(RETRY_AFTER_SECONDS)}) from None
            except Unavailable:
                outcome = "unavailable"
                raise ApiError(503, "unavailable", "The service cannot take work right now.") from None
            except DeadlineExceeded:
                outcome = "timeout"
                raise ApiError(504, "timeout", "Synthesis did not finish in time.") from None
            except WorkFailed as error:
                if isinstance(error.cause, InvalidText):
                    outcome = "invalid_text"
                    raise ApiError(400, "unspeakable_input", "The engine cannot speak this input.") from None
                outcome = "error"
                log.error("synthesis failed engine=%s type=%s", engine.id, type(error.cause).__name__)
                raise ApiError(500, "synthesis_failed", "Synthesis failed.") from None
            outcome = "ok"
            return Response(wav, media_type="audio/wav")
        finally:
            for task in (job, gone):
                task.cancel()
            await asyncio.gather(job, gone, return_exceptions=True)
            elapsed = time.monotonic() - started
            metrics.count("sonora_speech_total", engine=engine.id, outcome=outcome)
            metrics.observe("sonora_speech_seconds", elapsed, engine=engine.id)
            log.info("speech engine=%s outcome=%s ms=%d", engine.id, outcome, elapsed * 1000)

    async def metrics_page(request: Request) -> Response:
        gauges = [("sonora_queue_depth", {}, scheduler.depth),
                  ("sonora_inference_active", {}, int(scheduler.busy)),
                  ("sonora_inference_stuck", {}, int(scheduler.stuck))]
        gauges += [("sonora_engine_available", {"engine": model}, int(model in engines)) for model in KNOWN_MODELS]
        return PlainTextResponse(metrics.render(gauges), media_type="text/plain; version=0.0.4")

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        nonlocal scheduler
        scheduler = Scheduler(queue_max, deadline_seconds, metrics, stuck_after)
        scheduler.start()
        app.state.scheduler = scheduler
        try:
            yield
        finally:
            await scheduler.close()

    async def not_found(request: Request, error: HTTPException) -> Response:
        code = "method_not_allowed" if error.status_code == 405 else "not_found"
        return ApiError(error.status_code, code, "No such route.", error.headers).response()

    return Starlette(
        routes=[
            Route("/health", route("health", health, protected=False), methods=["GET"]),
            Route("/v1/models", route("models", models), methods=["GET"]),
            Route("/v1/voices", route("voices", voices), methods=["GET"]),
            Route("/v1/audio/speech", route("speech", speech), methods=["POST"]),
            Route("/metrics", route("metrics", metrics_page), methods=["GET"]),
        ],
        lifespan=lifespan,
        exception_handlers={HTTPException: not_found},
    )


def languages_of(engine: Engine) -> list[str]:
    return sorted({language for voice in engine.voices.values() for language in voice.languages})


async def _disconnected(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass
