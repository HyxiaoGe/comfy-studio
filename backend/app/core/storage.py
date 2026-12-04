from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Protocol

import boto3
from botocore.client import Config as BotoConfig
from botocore.exceptions import ClientError

from app.core.config import get_settings


class StorageBackend(Protocol):
    @property
    def bucket_name(self) -> str: ...

    async def put_bytes(self, object_key: str, data: bytes, content_type: str) -> None: ...

    async def get_bytes(self, object_key: str) -> bytes: ...

    async def delete_object(self, object_key: str) -> None: ...


class LocalStorageBackend:
    def __init__(self, root_dir: str, bucket: str = "local-media") -> None:
        self._root = Path(root_dir).expanduser().resolve()
        self._bucket = bucket
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def bucket_name(self) -> str:
        return self._bucket

    def _resolve(self, object_key: str) -> Path:
        clean_key = object_key.lstrip("/").replace("..", "_")
        target = (self._root / clean_key).resolve()
        if not str(target).startswith(str(self._root)):
            raise ValueError("Invalid storage object key")
        return target

    async def put_bytes(self, object_key: str, data: bytes, content_type: str) -> None:
        del content_type
        target = self._resolve(object_key)

        def _write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        await asyncio.to_thread(_write)

    async def get_bytes(self, object_key: str) -> bytes:
        target = self._resolve(object_key)
        if not target.exists():
            raise FileNotFoundError(f"Object not found: {object_key}")
        return await asyncio.to_thread(target.read_bytes)

    async def delete_object(self, object_key: str) -> None:
        target = self._resolve(object_key)
        if target.exists():
            await asyncio.to_thread(target.unlink, missing_ok=True)


class S3StorageBackend:
    def __init__(
        self,
        endpoint_url: str,
        access_key: str,
        secret_key: str,
        bucket_name: str,
        region: str = "us-east-1",
    ) -> None:
        self._bucket = bucket_name
        self._bucket_ensured = False
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    @property
    def bucket_name(self) -> str:
        return self._bucket

    def _ensure_bucket_sync(self) -> None:
        if self._bucket_ensured:
            return
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self._bucket)
        self._bucket_ensured = True

    async def put_bytes(self, object_key: str, data: bytes, content_type: str) -> None:
        def _put() -> None:
            self._ensure_bucket_sync()
            self._client.put_object(
                Bucket=self._bucket,
                Key=object_key,
                Body=data,
                ContentType=content_type,
            )

        await asyncio.to_thread(_put)

    async def get_bytes(self, object_key: str) -> bytes:
        def _get() -> bytes:
            try:
                resp = self._client.get_object(Bucket=self._bucket, Key=object_key)
                return resp["Body"].read()
            except ClientError as exc:
                raise FileNotFoundError(f"S3 object not found: {object_key}") from exc

        return await asyncio.to_thread(_get)

    async def delete_object(self, object_key: str) -> None:
        def _del() -> None:
            self._client.delete_object(Bucket=self._bucket, Key=object_key)

        await asyncio.to_thread(_del)


_storage_instance: StorageBackend | None = None


def reset_storage_backend() -> None:
    global _storage_instance
    _storage_instance = None


def get_storage() -> StorageBackend:
    global _storage_instance
    if _storage_instance is None:
        s = get_settings()
        if s.storage_backend == "s3":
            _storage_instance = S3StorageBackend(
                endpoint_url=s.s3_endpoint_url,
                access_key=s.s3_access_key,
                secret_key=s.s3_secret_key,
                bucket_name=s.s3_bucket_name,
                region=s.s3_region,
            )
        else:
            _storage_instance = LocalStorageBackend(s.local_storage_dir, bucket=s.s3_bucket_name)
    return _storage_instance
