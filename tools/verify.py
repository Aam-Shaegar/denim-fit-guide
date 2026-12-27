import argparse
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from time import monotonic, sleep

import httpx

from ops.dev import cluster


def loopback_ports():
    with socket.socket() as frontend, socket.socket() as api:
        for handle in (frontend, api):
            handle.bind(("127.0.0.1", 0))
        return str(frontend.getsockname()[1]), str(api.getsockname()[1])


def browsers(work: Path, dsn: str):
    root = Path.cwd()
    for name in ("dist", "migrations"):
        (work / name).symlink_to(root / name, target_is_directory=True)
    shop, api = loopback_ports()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("AWS_", "TF_", "PG", "DATABASE_", "PYTHON"))
    }
    env.update(TF_LAB_DSN=dsn, TF_PORT=shop, TF_API_PORT=api, PYTHONPATH=str(root))
    origin = "http://127.0.0.1:" + shop
    process = subprocess.Popen(
        [sys.executable, "-m", "ops.dev"], cwd=work, env=env, start_new_session=True
    )
    try:
        until = monotonic() + 30
        with httpx.Client(timeout=2, trust_env=False) as client:
            while process.poll() is None and monotonic() < until:
                try:
                    ready = (
                        client.get(origin + "/").is_success
                        and client.get("http://127.0.0.1:" + api + "/ready").is_success
                    )
                except httpx.TransportError:
                    ready = False
                if ready:
                    break
                sleep(0.25)
            else:
                raise RuntimeError("local storefront failed to start")
        for engine in ("chromium", "webkit"):
            settings = env | {
                "TF_STOREFRONT": origin,
                "TF_ENGINE": engine,
                "TF_IMAGES": str(root / ".state" / "verification" / engine),
                "TF_PILOT": "1" if engine == "webkit" else "0",
            }
            subprocess.run(["npm", "run", "e2e"], env=settings, check=True)
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=25)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browsers", action="store_true")
    args = parser.parse_args()
    subprocess.run([sys.executable, "-m", "ruff", "check"], check=True)
    subprocess.run([sys.executable, "-m", "ruff", "format", "--check"], check=True)
    subprocess.run(["npm", "run", "check"], check=True)
    if Path(".git").exists():
        subprocess.run([sys.executable, "tools/ownership.py", "history"], check=True)
        for scope in ("history", "index"):
            subprocess.run([sys.executable, "tools/guard.py", scope], check=True)
        subprocess.run([sys.executable, "-m", "tools.contracts"], check=True)
    with tempfile.TemporaryDirectory(prefix="denim-check-", dir="/tmp") as name:
        work = Path(name)
        with cluster(work) as dsn:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "--assert=plain",
                    "--tb=short",
                    "--show-capture=no",
                ],
                env=os.environ | {"TF_TEST_DSN": dsn},
                check=True,
            )
            if args.browsers:
                browsers(work, dsn)


if __name__ == "__main__":
    main()
