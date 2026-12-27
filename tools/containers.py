import argparse
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter, sleep

import httpx
import pyotp

from fit.domain.features import FeatureBuilder
from fit.domain.fit import FitPolicy
from ops.example import sample
from tests.test_fit import anna, jeans


def port():
    with socket.socket() as handle:
        handle.bind(("127.0.0.1", 0))
        return str(handle.getsockname()[1])


def material(directory: Path, model: Path):
    def write(name, data):
        target = directory / name
        target.write_text(data)
        target.chmod(0o444)

    key = secrets.token_urlsafe(36)
    otp = pyotp.random_base32()
    model_key = secrets.token_urlsafe(36)
    write(
        "shops",
        json.dumps(
            {
                "sample": {
                    "integration_key": key,
                    "event_key": secrets.token_urlsafe(36),
                    "factors": {"operator": otp},
                }
            }
        ),
    )
    write("model-key", model_key)
    write("empty", "")
    users = {"migration": "postgres", "worker": "dfg_worker", "api": "dfg_api"}
    roles = []
    for scope, user in users.items():
        password = secrets.token_hex(32)
        dsn = f"host=database dbname=denim user={user} password={password} sslmode=verify-full sslrootcert=/run/secrets/pg_ca"
        write(scope + "-dsn", dsn)
        if scope == "migration":
            write("pg-pass", password)
        else:
            roles.append(
                f"CREATE ROLE {user} LOGIN PASSWORD '{password}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;"
            )
    access = secrets.token_hex(12)
    secret = secrets.token_hex(32)
    write(
        "s3-env",
        f"AWS_ACCESS_KEY_ID={access}\nAWS_SECRET_ACCESS_KEY={secret}\nS3_BUCKET=denim-check\n",
    )
    for scope in ("api", "worker"):
        write(
            scope + "-storage",
            f"[default]\naws_access_key_id={access}\naws_secret_access_key={secret}\n",
        )
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=database",
            "-addext",
            "subjectAltName=DNS:database,DNS:gateway",
            "-keyout",
            str(directory / "tls-key"),
            "-out",
            str(directory / "pg-ca"),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    (directory / "pg-ca").chmod(0o444)
    info = json.loads((model / "release.json").read_text())
    if info["source"] != "synthetic":
        raise ValueError("use a synthetic bundle")
    bundle = directory / "bundle"
    bundle.mkdir()
    for filename in ("release.json", "fit.cbm", "risk.cbm"):
        shutil.copyfile(model / filename, bundle / filename)
        (bundle / filename).chmod(0o444)
    return key, otp, model_key, roles, info


