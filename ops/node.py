import json
import os
import secrets
import sys
import time
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from psycopg import connect, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from fit.factory import merchants, storage
from fit.service.ports import Unavailable
from fit.settings import database_url, shop_name
from fit.transport.office import Invitation
from fit.transport.people import Domain
from ops.migrate import migrate
from ops.office import write_invite
from ops.privileges import grant


def emit(place: Path, name: str, data: str | bytes):
    destination = place / name
    with destination.open("xb") as file:
        file.write(data.encode() if isinstance(data, str) else data)
        file.flush()
        os.fsync(file.fileno())
        os.fchmod(file.fileno(), 0o444)


def certificates(place: Path, origin: str):
    now = datetime.now(UTC)
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Private " + uuid4().hex)])
    authority = ec.generate_private_key(ec.SECP256R1())
    pem = serialization.Encoding.PEM

    def sign(name, key, ca, days, names=None):
        base = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=days))
            .add_extension(
                x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True
            )
            .add_extension(
                x509.KeyUsage(True, False, False, False, False, ca, ca, False, False), critical=True
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(authority.public_key()),
                critical=False,
            )
        )
        if names:
            base = base.add_extension(x509.SubjectAlternativeName(names), critical=False)
            base = base.add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
            )
        return base.sign(authority, hashes.SHA256()).public_bytes(pem)

    emit(place, "ca", sign(issuer, authority, True, 400))
    for label in ("database", "gateway", "edge"):
        identity = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
        names = [x509.DNSName(label)]
        if label == "edge":
            names.append(x509.IPAddress(ip_address("127.0.0.1")))
            host = urlsplit(origin).hostname
            if host and host != "127.0.0.1":
                names.append(x509.DNSName(host))
        key = ec.generate_private_key(ec.SECP256R1())
        emit(place, label + "-cert", sign(identity, key, False, 365, names))
        emit(
            place,
            label + "-key",
            key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
        )


def generate(place: Path, shop: str, origin: str, owner: str):
    shop_name(shop)
    Domain(origin=origin, active=True)
    Invitation(owner=owner, role="admin")
    certificates(place, origin)
    if not (place / "shops").exists():
        account = {
            "integration_key": secrets.token_hex(32),
            "event_key": secrets.token_hex(32),
            "office_origin": origin,
            "office_key": Fernet.generate_key().decode(),
        }
        emit(place, "shops", json.dumps({shop: account}))
    os.environ["TF_SHOPS_FILE"] = str(place / "shops")
    accounts = merchants()
    if set(accounts) != {shop} or accounts[shop].office_origin != origin:
        raise ValueError("shop identity")
    emit(place, "inbox", Fernet.generate_key())
    identities = []
    for scope, actions in (
        ("api", ["Write"]),
        ("worker", ["Read", "Write"]),
        ("setup", ["Admin", "List", "Read", "Write"]),
    ):
        password = secrets.token_hex(32)
        name = "postgres" if scope == "setup" else "dfg_" + scope
        if scope == "setup":
            emit(place, "pg-pass", password)
        dsn = make_conninfo(
            host="database",
            dbname="denim",
            user=name,
            password=password,
            sslmode="verify-full",
            sslrootcert="/run/secrets/ca",
            connect_timeout=5,
        )
        emit(place, scope + "-dsn", dsn)
        access, secret = secrets.token_hex(10), secrets.token_hex(32)
        emit(
            place,
            scope + "-storage",
            f"[default]\naws_access_key_id = {access}\naws_secret_access_key = {secret}\n",
        )
        identities.append(
            {
                "name": scope,
                "credentials": [{"accessKey": access, "secretKey": secret}],
                "actions": [action + ":denim-catalog" for action in actions],
            }
        )
    emit(place, "access", json.dumps({"identities": identities}))


def bucket():
    store = storage()
    until = time.monotonic() + 80
    while True:
        try:
            try:
                store.client.head_bucket(Bucket=store.bucket)
            except ClientError as error:
                if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                    raise
                store.client.create_bucket(Bucket=store.bucket)
            key = "readiness/incoming/" + uuid4().hex
            store.put(key, b"ready")
            try:
                if store.get(key) != b"ready":
                    raise ValueError("storage verification")
            finally:
                store.delete(key)
            return
        except BotoCoreError, ClientError, Unavailable:
            if time.monotonic() >= until:
                raise
            time.sleep(2)


def provision(dsn: str, shop: str, creating: bool):
    migrate(dsn)
    configs = []
    with connect(dsn, row_factory=dict_row) as db:
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        db.execute("REVOKE TEMPORARY ON DATABASE denim FROM PUBLIC")
        for scope in ("api", "worker"):
            cfg = conninfo_to_dict(Path("/run/secrets", scope + "-dsn").read_text())
            role = "dfg_" + scope
            if cfg["user"] != role:
                raise ValueError("role")
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                db.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(cfg["password"])
                    )
                )
            db.execute(
                sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(
                    sql.Identifier(role)
                )
            )
            grant(db, role, scope)
            configs.append(cfg)
        current = db.execute("SELECT shop FROM shop").fetchall()
        if current != [{"shop": shop}] and (not creating or current):
            raise ValueError("database identity")
    for cfg in configs:
        with connect(make_conninfo(**cfg)) as live:
            live.execute(
                "SELECT 1 FROM migration"
                if cfg["user"] == "dfg_api"
                else "SELECT 1 FROM job LIMIT 0"
            )
    return not current


def manage(action: str, shop: str, owner: str):
    dsn = database_url()
    shops = merchants()
    if set(shops) != {shop}:
        raise ValueError("shop")
    if action in ("create", "resume"):
        bucket()
        if not provision(dsn, shop, action == "create"):
            return
        action = "init"
    elif action != "reset":
        raise ValueError("expected setup or reset")
    out = Path("/result", "invite-" + uuid4().hex[:12] + ".txt")
    until = write_invite(dsn, shops, action, shop, owner, out)
    print("Одноразовое приглашение", out.name, "действует до", until.isoformat())


def main():
    match sys.argv[1:]:
        case ["generate", shop, origin, admin]:
            generate(Path("/output"), shop, origin, admin)
        case ["certificates", origin]:
            certificates(Path("/output"), origin)
        case [action, shop, admin]:
            manage(action, shop, admin)
        case _:
            raise ValueError("node action")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(
            "Подготовка не завершена.",
            type(error).__name__,
            getattr(error, "sqlstate", "") or "",
            file=sys.stderr,
        )
        sys.exit(1)
