import argparse
import asyncio
import hashlib
import json
import os
import platform
import secrets
import socket
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime
from math import ceil
from pathlib import Path
from time import perf_counter, sleep

import httpx
from psycopg import connect
from psycopg.rows import dict_row

from fit.service.access import Credentials
from fit.service.ports import Actor
from fit.service.rollout import Release
from ops.dev import cluster, setup
from ops.rollout import activate
from tools.recovery import rehearsal

ORIGIN = "https://shop.example"
ROUTE = "/v1/recommendations"
SHOP = "sample"


@contextmanager
def serve(module: str, env: dict):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        fd = sock.fileno()
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                module,
                "--factory",
                "--fd",
                str(fd),
                "--log-level",
                "error",
                "--no-access-log",
            ],
            env=env,
            pass_fds=(fd,),
        )
        try:
            with httpx.Client(base_url=url, timeout=2, trust_env=False) as http:
                deadline = perf_counter() + 45
                while perf_counter() < deadline and process.poll() is None:
                    try:
                        if http.get("/ready").is_success:
                            break
                    except httpx.TransportError:
                        sleep(0.1)
                else:
                    raise RuntimeError("server failed to start: " + module)
                yield url
        finally:
            process.terminate()
            process.wait(timeout=10)


@contextmanager
def scorer(model: Path, key_path: Path):
    manifest = (model / "release.json").read_bytes()
    meta = json.loads(manifest)
    if meta["source"] != "synthetic":
        raise ValueError("synthetic bundle only")
    env = os.environ.copy()
    for name in list(env):
        if name.startswith(("AWS_", "PG", "TF_", "DATABASE_")):
            del env[name]
    env.update(
        TF_MODEL_PATH=str(model),
        TF_MODEL_KEY_FILE=str(key_path),
        TF_MANIFEST_SHA256=hashlib.sha256(manifest).hexdigest(),
    )
    with serve("ml.server:app", env) as url:
        yield url, meta


