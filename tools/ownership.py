import re
import subprocess
import sys
from pathlib import Path


def git(*args: str):
    return subprocess.check_output(["git", *args]).decode()


def identity(value: str):
    person, _, address = value.partition(" <")
    login, _, domain = address.removesuffix(">").partition("@")
    if (person, login, domain) != (
        "Aam-Shaegar",
        "185687652+Aam-Shaegar",
        "users.noreply.github.com",
    ):
        raise ValueError("Используйте публичное авторство владельца репозитория")


def message(body: str):
    if re.search(r"^\s*co[- ]?authored[- ]?by\s*:", body, re.I | re.M):
        raise ValueError("Для этого проекта допускается только один автор")


def history(ref: str):
    if ref != "--all" and not re.fullmatch(r"[a-f0-9]{40}", ref):
        raise ValueError("commit reference")
    records = git("log", "-z", "--format=%an <%ae>%x00%cn <%ce>%x00%B", ref).split("\0")
    if len(records) < 4 or records.pop() != "":
        raise ValueError("empty history")
    for i in range(0, len(records), 3):
        author, committer, body = records[i : i + 3]
        identity(author)
        identity(committer)
        message(body)
    tags = git("for-each-ref", "--format=%(objecttype) %(taggername) %(taggeremail)", "refs/tags")
    for line in tags.splitlines():
        if line.startswith("tag "):
            identity(line[4:])
    print(len(records) // 3, "commits verified")


def check(arguments: list[str]):
    match arguments:
        case ["commit", path]:
            for kind in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
                identity(git("var", kind).strip().rsplit(" ", 2)[0])
            message(Path(path).read_text())
        case ["history"]:
            history("--all")
        case ["history", ref]:
            history(ref)
        case _:
            raise ValueError("ownership check")


if __name__ == "__main__":
    try:
        check(sys.argv[1:])
    except ValueError as exc:
        sys.exit(str(exc))
