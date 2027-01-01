"""Optional host-side high-water mark for local license validation.

This state is independent of the Kornte database, so it can detect database-only
restores when the host filesystem is preserved. It does not prevent host image
rollback, filesystem snapshot rollback, or cloning the instance private key.
"""

try:
    import fcntl
except ImportError:
    fcntl = None
    try:
        import msvcrt
    except ImportError:
        msvcrt = None
import json
import os
import secrets
import stat
import time

from .license_documents import public_key_thumbprint


_MAX_STATE_BYTES = 8192
_CLOCK_ROLLBACK_TOLERANCE = 300
_STATE_REFRESH_INTERVAL = 300


def _check_parent_directory(path):
    if not isinstance(path, str) or not os.path.isabs(path) or "\x00" in path:
        raise ValueError("Host license state path must be an absolute path")
    parent = os.path.dirname(path)
    if not parent or os.path.realpath(parent) != parent:
        raise ValueError("Host license state directory must not contain symlinks")
    try:
        info = os.stat(parent, follow_symlinks=False)
    except OSError as exc:
        raise ValueError("Host license state directory is unavailable") from exc
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("Host license state directory is unavailable")
    if hasattr(os, "geteuid") and (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o022):
        raise ValueError("Host license state directory must be owned by the Kornte service user and not group/world writable")
    return parent


def _open_lock(path):
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path + ".lock", flags, 0o600)
    except OSError as exc:
        raise ValueError("Host license state lock cannot be opened safely") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Host license state lock must be a protected regular file owned by the Kornte service user")
        if hasattr(os, "geteuid") and (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077):
            raise ValueError("Host license state lock must be a protected regular file owned by the Kornte service user")
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        elif msvcrt is not None:
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        return fd
    except Exception:
        os.close(fd)
        raise


def _read_state(path):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError("Host license high-water state cannot be opened safely") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Host license high-water state must be a protected regular file owned by the Kornte service user")
        if hasattr(os, "geteuid") and (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077):
            raise ValueError("Host license high-water state must be a protected regular file owned by the Kornte service user")
        with os.fdopen(fd, "rb", closefd=True) as stream:
            fd = -1
            content = stream.read(_MAX_STATE_BYTES + 1)
    finally:
        if fd >= 0:
            os.close(fd)
    if not content or len(content) > _MAX_STATE_BYTES:
        raise ValueError("Host license high-water state is empty or oversized")
    try:
        state = json.loads(content)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("Host license high-water state is invalid JSON") from exc
    if (not isinstance(state, dict) or set(state) != {
            "version", "deployment_uuid", "instance_key_thumbprint", "sequence", "last_validated_at"}
            or not isinstance(state.get("version"), int) or isinstance(state.get("version"), bool)
            or state.get("version") != 1
            or not isinstance(state.get("deployment_uuid"), str)
            or not isinstance(state.get("instance_key_thumbprint"), str)
            or not isinstance(state.get("sequence"), int) or isinstance(state.get("sequence"), bool)
            or state["sequence"] < 1
            or not isinstance(state.get("last_validated_at"), int)
            or isinstance(state.get("last_validated_at"), bool)):
        raise ValueError("Host license high-water state has an invalid schema")
    return state


def _write_state(path, parent, state):
    encoded = json.dumps(state, sort_keys=True, separators=(",", ":")).encode("ascii")
    if len(encoded) > _MAX_STATE_BYTES:
        raise ValueError("Host license high-water state is oversized")
    temporary = os.path.join(parent, ".kornte-license-state-" + secrets.token_hex(16))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = -1
    try:
        fd = os.open(temporary, flags, 0o600)
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb", closefd=True) as stream:
            fd = -1
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        if os.name != "nt":
            directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    except OSError as exc:
        raise ValueError("Host license high-water state could not be updated safely") from exc
    finally:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def check_and_advance(path, deployment_uuid, instance_public_key, sequence, now=None):
    """Reject sequence/clock rollback, then durably advance protected host state."""
    if not isinstance(deployment_uuid, str) or not deployment_uuid:
        raise ValueError("Deployment UUID is required for host license state")
    if (not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1):
        raise ValueError("License sequence is invalid for host high-water state")
    if now is not None and (not isinstance(now, int) or isinstance(now, bool)):
        raise ValueError("Current time is invalid for host high-water state")
    current_time = int(time.time()) if now is None else now
    if current_time <= 0:
        raise ValueError("Current time is invalid for host high-water state")
    parent = _check_parent_directory(path)
    thumbprint = public_key_thumbprint(instance_public_key)
    lock_fd = _open_lock(path)
    try:
        state = _read_state(path)
        if state:
            if (state["deployment_uuid"] != deployment_uuid
                    or state["instance_key_thumbprint"] != thumbprint):
                raise ValueError("Host license high-water state belongs to a different runtime identity")
            if sequence < state["sequence"]:
                raise ValueError("License sequence rollback detected against host high-water state")
            if current_time < state["last_validated_at"] - _CLOCK_ROLLBACK_TOLERANCE:
                raise ValueError("Local system clock moved backwards beyond host high-water tolerance")
        else:
            state = {"version": 1, "deployment_uuid": deployment_uuid,
                     "instance_key_thumbprint": thumbprint, "sequence": sequence,
                     "last_validated_at": current_time}
            _write_state(path, parent, state)
            return sequence
        needs_write = (sequence > state["sequence"]
                       or current_time >= state["last_validated_at"] + _STATE_REFRESH_INTERVAL)
        if not needs_write:
            return state["sequence"]
        state["sequence"] = max(sequence, state["sequence"])
        state["last_validated_at"] = max(current_time, state["last_validated_at"])
        _write_state(path, parent, state)
        return state["sequence"]
    finally:
        os.close(lock_fd)