def garment(i: int) -> dict:
    return {
        "waist_flat_cm": (390 + i % 10) / 10,
        "inseam_cm": (805 + i // 10 % 10) / 10,
        "hip_flat_cm": (495 + i // 100 % 10) / 10,
        "rise_cm": 27.5,
        "stretch": 2,
    }


def headers(session: dict, key: str) -> dict:
    return {
        "Authorization": "Bearer " + session["access_token"],
        "Idempotency-Key": key,
        "Origin": ORIGIN,
    }


def query(session: dict, index: int) -> dict:
    return {
        "session_id": session["session_id"],
        "style_id": "B-410-blue",
        "preference": "same",
        "reference": garment(index),
    }


def issue(client: httpx.Client, key: str, owner: str):
    result = client.post(
        "/v1/sessions",
        headers={"X-Shop": SHOP, "X-Store-Key": key},
        json={"owner": owner, "origin": ORIGIN},
    )
    result.raise_for_status()
    return result.json()


def probe(client, session, key, expected):
    response = client.post(ROUTE, headers=headers(session, key), json=query(session, 555))
    response.raise_for_status()
    result = response.json()
    if (
        result["model_version"] != expected
        or result["catalog_version"] != "c17"
        or result["fallback"] is not None
    ):
        raise RuntimeError("unexpected serving version")
    return {
        k: result[k]
        for k in ("method", "policy_version", "model_version", "status", "selected_sku")
    }


def distribution(durations):
    if not durations:
        return None
    values = sorted(durations)
    return {f"p{p}": round(values[ceil(p * len(values) / 100) - 1], 3) for p in (50, 95, 99, 100)}


async def load(url: str, sessions: list, version: str, peak: int):
    rate = peak * 2
    count = 1000
    inputs = [garment(i) for i in range(count)]
    if len({json.dumps(x, sort_keys=True) for x in inputs}) != count:
        raise RuntimeError("repeated input")
    async with httpx.AsyncClient(base_url=url, timeout=3.0, trust_env=False) as http:
        await http.get("/ready")
        start = perf_counter() + 0.2

        async def submit(i):
            session = sessions[i % len(sessions)]
            due = start + i / rate
            await asyncio.sleep(max(0, due - perf_counter()))
            sent = perf_counter()
            try:
                response = await http.post(
                    ROUTE, headers=headers(session, f"run-{i}"), json=query(session, i)
                )
                body = response.json()
                elapsed = (perf_counter() - sent) * 1000
                duration = float(response.headers["Server-Timing"].split("dur=")[1])
                ok = (
                    response.status_code == 200
                    and body.get("method") == "model"
                    and body.get("model_version") == version
                    and body.get("catalog_version") == "c17"
                    and not body.get("fallback")
                    and body.get("status") in {"recommend", "compare"}
                )
                status = body.get("fallback") or body.get("status") or str(response.status_code)
                return sent, duration, elapsed, ok, status
            except (httpx.TransportError, ValueError, KeyError, IndexError) as exc:
                return sent, None, None, False, type(exc).__name__

        rows = await asyncio.gather(*(submit(i) for i in range(count)))
    return summarize(rows, start, peak)


def summarize(rows, start: float, peak: int):
    count = len(rows)
    rate = peak * 2
    valid = [r for r in rows if r[3]]
    fast = sum(r[1] <= 300 for r in valid)
    sent = [r[0] for r in rows]
    span = max(sent) - min(sent)
    return {
        "assumed_peak_per_second": peak,
        "target_per_second": rate,
        "observed_per_second": round((count - 1) / span, 3),
        "schedule_delay_ms": distribution(
            [(s - start - i / rate) * 1000 for i, s in enumerate(sent)]
        ),
        "distinct_measurement_sets": count,
        "valid_model_answers": len(valid),
        "failed_or_fallback": count - len(valid),
        "outcomes": dict(Counter(r[4] for r in rows)),
        "successful_server_ms": distribution([r[1] for r in valid]),
        "successful_client_ms": distribution([r[2] for r in valid]),
        "fast_success": fast,
        "pass": count == 1000 and fast >= 950 and (count - 1) / span >= 0.99 * rate,
    }


def exercise(dsn, state, bundle, previous, peak):
    os.environ["DATABASE_URL"] = dsn
    setup(state, ORIGIN)
    config = state / "shops.json"
    values = json.loads(config.read_text())
    key = values[SHOP]["integration_key"]
    key_path = state / "inference"
    key_path.write_text(secrets.token_urlsafe(36))
    key_path.chmod(0o600)
    result = {
        "start": datetime.now(UTC).isoformat(),
        "system": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cores": os.cpu_count(),
        "loopback": True,
    }
    with connect(dsn) as c:
        result["postgres"] = c.execute("SHOW server_version").fetchone()[0]
    result["recovery"] = rehearsal(state, dsn, Credentials(**values[SHOP]))

    def switch(mode, path=bundle):
        return activate(dsn, SHOP, mode, ["B"], path, "test")

    @contextmanager
    def stack(path):
        with scorer(path, key_path) as (address, info):
            values[SHOP].update(model_url=address, model_key=key_path.read_text())
            config.write_text(json.dumps(values))
            env = os.environ | {"TF_ENV": "test"}
            with (
                serve("fit.factory:app", env) as url,
                httpx.Client(base_url=url, timeout=4, trust_env=False) as http,
            ):
                yield http, url, info

    with stack(previous) as (client, _, old):
        switch("live", previous)
        result["previous"] = probe(client, issue(client, key, "first"), "original", old["version"])
    with stack(bundle) as (client, url, info):
        version = info["version"]
        if old["version"] == version:
            raise ValueError("two different bundles required")
        result["schema"] = info["schema"]
        result["training_code"] = info["code"]
        release = Release(version, "canary", ["B"])
        owners = [f"check{i}" for i in range(1000)]
        selected = [x for x in owners if release.show(Actor(SHOP, "", x, "shopper"))]
        outside = next(x for x in owners if x not in selected)
        inside = issue(client, key, selected[0])
        control = issue(client, key, outside)
        switch("shadow")
        result["shadow"] = probe(client, inside, "parallel", None)
        switch("canary")
        result["canary"] = {
            "selected_of_1000": len(selected),
            "buckets_of_100": 5,
            "inside": probe(client, inside, "show", version),
            "outside": probe(client, control, "hide", None),
        }
        switch("live")
        sessions = [issue(client, key, f"load{i}") for i in range(50)]
        result["tf10"] = asyncio.run(load(url, sessions, version, peak))
        result["off_change"] = switch("off")
        result["off"] = probe(client, inside, "disabled", None)
    with stack(previous) as (client, _, restored):
        switch("live", previous)
        result["reverted"] = probe(
            client, issue(client, key, "last"), "original", restored["version"]
        )
        if result["previous"] != result["reverted"]:
            raise RuntimeError("rollback changed outcome")
        switch("off")
    with connect(dsn, row_factory=dict_row) as c:
        result["trials"] = c.execute("""SELECT version,mode,shown,failure,count(*) AS decisions,
        round(percentile_disc(0.95) WITHIN GROUP (ORDER BY latency_ms)::numeric,3)::float AS p95_ms
        FROM scoring_run GROUP BY version,mode,shown,failure ORDER BY 1,2,3""").fetchall()
        result["switches"] = c.execute(
            "SELECT action,target FROM audit WHERE action LIKE 'model_%' ORDER BY id"
        ).fetchall()
        result["journal_decisions"] = c.execute("SELECT count(*) AS n FROM decision").fetchone()[
            "n"
        ]
    result["end"] = datetime.now(UTC).isoformat()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--peak", type=int, default=20, choices=range(5, 101), metavar="5..100")
    args = parser.parse_args()
    if (
        os.getenv("TF_BUCKET")
        or os.getenv("DATABASE_URL_FILE")
        or os.getenv("TF_ENV", "test") not in {"test", "development"}
    ):
        raise RuntimeError("requires isolated test environment")
    with tempfile.TemporaryDirectory(prefix="denim-test-", dir="/tmp") as name:
        state = Path(name)
        with cluster(state) as dsn:
            result = exercise(dsn, state, args.model.resolve(), args.previous.resolve(), args.peak)
    print(json.dumps(result, indent=2))
    if not result["tf10"]["pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
