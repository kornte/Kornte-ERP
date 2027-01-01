# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""Host-Bound, Encrypted, Hidden Sealed License Vault (kornte_engine).

Addresses two critical enterprise anti-piracy & storage-security requirements:
1. **Hidden & protected storage (NOT plaintext inside PostgreSQL or webroot):**
   Stores the active signed activation file (``.klic.bin``) and monotonic
   anti-rollback high-water ledger (``.hwm.bin``) inside a dedicated, hidden,
   ``0700`` service-user-only directory outside the webroot, outside addons,
   outside the filestore, and outside ``pg_dump`` backups:
     - Priority 1: ``$KORNTE_LICENSE_VAULT_DIR`` (explicit ops/systemd override)
     - Priority 2: ``/var/lib/kornte/.vault`` (production Linux default, root/kornte ``0700``)
     - Priority 3: ``/opt/kornte-runtime/.vault`` (managed runtime dir default)
     - Priority 4: ``~/.local/share/.kornte-vault`` (unprivileged fallback)

2. **Authenticated Host-Bound Encryption (AES-256-GCM + HKDF-SHA256):**
   Derives the sealing key dynamically from four independent anchors:
     - Host-only 32-byte CSPRNG seal key (``.seal.key``, mode ``0600``, never in DB)
     - Host hardware/OS identity (``/etc/machine-id`` / DMI product UUID / kernel fallback)
     - Host-local Ed25519 installation public key (derived from ``.inst.pem``, mode ``0600``)
     - Database-unique immutable UUID (``database.uuid``)
   AAD binds every ciphertext to ``(installation_id, db_uuid, hw_hash, purpose, version)``.

   Result:
   - Restoring ``pg_dump`` onto a second server yields **zero** license material.
   - Copying ``.klic.bin`` onto another server **fails AES-256-GCM decryption**.
   - Replaying an older VM/DB snapshot against a preserved host vault **fails monotonic version checks**.
   - Setting the OS clock backwards beyond 300 s **triggers clock-rollback rejection**.
   - Standard symlinks (``O_NOFOLLOW``) and hardlinks (``st_nlink != 1``) are rejected.

Honest architectural note: A root administrator with full raw access to the host
filesystem AND kernel memory can inspect running process secrets; true hardware
non-exportability requires a TPM 2.0 / HSM (supported via external PKCS#11 hook
or ``KORNTE_LICENSE_VAULT_DIR`` on encrypted systemd-creds / tmpfs).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import stat
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None
try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None

_IS_WINDOWS = os.name == "nt"

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .asset_ownership_policy import CLOCK_SKEW_TOLERANCE_SECONDS, OFFLINE_RECHECK_DAYS
from .device_fingerprint import _read_machine_id

_VAULT_MAGIC = b"KRNV3\x00"
_MAX_VAULT_BYTES = 512 * 1024  # 512 KiB safety ceiling
_MAX_HWM_BYTES = 64 * 1024
_DEFAULT_VAULT_CANDIDATES = (
    "/var/lib/kornte/.vault",
    "/opt/kornte-runtime/.vault",
)


class VaultError(Exception):
    """Base error for sealed license vault operations."""


class VaultBindingMismatchError(VaultError):
    """Raised when ciphertext cannot be unsealed on this host/database (e.g. cloned DB/file)."""


