"""File storage: local disk for development, Supabase Storage for production."""
from __future__ import annotations

from pathlib import Path

from .config import get_settings

settings = get_settings()


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("invalid storage key")
        return path

    def save(self, key: str, data: bytes, content_type: str) -> str:
        path = self._safe(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def load(self, key: str) -> bytes:
        return self._safe(key).read_bytes()

    def delete(self, key: str) -> None:
        self._safe(key).unlink(missing_ok=True)


class SupabaseStorage:
    def __init__(self, url: str, key: str, bucket: str):
        from supabase import create_client

        self.client = create_client(url, key)
        self.bucket = bucket

    def save(self, key: str, data: bytes, content_type: str) -> str:
        self.client.storage.from_(self.bucket).upload(
            key, data, {"content-type": content_type, "upsert": "true"}
        )
        return key

    def load(self, key: str) -> bytes:
        return self.client.storage.from_(self.bucket).download(key)

    def delete(self, key: str) -> None:
        self.client.storage.from_(self.bucket).remove([key])


_storage = None


def get_storage():
    global _storage
    if _storage is None:
        if settings.storage_backend == "supabase":
            _storage = SupabaseStorage(settings.supabase_url, settings.supabase_service_key, settings.supabase_bucket)
        else:
            _storage = LocalStorage(settings.local_storage_dir)
    return _storage
