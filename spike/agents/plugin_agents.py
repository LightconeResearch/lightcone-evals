"""Spike: Harbor agents that install the agent-skills plugin the way a user does.

The plugin source is a local agent-skills checkout (host path in
$AS_PLUGIN_SRC), uploaded into the container, then added as a marketplace and
installed into the same config home Harbor's run() uses.
"""
import os
import shlex
import shutil
import tempfile
from pathlib import Path

from harbor.agents.installed.claude_code import ClaudeCode
from harbor.agents.installed.codex import Codex

MARKET = "lightcone-research"
REMOTE_SRC = "/installed-agent/agent-skills"


async def _upload_marketplace(agent, environment) -> None:
    src = Path(os.environ.get("AS_PLUGIN_SRC", "~/lc-projects/agent-skills")).expanduser()
    with tempfile.TemporaryDirectory(prefix="as-src-") as tmp:
        dst = Path(tmp) / "agent-skills"
        dst.mkdir()
        for part in (".claude-plugin", ".agents", "plugins"):
            if (src / part).exists():
                shutil.copytree(src / part, dst / part, symlinks=False)
        await environment.upload_dir(dst, REMOTE_SRC)
    if environment.default_user is not None:
        await agent.exec_as_root(
            environment,
            command=f"chown -R {shlex.quote(str(environment.default_user))} {REMOTE_SRC}",
        )


class ClaudeCodePlugin(ClaudeCode):
    @staticmethod
    def name() -> str:
        return "claude-code-plugin"

    async def configure(self, environment) -> None:
        await super().configure(environment)
        await _upload_marketplace(self, environment)
        plugin = os.environ.get("AS_PLUGIN", "astra")
        cfg = (self.environment_logs_dir / "sessions").as_posix()
        await self.exec_as_agent(
            environment,
            command=(
                'export PATH="$HOME/.local/bin:$PATH"; set -e; '
                f"claude plugin marketplace add {REMOTE_SRC}; "
                f"claude plugin install {plugin}@{MARKET} --scope user; "
                "claude plugin list"
            ),
            env={"CLAUDE_CONFIG_DIR": cfg},
        )


class CodexPlugin(Codex):
    """Codex keeps the plugin switch in $CODEX_HOME/config.toml, and Harbor's
    run() rewrites that file, so the two tables are merged back in there."""

    @staticmethod
    def name() -> str:
        return "codex-plugin"

    def _plugin(self) -> str:
        return os.environ.get("AS_PLUGIN", "astra")

    async def configure(self, environment) -> None:
        await super().configure(environment)
        await _upload_marketplace(self, environment)
        await self._ensure_agent_owned_dir(environment, self._REMOTE_CODEX_HOME)
        await self.exec_as_agent(
            environment,
            command=(
                "set -e; if [ -s ~/.nvm/nvm.sh ]; then . ~/.nvm/nvm.sh; fi; "
                f"codex plugin marketplace add {REMOTE_SRC}; "
                f"codex plugin add {self._plugin()}@{MARKET}"
            ),
            env={"CODEX_HOME": self._REMOTE_CODEX_HOME.as_posix()},
        )

    def _build_effective_config(self, openai_base_url=None):
        config = super()._build_effective_config(openai_base_url)
        config.setdefault("marketplaces", {})[MARKET] = {
            "source_type": "local",
            "source": REMOTE_SRC,
        }
        config.setdefault("plugins", {})[f"{self._plugin()}@{MARKET}"] = {"enabled": True}
        return config


from harbor.agents.installed.antigravity_cli import AntigravityCli


class AntigravityPlugin(AntigravityCli):
    """Spike: install the plugin built by agent-skills PR 64 with `agy plugin install`."""

    @staticmethod
    def name() -> str:
        return "antigravity-cli-plugin"

    async def configure(self, environment) -> None:
        await super().configure(environment)
        await _upload_marketplace(self, environment)
        plugin = os.environ.get("AS_PLUGIN", "astra")
        result = await self.exec_as_agent(
            environment,
            command=(
                "set +e; agy=$HOME/.local/bin/agy; "
                f"$agy plugin install {REMOTE_SRC}/plugins/{plugin} </dev/null 2>&1; "
                "echo \"install exit: $?\"; $agy plugin list </dev/null 2>&1; "
                "ls -la ~/.gemini/config/plugins 2>&1 | head; true"
            ),
        )
        self.logger.info("antigravity plugin install: %s", getattr(result, "stdout", ""))