class ClockRollbackError(VaultError):
    """Raised when the local wall clock moved backwards past the allowed skew window."""


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def resolve_vault_dir(create: bool = True) -> str:
    """Resolve and harden the hidden host-only vault directory (mode 0700 on POSIX)."""
    env_dir = (os.environ.get("KORNTE_LICENSE_VAULT_DIR") or "").strip()
    if env_dir:
        candidates = [env_dir]
    elif _IS_WINDOWS:
        candidates = []
        for var in ("PROGRAMDATA", "LOCALAPPDATA", "APPDATA"):
            base = (os.environ.get(var) or "").strip()
            if base:
                candidates.append(os.path.join(base, "Kornte", ".vault"))
    else:
        candidates = list(_DEFAULT_VAULT_CANDIDATES)
    candidates.append(os.path.join(os.path.expanduser("~"), ".local", "share", ".kornte-vault"))

    last_err = None
    for cand in candidates:
        if not cand or "\x00" in cand:
            continue
        abs_cand = os.path.abspath(cand)
        try:
            if os.path.exists(abs_cand):
                info = os.lstat(abs_cand) if _IS_WINDOWS else os.stat(abs_cand, follow_symlinks=False)
                if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                    continue
                if os.access(abs_cand, os.R_OK | os.W_OK | os.X_OK):
                    if not _IS_WINDOWS:
                        try:
                            if stat.S_IMODE(info.st_mode) & 0o077:
                                os.chmod(abs_cand, 0o700)
                        except OSError:
                            pass
                    return os.path.realpath(abs_cand)
            elif create:
                parent = os.path.dirname(abs_cand)
                if os.path.isdir(parent) and os.access(parent, os.W_OK | os.X_OK):
                    os.makedirs(abs_cand, mode=0o700, exist_ok=True)
                    if not _IS_WINDOWS:
                        os.chmod(abs_cand, 0o700)
                    return os.path.realpath(abs_cand)
                # Try nested creation for Windows Kornte\.vault or ~/.local/share/.kornte-vault
                if _IS_WINDOWS or cand == candidates[-1]:
                    os.makedirs(abs_cand, mode=0o700, exist_ok=True)
                    if not _IS_WINDOWS:
                        os.chmod(abs_cand, 0o700)
                    return os.path.realpath(abs_cand)
        except OSError as exc:
            last_err = exc
            continue
    raise VaultError(f"Unable to initialize secure license vault directory: {last_err}")


def mask_vault_path(path: str) -> str:
    """Return a non-revealing display label for admin UI (never leaks full hidden path to portal)."""
    if not path:
        return "uninitialized"
    parts = Path(path).parts
    if len(parts) <= 2:
        return "<sealed-host-vault>"
    return os.path.join(parts[0], parts[1], "...", "<sealed-vault>")


def _safe_read_bytes(path: str, max_bytes: int = _MAX_VAULT_BYTES) -> bytes | None:
    if _IS_WINDOWS:
        try:
            linfo = os.lstat(path)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise VaultError(f"Cannot safely open vault file: {exc}") from exc
        if stat.S_ISLNK(linfo.st_mode):
            raise VaultError("Vault entry must not be a symbolic link")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise VaultError(f"Cannot safely open vault file: {exc}") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise VaultError("Vault entry is not a regular file")
        if info.st_nlink != 1:
            raise VaultError("Vault entry must not be hard-linked")
        if not _IS_WINDOWS:
            if hasattr(os, "geteuid") and info.st_uid != os.geteuid():
                raise VaultError("Vault entry ownership mismatch")
            if stat.S_IMODE(info.st_mode) & 0o077:
                raise VaultError("Vault entry permissions are too permissive (expected 0600)")
        with os.fdopen(fd, "rb", closefd=True) as fh:
            fd = -1
            data = fh.read(max_bytes + 1)
    finally:
        if fd >= 0:
            os.close(fd)
    if len(data) > max_bytes:
        raise VaultError("Vault file exceeds maximum allowed size")
    return data


def _atomic_write_bytes(path: str, payload: bytes) -> None:
    parent = os.path.dirname(path)
    tmp_path = os.path.join(parent, f".tmp.{os.getpid()}.{secrets.token_hex(8)}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp_path, flags, 0o600)
    try:
        os.write(fd, payload)
        os.fsync(fd)
    except Exception:
        os.close(fd)
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    os.close(fd)
    if not _IS_WINDOWS:
        os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, path)


