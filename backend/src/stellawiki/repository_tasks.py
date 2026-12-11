"""M2 repository import and checkout helpers.

Design references: DeepWiki-Open api/repository.py (shallow clone) and
OpenDeepWiki RepositoryAnalyzer.cs (workspace/commit lifecycle). No source copied.
See docs/upstream-reuse.md for pinned commits.
"""

from __future__ import annotations

import csv
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit


@dataclass(frozen=True)
class RepositorySpec:
    name: str
    ssh_url: str


def validate_ssh_url(value: str) -> str:
    url = value.strip()
    if not url or any(char.isspace() or ord(char) < 32 for char in url):
        raise ValueError("repository URL must be a single SSH URL")
    if url.startswith("ssh://"):
        parsed = urlsplit(url)
        if not parsed.hostname or parsed.password or not parsed.path.startswith("/"):
            raise ValueError("invalid SSH repository URL")
    elif not re.fullmatch(r"[\w.-]+@[\w.-]+:[^\s:]+", url):
        raise ValueError("repository URL must use git@host:path or ssh:// syntax")
    return url


def repository_name_from_ssh(ssh_url: str | None, fallback: str) -> str:
    """Derive the Git repository basename without changing its stored alias."""
    if not ssh_url:
        return fallback
    path = urlsplit(ssh_url).path if ssh_url.startswith("ssh://") else ssh_url.split(":", 1)[-1]
    name = unquote(path.rstrip("/").rsplit("/", 1)[-1])
    if name.lower().endswith(".git"):
        name = name[:-4]
    return name or fallback


def repository_spec_from_ssh(ssh_url: str) -> RepositorySpec:
    normalized = validate_ssh_url(ssh_url)
    return RepositorySpec(
        repository_name_from_ssh(normalized, "repository"), normalized
    )


def load_repository_specs(path: Path) -> list[RepositorySpec]:
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
    elif path.suffix.lower() in {".yaml", ".yml"}:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        rows = data.get("repositories") if isinstance(data, dict) else data
    else:
        raise ValueError("repository list must be .csv, .yaml or .yml")
    if not isinstance(rows, list) or not rows:
        raise ValueError("repository list is empty or malformed")
    specs: list[RepositorySpec] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"row {index} must be an object")
        name = row.get("name")
        url = row.get("ssh_url")
        if not isinstance(name, str) or not name.strip() or not isinstance(url, str):
            raise ValueError(f"row {index} requires name and ssh_url")
        url = validate_ssh_url(url)
        if url in seen:
            raise ValueError(f"duplicate repository URL in row {index}")
        seen.add(url)
        specs.append(RepositorySpec(name.strip(), url))
    return specs


def checkout_default_branch(ssh_url: str, workspace_root: Path) -> tuple[Path, str, str]:
    """Clone into a new task-owned directory and return path, branch, SHA.

    Caller owns removal of the returned directory after scan completion.
    """
    validate_ssh_url(ssh_url)
    workspace_root.mkdir(parents=True, exist_ok=True)
    checkout = Path(tempfile.mkdtemp(prefix="stellawiki-scan-", dir=workspace_root))
    environment = os.environ.copy()
    environment["GIT_TERMINAL_PROMPT"] = "0"
    environment["GIT_SSH_COMMAND"] = (
        "ssh -i /run/secrets/stellawiki-git-ssh/id_rsa "
        "-o IdentitiesOnly=yes -o BatchMode=yes "
        "-o StrictHostKeyChecking=accept-new "
        "-o UserKnownHostsFile=/tmp/stellawiki-known_hosts"
    )

    def git(*args: str, timeout: int = 60) -> str:
        result = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", *args],
            cwd=checkout,
            env=environment,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode:
            raise RuntimeError(f"git {args[0]} failed (exit {result.returncode})")
        return result.stdout.strip()

    try:
        git("clone", "--depth=1", "--single-branch", "--", ssh_url, ".", timeout=600)
        branch = git("symbolic-ref", "--short", "HEAD")
        commit = git("rev-parse", "HEAD")
        if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
            raise RuntimeError("git returned an invalid commit ID")
        return checkout, branch, commit
    except Exception:
        shutil.rmtree(checkout)
        raise
