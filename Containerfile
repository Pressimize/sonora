# No model weights, tokens or caches in this image: mount them at run time (README.md).
FROM docker.io/library/python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.lock ./
RUN pip install --require-hashes --only-binary=:all: -r requirements.lock \
    && pip check \
    && useradd --system --uid 10001 --user-group --no-create-home sonora
COPY LICENSE NOTICE.md ./
COPY sonora ./sonora
COPY scripts ./scripts
RUN chmod -R a+rX /app

# HOME and caches point at /tmp so the root filesystem can be mounted read-only.
ENV HOME=/tmp \
    HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 NEUTTS_TELEMETRY=0 DO_NOT_TRACK=1 \
    SONORA_NEUTTS_DIR=/models/neutts-mini-1 \
    SONORA_POKKA_DIR=/models/pokka-mini
USER 10001:10001
EXPOSE 8765
ENTRYPOINT ["python", "-m", "sonora"]
