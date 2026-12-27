import argparse
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import select
import shutil
import socket
import ssl
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

SOURCE = Path(__file__).resolve().parent
STACK = ("company.yaml", "front.conf", "storage.conf")
DATA = ("database", "gateway", "storage")
SERVICES = ("edge", "api", "worker")
MATERIAL = (
    "pg-pass",
    "access",
    "api-dsn",
    "worker-dsn",
    "setup-dsn",
    "api-storage",
    "worker-storage",
    "setup-storage",
    "shops",
    "inbox",
)
TLS = (
    "ca",
    "edge-key",
    "edge-cert",
    "gateway-key",
    "gateway-cert",
    "database-key",
    "database-cert",
)


class SetupError(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise SetupError(reason)


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data):
    temporary = path.with_name(path.name + "-" + secrets.token_hex(5))
    with temporary.open("x", encoding="utf-8") as file:
        os.fchmod(file.fileno(), 0o600)
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def location(path):
    resolved = path.expanduser().resolve()
    require(
        not path.is_symlink()
        and resolved != Path("/")
        and not resolved.is_relative_to(SOURCE.parent)
        and not any((parent / ".git").exists() for parent in (resolved, *resolved.parents))
        and all(c.isprintable() and c not in ",:$" for c in str(resolved)),
        "Нужен отдельный каталог за пределами исходников и Git без запятых, двоеточий и знака доллара.",
    )
    return resolved


def private(path):
    require(
        path.is_dir()
        and not path.is_symlink()
        and path.stat().st_uid == os.getuid()
        and path.stat().st_mode & 0o077 == 0,
        "Нужен ваш закрытый каталог с правами 700.",
    )


def regular(file):
    require(
        file.is_file()
        and not file.is_symlink()
        and file.stat().st_uid == os.getuid()
        and file.stat().st_nlink == 1,
        "Проверьте владельца и файлы установки.",
    )


def validate(shop, admin, port, origin):
    require(
        re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", shop) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", admin),
        "Проверьте идентификаторы компании и администратора.",
    )
    require(type(port) is int and 1024 <= port <= 65535, "Порт должен быть от 1024 до 65535.")
    if origin == f"https://127.0.0.1:{port}":
        return
    require(
        len(origin) <= 250
        and re.fullmatch(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", origin),
        "Нужен адрес вида https://fit.company.com без пути или порта.",
    )


def networks(subnet: str | None):
    if subnet is None:
        return None
    message = "Укажите адрес свободной частной IPv4-сети с префиксом /26."
    try:
        block = ipaddress.IPv4Network(subnet)
    except ValueError as exc:
        raise SetupError(message) from exc
    ranges = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    require(
        str(block) == subnet
        and block.prefixlen == 26
        and any(block.subnet_of(ipaddress.IPv4Network(cidr)) for cidr in ranges),
        message,
    )
    parts = block.subnets(new_prefix=28)
    plan = {
        name: {"ipam": {"config": [{"subnet": str(next(parts))}]}}
        for name in ("core", "files", "front")
    }
    return json.dumps({"networks": plan}, indent=2) + "\n"


def available(port):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError as exc:
            raise SetupError(
                "Локальный порт занят. При переносе сначала остановите исходную установку."
            ) from exc


def environment_for(extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "DFG_"))}
    env.update(extra or {})
    return env


def docker(*args, environment=None, capture=False, **kwargs):
    env = environment_for(environment)
    result = subprocess.run(
        ["docker", *args], env=env, check=True, capture_output=capture, **kwargs
    )
    if capture:
        return result.stdout.decode().strip()


def operator():
    return f"{os.getuid()}:{os.getgid()}"


def build(project, image):
    if image:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9:_.@/-]+", image), "Укажите локальный образ.")
    else:
        image = "denim-service:" + project
        docker("build", "--target", "api", "--tag", image, str(SOURCE.parent))
    digest = docker("image", "inspect", "--format", "{{.Id}}", image, capture=True)
    require(re.fullmatch(r"sha256:[0-9a-f]{64}", digest), "Не удалось проверить образ.")
    immutable = "denim-local:" + digest[7:]
    docker("image", "tag", digest, immutable)
    return digest


