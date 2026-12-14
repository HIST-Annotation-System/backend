FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.9.26 /uv /uvx /bin/

WORKDIR /app

ENV UV_PROJECT_ENVIRONMENT="/opt/venv"
ENV PATH="/opt/venv/bin:$PATH"

COPY pyproject.toml uv.lock ./

# --no-dev: type checkers and stubs stay out of the image.
RUN uv sync --frozen --no-dev

COPY . .

EXPOSE 8000

# Last, so a new commit does not invalidate the dependency layers.
ARG GIT_SHA=unknown
ENV GIT_SHA=$GIT_SHA

# The virtualenv is on PATH, so no `uv run`: it would re-resolve the lockfile on every container start.
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
