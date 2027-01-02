# Build context is dashboard-feed/. Config is mounted read-only at /config (config.yml).
FROM ghcr.io/astral-sh/uv:0.13.17@sha256:8378047194bd6f361220fb1a9af9cebb3f348ae967f2c7d5997d47fc3dd64fe9 AS uv

FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
# By default glibc keeps a memory pool for each thread and holds on to what the feed frees, until the container
# reaches its memory limit. Share one pool, and hand blocks of 128 KB and over straight back.
ENV MALLOC_ARENA_MAX=1 MALLOC_MMAP_THRESHOLD_=131072
# The pinned base digest lags Debian's security fixes, and the base image's pip is unused (uv built the venv)
# but carries vendored packages that scanners flag. Upgrade the OS packages and drop pip.
RUN apt-get update \
    && apt-get upgrade --yes --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && /usr/local/bin/python -m pip uninstall --yes pip
USER 1000:1000
ENTRYPOINT ["dashboard-feed"]
CMD ["serve"]
