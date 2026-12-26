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
