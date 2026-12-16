"""Sibling checkouts a managed repository builds from its parent directory."""

from collections.abc import Sequence
from pathlib import Path

from vlooper.github.fork import _checked_git


def _sibling_url(org: str, repo: str) -> str:
    return f"https://github.com/{org}/{repo}.git"


async def prepare_siblings(
    siblings: Sequence[str],
    root: Path,
    *,
    org: str,
    login: str,
    token: str,
) -> None:
    """Clone or refresh the configured sibling libraries before a task starts.

    The list comes from the repository's `siblings` override in repos.yaml. The libraries
    float on their default branch by their owners' decision, so a cached checkout must not
    keep a task on an old revision. The clones live beside the task workspaces and are
    protected from workspace retention.
    """
    for sibling in siblings:
        path = root / sibling
        if (path / ".git").is_dir():
            await _checked_git(["fetch", "origin", "--prune"], cwd=path, login=login, token=token)
            await _checked_git(
                ["reset", "--hard", "origin/main"], cwd=path, login=login, token=token
            )
            await _checked_git(["clean", "-fdx"], cwd=path, login=login, token=token)
        else:
            await _checked_git(
                ["clone", _sibling_url(org, sibling), str(path)],
                cwd=root,
                login=login,
                token=token,
            )
