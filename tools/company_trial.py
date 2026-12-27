import argparse
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from deploy.company import Instance, SetupError, checksum, docker, ingress, networks
from tools.containers import port


def trial(root: Path, image: str | None, evidence: Path | None, subnet: str | None = None):
    original, restored, archive = (root / name for name in ("original", "restored", "archive"))
    name = "trial" + secrets.token_hex(5)
    address = port()
    build = ["--image", image] if image else []
    allocation = ["--subnet", subnet] if subnet else []
    env = os.environ.copy()
    if evidence:
        evidence.mkdir(mode=0o700, parents=True, exist_ok=True)
        env["TF_TRIAL_IMAGES"] = str(evidence.resolve())

    def call(action, place, *args):
        subprocess.run(
            [sys.executable, "deploy/company.py", action, "--home", place, *args], check=True
        )

    def visit(phase):
        subprocess.run(["node", "tools/company.mjs", root, phase], env=env, check=True)

    def check(node):
        node.running()
        assert node.sql("SELECT shop FROM shop") == name
        assert node.sql("SELECT count(*) FROM variant") == "2"
        assert node.sql("SELECT quantity FROM stock WHERE sku='DEMO-30'") == "3"
        assert node.sql("SELECT enabled AND NOT integration_enabled FROM shop") == "t"
        assert (
            node.sql(
                "SELECT count(DISTINCT a.usename)=2 AND bool_and(s.ssl) FROM pg_stat_ssl s JOIN pg_stat_activity a USING(pid) WHERE a.usename IN ('dfg_api','dfg_worker')"
            )
            == "t"
        )

    def isolation(node):
        for role in ("api", "worker"):
            node.compose(
                "exec",
                "-T",
                role,
                "python",
                "-c",
                """from fit.factory import storage
from botocore.exceptions import ClientError
import sys
store=storage()
path="trial/incoming/temporary"
if sys.argv[1]=="api":
    store.put(path,b"catalog")
    try:
        store.client.get_object(Bucket=store.bucket,Key=path)
    except ClientError as error:
        assert error.response["ResponseMetadata"]["HTTPStatusCode"]==403
    else:
        raise AssertionError("Unexpected reader")
else:
    assert store.get(path)==b"catalog"
    with store.client.get_object(Bucket=store.bucket,Key=path)["Body"] as stream:
        assert stream.read()!=b"catalog"
    store.delete(path)
try:
    store.client.list_objects_v2(Bucket=store.bucket,MaxKeys=1)
except ClientError as error:
    assert error.response["ResponseMetadata"]["HTTPStatusCode"]==403
else:
    raise AssertionError("Unexpected listing")""",
                role,
            )
        print("Storage permissions and ciphertext verified.")

    def deferred_backup(node):
        stamp = node.sql("SELECT ready_at FROM job WHERE state='done'")
        assert stamp
        node.sql(
            "UPDATE job SET state='pending',ready_at=now()+interval '1 day' WHERE state='done'"
        )
        try:
            with node.consistent_view():
                raise AssertionError("An incomplete catalog was accepted")
        except SetupError as error:
            assert "завершения импорта" in str(error)
        finally:
            node.sql("UPDATE job SET state='done',ready_at=created_at WHERE state='pending'")
        print("Unfinished import deferred the snapshot.")

    def proxy(node):
        bundle = root / "proxy"
        bundle.mkdir(mode=0o700)
        for src, target in (
            ("ca", "ca.pem"),
            ("edge-cert", "fullchain.pem"),
            ("edge-key", "privkey.pem"),
        ):
            shutil.copyfile(node.directory / src, bundle / target)
        conf = root / "front.conf"
        conf.write_text(ingress("https://fit.example.org", node.port, node.id))
        docker(
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "nginx",
            "--mount",
            f"type=bind,src={bundle},dst=/etc/denim/{node.id},readonly",
            "--mount",
            f"type=bind,src={conf},dst=/etc/nginx/conf.d/default.conf,readonly",
            "nginx:1.30.0-alpine@sha256:0272e4604ed93c1792f03695a033a6e8546840f86e0de20a884bb17d2c924883",
            "-t",
        )

    try:
        call(
            "create",
            original,
            "--shop",
            name,
            "--admin",
            "director",
            "--port",
            address,
            *build,
            *allocation,
        )
        first = Instance(original)
        assert first.plan == networks(subnet)
        proxy(first)
        isolation(first)
        assert (
            first.sql(
                "SELECT NOT enabled AND NOT integration_enabled AND active_version IS NULL FROM shop"
            )
            == "t"
        )
        call("up", original)
        visit("initial")
        check(first)
        deferred_backup(first)
        before = first.compose("ps", "--quiet", "api", capture=True)
        started = docker("inspect", "--format", "{{.State.StartedAt}}", before, capture=True)
        call("backup", original, "--target", archive)
        assert before == first.compose("ps", "--quiet", "api", capture=True)
        assert started == docker(
            "inspect", "--format", "{{.State.StartedAt}}", before, capture=True
        )
        check(first)
        call("down", original)
        call(
            "restore",
            restored,
            "--source",
            archive,
            "--keys",
            original / "secrets/shops",
            "--image",
            first.image,
            *allocation,
        )
        second = Instance(restored)
        assert first.id != second.id and second.plan == first.plan
        for table in ("access_session", "embed_context", "replay"):
            assert second.sql("SELECT count(*) FROM " + table) == "0"
        assert checksum(first.directory / "inbox") != checksum(second.directory / "inbox")
        assert checksum(first.directory / "shops") == checksum(second.directory / "shops")
        visit("restored")
        check(second)
        prior = checksum(second.directory / "ca")
        call("renew", restored)
        assert prior != checksum(second.directory / "ca")
        check(second)
        call("reset", restored)
        visit("reset")
        check(second)
        print(
            "Verified per-shop installation, import, trusted HTTPS, keys, dump, restore, sessions and recovery."
        )
    finally:
        for location in (restored, original):
            if (location / "instance.json").is_file():
                node = Instance(location)
                if node.shop != name or node.home.parent != root or node.port != int(address):
                    raise RuntimeError("Not a temporary installation")
                node.verify(check_image=False)
                node.compose("down", "--volumes", "--timeout", "15")
                if not image and location == original:
                    docker("image", "rm", "denim-service:" + node.id)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--image")
    cli.add_argument("--subnet")
    cli.add_argument("--evidence", type=Path)
    config = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="denim-trial-", dir="/tmp") as tmp:
        trial(Path(tmp).resolve(), config.image, config.evidence, config.subnet)
