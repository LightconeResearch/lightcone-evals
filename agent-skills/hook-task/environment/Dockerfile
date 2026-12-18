# Generic image for one hook-spec test. run_hooks.py fills the build context:
#   project/        the spec's fixture files, copied to /app
#   stubs/          the spec's PATH stubs (may hold only .keep)
#   setup.sh        the spec's setup commands, run once in /app
#   hook-test.json  what the agent class needs: plugin, kind, allow_shell,
#                   runs_commands, edits_file
FROM python:3.12-slim

# Shared uv cache and Python dir, so root (build) and the agent user see the
# same warmed toolchain. $E2E_BIN comes first on PATH, as in e2e-hooks.mjs:
# a setup command that installs a CLI aims it there.
ENV DEBIAN_FRONTEND=noninteractive \
    UV_CACHE_DIR=/opt/uv-cache \
    UV_PYTHON_INSTALL_DIR=/opt/uv-python \
    E2E_BIN=/opt/e2e-bin
ENV PATH=/opt/e2e-bin:$PATH

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git curl procps \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir uv==0.12.13
RUN mkdir -p /opt/e2e-bin /opt/hook-test /opt/uv-cache /opt/uv-python /hook-tmp && chmod 1777 /hook-tmp
# A login shell resets PATH: Debian's /etc/profile sets its own. Codex runs
# the agent's commands through one, so without this the stubs are not on
# PATH for those commands while hooks (run from Codex itself) still find them.
RUN printf '%s\n' 'case ":$PATH:" in *":/opt/e2e-bin:"*) ;; *) PATH="/opt/e2e-bin:$PATH"; export PATH ;; esac' \
        > /etc/profile.d/e2e-bin.sh

COPY stubs/ /opt/e2e-bin/
COPY project/ /app/
COPY setup.sh /opt/hook-test/setup.sh

# Setup runs once, before any session (e2e-hooks.mjs does the same). Stub
# calls made by setup do not count, so the log starts empty after it. The
# pristine copy is made after setup, so a setup change to the edited file
# cannot count as an agent edit.
RUN cd /app && sh -e /opt/hook-test/setup.sh \
    && cp -a /app /opt/hook-test/pristine \
    && : > /opt/hook-test/stub-invocations.log

# The project is a git repository with a commit. Setup may already have made
# one (tests/lightcone-upgrade.yaml commits its own fixture): a second seed
# commit would then have nothing to commit and fail the build. A setup that
# only ran `git init` leaves no HEAD, so it still gets the seed commit.
RUN if ! git -C /app rev-parse --verify -q HEAD >/dev/null 2>&1; then \
        git -C /app init -q && git -C /app add -A \
        && git -C /app -c user.name=e2e -c user.email=e2e@example.invalid commit -q -m seed; \
    fi \
    && chmod -R a+rwX /app /opt/uv-cache /opt/uv-python /opt/e2e-bin \
    && chmod a+rw /opt/hook-test/stub-invocations.log \
    && git config --system --add safe.directory '*'

COPY hook-test.json /opt/hook-test/agent.json

# Each trial is its own container, so this TMPDIR belongs to one session and
# its hooks. Set last, so build steps do not leave files in it.
ENV TMPDIR=/hook-tmp
WORKDIR /app
