"""Run git in the catalog repo. Injectable so tests never touch a real repo."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

GitRunner = Callable[..., int]


class GitError(Exception):
    pass


def make_runner(repo_root: Path) -> GitRunner:
    def run(args: list[str], check: bool = True) -> int:
        proc = subprocess.run(["git", *args], cwd=repo_root, capture_output=True, text=True)
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip() or proc.stdout.strip()}")
        return proc.returncode

    return run


def commit_and_push(git: GitRunner, paths: list[str], message: str) -> bool:
    """Stage paths, commit if anything changed, push. Returns True if a commit was pushed."""
    git(["add", "--", *paths])
    if git(["diff", "--cached", "--quiet"], check=False) == 0:
        return False
    git(["commit", "-m", message])
    if git(["push"], check=False) != 0:
        git(["pull", "--rebase"])
        git(["push"])
    return True
