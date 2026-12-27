import ast
import io
import re
import stat
import subprocess
import sys
import tokenize
import zipfile
from pathlib import Path, PurePosixPath
from unicodedata import normalize

DENIED = re.compile(
    r"(^|/)(\.env[^/]*|\.DS_Store|"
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
    ".githooks/commit-msg",
    ".githooks/pre-push",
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
    hidden = [p for p in path.parts if p.startswith(".")]
    if (
        path.is_absolute()
        or path.as_posix() != name
        or "\\" in name
        or not name.isprintable()
        or (
            hidden
            and name not in EXACT
            and not (hidden == [".github"] and name.startswith(".github/workflows/"))
        )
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
        if (
            (path.suffix == ".css" and "/*" in clean)
            or (path.suffix == ".sql" and "--" in clean)
            or (path.suffix != ".css" and re.search(r"(?:^|\s)#", clean, re.M))
        ):
            raise ValueError(f"{name} comment")


def exclusions() -> tuple[str, ...]:
    result = subprocess.run(
        ["git", "config", "--path", "--get", "publication.exclusions"],
        capture_output=True,
        text=True,
    )
    if result.returncode == 1:
        return ()
    result.check_returncode()
    source = Path(result.stdout.strip())
    if not source.is_absolute() or not source.is_file():
        raise ValueError("publication.exclusions file unavailable")
    lines = source.read_text().splitlines()
    terms = tuple(normalize("NFKC", line.strip()).casefold() for line in lines if line.strip())
    if not terms:
        raise ValueError("publication.exclusions is empty")
    return terms


def screen(text: str, terms: tuple[str, ...]):
    if terms:
        lower = normalize("NFKC", text).casefold()
        if any(term in lower for term in terms):
            raise ValueError("excluded by local publication policy")


def outgoing(lines, terms: tuple[str, ...]):
    reachable = set(git("rev-list", "--all").decode().split())
    for line in lines:
        local, sha, remote, _ = line.strip().split()
        screen(local + " " + remote, terms)
        if sha == "0" * 40:
            continue
        if not re.fullmatch(r"[a-f0-9]{40}", sha):
            raise ValueError("unexpected outgoing object")
        ref = git("rev-parse", "--verify", sha + "^{commit}").decode().strip()
        if ref not in reachable or (
            ref != sha
            and sha
            not in git("for-each-ref", "--format=%(objectname)", "refs/tags").decode().split()
        ):
            raise ValueError("publish a local branch or tag first")


def scan(mode: str) -> int:
    terms = exclusions()

    def entry(name: str, data: bytes):
        check(name, data)
        screen(name + "\n" + data.decode(), terms)

    if mode.endswith(".zip"):
        with zipfile.ZipFile(mode) as archive:
            names = set()
            for item in archive.infolist():
                if (
                    item.filename in names
                    or stat.S_ISLNK(item.external_attr >> 16)
                    or item.file_size > 2_500_000
                ):
                    raise ValueError("unsafe archive entry")
                names.add(item.filename)
                if not item.is_dir():
                    entry(item.filename, archive.read(item))
            if not names:
                raise ValueError("empty archive")
            return len(archive.infolist())
    if mode not in {"history", "index"}:
        raise ValueError(mode)
    trees = git("rev-list", "--all").decode().split() if mode == "history" else [None]
    if mode == "history":
        metadata = git("log", "--all", "--format=%B") + git(
            "for-each-ref", "--format=%(refname) %(contents)", "refs/tags"
        )
        screen(
            metadata.decode() + "\n" + git("for-each-ref", "--format=%(refname)").decode(), terms
        )
        if SECRET.search(metadata.decode()):
            raise ValueError("sensitive revision metadata")
    seen = set()
    entries = []
    for tree in trees:
        listing = git("ls-tree", "-rz", tree) if tree else git("ls-files", "-sz")
        for record in listing.split(b"\0")[:-1]:
            if record in seen:
                continue
            info, name = record.split(b"\t", 1)
            flags, obj, stage = info.decode().split()
            if flags not in ("100644", "100755") or (not tree and stage != "0"):
                raise ValueError("non-file entry")
            entries.append((name.decode(), stage if tree else obj))
            seen.add(record)
    for offset in range(0, len(entries), 32):
        batch = entries[offset : offset + 32]
        data = subprocess.check_output(
            ["git", "cat-file", "--batch"], input="".join(sha + "\n" for _, sha in batch).encode()
        )
        stream = io.BytesIO(data)
        for name, sha in batch:
            oid, kind, size = stream.readline().decode().split()
            if oid != sha or kind != "blob":
                raise ValueError("unexpected git object")
            entry(name, stream.read(int(size)))
            if stream.read(1) != b"\n":
                raise ValueError("truncated git object")
    return len(seen)


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["message", path]:
            screen(Path(path).read_text(), exclusions())
        case ["push"]:
            outgoing(sys.stdin, exclusions())
            print(f"{scan('history')} entries checked")
        case [mode]:
            print(f"{scan(mode)} entries checked")
        case _:
            sys.exit("publication check")
