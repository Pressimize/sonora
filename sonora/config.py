"""Settings from the environment. Nothing here is taken from a request."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8765
    tokens_file: str = "/run/secrets/sonora_tokens"
    queue_max: int = 16
    deadline_seconds: float = 180.0
    threads: int = 2
    warmup: bool = True
    neutts_dir: str | None = None
    pokka_dir: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        settings = cls(
            host=env.get("SONORA_HOST") or cls.host,
            port=int(env.get("SONORA_PORT") or cls.port),
            tokens_file=env.get("SONORA_TOKENS_FILE") or cls.tokens_file,
            queue_max=int(env.get("SONORA_QUEUE_MAX") or cls.queue_max),
            deadline_seconds=float(env.get("SONORA_DEADLINE_SECONDS") or cls.deadline_seconds),
            threads=int(env.get("SONORA_THREADS") or cls.threads),
            warmup=(env.get("SONORA_WARMUP") or "1") != "0",
            neutts_dir=env.get("SONORA_NEUTTS_DIR") or None,
            pokka_dir=env.get("SONORA_POKKA_DIR") or None,
        )
        if settings.queue_max < 0 or settings.threads < 1:
            raise ValueError("SONORA_QUEUE_MAX must be >= 0 and SONORA_THREADS >= 1")
        if not (math.isfinite(settings.deadline_seconds) and settings.deadline_seconds > 0):
            raise ValueError("SONORA_DEADLINE_SECONDS must be a positive number")
        return settings
