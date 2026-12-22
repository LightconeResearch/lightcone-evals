#!/usr/bin/env python3
"""Remove each file under a folder that holds a model key, before the folder
is uploaded as a workflow artifact.

GitHub masks a secret in the job log only; it does not look inside an
uploaded artifact, and any signed-in GitHub user can download an artifact of
a public repository. Harbor writes its own configs with the keys left out,
but an agent can still print a key into its transcript, for example with
`env`. This removes each file whose contents or path hold a key, and names
the file and the key's variable, never the value.

Only regular files stay: every link, FIFO, socket or device is removed
unread, because the upload would follow a link out of the folder and a read
of a FIFO would block. A file that cannot be read cannot be checked, so it
is removed too. If an entry can be neither checked nor removed, the script
stops with an error, and the workflow uploads nothing.

    python3 drop_secret_files.py <folder>

A finished scan exits 0 and, under GitHub Actions, writes found=true or
found=false to $GITHUB_OUTPUT; the workflow fails the leg on found=true
after the upload. The keys come from the variables in SECRET_ENV; an unset
or empty variable is skipped.
"""
import os
import stat
import sys
from pathlib import Path

SECRET_ENV = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "GEMINI_API_KEY")


def stop(error: OSError) -> None:
    """os.walk skips a folder it cannot list; a scan must not, so it stops."""
    raise error


def drop_secret_files(root: Path, env: dict[str, str]) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """Clean `root` as the module docstring says.

    Return the files that held a key, each relative to `root` with the
    names of the variables whose values it held, and the other entries that
    were removed (not regular files, or unreadable).
    """
    secrets = {name: env[name].strip().encode() for name in SECRET_ENV if env.get(name, "").strip()}
    found, other = [], []
    for folder, dirs, files in os.walk(root, onerror=stop):
        for name in [d for d in dirs if (Path(folder) / d).is_symlink()]:
            dirs.remove(name)
            path = Path(folder) / name
            path.unlink()
            other.append(path.relative_to(root).as_posix())
        for file in files:
            path = Path(folder) / file
            rel = path.relative_to(root).as_posix()
            try:
                data = path.read_bytes() if stat.S_ISREG(path.lstat().st_mode) else None
            except FileNotFoundError:
                continue  # gone since the walk listed it: nothing to upload
            except OSError:
                data = None
            if data is None:
                path.unlink(missing_ok=True)
                other.append(rel)
                continue
            names = [name for name, value in secrets.items() if value in data or value in rel.encode()]
            if names:
                path.unlink()
                found.append((rel, names))
    return sorted(found), sorted(other)


def command_text(text: str) -> str:
    """Escape `text` as a GitHub workflow command needs, so it cannot end the line."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit("usage: drop_secret_files.py <folder>")
    root = Path(sys.argv[1])
    found, other = drop_secret_files(root, dict(os.environ)) if root.is_dir() else ([], [])
    for rel, names in found:
        print(f"::error::{command_text(rel)} held the value of {', '.join(names)}; the file is removed and not uploaded")
    for rel in other:
        print(f"::warning::{command_text(rel)} is not a readable regular file; it is removed and not uploaded")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a") as fh:
            fh.write(f"found={'true' if found else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
