"""Harbor agents that install an agent-skills plugin the way a user does.

One shared base (PluginAgentMixin) and one thin class per harness. The
plugin source is a local agent-skills checkout on the host ($AS_PLUGIN_SRC).
The base uploads its marketplace files into the container, and each class
adds the marketplace and installs the plugin into the same config home that
Harbor's run() uses.

Which plugin to install, and how the session may use tools, comes from the
task: the hook-task image holds /opt/hook-test/agent.json, written by
run_hooks.py from the spec test. So one agent class serves every test. Any
other task (the big test) names the plugin with the `plugin` agent kwarg,
and the session keeps the harness's own tool settings.

Run with PYTHONPATH pointing at this folder:
    harbor run -a plugin_agents:ClaudeCodePlugin ...
    harbor run -a plugin_agents:CodexPlugin --ak dangerously_bypass_hook_trust=true ...

--skill stays the "skills only" mode: it copies SKILL.md files, no hooks.
"""

import json
import os
import shlex
import shutil
import tempfile
from pathlib import Path
from typing import Any

from harbor.agents.installed.claude_code import ClaudeCode, ClaudeCodeOptions
from harbor.agents.installed.codex import Codex, CodexOptions

MARKET = "lightcone-research"
REMOTE_SRC = "/installed-agent/agent-skills"
TEST_CONFIG = "/opt/hook-test/agent.json"
# The files a marketplace install reads: both manifests and the built plugins.
MARKETPLACE_PARTS = (".claude-plugin", ".agents", "plugins")


class PluginOption:
    """The `plugin` agent kwarg: which plugin to install outside a hook-task.

    Harbor checks every agent kwarg against the agent's options model, so the
    option is declared there. It has no CLI flag or env var of its own.
    """

    plugin: str | None = None


class ClaudeCodePluginOptions(PluginOption, ClaudeCodeOptions):
    pass


class CodexPluginOptions(PluginOption, CodexOptions):
    pass


class PluginAgentMixin:
    """Shared steps: read the test config, upload the marketplace."""

    _hook_test: dict[str, Any]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._hook_test = {}

    async def _read_hook_test(self, environment) -> dict[str, Any]:
        """The hook-task's test config, or {} in any other task."""
        result = await environment.exec(command=f"test -e {TEST_CONFIG} && cat {TEST_CONFIG}", user="root")
        self._hook_test = json.loads(result.stdout) if result.return_code == 0 and result.stdout else {}
        if not self.plugin:
            raise RuntimeError(f"no plugin to install: {TEST_CONFIG} is missing and no `plugin` agent kwarg is set")
        return self._hook_test

    @property
    def plugin(self) -> str | None:
        return self._hook_test.get("plugin") or self.options.plugin

    async def _upload_marketplace(self, environment) -> None:
        src_env = os.environ.get("AS_PLUGIN_SRC")
        if not src_env:
            raise RuntimeError("Set AS_PLUGIN_SRC to an agent-skills checkout")
        src = Path(src_env).expanduser()
        with tempfile.TemporaryDirectory(prefix="as-src-") as tmp:
            dst = Path(tmp) / "agent-skills"
            dst.mkdir()
            for part in MARKETPLACE_PARTS:
                if (src / part).exists():
                    shutil.copytree(src / part, dst / part, symlinks=False)
            await environment.upload_dir(dst, REMOTE_SRC)
        if environment.default_user is not None:
            await self.exec_as_root(
                environment,
                command=f"chown -R {shlex.quote(str(environment.default_user))} {REMOTE_SRC}",
            )


class ClaudeCodePlugin(PluginAgentMixin, ClaudeCode):
    options_model = ClaudeCodePluginOptions

    @staticmethod
    def name() -> str:
        return "claude-code-plugin"

    async def configure(self, environment) -> None:
        test = await self._read_hook_test(environment)
        self._apply_test_tools(test)
        await super().configure(environment)
        await self._upload_marketplace(environment)
        cfg = (self.environment_logs_dir / "sessions").as_posix()
        await self.exec_as_agent(
            environment,
            command=(
                'export PATH="$HOME/.local/bin:$PATH"; set -e; '
                f"claude plugin marketplace add {REMOTE_SRC}; "
                f"claude plugin install {shlex.quote(self.plugin)}@{MARKET} --scope user; "
                "claude plugin list"
            ),
            env={"CLAUDE_CONFIG_DIR": cfg},
        )

    def _apply_test_tools(self, test: dict[str, Any]) -> None:
        """No limits outside a hook-task. In one, the same tool limits as e2e-hooks.mjs gives a headless session.

        e2e-hooks runs Claude with acceptEdits, so a test without allow_shell
        cannot use Bash; Harbor runs bypassPermissions, so Bash is denied
        here instead. allow_shell: the edit must go through Bash, so the
        file-editing tools are denied. runs_commands: e2e-hooks gives the
        session bypassPermissions and 10 turns, so no tool is denied.
        """
        if not test:
            return
        if test.get("runs_commands"):
            if self.options.max_turns is None:
                self.options.max_turns = 10
            return
        if test.get("allow_shell"):
            self.options.allowed_tools = "Bash"
            self.options.disallowed_tools = "Edit,Write,MultiEdit,NotebookEdit"
        else:
            self.options.disallowed_tools = "Bash"
        if self.options.max_turns is None:
            # A skill test needs a turn to load the skill and one to answer,
            # and the skill may send the agent to read a file first.
            if test.get("kind") == "skills":
                self.options.max_turns = 6
            else:
                self.options.max_turns = 6 if (test.get("edits_file") or test.get("allow_shell")) else 2


class CodexPlugin(PluginAgentMixin, Codex):
    """Codex keeps the plugin switch in $CODEX_HOME/config.toml. Harbor's
    configure() and run() rewrite that file, so the marketplace and plugin
    tables are merged back in through Harbor's config builder."""

    options_model = CodexPluginOptions

    @staticmethod
    def name() -> str:
        return "codex-plugin"

    async def configure(self, environment) -> None:
        # Read first: super().configure() builds config.toml, which needs the plugin name.
        await self._read_hook_test(environment)
        await super().configure(environment)
        await self._upload_marketplace(environment)
        await self._ensure_agent_owned_dir(environment, self._REMOTE_CODEX_HOME)
        await self.exec_as_agent(
            environment,
            command=(
                "set -e; if [ -s ~/.nvm/nvm.sh ]; then . ~/.nvm/nvm.sh; fi; "
                f"codex plugin marketplace add {REMOTE_SRC}; "
                f"codex plugin add {shlex.quote(self.plugin)}@{MARKET}"
            ),
            env={"CODEX_HOME": self._REMOTE_CODEX_HOME.as_posix()},
        )

    def _build_effective_config(self, openai_base_url=None):
        config = super()._build_effective_config(openai_base_url)
        if self.plugin:
            config.setdefault("marketplaces", {})[MARKET] = {
                "source_type": "local",
                "source": REMOTE_SRC,
            }
            config.setdefault("plugins", {})[f"{self.plugin}@{MARKET}"] = {"enabled": True}
        return config
