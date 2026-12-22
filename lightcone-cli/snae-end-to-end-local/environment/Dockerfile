FROM python:3.12-slim

# The runner rewrites this line to pin the stack under test. Keep the exact
# "ARG LIGHTCONE_COMMIT=" spelling.
ARG LIGHTCONE_COMMIT=94aa6f6e89ffef3a00a68ba3c6c0dc910b73015d

# lc scrubs ambient UV_* settings from recipe environments, except these two:
# a shared interpreter and a shared package cache, seen identically by root
# (oracle, verifier) and the unprivileged agent user.
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON_INSTALL_DIR=/opt/uv-python \
    UV_CACHE_DIR=/opt/uv-cache

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
        jq \
        procps \
        ripgrep \
        time \
    && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir uv==0.12.13 \
    && uv python install 3.12

# astra comes from lc's own environment, so both read the same spec version.
RUN UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin \
    uv tool install --python 3.12 --with-executables-from astra-tools \
        "git+https://github.com/LightconeResearch/lightcone-cli.git@${LIGHTCONE_COMMIT}"

# An identity for whoever commits, and root reading the agent-owned repository.
RUN git config --system user.name "Lightcone Eval" \
    && git config --system user.email eval@lightcone \
    && git config --system init.defaultBranch main \
    && git config --system --add safe.directory '*'

# A finished project with its environment: what the task measures starts here.
RUN lc init /root/snae
COPY project/ /root/snae/
RUN cd /root/snae \
    && uv add numpy==2.2.6 scipy==1.16.0 matplotlib==3.10.3 \
    && git add -A \
    && git commit -q -m 'Seed the eval task'

# The agent is unprivileged: tools readable, cache and project writable, and
# /root traversable (it is 0700 on this base image).
RUN chmod -R a+rX /opt/uv-tools /opt/uv-python \
    && chmod -R a+rwX /opt/uv-cache /root/snae \
    && chmod 711 /root

WORKDIR /root/snae
