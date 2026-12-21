"""Harbor agents that install an agent-skills plugin the way a user does.

One shared base (PluginAgentMixin) and one thin class per harness. The
plugin source is a local agent-skills checkout on the host ($AS_PLUGIN_SRC).
The base uploads its marketplace files into the container, and each class
adds the marketplace and installs the plugin into the same config home that
Harbor's run() uses.

Which plugin to install, and how the session may use tools, comes from the
task: the hook-task image holds /opt/hook-test/agent.json, written by
run_hooks.py from the spec test. So one agent class serves every test.

Run with PYTHONPATH pointing at this folder:
    harbor run -a plugin_agents:ClaudeCodePlugin ...
    harbor run -a plugin_agents:CodexPlugin --ak dangerously_bypass_hook_trust=true ...
    harbor run -a plugin_agents:AntigravityPlugin ...   # needs GEMINI_API_KEY

--skill stays the "skills only" mode: it copies SKILL.md files, no hooks.
"""

import json
import os
import shlex
import shutil
import tempfile
from pathlib import Path
from typing import Any

from harbor.agents.installed.antigravity_cli import AntigravityCli
from harbor.agents.installed.claude_code import ClaudeCode
from harbor.agents.installed.codex import Codex

MARKET = "lightcone-research"
REMOTE_SRC = "/installed-agent/agent-skills"
TEST_CONFIG = "/opt/hook-test/agent.json"
# The files a marketplace install reads: both manifests and the built plugins.
MARKETPLACE_PARTS = (".claude-plugin", ".agents", "plugins")


class PluginAgentMixin:
    """Shared steps: read the test config, upload the marketplace."""

    _hook_test: dict[str, Any]

    async def _read_hook_test(self, environment) -> dict[str, Any]:
        result = await environment.exec(command=f"cat {TEST_CONFIG}", user="root")
        if result.return_code != 0 or not result.stdout:
            raise RuntimeError(f"{TEST_CONFIG} is missing: the task is not a hook-task")
        self._hook_test = json.loads(result.stdout)
        return self._hook_test

    @property
    def plugin(self) -> str:
        return self._hook_test["plugin"]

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
        """Same tool limits as e2e-hooks.mjs gives a headless session.

        e2e-hooks runs Claude with acceptEdits, so a test without allow_shell
        cannot use Bash; Harbor runs bypassPermissions, so Bash is denied
        here instead. allow_shell: the edit must go through Bash, so the
        file-editing tools are denied. runs_commands: e2e-hooks gives the
        session bypassPermissions and 10 turns, so no tool is denied.
        """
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


def file_edit_only(test: dict[str, Any]) -> bool:
    """A file-edit test that asks for no shell: only the file-editing tool may
    fire the edit hook. The astra hook also validates a shell command that
    names astra.yaml, so a `cat astra.yaml` after the edit would put the same
    report in the trace and hide a hook that misses the file-editing tool.
    Same rule as fileEditOnly in agent-skills' e2e-hooks.mjs."""
    return bool(test.get("edits_file")) and not test.get("allow_shell") and not test.get("runs_commands")


class CodexPlugin(PluginAgentMixin, Codex):
    """Codex keeps the plugin switch in $CODEX_HOME/config.toml. Harbor's
    configure() and run() rewrite that file, so the marketplace and plugin
    tables are merged back in through Harbor's config builder."""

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
        if getattr(self, "_hook_test", None):
            config.setdefault("marketplaces", {})[MARKET] = {
                "source_type": "local",
                "source": REMOTE_SRC,
            }
            config.setdefault("plugins", {})[f"{self.plugin}@{MARKET}"] = {"enabled": True}
            if file_edit_only(self._hook_test):
                # Codex's documented feature switch; apply_patch is a separate
                # tool and stays (e2e-hooks passes -c features.shell_tool=false).
                config.setdefault("features", {})["shell_tool"] = False
        return config


class AntigravityPlugin(PluginAgentMixin, AntigravityCli):
    """Antigravity installs a plugin from its folder with `agy plugin install`.

    The folder must hold an Antigravity manifest (.antigravity-plugin/), which
    the agent-skills build does not make yet (agent-skills PR 64). agy keeps
    installed plugins under ~/.gemini/config/plugins, apart from the
    settings.json that Harbor's run() rewrites, so the install stays.

    Harbor's run() writes "modelProvider": "gemini" into agy's settings.json
    whenever a GEMINI_API_KEY is set, so the key alone is enough here. First
    real run (Dec 18, gemini/gemini-3.5-flash, agent-skills PR 64's plugins):
    the SessionStart hooks fire; the edit tasks hit a Gemini rate limit.
    Tool restrictions (allow_shell) are not applied: agy has no per-tool
    allow or deny flag that this class uses.
    """

    @staticmethod
    def name() -> str:
        return "antigravity-cli-plugin"

    async def configure(self, environment) -> None:
        await self._read_hook_test(environment)
        await super().configure(environment)
        await self._upload_marketplace(environment)
        plugin_dir = f"{REMOTE_SRC}/plugins/{self.plugin}"
        await self.exec_as_agent(
            environment,
            command=(
                f"set -e; test -d {shlex.quote(plugin_dir + '/.antigravity-plugin')} || "
                f"{{ echo 'no Antigravity manifest in {plugin_dir}' >&2; exit 1; }}; "
                f"$HOME/.local/bin/agy plugin install {shlex.quote(plugin_dir)} </dev/null"
            ),
        )
