FROM python:3.12-slim
# Shared uv cache so the agent user and root see the same warmed astra-tools.
ENV DEBIAN_FRONTEND=noninteractive UV_CACHE_DIR=/opt/uv-cache UV_PYTHON_INSTALL_DIR=/opt/uv-python
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git curl procps \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir uv==0.12.13
# Warm the pinned toolchain the astra hooks call, so the first hook call does
# not race its 90 s timeout against a download.
RUN uvx astra-tools@0.2.19 --help > /dev/null
COPY project/ /app/
RUN git -C /app init -q && git -C /app add -A \
    && git -C /app -c user.name=e2e -c user.email=e2e@x commit -q -m seed \
    && chmod -R a+rwX /app /opt/uv-cache \
    && git config --system --add safe.directory '*'
WORKDIR /app
