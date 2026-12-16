import asyncio
import subprocess
from pathlib import Path

import pytest

import vlooper.github.siblings as siblings_module
from vlooper.github.siblings import prepare_siblings


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )


def test_prepare_siblings_clones_and_refreshes_to_upstream_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    upstream = tmp_path / "tpl.git"
    seed = tmp_path / "seed"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(upstream)],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "clone", str(upstream), str(seed)],
        check=True,
        capture_output=True,
        text=True,
    )
    _git(seed, "config", "user.name", "seed")
    _git(seed, "config", "user.email", "seed@example.com")
    (seed / "VERSION").write_text("1\n", encoding="utf-8")
    _git(seed, "add", "VERSION")
    _git(seed, "commit", "-m", "v1")
    _git(seed, "push", "origin", "main")
    monkeypatch.setattr(siblings_module, "_sibling_url", lambda _org, _repo: str(upstream))

    root = tmp_path / "workspaces"
    root.mkdir()

    asyncio.run(
        prepare_siblings(("tpl",), root, org="ai-warevo", login="ai-vibeqodez", token="token")
    )
    checkout = root / "tpl"
    assert (checkout / "VERSION").read_text(encoding="utf-8") == "1\n"

    (checkout / "junk.txt").write_text("untracked\n", encoding="utf-8")
    (seed / "VERSION").write_text("2\n", encoding="utf-8")
    _git(seed, "add", "VERSION")
    _git(seed, "commit", "-m", "v2")
    _git(seed, "push", "origin", "main")

    asyncio.run(
        prepare_siblings(("tpl",), root, org="ai-warevo", login="ai-vibeqodez", token="token")
    )
    assert (checkout / "VERSION").read_text(encoding="utf-8") == "2\n"
    assert not (checkout / "junk.txt").exists()