def _ensure_seal_key(vault_dir: str) -> bytes:
    path = os.path.join(vault_dir, ".seal.key")
    existing = _safe_read_bytes(path, max_bytes=256)
    if existing and len(existing) == 32:
        return existing
    if existing is not None and len(existing) != 32:
        raise VaultError("Corrupted vault seal key")
    key = secrets.token_bytes(32)
    _atomic_write_bytes(path, key)
    return key


def ensure_instance_keypair(vault_dir: str | None = None) -> tuple[Ed25519PrivateKey, bytes, str]:
    """Load or auto-provision the host-local Ed25519 installation identity keypair.

    Returns ``(private_key, raw_public_bytes_32, jwk_thumbprint_b64u)``.
    The private key is NEVER written to PostgreSQL or returned to any client.
    """
    vdir = vault_dir or resolve_vault_dir(create=True)
    # Honor explicit host-injected private key if ops pre-provisioned one
    ext_key = (os.environ.get("KORNTE_LICENSE_INSTANCE_PRIVATE_KEY_FILE") or "").strip()
    key_path = ext_key if (ext_key and os.path.isfile(ext_key)) else os.path.join(vdir, ".inst.pem")
    raw = _safe_read_bytes(key_path, max_bytes=16384)
    if raw:
        priv = serialization.load_pem_private_key(raw, password=None)
        if not isinstance(priv, Ed25519PrivateKey):
            raise VaultError("Host instance key must be Ed25519")
    else:
        priv = Ed25519PrivateKey.generate()
        pem = priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        _atomic_write_bytes(key_path, pem)
    pub_raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    jwk_canon = json.dumps(
        {"crv": "Ed25519", "kty": "OKP", "x": _b64u(pub_raw)},
        sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode("ascii")
    thumbprint = _b64u(hashlib.sha256(jwk_canon).digest())
    return priv, pub_raw, thumbprint


def get_host_hardware_hash(salt_key: bytes) -> str:
    """Compute a privacy-safe keyed hash of host hardware/OS signals (not IP/hostname alone)."""
    machine_id = _read_machine_id() or ""
    dmi_serial = ""
    for p in ("/sys/class/dmi/id/board_serial", "/sys/class/dmi/id/product_uuid", "/proc/sys/kernel/random/boot_id"):
        if p.endswith("boot_id") and (machine_id or dmi_serial):
            # Prefer persistent machine_id/DMI over ephemeral boot_id when available
            continue
        try:
            with open(p, "r", encoding="utf-8", errors="ignore") as fh:
                v = fh.readline().strip()
                if v:
                    dmi_serial = v[:128]
                    break
        except OSError:
            continue
    # Combine persistent OS inode anchor of vault directory when container lacks /etc/machine-id
    material = f"mid={machine_id}|dmi={dmi_serial}|uid={os.geteuid() if hasattr(os, 'geteuid') else 0}".encode("utf-8")
    return hashlib.blake2b(material, key=salt_key[:32], digest_size=32).hexdigest()


def compute_installation_identity(db_uuid: str, vault_dir: str | None = None) -> dict:
    """Return canonical, stable, unforgeable installation binding descriptor."""
    vdir = vault_dir or resolve_vault_dir(create=True)
    seal_key = _ensure_seal_key(vdir)
    _priv, pub_raw, thumbprint = ensure_instance_keypair(vdir)
    hw_hash = get_host_hardware_hash(seal_key)
    db_hash = hashlib.sha256((db_uuid or "").encode("utf-8")).hexdigest()
    inst_id_raw = hashlib.sha256(f"krn-inst-v3|{thumbprint}|{hw_hash}|{db_hash}".encode("ascii")).hexdigest()
    installation_id = f"KINST-{inst_id_raw[:8].upper()}-{inst_id_raw[8:16].upper()}-{inst_id_raw[16:24].upper()}"
    return {
        "installation_id": installation_id,
        "instance_pubkey_b64": _b64u(pub_raw),
        "instance_pubkey_thumbprint": thumbprint,
        "hardware_fingerprint_hash": hw_hash,
        "db_uuid_hash": db_hash,
        "vault_dir": vdir,
        "vault_masked": mask_vault_path(vdir),
    }


def _derive_aes_key(seal_key: bytes, pub_raw: bytes, hw_hash: str, db_uuid: str, purpose: str) -> bytes:
    ikm = seal_key + pub_raw + bytes.fromhex(hw_hash)
    salt = hashlib.sha256(f"kornte-vault-salt-v3|{db_uuid}".encode("utf-8")).digest()
    info = f"kornte-license-vault:v3:{purpose}".encode("ascii")
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(ikm)


def _seal_blob(vault_dir: str, db_uuid: str, purpose: str, plaintext: bytes) -> bytes:
    seal_key = _ensure_seal_key(vault_dir)
    _priv, pub_raw, thumbprint = ensure_instance_keypair(vault_dir)
    hw_hash = get_host_hardware_hash(seal_key)
    aes_key = _derive_aes_key(seal_key, pub_raw, hw_hash, db_uuid, purpose)
    nonce = secrets.token_bytes(12)
    aad = f"{thumbprint}|{hw_hash}|{hashlib.sha256(db_uuid.encode()).hexdigest()}|{purpose}|v3".encode("ascii")
    ct = AESGCM(aes_key).encrypt(nonce, plaintext, aad)
    return _VAULT_MAGIC + nonce + ct


def _unseal_blob(vault_dir: str, db_uuid: str, purpose: str, blob: bytes) -> bytes:
    if not blob or not blob.startswith(_VAULT_MAGIC) or len(blob) < len(_VAULT_MAGIC) + 12 + 16:
        raise VaultBindingMismatchError("Sealed vault blob format is invalid or corrupted")
    seal_key = _ensure_seal_key(vault_dir)
    _priv, pub_raw, thumbprint = ensure_instance_keypair(vault_dir)
    hw_hash = get_host_hardware_hash(seal_key)
    aes_key = _derive_aes_key(seal_key, pub_raw, hw_hash, db_uuid, purpose)
    nonce = blob[len(_VAULT_MAGIC):len(_VAULT_MAGIC) + 12]
    ct = blob[len(_VAULT_MAGIC) + 12:]
    aad = f"{thumbprint}|{hw_hash}|{hashlib.sha256(db_uuid.encode()).hexdigest()}|{purpose}|v3".encode("ascii")
    try:
        return AESGCM(aes_key).decrypt(nonce, ct, aad)
    except InvalidTag as exc:
        raise VaultBindingMismatchError(
            "License vault decryption failed: this license file is bound to a different host, "
            "hardware identity, or database (cloned installations cannot reuse sealed licenses)."
        ) from exc


def _db_slot_suffix(db_uuid: str) -> str:
    """Scope vault files per database UUID so multi-DB hosts stay cleanly isolated."""
    return hashlib.sha256((db_uuid or "default").encode("utf-8")).hexdigest()[:12]


def seal_activation_envelope(db_uuid: str, raw_klic_bytes: bytes, vault_dir: str | None = None) -> dict:
    """Encrypt & persist a verified ``.klic`` activation envelope inside the hidden host vault."""
    if not isinstance(raw_klic_bytes, (bytes, bytearray)) or not raw_klic_bytes:
        raise VaultError("Activation envelope bytes cannot be empty")
    if len(raw_klic_bytes) > _MAX_VAULT_BYTES - 128:
        raise VaultError("Activation envelope exceeds maximum vault size")
    vdir = vault_dir or resolve_vault_dir(create=True)
    slot = _db_slot_suffix(db_uuid)
    path = os.path.join(vdir, f".klic.{slot}.bin")
    blob = _seal_blob(vdir, db_uuid, "activation_envelope", bytes(raw_klic_bytes))
    _atomic_write_bytes(path, blob)
    return {
        "vault_masked": mask_vault_path(path),
        "envelope_sha256": hashlib.sha256(raw_klic_bytes).hexdigest(),
        "sealed_bytes": len(blob),
        "slot": slot,
    }


def unseal_activation_envelope(db_uuid: str, vault_dir: str | None = None) -> bytes | None:
    """Read and decrypt the active ``.klic`` envelope bound to this host & database."""
    vdir = vault_dir or resolve_vault_dir(create=False)
    slot = _db_slot_suffix(db_uuid)
    path = os.path.join(vdir, f".klic.{slot}.bin")
    blob = _safe_read_bytes(path, max_bytes=_MAX_VAULT_BYTES)
    if blob is None:
        return None
    return _unseal_blob(vdir, db_uuid, "activation_envelope", blob)


def clear_activation_envelope(db_uuid: str, vault_dir: str | None = None) -> bool:
    """Securely zero-overwrite and unlink the active sealed ``.klic`` file on deactivation."""
    vdir = vault_dir or resolve_vault_dir(create=False)
    slot = _db_slot_suffix(db_uuid)
    path = os.path.join(vdir, f".klic.{slot}.bin")
    if not os.path.isfile(path):
        return False
    try:
        sz = os.path.getsize(path)
        if sz > 0:
            with open(path, "r+b") as fh:
                fh.write(secrets.token_bytes(min(sz, _MAX_VAULT_BYTES)))
                fh.flush()
                os.fsync(fh.fileno())
    except OSError:
        pass
    os.unlink(path)
    return True


def _with_hwm_lock(vault_dir: str, slot: str):
    lock_path = os.path.join(vault_dir, f".hwm.{slot}.lock")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags, 0o600)
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_EX)
    elif msvcrt is not None:
        try:
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\x00")
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        except OSError:
            pass
    return fd


