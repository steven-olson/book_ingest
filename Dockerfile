# Image for the ingest service.
#
# The Textual TUI is the primary entry point and needs a TTY, so this
# image is designed to be run via `docker compose run --rm ingest …`
# (interactive) or `docker compose exec ingest …` against a container
# kept alive by the default CMD.

FROM python:3.12-slim

# uv: fast dependency installer; reads the project's uv.lock for
# reproducible installs.
COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /uvx /bin/

WORKDIR /app

# Install dependencies in their own layer so source-only edits don't
# bust the dep cache. `--no-install-project` skips installing the
# project itself (it has no build-system entry; we run it via module
# path against the source on PYTHONPATH).
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

# Put the project venv on PATH so `python` / installed entry points
# resolve to the locked environment without an explicit `uv run`.
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Source code last — most-changed layer, smallest cache invalidation.
COPY src/ ./src/

# Stay alive so `docker compose exec` and `docker compose run` work
# without needing to override the command.
CMD ["tail", "-f", "/dev/null"]
