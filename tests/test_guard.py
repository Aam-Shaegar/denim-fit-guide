import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from tools.guard import check, scan


@pytest.mark.parametrize(
    "name", [".env.local", "src/a.cbm", "data/example.py", "docs/photo.jpg", "../x.md"]
)
def test_forbidden(name):
    with pytest.raises(ValueError):
        check(name, b"example")


def test_forced_index_and_archive(tmp_path):
    guard = Path("tools/guard.py").resolve()
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "example.md").write_text("gh" + "p_" + "Z" * 36)
    subprocess.run(["git", "add", "-f", "."], cwd=tmp_path, check=True)
    result = subprocess.run([sys.executable, guard, "index"], cwd=tmp_path, capture_output=True)
    assert result.returncode and b"sensitive content" in result.stderr
    archive = tmp_path / "unsafe.zip"
    with ZipFile(archive, "w") as file:
        file.writestr("a.key", "synthetic")
    with pytest.raises(ValueError):
        scan(str(archive))


def test_syntax():
    check("fit/sample.py", b'code = "# inside a string"')
    with pytest.raises(ValueError):
        check("fit/sample.py", b"# comment")
    with pytest.raises(ValueError):
        check("fit/sample.py", b'"""description"""')
    check("fit/port.py", b"def f(): ...")


def test_hidden_metadata_and_archives(tmp_path):
    import stat
    from zipfile import ZipInfo

    for name in (".local/cache.py", "docs/.keys/config.json", r"..\dots.py", "./lib.py"):
        with pytest.raises(ValueError):
            check(name, b"")
    check(".github/workflows/test.yaml", b'name: "string # value"')
    check("test.sql", b"SELECT '-- string'")
    for name, body in (("x.sql", b"SELECT 1 -- annotation"), ("a.yaml", b"key: 1 # inline")):
        with pytest.raises(ValueError, match="comment"):
            check(name, body)
    unsafe = tmp_path / "link.zip"
    with ZipFile(unsafe, "w") as archive:
        entry = ZipInfo("config.json")
        entry.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(entry, "target")
    with pytest.raises(ValueError, match="unsafe archive"):
        scan(str(unsafe))


def test_history_checks_deleted_files_and_tags(tmp_path):
    guard = Path("tools/guard.py").resolve()

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Review", "-c", "user.email=test@example.invalid", *args],
            cwd=tmp_path,
        )

    git("init", "-b", "main", "-q")
    (tmp_path / "readme.md").write_text("ok")
    git("add", ".")
    git("commit", "-qm", "safe")
    git("switch", "-qc", "case")
    (tmp_path / "unsafe.txt").write_text("gh" + "p_" + "T" * 35)
    git("add", ".")
    git("commit", "-qm", "test material")
    git("tag", "source")
    git("switch", "-q", "main")
    git("branch", "-D", "case")
    assert (
        subprocess.run(
            [sys.executable, guard, "index"], cwd=tmp_path, capture_output=True
        ).returncode
        == 0
    )
    result = subprocess.run([sys.executable, guard, "history"], cwd=tmp_path, capture_output=True)
    assert result.returncode and b"sensitive content" in result.stderr


def test_publication_policy_checks_paths_messages_history_and_pushes(tmp_path):
    guard = Path("tools/guard.py").resolve()
    directory = tmp_path / "project"
    directory.mkdir()

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Review", "-c", "user.email=test@example.invalid", *args],
            cwd=directory,
            text=True,
        ).strip()

    def inspect(*args, body=""):
        return subprocess.run(
            [sys.executable, guard, *args],
            input=body,
            capture_output=True,
            text=True,
            cwd=directory,
        ).returncode

    terms = tmp_path / "local"
    terms.write_text("testonly\n")
    git("init", "-b", "main", "-q")
    git("config", "publication.exclusions", str(terms))
    file = directory / "testonly.md"
    file.write_text("safe")
    git("add", ".")
    assert inspect("index")
    file.rename(directory / "case.md")
    file = directory / "case.md"
    file.write_text("TestOnly")
    git("add", "-A")
    assert inspect("index") and inspect("message", str(file))
    file.write_text("safe")
    git("add", "-A")
    assert not inspect("index") and not inspect("message", str(file))
    git("commit", "-qm", "safe")
    head = git("rev-parse", "HEAD")
    git("tag", "-a", "v1", "-m", "first")
    tag = git("rev-parse", "v1")
    empty = "0" * 40
    assert not inspect("push", body=f"refs/tags/v1 {tag} refs/tags/v1 {empty}\n")
    assert inspect("push", body=f"HEAD {head} refs/heads/testOnly {empty}\n")
    git("commit", "-q", "--allow-empty", "-m", "TESTONLY")
    assert inspect("history")
    terms.unlink()
    assert inspect("index")
