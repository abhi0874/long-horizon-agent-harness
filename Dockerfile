FROM ghcr.io/astral-sh/uv:0.11.26@sha256:3d868e555f8f1dbc324afa005066cd11e1053fc4743b9808ca8025283e65efa5 AS uv
FROM python:3.12.13-slim-bookworm@sha256:4766d8b510c428e595d74b9cc5bbb2fae8e26316fffb4adc89908d79aacd58a2 AS python
FROM python AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/harness
WORKDIR /build
COPY pyproject.toml uv.lock .python-version README.md LICENSE ./
COPY src/ ./src/
RUN uv sync --locked --no-dev --no-editable --no-cache

FROM python AS runtime
RUN groupadd --gid 10001 harness \
    && useradd --uid 10001 --gid 10001 --no-create-home harness \
    && install -d -m 0700 -o 10001 -g 10001 /runs
COPY --from=build /opt/harness /opt/harness
ENV PATH="/opt/harness/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 \
    HARNESS_CONTAINER_MODE=offline
USER 10001:10001
WORKDIR /runs
ENTRYPOINT ["/opt/harness/bin/harness"]
CMD ["--help"]