def validate(args, directory: Path):
    key, otp, model_key, roles, info = material(directory, args.model)
    project = "denim-validation-" + secrets.token_hex(5)
    api_port, ml_port = port(), port()
    while ml_port == api_port:
        ml_port = port()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("AWS_", "TF_", "PG", "COMPOSE_", "DATABASE_"))
    }
    env.update(
        TF_API_IMAGE=args.api,
        TF_INFERENCE_IMAGE=args.inference,
        TF_MODEL_BUNDLE=str(directory / "bundle"),
        TF_SECRETS=str(directory),
        TF_BUCKET="denim-check",
        TF_SHOP_LIST="sample",
        TF_API_PORT=api_port,
        TF_INFERENCE_PORT=ml_port,
        TF_S3_ENDPOINT="https://gateway:8443",
        TF_MANIFEST_SHA256=hashlib.sha256((args.model / "release.json").read_bytes()).hexdigest(),
        TF_ENV="staging",
    )
    command = [
        "docker",
        "compose",
        "--env-file",
        str(directory / "empty"),
        "--project-name",
        project,
        "-f",
        "deploy/compose.yaml",
        "-f",
        "deploy/validation.yaml",
        "--profile",
        "*",
    ]

    def compose(*parts, content=None):
        completed = subprocess.run(
            [*command, *parts], env=env, capture_output=True, text=True, input=content, timeout=160
        )
        if completed.returncode:
            error = completed.stderr.splitlines()
            safe = next(
                (
                    x
                    for x in reversed(error)
                    if any(
                        w in x
                        for w in (
                            "Error",
                            "error",
                            "failed",
                            "denied",
                            "invalid",
                            "not found",
                            "unhealthy",
                        )
                    )
                ),
                "unavailable",
            )
            if len(safe) > 250 or any(
                x in safe.lower() for x in ("password", "secret", "key=", "token", "/users/")
            ):
                safe = "configuration or runtime failure"
            raise RuntimeError(f"compose {parts[0]}: {safe}")
        return completed.stdout

    def operator(*actions):
        return compose("run", "--rm", "--no-deps", "-T", "migrate", "python", "-m", *actions)

    def inspect(identifier, field):
        return subprocess.check_output(
            ["docker", "inspect", "--format", field, identifier], env=env, text=True, timeout=10
        ).strip()

    def runtime(service):
        container = compose("ps", "-q", service).strip()
        if not container:
            raise RuntimeError("service missing")
        return inspect(container, "{{.Image}} {{.State.StartedAt}}")

    def postgres(sql):
        return compose(
            "exec",
            "-T",
            "database",
            "psql",
            "-X",
            "-U",
            "postgres",
            "-d",
            "denim",
            "-tA",
            "-v",
            "ON_ERROR_STOP=1",
            content=sql,
        ).strip()

    report = {"started": datetime.now(UTC).isoformat(), "stage": "staging", "sources": "synthetic"}
    try:
        compose("config", "--quiet")
        compose("up", "--pull", "never", "-d", "--wait", "database", "storage", "gateway")
        postgres("\n".join(roles))
        operator("ops.migrate")
        operator("ops.migrate")
        for role in ("api", "worker"):
            operator("ops.privileges", role, "dfg_" + role)
        origin = "https://shop.example"
        operator("ops.tenant", "onboard", "sample", "--owner", "operator", "--origin", origin)
        report["onboard"] = "ok"
        compose(
            "up",
            "--pull",
            "never",
            "-d",
            "--wait",
            "--wait-timeout",
            "60",
            "api",
            "worker",
            "inference",
        )
        report["ready"] = True
        with httpx.Client(
            base_url="http://127.0.0.1:" + api_port, timeout=6, trust_env=False
        ) as http:
            system = {"X-Shop": "sample", "X-Store-Key": key}
            r = http.post(
                "/v1/staff/sessions",
                headers=system,
                json={"owner": "operator", "origin": origin, "code": pyotp.TOTP(otp).now()},
            )
            r.raise_for_status()
            admin = {"Authorization": "Bearer " + r.json()["access_token"]}
            report["admin_mfa"] = (
                http.get("/v1/admin/health", headers=admin).raise_for_status().status_code
            )

            def upload():
                request = http.post(
                    "/v1/imports", headers=system | {"Content-Type": "text/csv"}, content=sample()
                )
                request.raise_for_status()
                return request.json()["job_id"]

            job = upload()
            if job != upload():
                raise RuntimeError("repeated import")
            created = http.post(
                "/v1/sessions", headers=system, json={"origin": origin, "owner": "test"}
            )
            created.raise_for_status()
            session = created.json()
            auth = {
                "Origin": origin,
                "Authorization": "Bearer " + session["access_token"],
                "Idempotency-Key": "test",
            }
            deadline = perf_counter() + 25
            while perf_counter() < deadline:
                grid = http.get("/v1/grid/B-410-blue", headers=auth).raise_for_status().json()
                if len(grid["items"]) == 2:
                    break
                sleep(0.5)
            else:
                raise RuntimeError("worker failed to publish")
            request = {
                "session_id": session["session_id"],
                "style_id": "B-410-blue",
                "reference": {"waist_flat_cm": 39, "inseam_cm": 81},
            }
            result = (
                http.post("/v1/recommendations", headers=auth, json=request)
                .raise_for_status()
                .json()
            )
            if result["status"] != "compare" or result["candidates"][0]["sku"] != "B410-30-32":
                raise RuntimeError("comparison mismatch")
            report["api"] = {
                "catalog": result["catalog_version"],
                "comparison": result["status"],
                "first": result["candidates"][0]["sku"],
                "duplicate_import": True,
            }
            endpoint = "http://127.0.0.1:" + ml_port
            feature = FeatureBuilder().build(anna(), FitPolicy().compare(anna(), [jeans()])[0])
            prediction = http.post(
                endpoint + "/score",
                headers={"X-Model-Key": model_key},
                json={
                    "schema_id": info["schema"],
                    "policy": info["policy"],
                    "version": info["version"],
                    "items": [asdict(feature)],
                },
            )
            scores = prediction.raise_for_status().json()["scores"]
            if (
                len(scores) != 1
                or scores[0]["sku"] != feature.sku
                or not all(0 <= scores[0][name] <= 1 for name in ("fit", "risk"))
            ):
                raise RuntimeError("inference")
            report["direct_prediction"] = scores[0]
            if args.previous_api:
                running_model = runtime("inference")
                previous = inspect(args.previous_api, "{{.Id}}")
                current = inspect(args.api, "{{.Id}}")
                if previous == current:
                    raise RuntimeError("application images must differ")
                before = postgres("SELECT count(*) FROM migration;")
                report["application_switches"] = []
                for image, digest in ((args.previous_api, previous), (args.api, current)):
                    started = perf_counter()
                    env["TF_API_IMAGE"] = image
                    compose(
                        "up",
                        "--pull",
                        "never",
                        "--no-deps",
                        "-d",
                        "--wait",
                        "--wait-timeout",
                        "60",
                        "api",
                        "worker",
                    )
                    http.get("/ready").raise_for_status()
                    replay = http.post("/v1/recommendations", headers=auth, json=request)
                    if replay.raise_for_status().json() != result:
                        raise RuntimeError("decision changed after application switch")
                    fresh = http.post(
                        "/v1/recommendations",
                        headers=auth | {"Idempotency-Key": secrets.token_hex(8)},
                        json=request,
                    )
                    if fresh.raise_for_status().json()["candidates"] != result["candidates"]:
                        raise RuntimeError("catalog changed after application switch")
                    if any(runtime(name).split()[0] != digest for name in ("api", "worker")):
                        raise RuntimeError("unexpected application image")
                    if runtime("inference") != running_model:
                        raise RuntimeError("inference restarted during application switch")
                    if postgres("SELECT count(*) FROM migration;") != before:
                        raise RuntimeError("schema changed during application switch")
                    report["application_switches"].append(
                        {
                            "api": image,
                            "image_id": digest,
                            "seconds": round(perf_counter() - started, 3),
                            "migrations": int(before),
                            "identical_replay": True,
                            "fresh_comparison": True,
                            "same_inference_process": True,
                        }
                    )
            tls = postgres(
                "SELECT count(DISTINCT usename) FROM pg_stat_activity JOIN pg_stat_ssl USING(pid) WHERE ssl AND usename IN ('dfg_api','dfg_worker');"
            )
            if tls != "2":
                raise RuntimeError("unverified database transport")
            report["postgres_tls_runtime_roles"] = int(tls)
            report["s3_tls_import"] = "ok"
            operator("ops.tenant", "suspend", "sample")
            if http.get("/v1/profile", headers=auth).status_code != 403:
                raise RuntimeError("session after suspension")
            report["suspended"] = "403"
        report["finished"] = datetime.now(UTC).isoformat()
        return report
    finally:
        compose("down", "--volumes", "--timeout", "10")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", required=True)
    parser.add_argument("--previous-api")
    parser.add_argument("--inference", required=True)
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    if args.previous_api == args.api:
        parser.error("use distinct application images")
    with tempfile.TemporaryDirectory(prefix="denim-validation-", dir="/tmp") as name:
        print(json.dumps(validate(args, Path(name)), indent=2))


if __name__ == "__main__":
    main()
