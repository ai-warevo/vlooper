FROM node:22-bookworm-slim AS node

# The combined C++23 toolchain used by the target repositories: GCC 15, Clang 22
# (libstdc++ and libc++), CMake, Ninja, Conan and the test/lint runtimes. The final OS is
# Ubuntu 26.04. CONAN_HOME=/opt/conan2 and CCACHE_DIR=/opt/ccache are backed by
# persistent runtime volumes.
FROM ghcr.io/ai-warevo/ci-cpp23:gcc-15-clang-22

ARG PYTHON_VERSION=3.12

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHON_VERSION=${PYTHON_VERSION} \
    UV_PYTHON_INSTALL_DIR=/opt/uv/python \
    CONAN_HOME=/opt/conan2 \
    PATH=/app/.venv/bin:/opt/uv/tools/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

# Toolchains the agent needs for repository checks: Python/uv, Node, Rust, the C++23
# toolchain inherited above, git and gh. Go is intentionally absent: no managed target
# uses it. Node comes from the official image; OpenCode is pinned to the version verified
# in the Phase 0 spike.
RUN apt-get update \
 && apt-get install -y --no-install-recommends gh rustc cargo \
 && rm -rf /var/lib/apt/lists/*

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && ln -s ../lib/node_modules/corepack/dist/corepack.js /usr/local/bin/corepack \
 && npm install -g @opencode/cli@2.5.1 \
 && npm cache clean --force

RUN useradd --uid 10001 --home-dir /data --no-create-home --shell /usr/sbin/nologin vlooper \
 && mkdir -p /app /data /etc/opencode /etc/vlooper \
 && chown vlooper:vlooper /data

WORKDIR /app
COPY pyproject.toml uv.lock README.md repos.yaml .python-version ./
COPY src ./src
RUN UV_CACHE_DIR=/tmp/uv-cache uv python install "${PYTHON_VERSION}" \
 && UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --no-dev \
      --python "${PYTHON_VERSION}" --no-python-downloads \
 && rm -rf /tmp/uv-cache \
 && chmod -R a+rX /app /opt/uv

COPY --chmod=0444 deploy/opencode.json /etc/opencode/opencode.json
COPY --chmod=0444 deploy/ccache.conf /etc/ccache.conf
RUN mkdir -p /opt/ccache && chown vlooper:vlooper /opt/ccache

USER 10001:10001
ENV HOME=/data XDG_DATA_HOME=/data \
    CCACHE_DIR=/opt/ccache \
    CMAKE_C_COMPILER_LAUNCHER=ccache \
    CMAKE_CXX_COMPILER_LAUNCHER=ccache
EXPOSE 8090
CMD ["vlooper"]
