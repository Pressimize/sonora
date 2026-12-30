"""`python -m sonora`: load tokens and engines, then serve."""

import logging
import os
import sys

from .config import Settings


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    log = logging.getLogger("sonora")
    log.setLevel(logging.INFO)
    settings = Settings.from_env()

    # Before any SDK is imported: no downloads, no usage reports, a fixed number of CPU threads.
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", NEUTTS_TELEMETRY="0", DO_NOT_TRACK="1")
    for name in ("RAYON_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[name] = str(settings.threads)

    import uvicorn

    from .app import create_app
    from .auth import TokenStore
    from .engines import load_engines

    try:
        tokens = TokenStore.from_file(settings.tokens_file)
    except (OSError, ValueError) as error:
        log.error("cannot load client tokens: %s", error)
        return 2
    engines = load_engines(settings)
    app = create_app(engines, tokens, queue_max=settings.queue_max, deadline_seconds=settings.deadline_seconds)
    log.info("serving on %s:%d engines=%s", settings.host, settings.port, ",".join(engines) or "none")
    uvicorn.run(app, host=settings.host, port=settings.port, access_log=False, log_level="warning",
                server_header=False, proxy_headers=False, limit_concurrency=64,
                timeout_keep_alive=5, timeout_graceful_shutdown=10)
    return 0


if __name__ == "__main__":
    sys.exit(main())
