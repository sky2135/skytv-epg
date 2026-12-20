"""Keep each server's last good provider VOD inventory private, as a fallback.

When one provider refuses a login or is briefly down, the VOD build can reuse
that server's last successfully downloaded inventory (for a bounded time)
instead of refusing to publish every server. The raw inventory may contain
private URLs, so it only ever leaves the build job as authenticated
ciphertext in the Actions cache, sealed with the same service-account-derived
key as the other private caches.

Directory layout (inside the runner's temporary directory only):
``<server>_vod_bundle.json`` — the inventory exactly as the build saved it;
``<server>.fallback.json`` — capture time, size, SHA-256 and account binding.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import time
import zlib
from pathlib import Path
from typing import Any, Mapping

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

if __package__:
    from .private_matcher_cache import encryption_key as matching_encryption_key
else:
    from private_matcher_cache import encryption_key as matching_encryption_key

SCHEMA_VERSION = 1
MAGIC = b"SKYTV-VOD-FALLBACK-1\n"
SERVER_RE = re.compile(r"server_[1-9][0-9]?\Z")
MAX_BUNDLE_BYTES = 192 * 1024 * 1024
MAX_SERVERS = 12
MAX_TOTAL_BYTES = 3 * MAX_BUNDLE_BYTES
MAX_SEALED_BYTES = 320 * 1024 * 1024
MAX_METADATA_BYTES = 4096
DEFAULT_MAX_AGE_SECONDS = 72 * 3600
_HEX = re.compile(r"[0-9a-f]{64}\Z")


class FallbackError(ValueError):
    pass


def account_binding(server_id: str, base_url: str, username: str) -> str:
    """Ties a saved inventory to the provider account, never to its password.

    A changed password for the same account keeps the fallback usable; a
    different provider or account does not inherit another one's catalogue.
    """
    value = json.dumps([server_id, base_url.strip().rstrip("/").casefold(), username.strip()])
    return hashlib.sha256(value.encode()).hexdigest()


def _bundle_name(server_id: str) -> str:
    return f"{server_id}_vod_bundle.json"


def _meta_name(server_id: str) -> str:
    return f"{server_id}.fallback.json"


def _check_server(server_id: str) -> str:
    if not isinstance(server_id, str) or not SERVER_RE.fullmatch(server_id):
        raise FallbackError("Invalid fallback server.")
    return server_id


def _write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_bytes(content)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_regular(path: Path, maximum: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise FallbackError("Fallback file is not a regular file.")
    if path.stat().st_size > maximum:
        raise FallbackError("Fallback file is too large.")
    return path.read_bytes()


def _metadata(raw: bytes, server_id: str) -> dict[str, Any]:
    value = json.loads(raw)
    if (not isinstance(value, Mapping) or value.get("schemaVersion") != SCHEMA_VERSION
            or value.get("serverId") != server_id
            or type(value.get("capturedAt")) not in (int, float) or value["capturedAt"] < 0
            or type(value.get("bytes")) is not int or not 0 < value["bytes"] <= MAX_BUNDLE_BYTES
            or not isinstance(value.get("sha256"), str) or not _HEX.fullmatch(value["sha256"])
            or not isinstance(value.get("account"), str) or not _HEX.fullmatch(value["account"])):
        raise FallbackError("Fallback metadata is invalid.")
    return dict(value)


def save_bundle(directory: Path, server_id: str, raw: bytes, account: str, *, now: float | None = None) -> None:
    """Record a freshly downloaded, already validated inventory."""
    _check_server(server_id)
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BUNDLE_BYTES or not _HEX.fullmatch(account):
        raise FallbackError("Fallback bundle is invalid.")
    meta = {"schemaVersion": SCHEMA_VERSION, "serverId": server_id,
            "capturedAt": time.time() if now is None else now, "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(), "account": account}
    _write_atomic(directory / _bundle_name(server_id), raw)
    _write_atomic(directory / _meta_name(server_id), json.dumps(meta, sort_keys=True).encode())


def load_bundle(directory: Path, server_id: str, account: str, *, now: float | None = None,
                max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS) -> tuple[bytes, float] | None:
    """The saved inventory and its age in seconds, or None when unusable."""
    _check_server(server_id)
    try:
        meta = _metadata(_read_regular(directory / _meta_name(server_id), MAX_METADATA_BYTES), server_id)
        if not hmac.compare_digest(meta["account"], account):
            return None
        age = (time.time() if now is None else now) - meta["capturedAt"]
        if not 0 <= age <= max_age_seconds:
            return None
        raw = _read_regular(directory / _bundle_name(server_id), MAX_BUNDLE_BYTES)
        if len(raw) != meta["bytes"] or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), meta["sha256"]):
            return None
        return raw, age
    except (OSError, ValueError, TypeError):
        return None


def encryption_key() -> bytes | None:
    key = matching_encryption_key()
    return None if key is None else hmac.new(key, MAGIC, hashlib.sha256).digest()


def _collect(directory: Path) -> dict[str, tuple[dict[str, Any], bytes]]:
    found: dict[str, tuple[dict[str, Any], bytes]] = {}
    for meta_path in sorted(directory.glob("server_*.fallback.json")):
        server_id = meta_path.name[: -len(".fallback.json")]
        _check_server(server_id)
        meta = _metadata(_read_regular(meta_path, MAX_METADATA_BYTES), server_id)
        raw = _read_regular(directory / _bundle_name(server_id), MAX_BUNDLE_BYTES)
        if len(raw) != meta["bytes"] or hashlib.sha256(raw).hexdigest() != meta["sha256"]:
            raise FallbackError("Fallback bundle does not match its metadata.")
        found[server_id] = (meta, raw)
    if not found or len(found) > MAX_SERVERS or sum(len(raw) for _meta, raw in found.values()) > MAX_TOTAL_BYTES:
        raise FallbackError("Nothing valid to seal.")
    return found


def seal(directory: Path, destination: Path) -> bool:
    """Persist only authenticated ciphertext for the shared Actions cache."""
    try:
        key = encryption_key()
        if key is None or not directory.is_dir():
            return False
        found = _collect(directory)
        header = json.dumps([meta for meta, _raw in found.values()], sort_keys=True).encode()
        compressor = zlib.compressobj(6)
        parts = [compressor.compress(len(header).to_bytes(4, "big") + header)]
        for _meta, raw in found.values():
            parts.append(compressor.compress(raw))
        parts.append(compressor.flush())
        body = b"".join(parts)
        if len(body) > MAX_SEALED_BYTES:
            return False
        nonce = os.urandom(12)
        _write_atomic(destination, MAGIC + nonce + AESGCM(key).encrypt(nonce, body, MAGIC))
        return True
    except (OSError, TypeError, ValueError, zlib.error):
        return False


def restore(source: Path, directory: Path) -> bool:
    """Check the whole sealed archive before writing any restored inventory."""
    try:
        key = encryption_key()
        if key is None:
            return False
        sealed = _read_regular(source, MAX_SEALED_BYTES + len(MAGIC) + 28)
        if not sealed.startswith(MAGIC) or len(sealed) < len(MAGIC) + 28:
            return False
        nonce = sealed[len(MAGIC):len(MAGIC) + 12]
        body = AESGCM(key).decrypt(nonce, sealed[len(MAGIC) + 12:], MAGIC)
        inflater = zlib.decompressobj()
        plain = inflater.decompress(body, MAX_TOTAL_BYTES + 64 * 1024)
        if inflater.unconsumed_tail or not inflater.eof:
            return False
        size = int.from_bytes(plain[:4], "big")
        if not 2 <= size <= MAX_SERVERS * MAX_METADATA_BYTES:
            return False
        metas = json.loads(plain[4:4 + size])
        if not isinstance(metas, list) or not 0 < len(metas) <= MAX_SERVERS:
            return False
        offset = 4 + size
        files: dict[str, bytes] = {}
        for value in metas:
            server_id = _check_server(value.get("serverId") if isinstance(value, Mapping) else None)
            meta = _metadata(json.dumps(value).encode(), server_id)
            raw = plain[offset:offset + meta["bytes"]]
            offset += meta["bytes"]
            if len(raw) != meta["bytes"] or hashlib.sha256(raw).hexdigest() != meta["sha256"] or server_id in {
                    name.split(".")[0] for name in files}:
                return False
            files[_bundle_name(server_id)] = raw
            files[_meta_name(server_id)] = json.dumps(meta, sort_keys=True).encode()
        if offset != len(plain):
            return False
        for name, content in files.items():
            _write_atomic(directory / name, content)
        return True
    except (InvalidTag, OSError, TypeError, ValueError, zlib.error):
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("seal", "restore"))
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--file", type=Path, required=True)
    args = parser.parse_args()
    ok = seal(args.directory, args.file) if args.mode == "seal" else restore(args.file, args.directory)
    print("Private VOD fallback " + ("ready." if ok else "unavailable; every server must answer this run."))


if __name__ == "__main__":
    main()
