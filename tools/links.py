import argparse
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx


def pages():
    return [*sorted(Path(".").glob("*.md")), *sorted(Path("docs").rglob("*.md"))]


def references(root: Path, files: list[Path]):
    external = set()
    count = 0
    for page in files:
        markup = re.sub(r"```.*?```", "", page.read_text(), flags=re.S)
        for link in re.findall(r"\[[^\]]+\]\(([^)]+)\)", markup):
            dest = urlsplit(link)
            if dest.scheme == "https" and dest.hostname and not dest.username and not dest.password:
                external.add(link)
                continue
            if dest.scheme == "http" and dest.hostname == "127.0.0.1":
                continue
            if dest.scheme or dest.netloc or not link or link.startswith("/"):
                raise ValueError(f"{page}: {link}")
            path = (page.parent / unquote(dest.path)).resolve() if dest.path else page.resolve()
            if not path.is_relative_to(root.resolve()) or not path.is_file():
                raise ValueError(f"{page}: {link}")
            if dest.fragment:
                titles = re.findall(r"^#+ (.+)$", path.read_text(), re.M)
                anchors = {
                    re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-") for title in titles
                }
                if unquote(dest.fragment) not in anchors:
                    raise ValueError(f"missing heading in {link}")
            count += 1
    return count, external


def probe(url):
    if urlsplit(url).hostname not in {
        "arxiv.org",
        "docs.astral.sh",
        "docs.aws.amazon.com",
        "docs.docker.com",
        "docs.github.com",
        "docs.python.org",
        "github.com",
        "git-scm.com",
        "google.github.io",
        "www.postgresql.org",
    } or urlsplit(url).port not in (443, None):
        return "manual"
    try:
        with httpx.stream(
            "GET", url, timeout=10, trust_env=False, follow_redirects=False
        ) as response:
            return response.status_code
    except httpx.HTTPError as error:
        return type(error).__name__


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--external", action="store_true")
    args = parser.parse_args()
    count, external = references(Path.cwd(), pages())
    print(len(pages()), "documents", count, "local links", len(external), "external URLs")
    broken = 0
    if args.external:
        targets = sorted(external)
        with ThreadPoolExecutor(max_workers=4) as executor:
            for url, status in zip(targets, executor.map(probe, targets), strict=True):
                print(status, url)
                if status in (404, 410):
                    broken += 1
                elif not isinstance(status, int) or not 200 <= status < 400:
                    print("Recheck externally", url)
    if broken:
        raise SystemExit("Missing external resources")


if __name__ == "__main__":
    main()