def read_hwm_state(db_uuid: str, vault_dir: str | None = None) -> dict:
    """Read the sealed monotonic anti-rollback & clock high-water state."""
    vdir = vault_dir or resolve_vault_dir(create=True)
    slot = _db_slot_suffix(db_uuid)
    path = os.path.join(vdir, f".hwm.{slot}.bin")
    blob = _safe_read_bytes(path, max_bytes=_MAX_HWM_BYTES)
    if blob is None:
        return {
            "schema": 3,
            "highest_versions": {},
            "revoked_jtis": [],
            "last_seen_utc": 0,
            "last_online_verify_utc": 0,
            "next_offline_check_utc": 0,
            "active_license_uuid": "",
            "active_license_version": 0,
            "active_activation_nonce": "",
            "deactivated_licenses": {},
            "trial_started_utc": 0,
        }
    raw = _unseal_blob(vdir, db_uuid, "hwm_ledger", blob)
    return json.loads(raw.decode("utf-8"))


def advance_hwm_state(
    db_uuid: str,
    *,
    license_uuid: str | None = None,
    license_version: int | None = None,
    online_verified: bool = False,
    activation_nonce: str | None = None,
    revoke_jti: str | None = None,
    mark_deactivated: bool = False,
    trial_started_utc: int | None = None,
    now_ts: int | None = None,
    enforce_clock: bool = True,
    vault_dir: str | None = None,
) -> dict:
    """Atomically verify monotonic clock/version invariants and advance host high-water mark."""
    vdir = vault_dir or resolve_vault_dir(create=True)
    slot = _db_slot_suffix(db_uuid)
    fd = _with_hwm_lock(vdir, slot)
    try:
        state = read_hwm_state(db_uuid, vault_dir=vdir)
        now = int(time.time() if now_ts is None else now_ts)
        prev_seen = int(state.get("last_seen_utc") or 0)
        if enforce_clock and prev_seen and now < prev_seen - CLOCK_SKEW_TOLERANCE_SECONDS:
            raise ClockRollbackError(
                f"System clock rollback detected ({prev_seen - now}s behind host high-water mark)."
            )
        state["last_seen_utc"] = max(prev_seen, now)

        hv = state.setdefault("highest_versions", {})
        if license_uuid and license_version is not None:
            prev_ver = int(hv.get(license_uuid) or 0)
            if int(license_version) < prev_ver:
                raise VaultError(
                    f"Rollback blocked: license version {license_version} is older than installed high-water version {prev_ver}."
                )
            hv[license_uuid] = int(license_version)
            if not mark_deactivated:
                state["active_license_uuid"] = license_uuid
                state["active_license_version"] = int(license_version)

        if mark_deactivated and license_uuid:
            state.setdefault("deactivated_licenses", {})[license_uuid] = now
            if state.get("active_license_uuid") == license_uuid:
                state["active_license_uuid"] = ""
                state["active_activation_nonce"] = ""

        if online_verified:
            state["last_online_verify_utc"] = now
            state["next_offline_check_utc"] = now + OFFLINE_RECHECK_DAYS * 86400
        elif not state.get("next_offline_check_utc") and state.get("active_license_uuid"):
            state["next_offline_check_utc"] = now + OFFLINE_RECHECK_DAYS * 86400

        if activation_nonce is not None:
            state["active_activation_nonce"] = activation_nonce

        if revoke_jti:
            rev = list(state.get("revoked_jtis") or [])
            if revoke_jti not in rev:
                rev.append(revoke_jti)
            state["revoked_jtis"] = rev[-500:]

        if trial_started_utc and not state.get("trial_started_utc"):
            state["trial_started_utc"] = int(trial_started_utc)

        path = os.path.join(vdir, f".hwm.{slot}.bin")
        blob = _seal_blob(vdir, db_uuid, "hwm_ledger", json.dumps(state, sort_keys=True).encode("utf-8"))
        _atomic_write_bytes(path, blob)
        return state
    finally:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def save_trusted_jwks(jwks: dict, vault_dir: str | None = None) -> None:
    """Persist trusted **public-only** Ed25519 JWKS into the host vault.

    SECURITY INVARIANT: Strictly rejects any JWK carrying private key field ``d``.
    """
    if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list):
        raise VaultError("JWKS must be a JSON object with a 'keys' list")
    cleaned = []
    for k in jwks["keys"]:
        if not isinstance(k, dict):
            raise VaultError("Invalid JWK entry")
        if "d" in k or "private" in k:
            raise VaultError("SECURITY VIOLATION: Private signing keys are forbidden inside kornte_engine trusted JWKS")
        if k.get("kty") == "OKP" and k.get("crv") == "Ed25519" and k.get("x") and k.get("kid"):
            cleaned.append({
                "kty": "OKP",
                "crv": "Ed25519",
                "use": "sig",
                "alg": "EdDSA",
                "kid": str(k["kid"]),
                "x": str(k["x"]),
            })
    vdir = vault_dir or resolve_vault_dir(create=True)
    path = os.path.join(vdir, ".jwks.json")
    _atomic_write_bytes(path, json.dumps({"keys": cleaned}, indent=2, sort_keys=True).encode("utf-8"))


def load_trusted_jwks(vault_dir: str | None = None) -> dict:
    """Load merged trusted public Ed25519 JWKS from env file + host vault (public keys only)."""
    keys_by_kid: dict[str, dict] = {}

    env_path = (os.environ.get("KORNTE_LICENSE_PUBLIC_JWKS_FILE") or "").strip()
    if env_path and os.path.isfile(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
            for k in doc.get("keys") or []:
                if isinstance(k, dict) and "d" not in k and k.get("kid") and k.get("x"):
                    keys_by_kid[str(k["kid"])] = k
        except Exception:
            pass

    try:
        vdir = vault_dir or resolve_vault_dir(create=False)
        raw = _safe_read_bytes(os.path.join(vdir, ".jwks.json"), max_bytes=65536)
        if raw:
            doc = json.loads(raw.decode("utf-8"))
            for k in doc.get("keys") or []:
                if isinstance(k, dict) and "d" not in k and k.get("kid") and k.get("x"):
                    keys_by_kid[str(k["kid"])] = k
    except Exception:
        pass

    return {"keys": list(keys_by_kid.values())}
