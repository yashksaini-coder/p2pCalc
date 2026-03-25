FROM python:3.13-slim

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev libgmp-dev curl && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock ./
COPY src/ src/

COPY scripts/ scripts/

RUN uv sync --no-dev --frozen

EXPOSE 8001 9000

ENTRYPOINT ["uv", "run", "p2pcalc"]
