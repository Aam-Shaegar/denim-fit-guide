import ast
import io
import re
import subprocess
import sys
import tokenize
import zipfile
from pathlib import PurePosixPath

DENIED = re.compile(
    r"(^|/)(\.env[^/]*|\.DS_Store|\.(idea|vscode|aws|git|agents|venv|state|cache)|\.(?!(?:github|githooks)/)[^/]+(?=/)|"
    r"node_modules|__pycache__|.*_cache|logs?|coverage|dist|build|data|dumps?|backups?|"
    r"artifacts|catboost_info|orders|sessions|returns|checkpoints)(/|$)",
    re.I,
)
EXTENSIONS = {
    ".toml",
    ".py",
    ".md",
    ".lock",
    ".yaml",
    ".yml",
    ".css",
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".json",
    ".sql",
    ".html",
    ".svg",
    ".sh",
    ".txt",
    ".conf",
}
EXACT = {
    ".gitignore",
    ".gitattributes",
    ".dockerignore",
    ".python-version",
    ".githooks/pre-commit",
    "Dockerfile",
    "Makefile",
    ".prettierignore",
}
SECRET = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-live-|AKIA|ASIA)[A-Za-z0-9_]{16,}"
    r"|(?:password|token|secret|api[_-]?key)\s*[:=]\s*['\"][\w./+=-]{16,}['\"]"
    r"|://[^/\s:]+:[^/@\s]+@|[\w.+-]+@[\w.-]+\.(?:com|net|ru|org)\b|/Users/[\w.-]+/",
    re.I,
)


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def check(name: str, data: bytes) -> None:
    path = PurePosixPath(name)
    if (
        path.is_absolute()
        or ".." in path.parts
        or DENIED.search(name)
        or (name not in EXACT and path.suffix not in EXTENSIONS)
        or len(data) > 2_500_000
        or b"\0" in data
    ):
        raise ValueError(f"{name} excluded")
    text = data.decode()
    if SECRET.search(text):
        raise ValueError(f"{name} sensitive content")
    if path.suffix == ".py":
        if any(t.type == tokenize.COMMENT for t in tokenize.tokenize(io.BytesIO(data).readline)):
            raise ValueError(f"{name} comment")
        for node in ast.walk(ast.parse(text)):
            if (
                isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant)
                and node.value.value is not Ellipsis
            ):
                raise ValueError(f"{name} unused literal")
    if (
        path.suffix in {".sql", ".css", ".html", ".svg", ".yaml", ".toml", ".sh", ".conf"}
        or name in EXACT
    ):
        clean = re.sub(r"""'(?:''|[^'])*'|"(?:\\.|[^"])*" """.strip(), "", text)
        if (
            re.search(r"/\*|<!--|^\s*--", clean, re.M)
            and name not in {".gitignore", ".dockerignore"}
            and path.suffix != ".css"
        ):
            raise ValueError(f"{name} comment")
        if (path.suffix == ".css" and "/*" in clean) or (
            path.suffix != ".css" and re.search(r"^\s*#", clean, re.M)
        ):
            raise ValueError(f"{name} comment")


def scan(mode: str) -> int:
    if mode.endswith(".zip"):
        with zipfile.ZipFile(mode) as archive:
            for item in archive.infolist():
                if not item.is_dir():
                    check(item.filename, archive.read(item))
            return len(archive.infolist())
    if mode not in {"history", "index"}:
        raise ValueError(mode)
    trees = git("rev-list", "--all").decode().split() if mode == "history" else [None]
    seen = set()
    for tree in trees:
        listing = git("ls-tree", "-rz", tree) if tree else git("ls-files", "-sz")
        for record in listing.split(b"\0")[:-1]:
            if record in seen:
                continue
            info, name = record.split(b"\t", 1)
            flags, obj, stage = info.decode().split()
            if flags not in ("100644", "100755"):
                raise ValueError("non-file entry")
            check(name.decode(), git("cat-file", "blob", stage if tree else obj))
            seen.add(record)
    return len(seen)


if __name__ == "__main__":
    print(f"{scan(sys.argv[1])} entries checked")
