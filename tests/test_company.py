import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.x509.oid import ExtendedKeyUsageOID
from psycopg.conninfo import conninfo_to_dict

from deploy.company import (
    Instance,
    SetupError,
    checksum,
    ingress,
    location,
    locked,
    networks,
    private,
    snapshot,
    validate,
)
from ops.node import generate
from ops.worker import healthy

ORIGIN = "https://fit.example.org"


def test_host_configuration(tmp_path):
    ast.parse(Path("deploy/company.py").read_text(), feature_version=(3, 11))
    for port in (1024, 65535):
        validate("acme-1", "first.admin", port, ORIGIN)
        validate("acme-1", "first.admin", port, "https://127.0.0.1:" + str(port))
    for origin in (
        "https://fit.example.org/",
        "http://fit.example.org",
        "https://127.0.0.1:8000",
        ORIGIN + ":443",
        ORIGIN + "\n",
        "https://a-.org",
        "https://test;anything.org",
    ):
        with pytest.raises(SetupError):
            validate("acme", "admin", 8443, origin)
    for shop, owner, port in (
        ("../", "user", 8443),
        ("line", "a b", 8443),
        ("line", "u", 0),
        ("line", "u", 65536),
        ("line", "u", True),
    ):
        with pytest.raises(SetupError):
            validate(shop, owner, port, ORIGIN)
    workspace = tmp_path / "code"
    (workspace / ".git").mkdir(parents=True)
    with pytest.raises(SetupError):
        location(workspace / "installation")
    with pytest.raises(SetupError):
        location(Path.cwd() / "local")
    with pytest.raises(SetupError):
        location(tmp_path / "shop,2")
    home = tmp_path / "private"
    home.mkdir(mode=0o700)
    assert location(home) == home.resolve()
    with locked(home), pytest.raises(SetupError), locked(home):
        pytest.fail("parallel operations")
    with locked(home):
        private(home)
    home.chmod(0o755)
    with pytest.raises(SetupError):
        private(home)
    config = ingress(ORIGIN, 8654, "dfg1")
    assert "proxy_ssl_verify on" in config and "proxy_set_header Host fit.example.org" in config
    assert "location /embed/" in config and "zone=dfg1_embed" in config
    assert "127.0.0.1:8654" in config and "limit_req_status 429" in config
    assert not ingress("https://127.0.0.1:8443", 8443, "dfg2")


def test_node_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("TF_ENV", "production")
    monkeypatch.setenv("TF_SHOPS_FILE", str(tmp_path / "shops"))
    generate(tmp_path, "test1", ORIGIN, "user")
    office = json.loads((tmp_path / "shops").read_text())["test1"]
    assert office["office_origin"] == ORIGIN
    inbox = (tmp_path / "inbox").read_bytes()
    Fernet(inbox)
    assert inbox != office["office_key"].encode()
    ca = x509.load_pem_x509_certificate((tmp_path / "ca").read_bytes())
    for name in ("database", "gateway", "edge"):
        cert = x509.load_pem_x509_certificate((tmp_path / (name + "-cert")).read_bytes())
        cert.verify_directly_issued_by(ca)
        usage = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        assert ExtendedKeyUsageOID.SERVER_AUTH in usage
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        assert x509.DNSName(name) in names
        assert (x509.DNSName("fit.example.org") in names) == (name == "edge")
        assert cert.not_valid_after_utc < ca.not_valid_after_utc
    assert not (tmp_path / "ca-key").exists()
    roles = [
        conninfo_to_dict((tmp_path / (s + "-dsn")).read_text()) for s in ("api", "worker", "setup")
    ]
    assert [r["user"] for r in roles] == ["dfg_api", "dfg_worker", "postgres"]
    assert len({r["password"] for r in roles}) == 3 and all(
        r["sslmode"] == "verify-full" for r in roles
    )
    identities = json.loads((tmp_path / "access").read_text())["identities"]
    assert len({i["credentials"][0]["accessKey"] for i in identities}) == 3
    assert identities[0]["actions"] == ["Write:denim-catalog"]
    assert all(not path.stat().st_mode & 0o222 for path in tmp_path.iterdir())
    with pytest.raises(FileExistsError):
        generate(tmp_path, "test1", ORIGIN, "user")


