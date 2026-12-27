import subprocess
import sys
from pathlib import Path

import pytest

from tools.ownership import identity, message


def test_reject_other_identities():
    with pytest.raises(ValueError):
        identity("Someone <another@example.invalid>")
    with pytest.raises(ValueError):
        identity("Aam-Shaegar <another@example.invalid>")
    with pytest.raises(ValueError):
        message("subject\n\nCo-" + "authored-by: Extra <extra@example.invalid>")
    message("Обновить документацию")


def test_commit_hook_and_published_history(tmp_path):
    root = Path(__file__).resolve().parents[1]
    src = root / "tools/ownership.py"

    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, text=True, capture_output=True)

    assert git("init", "-q").returncode == 0
    assert git("config", "core.hooksPath", str(root / ".githooks")).returncode == 0
    assert git("config", "user.name", "Other").returncode == 0
    assert git("config", "user.email", "another@example.invalid").returncode == 0
    (tmp_path / "tools").mkdir()
    for name in ("ownership.py", "guard.py"):
        (tmp_path / "tools" / name).symlink_to(root / "tools" / name)
    python = tmp_path / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    attempt = git("commit", "--allow-empty", "-m", "test")
    assert attempt.returncode and "владельца" in attempt.stderr
    assert git("config", "core.hooksPath", str(tmp_path / "unused")).returncode == 0
    assert git("commit", "--allow-empty", "-m", "test").returncode == 0
    log = subprocess.run(
        [sys.executable, src, "history"], cwd=tmp_path, capture_output=True, text=True
    )
    assert log.returncode and "владельца" in log.stderr
