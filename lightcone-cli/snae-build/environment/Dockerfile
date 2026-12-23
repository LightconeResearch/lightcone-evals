FROM python:3.12-slim

# run_task.py (pin_stack) rewrites this line to pin the stack under test
# (stack_ref). Keep the exact "ARG LIGHTCONE_COMMIT=" spelling.
ARG LIGHTCONE_COMMIT=94aa6f6e89ffef3a00a68ba3c6c0dc910b73015d

# lc scrubs ambient UV_* settings from recipe environments, except these two
# (see lightcone/engine/project.py): a shared managed interpreter and a
# shared package cache, seen identically by root (oracle, verifier) and the
# unprivileged agent user.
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
    && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir uv==0.12.13 \
    && uv python install 3.12

# lc (whose entry points mirror the git-annex executables, so `git add` of
# annexed files works) and astra, installed the way a user installs them —
# `uv tool install` — but linked system-wide so every user sees the same
# tools. astra comes from lc's own environment, so the astra-tools and
# astra-spec that check the spec are the ones this lightcone-cli runs on.
RUN UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin \
    uv tool install --python 3.12 --with-executables-from astra-tools \
        "git+https://github.com/LightconeResearch/lightcone-cli.git@${LIGHTCONE_COMMIT}"

# A git identity for whoever commits (the agent is told to; the engine
# commits every output), and root reading the agent-owned repo in the
# verifier without git's dubious-ownership refusal.
RUN git config --system user.name "Lightcone Eval" \
    && git config --system user.email eval@lightcone \
    && git config --system init.defaultBranch main \
    && git config --system --add safe.directory '*'

# Scaffold the project exactly as lightcone-cli's own eval does: `lc init`,
# the task seed overlaid, then a clean seed commit (lc materialize refuses a
# dirty tree).
# No scientific dependencies are pre-seeded — declaring them (`uv add`) is
# part of what the task measures.
RUN lc init /root/snae-build
COPY seed/ /root/snae-build/
RUN cd /root/snae-build \
    && git add -A \
    && git commit -q -m 'Seed the eval task'

# Warm the shared cache with the packages the recipes will plausibly need so
# a trial does not hinge on PyPI; the project itself stays dependency-free.
RUN uv init /tmp/warm \
    && cd /tmp/warm && uv add numpy scipy matplotlib \
    && rm -rf /tmp/warm

# The harness runs the agent as an unprivileged user with HOME=/home/<user>
# and the verifier as root: tools and interpreter readable by all, cache and
# project writable, and /root traversable (it is 0700 on this base image).
RUN chmod -R a+rX /opt/uv-tools /opt/uv-python \
    && chmod -R a+rwX /opt/uv-cache /root/snae-build \
    && chmod 711 /root

WORKDIR /root/snae-build
