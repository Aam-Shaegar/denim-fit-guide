import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from cryptography.fernet import Fernet, InvalidToken

from fit.service.ports import Conflict, Unavailable


class PrivateDirectory:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        target = (self.root / key).resolve()
        if self.root not in target.parents:
            raise ValueError("outside storage")
        return target

    def put(self, key: str, content: bytes):
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as file:
            file.write(content)
        os.replace(file.name, target)

    def put_once(self, key: str, content: bytes):
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent) as temp:
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
            try:
                os.link(temp.name, target)
            except FileExistsError as e:
                if target.read_bytes() != content:
                    raise Conflict("immutable_object") from e

    def get(self, key: str) -> bytes:
        return self.path(key).read_bytes()

    def delete(self, key: str):
        self.path(key).unlink(missing_ok=True)


class S3:
    def __init__(self, bucket: str, endpoint: str | None = None, inbox_key: bytes | None = None):
        self.inbox = Fernet(inbox_key) if inbox_key is not None else None
        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            region_name=os.getenv("AWS_REGION", "us-east-1"),
            config=Config(
                connect_timeout=2,
                read_timeout=5,
                retries={"mode": "standard", "total_max_attempts": 3},
                s3={"addressing_style": "path"},
            ),
        )

    def _seal(self, key: str, content: bytes):
        if self.inbox is not None and "/incoming/" in key:
            return self.inbox.encrypt(key.encode() + b"\0" + content)
        return content

    def _open(self, key: str, data: bytes):
        if self.inbox is None or "/incoming/" not in key:
            return data
        try:
            name, marker, content = self.inbox.decrypt(data).partition(b"\0")
        except InvalidToken as exc:
            raise Unavailable("storage_integrity") from exc
        if not marker or name != key.encode():
            raise Unavailable("storage_integrity")
        return content

    def put(self, key: str, content: bytes):
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=self._seal(key, content))
        except (BotoCoreError, ClientError) as e:
            raise Unavailable("storage_put") from e

    def put_once(self, key: str, content: bytes):
        try:
            self.client.put_object(
                Bucket=self.bucket, Key=key, Body=self._seal(key, content), IfNoneMatch="*"
            )
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise Unavailable("storage_put") from error
            if self.get(key) != content:
                raise Conflict("immutable_object") from error
        except BotoCoreError as error:
            raise Unavailable("storage_put") from error

    def get(self, key: str) -> bytes:
        try:
            with self.client.get_object(Bucket=self.bucket, Key=key)["Body"] as stream:
                return self._open(key, stream.read())
        except (BotoCoreError, ClientError) as e:
            raise Unavailable("storage_get") from e

    def delete(self, key: str):
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except (BotoCoreError, ClientError) as e:
            raise Unavailable("storage_delete") from e
