#!/usr/bin/env python3
"""Remove each file under a folder that holds a model key, before the folder
is uploaded as a workflow artifact.

GitHub masks a secret in the job log only; it does not look inside an
uploaded artifact, and any signed-in GitHub user can download an artifact of
a public repository. Harbor writes its own configs with the keys left out,
but an agent can still print a key into its transcript, for example with
`env`. This removes each such file, names the file and the key's variable,
never the value, and exits 1 so the leg fails and someone looks.

    python3 drop_secret_files.py <folder>

The keys come from the variables in SECRET_ENV; an unset or empty variable
is skipped.
"""
import os
import sys
from pathlib import Path

SECRET_ENV = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "GEMINI_API_KEY")


def drop_secret_files(root: Path, env: dict[str, str]) -> list[tuple[str, list[str]]]:
    """Remove each file under `root` that holds a value of SECRET_ENV.

    Return each removed file, relative to `root`, with the names of the
    variables whose values it held. A symbolic link is read through and
    removed itself; its target stays.
    """
    secrets = {name: env[name].strip().encode() for name in SECRET_ENV if env.get(name, "").strip()}
    removed = []
    for folder, _, files in os.walk(root):
        for file in sorted(files):
            path = Path(folder) / file
            try:
                data = path.read_bytes()
            except OSError:
                continue  # a dangling link or an unreadable file uploads nothing either
            names = [name for name, value in secrets.items() if value in data]
            if names:
                path.unlink()
                removed.append((path.relative_to(root).as_posix(), names))
    return sorted(removed)


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit("usage: drop_secret_files.py <folder>")
    root = Path(sys.argv[1])
    if not root.is_dir():
        return 0
    removed = drop_secret_files(root, dict(os.environ))
    for rel, names in removed:
        # Escaped as GitHub's workflow commands need, so a file name cannot end the line.
        rel = rel.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error::{rel} held the value of {', '.join(names)}; the file is removed and not uploaded")
    return 1 if removed else 0


if __name__ == "__main__":
    sys.exit(main())