def ingress(origin, port, project):
    hostname = urlsplit(origin).hostname
    if hostname == "127.0.0.1":
        return ""
    return f"""limit_req_zone $binary_remote_addr zone={project}_login:1m rate=6r/m;
limit_req_zone $binary_remote_addr zone={project}_embed:4m rate=30r/s;
server {{
    listen 443 ssl;
    server_name {hostname};
    ssl_certificate /etc/denim/{project}/fullchain.pem;
    ssl_certificate_key /etc/denim/{project}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    client_max_body_size 5000000;
    access_log off;
    server_tokens off;
    if ($host != {hostname}) {{ return 421; }}
    proxy_ssl_server_name on;
    proxy_ssl_name edge;
    proxy_ssl_trusted_certificate /etc/denim/{project}/ca.pem;
    proxy_ssl_verify on;
    proxy_set_header Host {hostname};
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_http_version 1.1;
    proxy_read_timeout 100s;
    add_header Strict-Transport-Security "max-age=86400" always;
    location ~ ^/office/(login|activate|enroll)$ {{
        limit_req zone={project}_login burst=6 nodelay;
        limit_req_status 429;
        proxy_pass https://127.0.0.1:{port};
    }}
    location /embed/ {{
        limit_req zone={project}_embed burst=80 nodelay;
        limit_req_status 429;
        proxy_pass https://127.0.0.1:{port};
    }}
    location / {{
        proxy_pass https://127.0.0.1:{port};
    }}
}}
"""


@contextmanager
def locked(home):
    private(home)
    with (home / "manage.lock").open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SetupError("Установка уже обслуживается другим процессом.") from exc
        yield