def test_company_recovery_verifies_archive(tmp_path):
    copy = tmp_path / "copy"
    copy.mkdir(mode=0o700)
    key = tmp_path / "shops"
    key.write_bytes(os.urandom(64))
    key.chmod(0o600)
    dump = copy / "database.pgdump"
    dump.write_bytes(os.urandom(1024))
    info = {
        "schema": 1,
        "identity": checksum(key),
        "size": 1024,
        "sha256": checksum(dump),
        "shop": "company",
        "admin": "a",
        "port": 8874,
        "office": ORIGIN,
    }
    (copy / "snapshot.json").write_text(json.dumps(info))
    assert snapshot(copy, key) == (info, dump)
    invalid = tmp_path / "mistake"
    invalid.write_bytes(os.urandom(64))
    invalid.chmod(0o600)
    with pytest.raises(SetupError):
        snapshot(copy, invalid)
    dump.write_bytes(os.urandom(1024))
    with pytest.raises(SetupError):
        snapshot(copy, key)
    with patch("deploy.company.docker") as run:
        instance = Instance(
            tmp_path,
            info | {"id": "dfg" + "b" * 16, "state": "restoring", "digest": "sha256:" + "a" * 64},
        )
        with pytest.raises(SetupError):
            instance.resume()
        run.assert_not_called()


def test_worker_heartbeat(tmp_path):
    path = tmp_path / "live"
    assert not healthy(path)
    path.touch()
    assert healthy(path)
    for when in (time.time() - 95, time.time() + 900):
        os.utime(path, (when, when))
        assert not healthy(path)


def test_snapshot_skips_browser_state(tmp_path):
    info = {
        "schema": 1,
        "id": "dfg" + "b" * 16,
        "state": "configured",
        "digest": "sha256:" + "a" * 64,
        "identity": "a" * 64,
        "shop": "firm",
        "admin": "director",
        "port": 8044,
        "office": ORIGIN,
    }
    node = Instance(tmp_path, info)
    with (
        patch.object(node, "running"),
        patch.object(node, "compose") as command,
        patch.object(node, "consistent_view") as view,
    ):
        view.return_value.__enter__.return_value = "00000002-00000001-1"
        command.side_effect = lambda *args, stdout: stdout.write(b"archive")
        node.backup(tmp_path / "snapshot")
    args = command.call_args.args
    assert "--snapshot=00000002-00000001-1" in args
    for table in ("access_session", "embed_context", "replay"):
        assert "--exclude-table-data=public." + table in args


def test_custom_networks_are_private_split_and_bound_to_instance(tmp_path):
    assert networks(None) is None
    for invalid in (
        "8.8.8.0/26",
        "::/26",
        "127.0.0.0/26",
        "172.20.1.1/26",
        "172.20.1.0/24",
        "169.254.10.0/26",
        "not-an-address",
        "",
    ):
        with pytest.raises(SetupError):
            networks(invalid)
    for network in ("10.0.0.0/26", "172.16.0.0/26", "192.168.9.0/26"):
        data = json.loads(networks(network))
        assert set(data) == {"networks"}
        for name, offset in (("core", 0), ("files", 16), ("front", 32)):
            block = network[:-4] + str(offset) + "/28"
            assert data["networks"][name] == {"ipam": {"config": [{"subnet": block}]}}

    metadata = {
        "schema": 1,
        "id": "dfg" + "e" * 16,
        "digest": "sha256:" + "f" * 64,
        "shop": "firm",
        "admin": "director",
        "port": 8044,
        "office": ORIGIN,
    }
    assert Instance(tmp_path, metadata).command("ps").count("-f") == 1
    node = Instance(tmp_path, metadata | {"subnet": "172.16.2.0/26"})

    def fake(directory, *args):
        (directory / "shops").write_text("test")

    with patch.object(node, "generate", side_effect=fake):
        node.init(None)
    node = Instance(tmp_path)
    node.verify(check_image=False)
    assert node.command("ps")[-3:] == ["-f", str(tmp_path / "networks.json"), "ps"]
    (tmp_path / "networks.json").write_text("{}")
    with pytest.raises(SetupError):
        node.verify(check_image=False)


def test_health_command_without_site_packages():
    probe = subprocess.run(
        [sys.executable, "-E", "-S", "-m", "ops.worker", "health"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        timeout=6,
    )
    assert probe.returncode in (0, 1)
    assert not probe.stderr and not probe.stdout