class Instance:
    def __init__(self, home, metadata=None):
        self.home = home
        self.config = home / "instance.json"
        self.overlay = home / "networks.json"
        if metadata is None:
            regular(self.config)
            metadata = json.loads(self.config.read_text())
        self.plan = networks(metadata.get("subnet"))
        self.info = metadata
        self.id = metadata["id"]
        self.shop = metadata["shop"]
        self.admin = metadata["admin"]
        self.origin = metadata["office"]
        self.port = metadata["port"]
        self.directory = home / "secrets"
        self.digest = metadata["digest"]
        validate(self.shop, self.admin, self.port, self.origin)
        require(
            re.fullmatch(r"dfg[0-9a-f]{16}", self.id)
            and re.fullmatch(r"sha256:[0-9a-f]{64}", self.digest)
            and metadata["schema"] == 1,
            "Некорректная конфигурация.",
        )
        self.image = "denim-local:" + self.digest[7:]
        self.env = {
            "DFG_PRIVATE": str(home),
            "DFG_SHOP": self.shop,
            "DFG_SERVICE": self.image,
            "DFG_PORT": str(self.port),
            "DFG_OPERATOR": operator(),
        }

    def state(self, value):
        self.info["state"] = value
        write(self.config, json.dumps(self.info, indent=2) + "\n")

    def command(self, *args):
        return [
            "compose",
            "--env-file",
            "/dev/null",
            "-p",
            self.id,
            "-f",
            str(self.home / "company.yaml"),
            *(["-f", str(self.overlay)] if self.plan else []),
            *args,
        ]

    def compose(self, *args, **kwargs):
        return docker(*self.command(*args), environment=self.env, **kwargs)

    def verify(self, check_image=True):
        for name in STACK:
            file = self.home / name
            regular(file)
            require(
                checksum(file) == self.info["config"][name],
                "Файлы развёртывания изменены. Восстановите оригиналы из той же версии.",
            )
        if self.plan:
            regular(self.overlay)
            require(self.overlay.read_text() == self.plan, "Схема сетей установки изменена.")
        if not check_image:
            return
        private(self.directory)
        private(self.home / "result")
        for name in MATERIAL + TLS:
            file = self.directory / name
            regular(file)
            require(
                file.stat().st_mode & 0o222 == 0 and file.stat().st_size > 0,
                "Нужны доступные только для чтения служебные файлы.",
            )
        require(
            docker("image", "inspect", "--format", "{{.Id}}", self.image, capture=True)
            == self.digest,
            "Верните исходный образ установки.",
        )
        require(
            checksum(self.directory / "shops") == self.info["identity"],
            "Ключи компании не соответствуют установке.",
        )

    def generate(self, directory, *args):
        docker(
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            operator(),
            "--mount",
            f"type=bind,src={directory},dst=/output",
            self.image,
            "python",
            "-m",
            "ops.node",
            *args,
        )

    def init(self, key):
        self.directory.mkdir(mode=0o700)
        (self.home / "result").mkdir(mode=0o700)
        for name in STACK:
            shutil.copyfile(SOURCE / name, self.home / name)
        if self.plan:
            write(self.overlay, self.plan)
        self.info["config"] = {name: checksum(self.home / name) for name in STACK}
        if key:
            destination = self.directory / "shops"
            shutil.copyfile(key, destination)
            destination.chmod(0o444)
        self.generate(self.directory, "generate", self.shop, self.origin, self.admin)
        self.info["identity"] = checksum(self.directory / "shops")
        example = ingress(self.origin, self.port, self.id)
        if example:
            write(self.home / "ingress.conf", example)
        self.state("restoring" if key else "creating")

    def start(self, *services):
        self.compose("up", "--wait", "--wait-timeout", "120", *services)

    def provision(self, action):
        self.compose("run", "--rm", "-T", "--no-deps", "provision", action, self.shop, self.admin)

    def ready(self, seconds=12):
        ctx = ssl.create_default_context(cafile=str(self.directory / "ca"))
        end = time.monotonic() + seconds
        while True:
            client = http.client.HTTPSConnection("127.0.0.1", self.port, context=ctx, timeout=4)
            try:
                client.connect()
                expires = ssl.cert_time_to_seconds(client.sock.getpeercert()["notAfter"])
                if expires - time.time() < 30 * 86400:
                    print(
                        "Внутренние сертификаты истекают менее чем через 30 дней. Запланируйте renew.",
                        file=sys.stderr,
                    )
                for path in ("/ready", "/office/", "/public/embed.js"):
                    client.request("GET", path, headers={"Host": urlsplit(self.origin).netloc})
                    response = client.getresponse()
                    if response.status != 200 or not response.read():
                        raise SetupError("Проверьте доступность " + path)
                return
            except (OSError, http.client.HTTPException, SetupError) as error:
                if time.monotonic() >= end:
                    raise SetupError("Не прошла проверка HTTPS, кабинета или виджета.") from error
                time.sleep(0.5)
            finally:
                client.close()

    def running(self):
        names = set(
            self.compose("ps", "--services", "--status", "running", capture=True).splitlines()
        )
        require(
            names == set(DATA + SERVICES), "Нужны все шесть работающих сервисов. Используйте up."
        )
        for service in ("database", "worker", "api"):
            cid = self.compose("ps", "--quiet", service, capture=True)
            require(
                cid
                and docker("inspect", "--format", "{{.State.Health.Status}}", cid, capture=True)
                == "healthy",
                "Проверьте состояние сервиса " + service,
            )
        self.ready(1)

    def resume(self):
        require(
            self.info["state"] in {"creating", "configured"},
            "Незавершённое восстановление. Не запускайте пустую базу.",
        )
        self.start("database", "gateway")
        self.provision("create" if self.info["state"] == "creating" else "resume")
        self.state("configured")
        self.start(*SERVICES)
        self.ready()
        print("Кабинет", self.origin + "/office/")
        print("Закрытая папка приглашений", self.home / "result")
        if (self.home / "ingress.conf").exists():
            print("Пример внешнего HTTPS", self.home / "ingress.conf")
        else:
            print("Локальная проверка с корневым сертификатом", self.directory / "ca")

    def sql(self, statement):
        return self.compose(
            "exec",
            "-T",
            "-u",
            "postgres",
            "database",
            "psql",
            "-X",
            "-v",
            "ON_ERROR_STOP=1",
            "-At",
            "-d",
            "denim",
            "-c",
            statement,
            capture=True,
        )

    @contextmanager
    def consistent_view(self):
        command = self.command(
            "exec",
            "-T",
            "-u",
            "postgres",
            "database",
            "psql",
            "-XqAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-d",
            "denim",
        )
        with subprocess.Popen(
            ["docker", *command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=environment_for(self.env),
            text=True,
        ) as db:
            try:
                db.stdin.write("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n")
                db.stdin.write(
                    "SELECT CASE WHEN EXISTS (SELECT 1 FROM job WHERE state IN ('pending','running')) THEN 'busy' ELSE pg_export_snapshot() END;\n"
                )
                db.stdin.flush()
                require(select.select([db.stdout], [], [], 20)[0], "База не ответила за 20 секунд.")
                view = db.stdout.readline().strip()
                require(view != "busy", "Дождитесь завершения импорта.")
                require(
                    re.fullmatch(r"[a-fA-F0-9]+-[a-fA-F0-9]+-[0-9]+", view),
                    "Не удалось получить снимок базы.",
                )
                yield view
            finally:
                db.stdin.close()
                try:
                    db.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    db.kill()
                    db.wait()
            require(db.returncode == 0, "Транзакция снимка прервана.")

    def backup(self, directory):
        self.running()
        dump = directory / "database.pgdump"
        with self.consistent_view() as view:
            directory.mkdir(mode=0o700, parents=True, exist_ok=False)
            private(directory)
            with dump.open("xb") as file:
                os.fchmod(file.fileno(), 0o600)
                self.compose(
                    "exec",
                    "-T",
                    "-u",
                    "postgres",
                    "database",
                    "pg_dump",
                    "-Fc",
                    "--snapshot=" + view,
                    "--lock-wait-timeout=15s",
                    "--no-acl",
                    "--no-owner",
                    "--exclude-table-data=public.access_session",
                    "--exclude-table-data=public.embed_context",
                    "--exclude-table-data=public.replay",
                    "-d",
                    "denim",
                    stdout=file,
                )
                file.flush()
                os.fsync(file.fileno())
        manifest = {
            k: self.info[k]
            for k in ("schema", "shop", "admin", "port", "office", "identity", "digest")
        }
        manifest.update(
            created=datetime.now(UTC).isoformat(), sha256=checksum(dump), size=dump.stat().st_size
        )
        write(directory / "snapshot.json", json.dumps(manifest, indent=2) + "\n")
        print("Копия базы готова. Сохраните файл secrets/shops отдельно в защищённом хранилище.")

    def restore(self, dump):
        require(self.info["state"] == "restoring", "Требуется новая установка.")
        self.start("database", "gateway")
        require(
            self.sql("SELECT count(*) FROM pg_tables WHERE schemaname='public'") == "0",
            "База должна быть пустой.",
        )
        with dump.open("rb") as file:
            self.compose(
                "exec",
                "-T",
                "-u",
                "postgres",
                "database",
                "pg_restore",
                "--single-transaction",
                "--exit-on-error",
                "--no-owner",
                "--no-acl",
                "-d",
                "denim",
                stdin=file,
            )
        require(self.sql("SELECT shop FROM shop") == self.shop, "В копии другая компания.")
        self.sql(
            "BEGIN; DELETE FROM access_session; DELETE FROM replay; UPDATE office_account SET expires_at=now() WHERE invitation_hash IS NOT NULL; COMMIT"
        )
        self.state("configured")

    def renew(self):
        require(self.info["state"] == "configured", "Сначала завершите установку.")
        alternative = self.home / ("tls-" + secrets.token_hex(6))
        alternative.mkdir(mode=0o700)
        for name in MATERIAL:
            shutil.copyfile(self.directory / name, alternative / name)
            (alternative / name).chmod(0o444)
        self.generate(alternative, "certificates", self.origin)
        self.compose("down", "--timeout", "60")
        old = self.home / ("previous-" + secrets.token_hex(6))
        self.directory.rename(old)
        try:
            alternative.rename(self.directory)
            self.resume()
        except BaseException:
            self.compose("down", "--timeout", "60")
            if self.directory.exists():
                self.directory.rename(alternative)
            old.rename(self.directory)
            self.resume()
            raise
        for name in MATERIAL + TLS:
            (old / name).unlink()
        old.rmdir()
        print("Замените доверенный сертификат на внешнем прокси и проверьте HTTPS.")


def snapshot(directory, key):
    private(directory)
    meta = directory / "snapshot.json"
    dump = directory / "database.pgdump"
    for file in (meta, dump, key):
        regular(file)
    require(
        key.stat().st_mode & 0o077 == 0 or key.parent.stat().st_mode & 0o077 == 0,
        "Закройте доступ к файлу ключей.",
    )
    data = json.loads(meta.read_text())
    require(
        data["schema"] == 1
        and data["identity"] == checksum(key)
        and data["size"] == dump.stat().st_size > 0
        and data["sha256"] == checksum(dump),
        "Копия неполная или ключи принадлежат другой компании.",
    )
    validate(data["shop"], data["admin"], data["port"], data["office"])
    return data, dump


def install(args, home):
    key = dump = None
    if args.action == "create":
        info = {
            "shop": args.shop,
            "admin": args.admin,
            "port": args.port,
            "office": args.office or f"https://127.0.0.1:{args.port}",
        }
    else:
        key = args.keys.expanduser()
        original, dump = snapshot(location(args.source), key)
        info = {k: original[k] for k in ("shop", "admin", "port", "office")}
    validate(info["shop"], info["admin"], info["port"], info["office"])
    require(not home.exists(), "Нужен новый каталог установки.")
    networks(args.subnet)
    info["subnet"] = args.subnet
    available(info["port"])
    project = "dfg" + secrets.token_hex(8)
    info.update(id=project, schema=1, digest=build(project, args.image))
    home.mkdir(mode=0o700, parents=True)
    with locked(home):
        node = Instance(home, info)
        node.init(key)
        node.verify()
        if dump:
            node.restore(dump)
        node.resume()


def parse(argv=None):
    cli = argparse.ArgumentParser(
        description="Собственная установка Denim Fit Guide на одном сервере"
    )
    commands = cli.add_subparsers(dest="action", required=True)
    for action, help_text in (
        ("create", "Установить пустой кабинет компании"),
        ("status", "Проверить контейнеры, кабинет и виджет"),
        ("up", "Запустить без потери данных"),
        ("down", "Остановить, сохранив тома"),
        ("backup", "Сохранить базу в новой закрытой папке"),
        ("restore", "Восстановить в новой установке с отдельными томами"),
        ("reset", "Отозвать доступ первого администратора и выдать новое приглашение"),
        ("renew", "Обновить внутренние сертификаты с перезапуском"),
    ):
        cmd = commands.add_parser(action, help=help_text)
        cmd.add_argument(
            "--home", type=Path, required=True, help="Закрытая папка установки вне проекта"
        )
        if action in ("create", "restore"):
            cmd.add_argument(
                "--subnet", help="Свободная частная сеть IPv4 /26 для трёх сетей Compose"
            )
            cmd.add_argument("--image", help="Проверенный локальный образ API вместо сборки")
        if action == "create":
            cmd.add_argument("--shop", required=True)
            cmd.add_argument("--admin", required=True)
            cmd.add_argument("--port", default=8443, type=int)
            cmd.add_argument("--office", help="Внешний HTTPS-адрес за обратным прокси")
        if action == "backup":
            cmd.add_argument("--target", type=Path, required=True)
        if action == "restore":
            cmd.add_argument("--source", type=Path, required=True)
            cmd.add_argument("--keys", type=Path, required=True)
    return cli.parse_args(argv)


def main(args):
    os.umask(0o077)
    home = location(args.home)
    if args.action in ("create", "restore"):
        install(args, home)
        return
    with locked(home):
        node = Instance(home)
        node.verify(args.action != "down")
        if args.action == "up":
            node.resume()
        if args.action == "down":
            node.compose("down", "--timeout", "60")
        if args.action == "status":
            node.compose("ps")
            node.running()
            print("Локальная проверка прошла.", node.origin + "/office/")
        if args.action == "reset":
            node.running()
            node.provision("reset")
            print("Приглашение находится в", home / "result")
        if args.action == "backup":
            target = location(args.target)
            require(
                not target.is_relative_to(home), "Каталог копии должен находиться вне установки."
            )
            node.backup(target)
        if args.action == "renew":
            node.renew()


if __name__ == "__main__":
    try:
        main(parse())
    except SetupError as error:
        sys.exit(str(error))
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(
            f"Операция прервана ({type(error).__name__}). Проверьте конфигурацию, права и состояние Docker."
        )
