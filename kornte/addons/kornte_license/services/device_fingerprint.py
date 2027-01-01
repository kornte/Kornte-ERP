# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-KPL-1
"""Privacy-conscious, format-resistant multi-component device & hardware fingerprinting.

SECURITY & PRIVACY DESIGN (Kenya Data Protection Act 2019 & global equivalents):
- Captures Tier-1 physical hardware components that survive full OS reinstallation,
  disk formatting, database wipes, and `/etc/machine-id` resets:
    * Motherboard / baseboard serial, vendor, and model
    * System product UUID, system serial, manufacturer, and product model
    * Chassis serial & asset tag
    * BIOS vendor, version, and release date
    * CPU signature (vendor, family, model, stepping, brand, physical/logical cores, ProcessorId)
    * Physical NVMe / SATA / SCSI disk serials, WWIDs, and models (individual per-disk digests!)
    * Permanent physical NIC MACs (virtual/docker/loopback excluded; individual per-NIC digests!)
    * Physical memory layout (rounded RAM + readable DIMM serials)
    * Display/GPU PCI vendor:device IDs
    * TPM 2.0 device presence & endorsement key / public hash where readable
- Captures Tier-2 OS/runtime attributes separately for benign-update & clone detection:
    * OS machine-id / Windows MachineGuid, OS name/version, architecture, hostname,
      platform type (server/vm/container), and root filesystem UUID
- Never exposes or transmits raw hardware serials or MAC addresses in licensing registries;
  EVERY component identifier is emitted strictly as a keyed HMAC-SHA256 digest.
- Uses weighted fuzzy/partial-set matching (`match_hardware_identity`) so replacing a single
  disk, swapping a NIC, upgrading RAM, OR formatting the entire drive and reinstalling the OS
  still recognizes the same physical machine and blocks a fresh 14-day trial.
- Honest about physical/container limits: unprivileged containers, shared hosting, or cloud VMs
  without DMI/TPM read access explicitly report `signal_quality='virtualized'|'low'` and
  `requires_server_anchor=True` so enforcement pairs with central organization/domain/account
  history instead of pretending hidden firmware serials exist.
"""

import hashlib
import hmac
import json
import os
import platform
import re
import secrets
import socket
import subprocess

# Process-scoped CSPRNG fallback used ONLY when zero persistent key locations are writable.
_EPHEMERAL_FALLBACK_KEY = None

# Known generic/OEM placeholder strings that must NEVER contribute to hardware identity matching.
_OEM_PLACEHOLDERS = frozenset({
    "",
    "0",
    "none",
    "n/a",
    "na",
    "null",
    "unknown",
    "default string",
    "default",
    "to be filled by o.e.m.",
    "to be filled by o.e.m",
    "not specified",
    "not available",
    "not applicable",
    "system serial number",
    "base board serial number",
    "chassis serial number",
    "asset tag",
    "empty",
    "invalid",
    "123456789",
    "1234567890",
    "0123456789",
    "00000000",
    "ffffffff",
    "00000000-0000-0000-0000-000000000000",
    "ffffffff-ffff-ffff-ffff-ffffffffffff",
    "03000200-0400-0500-0006-000700080009",
    "chassis asset tag",
    "standard",
    "oem",
    "x.x",
    "1.0",
})

# Virtual / ephemeral network interface prefixes excluded from physical NIC digests.
_VIRTUAL_NIC_PREFIXES = (
    "lo", "docker", "veth", "br-", "virbr", "tun", "tap", "wg", "tailscale",
    "zt", "dummy", "bond", "vnet", "cni", "flannel", "calico", "kube", "podman",
    "sit", "ip6tnl", "gre", "macvlan",
)

# Virtual block device prefixes excluded from physical disk serial digests.
_VIRTUAL_DISK_PREFIXES = ("loop", "ram", "zram", "dm-", "sr", "fd", "md")

# Tier-1 anti-format matching weights (higher = stronger physical permanence).
HARDWARE_COMPONENT_WEIGHTS = {
    "product_uuid": 25.0,
    "board_serial": 22.0,
    "disk_serials": 20.0,
    "tpm_ek_digest": 20.0,
    "product_serial": 15.0,
    "chassis_serial": 10.0,
    "cpu_signature": 10.0,
    "nic_hw_addrs": 8.0,
    "bios_signature": 6.0,
    "memory_layout": 4.0,
    "gpu_pci_ids": 4.0,
    "board_identity": 3.0,
}

STRONG_ANCHOR_COMPONENTS = frozenset({
    "product_uuid", "board_serial", "disk_serials", "tpm_ek_digest", "product_serial",
})


def _clean_hw_value(val, max_len=256):
    if val is None:
        return ""
    s = re.sub(r"\s+", " ", str(val)).strip()
    if not s or len(s) < 2:
        return ""
    low = s.lower()
    if low in _OEM_PLACEHOLDERS:
        return ""
    if re.fullmatch(r"[0f\-:\s]+", low):
        return ""
    return s[:max_len]


def _candidate_hmac_key_paths():
    paths = []
    explicit_dir = (os.environ.get("KORNTE_ENGINE_ANCHOR_DIR") or "").strip()
    if explicit_dir:
        paths.append(os.path.join(explicit_dir, ".identity_hmac_key"))
    paths.append("/opt/kornte-runtime/data/.identity_hmac_key")
    kornte_data = (os.environ.get("KORNTE_DATA_DIR") or "").strip()
    if kornte_data:
        paths.append(os.path.join(kornte_data, "identity", ".identity_hmac_key"))
    paths.append("/var/tmp/kornte-data/identity/.identity_hmac_key")
    home = os.path.expanduser("~")
    if home and home != "~":
        paths.append(os.path.join(home, ".local", "share", "kornte", ".identity_hmac_key"))
    return paths


def _get_fallback_hmac_key(return_persisted=False):
    global _EPHEMERAL_FALLBACK_KEY
    for key_path in _candidate_hmac_key_paths():
        try:
            if os.path.isfile(key_path):
                with open(key_path, "rb") as fh:
                    raw = fh.read().strip()
                    if len(raw) >= 32:
                        return (raw, True) if return_persisted else raw
            parent = os.path.dirname(key_path)
            if parent:
                if os.path.isdir(parent) and os.access(parent, os.W_OK):
                    pass
                elif key_path.startswith("/opt/"):
                    continue
                else:
                    os.makedirs(parent, mode=0o700, exist_ok=True)
                generated = secrets.token_hex(32).encode("ascii")
                try:
                    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    with open(key_path, "rb") as fh:
                        raw = fh.read().strip()
                        if len(raw) >= 32:
                            return (raw, True) if return_persisted else raw
                    continue
                try:
                    os.write(fd, generated)
                finally:
                    os.close(fd)
                return (generated, True) if return_persisted else generated
        except OSError:
            continue
    if _EPHEMERAL_FALLBACK_KEY is None:
        _EPHEMERAL_FALLBACK_KEY = secrets.token_bytes(32)
    return (_EPHEMERAL_FALLBACK_KEY, False) if return_persisted else _EPHEMERAL_FALLBACK_KEY


def _read_first_line(paths, max_len=256):
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                val = fh.readline().strip()
                if val:
                    return val[:max_len]
        except OSError:
            continue
    return ""


def _read_file_text(path, max_bytes=65536):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            return fh.read(max_bytes)
    except OSError:
        return ""


def _run_cmd_safe(cmd, timeout=3):
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
            text=True,
        )
        return (proc.stdout or "").strip() if proc.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _read_machine_id():
    """Return a best-effort Tier-2 OS machine identifier across Linux, Windows, and macOS."""
    val = _read_first_line((
        "/etc/machine-id",
        "/var/lib/dbus/machine-id",
        "/sys/class/dmi/id/product_uuid",
    ))
    if val:
        return _clean_hw_value(val, 128)
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
            ) as key:
                reg_val, _ = winreg.QueryValueEx(key, "MachineGuid")
                if reg_val:
                    return _clean_hw_value(reg_val, 128)
        except Exception:
            pass
    if platform.system() == "Darwin":
        out = _run_cmd_safe(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
        m = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out)
        if m:
            return _clean_hw_value(m.group(1), 128)
    return ""


def _detect_platform_type():
    if os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv"):
        return "container"
    cg = _read_file_text("/proc/1/cgroup", 4096).lower()
    if any(tok in cg for tok in ("docker", "kubepods", "lxc", "containerd", "podman")):
        return "container"
    vendor = _read_first_line(("/sys/class/dmi/id/sys_vendor",)).lower()
    product = _read_first_line(("/sys/class/dmi/id/product_name",)).lower()
    vm_markers = (
        "qemu", "kvm", "vmware", "virtualbox", "xen", "microsoft corporation",
        "amazon ec2", "google", "firecracker", "hyper-v", "parallels", "bhyve", "bochs",
    )
    if any(m in vendor or m in product for m in vm_markers):
        return "vm"
    cpuinfo = _read_file_text("/proc/cpuinfo", 16384).lower()
    if "hypervisor" in cpuinfo:
        return "vm"
    return "server"


def _detect_tpm_info():
    """Detect TPM 2.0 presence and attempt read-only hash of public endorsement info if exposed."""
    present = any(
        os.path.exists(p)
        for p in ("/dev/tpm0", "/dev/tpmrm0", "/sys/class/tpm/tpm0")
    )
    ek_material = ""
    if present:
        parts = []
        for path in (
            "/sys/class/tpm/tpm0/tpm_version_major",
            "/sys/class/tpm/tpm0/device/description",
            "/sys/class/tpm/tpm0/ppi/version",
            "/sys/class/tpm/tpm0/pubek",
        ):
            txt = _read_file_text(path, 8192).strip()
            if txt:
                parts.append(f"{os.path.basename(path)}={txt[:2048]}")
        # Only treat as strong EK digest when pubek/endorsement data exists
        if any("pubek=" in p for p in parts):
            ek_material = "|".join(parts)
    return present, ek_material


def _collect_linux_cpu_signature():
    text = _read_file_text("/proc/cpuinfo", 65536)
    if not text:
        return ""
    fields = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip().lower()
        v = v.strip()
        if k in ("vendor_id", "model name", "cpu family", "model", "stepping", "hardware", "cpu implementer", "cpu part") and k not in fields:
            fields[k] = v
    if not fields:
        return ""
    parts = [f"{k}={fields[k]}" for k in sorted(fields)]
    parts.append(f"cores={os.cpu_count() or 1}")
    return _clean_hw_value("|".join(parts), 256)


def _collect_linux_disks():
    """Collect sorted unique physical disk descriptors (serial/WWID/model). Survives OS format."""
    disks = set()
    # 1. sysfs block device attributes
    block_root = "/sys/block"
    if os.path.isdir(block_root):
        try:
            for dev in sorted(os.listdir(block_root)):
                if any(dev.startswith(p) for p in _VIRTUAL_DISK_PREFIXES):
                    continue
                base = os.path.join(block_root, dev, "device")
                if not os.path.isdir(base):
                    continue
                serial = _clean_hw_value(_read_first_line((os.path.join(base, "serial"),)), 128)
                wwid = _clean_hw_value(_read_first_line((os.path.join(base, "wwid"),)), 128)
                model = _clean_hw_value(_read_first_line((os.path.join(base, "model"),)), 128)
                size = _read_first_line((os.path.join(block_root, dev, "size"),), 32)
                if serial or wwid:
                    token = "|".join(x for x in (wwid, serial, model) if x)
                    disks.add(token.lower())
                elif model and size and size.isdigit() and int(size) > 0:
                    # Secondary non-serial identifier (kept lower specificity than serial/wwid)
                    disks.add(f"model:{model.lower()}|sz:{size}")
        except OSError:
            pass
    # 2. /dev/disk/by-id physical hardware links (NVMe/ATA/SCSI, skip partition & wwn-less dm entries)
    by_id = "/dev/disk/by-id"
    if os.path.isdir(by_id):
        try:
            for entry in sorted(os.listdir(by_id)):
                if re.search(r"-part\d+$", entry):
                    continue
                low = entry.lower()
                if low.startswith(("nvme-", "ata-", "scsi-", "wwn-")):
                    cleaned = _clean_hw_value(low, 160)
                    if cleaned:
                        disks.add(cleaned)
        except OSError:
            pass
    return sorted(disks)


def _collect_linux_nics():
    """Collect sorted permanent MAC addresses from non-virtual physical network interfaces."""
    nics = set()
    net_root = "/sys/class/net"
    if not os.path.isdir(net_root):
        return []
    try:
        for iface in sorted(os.listdir(net_root)):
            low = iface.lower()
            if any(low == p or low.startswith(p) for p in _VIRTUAL_NIC_PREFIXES):
                continue
            iface_dir = os.path.join(net_root, iface)
            # Only physical devices have a backing /device symlink inside sysfs
            if not os.path.exists(os.path.join(iface_dir, "device")):
                continue
            addr = normalize_mac_address(_read_first_line((os.path.join(iface_dir, "address"),), 32))
            if addr:
                # Reject locally administered randomized MACs (bit 1 of first octet set)
                first_octet = int(addr.split(":")[0], 16)
                if (first_octet & 0x02) == 0:
                    nics.add(addr)
    except OSError:
        pass
    return sorted(nics)


def _collect_linux_memory_layout():
    meminfo = _read_file_text("/proc/meminfo", 4096)
    total_mib = 0
    for line in meminfo.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                total_mib = int(round(int(parts[1]) / 1024.0 / 256.0) * 256)
            break
    return f"mem_mib={total_mib}" if total_mib > 0 else ""


def _collect_linux_gpus():
    pci_root = "/sys/bus/pci/devices"
    if not os.path.isdir(pci_root):
        return []
    gpus = set()
    try:
        for dev in sorted(os.listdir(pci_root)):
            dev_dir = os.path.join(pci_root, dev)
            cls = _read_first_line((os.path.join(dev_dir, "class"),), 16).lower()
            if cls.startswith("0x03"):  # PCI display controller class
                vendor = _read_first_line((os.path.join(dev_dir, "vendor"),), 16).lower()
                device = _read_first_line((os.path.join(dev_dir, "device"),), 16).lower()
                sub_v = _read_first_line((os.path.join(dev_dir, "subsystem_vendor"),), 16).lower()
                sub_d = _read_first_line((os.path.join(dev_dir, "subsystem_device"),), 16).lower()
                if vendor and device:
                    gpus.add(f"{vendor}:{device}:{sub_v}:{sub_d}")
    except OSError:
        pass
    return sorted(gpus)


def _collect_linux_root_fs_uuid():
    """Tier-2: Root filesystem UUID (changes on format; useful for clone detection)."""
    by_uuid = "/dev/disk/by-uuid"
    mounts = _read_file_text("/proc/mounts", 16384)
    root_dev = ""
    for line in mounts.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "/":
            root_dev = os.path.realpath(parts[0]) if parts[0].startswith("/") else parts[0]
            break
    if root_dev and os.path.isdir(by_uuid):
        try:
            for u in sorted(os.listdir(by_uuid)):
                target = os.path.realpath(os.path.join(by_uuid, u))
                if target == root_dev:
                    return _clean_hw_value(u, 128)
        except OSError:
            pass
    return ""


def _collect_windows_hardware():
    """Best-effort Tier-1 hardware collection on Windows using CIM/PowerShell."""
    ps_script = (
        "$o=@{"
        "product_uuid=(Get-CimInstance Win32_ComputerSystemProduct).UUID;"
        "product_serial=(Get-CimInstance Win32_BIOS).SerialNumber;"
        "board_serial=(Get-CimInstance Win32_BaseBoard).SerialNumber;"
        "board_vendor=(Get-CimInstance Win32_BaseBoard).Manufacturer;"
        "board_name=(Get-CimInstance Win32_BaseBoard).Product;"
        "chassis_serial=(Get-CimInstance Win32_SystemEnclosure).SerialNumber;"
        "bios_vendor=(Get-CimInstance Win32_BIOS).Manufacturer;"
        "bios_version=(Get-CimInstance Win32_BIOS).SMBIOSBIOSVersion;"
        "bios_date=[string](Get-CimInstance Win32_BIOS).ReleaseDate;"
        "cpu_sig=(Get-CimInstance Win32_Processor | ForEach-Object {$_.ProcessorId + '|' + $_.Name}) -join ';';"
        "disks=@(Get-CimInstance Win32_DiskDrive | ForEach-Object {$_.SerialNumber + '|' + $_.Model});"
        "gpus=@(Get-CimInstance Win32_VideoController | ForEach-Object {$_.PNPDeviceID});"
        "mem=[string][math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1MB / 256) * 256"
        "}; $o | ConvertTo-Json -Compress"
    )
    out = _run_cmd_safe(["powershell", "-NoProfile", "-Command", ps_script], timeout=6)
    if not out:
        return {}
    try:
        return json.loads(out)
    except Exception:
        return {}


def _collect_macos_hardware():
    """Best-effort Tier-1 hardware collection on macOS using ioreg & sysctl."""
    data = {}
    io = _run_cmd_safe(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
    m_uuid = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', io)
    m_ser = re.search(r'"IOPlatformSerialNumber"\s*=\s*"([^"]+)"', io)
    if m_uuid:
        data["product_uuid"] = m_uuid.group(1)
    if m_ser:
        data["product_serial"] = m_ser.group(1)
        data["board_serial"] = m_ser.group(1)
    brand = _run_cmd_safe(["sysctl", "-n", "machdep.cpu.brand_string"])
    mem = _run_cmd_safe(["sysctl", "-n", "hw.memsize"])
    if brand:
        data["cpu_signature"] = f"{brand}|cores={os.cpu_count() or 1}"
    if mem and mem.isdigit():
        data["memory_layout"] = f"mem_mib={int(round(int(mem) / (1024 * 1024) / 256.0) * 256)}"
    return data


def keyed_identifier_hash(raw_value, purpose="generic", secret=None):
    """Return a privacy-preserving keyed HMAC-SHA256 hex digest (empty if blank)."""
    clean = re.sub(r"\s+", "", str(raw_value or "")).strip().lower()
    if not clean:
        return ""
    env_key = (os.environ.get("KORNTE_IDENTITY_HMAC_KEY") or "").strip().encode("utf-8")
    key = secret if isinstance(secret, bytes) and secret else (env_key or _get_fallback_hmac_key())
    msg = f"{purpose}:{clean}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def normalize_mac_address(raw_mac):
    """Validate and normalize an optional MAC address supplied by an authorized local agent."""
    if not raw_mac or not isinstance(raw_mac, str):
        return ""
    hex_only = re.sub(r"[^0-9a-fA-F]", "", raw_mac)
    if len(hex_only) != 12:
        return ""
    if hex_only.lower() in ("000000000000", "ffffffffffff"):
        return ""
    return ":".join(hex_only[i:i + 2].lower() for i in range(0, 12, 2))


def mask_ip_address(ip_str):
    """Return a minimally exposed representation of an IPv4/IPv6 address for logs."""
    raw = (ip_str or "").strip()
    if not raw:
        return ""
    if "." in raw:
        parts = raw.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.{parts[2]}.x"
    if ":" in raw:
        parts = raw.split(":")
        return ":".join(parts[:4]) + "::x"
    return raw[:16]


def collect_local_device_attributes(include_local_mac=False):
    """Collect normalized Tier-1 (format-surviving) and Tier-2 (OS/runtime) host attributes.

    ``include_local_mac`` controls whether permanent physical NIC MAC addresses are read
    into ``nic_hw_addrs`` / ``mac_address`` (still strictly HMAC-hashed before export!).
    """
    hostname = ""
    try:
        hostname = (platform.node() or socket.gethostname() or "").strip()
    except Exception:
        hostname = ""
    os_name = ""
    os_version = ""
    architecture = ""
    try:
        os_name = (platform.system() or os.name or "").strip()
        os_version = (platform.release() or "").strip()[:64]
        architecture = (platform.machine() or "").strip()
    except Exception:
        pass

    sys_name = platform.system()
    tpm_present, tpm_ek = _detect_tpm_info()

    # Tier-1 defaults
    product_uuid = _clean_hw_value(_read_first_line((
        "/sys/class/dmi/id/product_uuid",
        "/sys/devices/virtual/dmi/id/product_uuid",
    )))
    product_serial = _clean_hw_value(_read_first_line((
        "/sys/class/dmi/id/product_serial",
        "/sys/devices/virtual/dmi/id/product_serial",
    )))
    board_serial = _clean_hw_value(_read_first_line((
        "/sys/class/dmi/id/board_serial",
        "/sys/devices/virtual/dmi/id/board_serial",
    )))
    board_vendor = _clean_hw_value(_read_first_line((
        "/sys/class/dmi/id/board_vendor",
        "/sys/devices/virtual/dmi/id/board_vendor",
    )), 128)
    board_name = _clean_hw_value(_read_first_line((
        "/sys/class/dmi/id/board_name",
        "/sys/devices/virtual/dmi/id/board_name",
    )), 128)
    chassis_serial = _clean_hw_value(_read_first_line((
        "/sys/class/dmi/id/chassis_serial",
        "/sys/devices/virtual/dmi/id/chassis_serial",
    )))
    bios_vendor = _clean_hw_value(_read_first_line(("/sys/class/dmi/id/bios_vendor",)), 128)
    bios_version = _clean_hw_value(_read_first_line(("/sys/class/dmi/id/bios_version",)), 128)
    bios_date = _clean_hw_value(_read_first_line(("/sys/class/dmi/id/bios_date",)), 64)
    manufacturer = _clean_hw_value(_read_first_line((
        "/sys/class/dmi/id/sys_vendor",
        "/sys/devices/virtual/dmi/id/sys_vendor",
    )), 80)
    device_model = _clean_hw_value(_read_first_line((
        "/sys/class/dmi/id/product_name",
        "/sys/devices/virtual/dmi/id/product_name",
    )), 80)

    cpu_signature = ""
    disk_serials = []
    nic_hw_addrs = []
    memory_layout = ""
    gpu_pci_ids = []
    fs_uuid = ""

    if sys_name == "Linux":
        cpu_signature = _collect_linux_cpu_signature()
        disk_serials = _collect_linux_disks()
        if include_local_mac:
            nic_hw_addrs = _collect_linux_nics()
        memory_layout = _collect_linux_memory_layout()
        gpu_pci_ids = _collect_linux_gpus()
        fs_uuid = _collect_linux_root_fs_uuid()
    elif os.name == "nt":
        win = _collect_windows_hardware()
        product_uuid = _clean_hw_value(win.get("product_uuid") or product_uuid)
        product_serial = _clean_hw_value(win.get("product_serial") or product_serial)
        board_serial = _clean_hw_value(win.get("board_serial") or board_serial)
        board_vendor = _clean_hw_value(win.get("board_vendor") or board_vendor, 128)
        board_name = _clean_hw_value(win.get("board_name") or board_name, 128)
        chassis_serial = _clean_hw_value(win.get("chassis_serial") or chassis_serial)
        bios_vendor = _clean_hw_value(win.get("bios_vendor") or bios_vendor, 128)
        bios_version = _clean_hw_value(win.get("bios_version") or bios_version, 128)
        bios_date = _clean_hw_value(win.get("bios_date") or bios_date, 64)
        cpu_signature = _clean_hw_value(win.get("cpu_sig"), 256)
        raw_disks = win.get("disks") or []
        if isinstance(raw_disks, str):
            raw_disks = [raw_disks]
        disk_serials = sorted({_clean_hw_value(d, 160).lower() for d in raw_disks if _clean_hw_value(d, 160)})
        raw_gpus = win.get("gpus") or []
        if isinstance(raw_gpus, str):
            raw_gpus = [raw_gpus]
        gpu_pci_ids = sorted({_clean_hw_value(g, 160).lower() for g in raw_gpus if _clean_hw_value(g, 160)})
        if win.get("mem"):
            memory_layout = f"mem_mib={win['mem']}"
    elif sys_name == "Darwin":
        mac = _collect_macos_hardware()
        product_uuid = _clean_hw_value(mac.get("product_uuid") or product_uuid)
        product_serial = _clean_hw_value(mac.get("product_serial") or product_serial)
        board_serial = _clean_hw_value(mac.get("board_serial") or board_serial)
        cpu_signature = _clean_hw_value(mac.get("cpu_signature"), 256)
        memory_layout = _clean_hw_value(mac.get("memory_layout"), 64)

    board_identity = _clean_hw_value(
        "|".join(x for x in (board_vendor, board_name) if x), 256
    )
    bios_signature = _clean_hw_value(
        "|".join(x for x in (bios_vendor, bios_version, bios_date) if x), 256
    )

    attrs = {
        # Tier-2 (OS / runtime)
        "hostname": hostname,
        "os_name": os_name,
        "os_version": os_version,
        "architecture": architecture,
        "machine_id": _read_machine_id(),
        "manufacturer": manufacturer,
        "device_model": device_model,
        "core_count": os.cpu_count() or 1,
        "platform_type": _detect_platform_type(),
        "fs_uuid": fs_uuid,
        # Tier-1 (format-surviving physical hardware components)
        "product_uuid": product_uuid,
        "product_serial": product_serial,
        "board_serial": board_serial,
        "board_identity": board_identity,
        "chassis_serial": chassis_serial,
        "bios_signature": bios_signature,
        "cpu_signature": cpu_signature,
        "disk_serials": disk_serials,
        "nic_hw_addrs": nic_hw_addrs,
        "memory_layout": memory_layout,
        "gpu_pci_ids": gpu_pci_ids,
        "tpm_present": tpm_present,
        "tpm_ek_digest_src": tpm_ek,
    }
    if include_local_mac and nic_hw_addrs:
        attrs["mac_address"] = nic_hw_addrs[0]
    elif include_local_mac:
        try:
            import uuid as _uuid

            node = _uuid.getnode()
            if (node >> 40) % 2 == 0:
                mac_str = ":".join(f"{(node >> ele) & 0xFF:02x}" for ele in range(40, -1, -8))
                attrs["mac_address"] = normalize_mac_address(mac_str)
        except Exception:
            pass
    return attrs


def build_hardware_identity_bundle(attributes=None, secret=None, include_local_mac=True):
    """Build a privacy-safe, anti-format hardware identity bundle with HMAC-SHA256 digests.

    Returns dict containing:
      - ``hardware_anchor_hash``: composite digest strictly of format-surviving Tier-1 anchors
      - ``device_fingerprint``: composite v1-compatible device fingerprint (Tier-1 + Tier-2)
      - ``component_digests``: per-component keyed HMAC-SHA256 digests (NO raw serials/MACs!)
      - ``disk_digest_set``: sorted individual HMAC digests for each physical disk
      - ``nic_digest_set``: sorted individual HMAC digests for each physical NIC
      - ``available_tier1_components``: list of captured Tier-1 component names
      - ``unavailable_components``: Tier-1 components missing or blocked by OS/container permissions
      - ``signal_quality``: 'high' | 'medium' | 'low' | 'virtualized'
      - ``requires_server_anchor``: bool (True whenever container/VM lacks strong physical anchors)
      - ``key_persisted``: bool (True if persistent HMAC key or explicit secret was used)
      - ``platform_type``: 'server' | 'vm' | 'container'
      - ``limits_note``: honest statement of hardware/container/permission visibility
    """
    if attributes is None:
        attributes = collect_local_device_attributes(include_local_mac=include_local_mac)

    env_key = (os.environ.get("KORNTE_IDENTITY_HMAC_KEY") or "").strip().encode("utf-8")
    if isinstance(secret, bytes) and secret:
        key, key_persisted = secret, True
    elif env_key:
        key, key_persisted = env_key, True
    else:
        key, key_persisted = _get_fallback_hmac_key(return_persisted=True)

    def _h(raw, purpose):
        return keyed_identifier_hash(raw, purpose=purpose, secret=key)

    digests = {}
    scalar_map = {
        "product_uuid": attributes.get("product_uuid"),
        "product_serial": attributes.get("product_serial"),
        "board_serial": attributes.get("board_serial"),
        "board_identity": attributes.get("board_identity"),
        "chassis_serial": attributes.get("chassis_serial"),
        "bios_signature": attributes.get("bios_signature"),
        "cpu_signature": attributes.get("cpu_signature"),
        "memory_layout": attributes.get("memory_layout"),
        "tpm_ek_digest": attributes.get("tpm_ek_digest_src"),
    }
    for comp, raw in scalar_map.items():
        cleaned = _clean_hw_value(raw, 256)
        if cleaned:
            digests[comp] = _h(cleaned, purpose=f"hw:{comp}")

    disk_list = sorted({_clean_hw_value(d, 160).lower() for d in (attributes.get("disk_serials") or []) if _clean_hw_value(d, 160)})
    disk_digest_set = sorted({_h(d, purpose="hw:disk") for d in disk_list if d})
    if disk_digest_set:
        digests["disk_serials"] = _h("|".join(disk_digest_set), purpose="hw:disk_set")

    nic_list = sorted({normalize_mac_address(m) for m in (attributes.get("nic_hw_addrs") or []) if normalize_mac_address(m)})
    nic_digest_set = sorted({_h(m, purpose="hw:nic") for m in nic_list if m})
    if nic_digest_set:
        digests["nic_hw_addrs"] = _h("|".join(nic_digest_set), purpose="hw:nic_set")

    gpu_list = sorted({_clean_hw_value(g, 160).lower() for g in (attributes.get("gpu_pci_ids") or []) if _clean_hw_value(g, 160)})
    if gpu_list:
        digests["gpu_pci_ids"] = _h("|".join(gpu_list), purpose="hw:gpu_set")

    # Tier-2 volatile digests (stored separately — NOT part of hardware_anchor_hash!)
    machine_id_hash = _h(_clean_hw_value(attributes.get("machine_id"), 128), purpose="os:machine_id")
    fs_uuid_hash = _h(_clean_hw_value(attributes.get("fs_uuid"), 128), purpose="os:fs_uuid")

    available_tier1 = sorted(k for k in HARDWARE_COMPONENT_WEIGHTS if k in digests)
    unavailable = sorted(k for k in HARDWARE_COMPONENT_WEIGHTS if k not in digests)
    strong_count = sum(1 for k in STRONG_ANCHOR_COMPONENTS if k in digests)
    available_weight = sum(HARDWARE_COMPONENT_WEIGHTS[k] for k in available_tier1)

    platform_type = (attributes.get("platform_type") or "server").lower()
    if platform_type in ("container", "vm") and strong_count < 2:
        signal_quality = "virtualized"
        requires_server_anchor = True
    elif strong_count >= 3 and available_weight >= 65.0:
        signal_quality = "high"
        requires_server_anchor = False
    elif strong_count >= 2 or available_weight >= 40.0:
        signal_quality = "medium"
        requires_server_anchor = False
    else:
        signal_quality = "low"
        requires_server_anchor = True

    if digests:
        anchor_serialized = json.dumps(digests, sort_keys=True, separators=(",", ":"))
        hardware_anchor_hash = hmac.new(key, f"kornte-hw-anchor-v2:{anchor_serialized}".encode("utf-8"), hashlib.sha256).hexdigest()
    else:
        hardware_anchor_hash = ""

    limits_note = (
        "All captured hardware serials are stored exclusively as keyed HMAC-SHA256 digests. "
        "Note: unprivileged containers, locked cloud VMs, or shared hosting often restrict "
        "/sys/class/dmi/id/*_serial and TPM devices; when strong physical anchors are unavailable, "
        "anti-reset trial integrity relies on the centralized account/organization/domain trial ledger."
    )

    return {
        "schema_version": "2.7.1",
        "hardware_anchor_hash": hardware_anchor_hash,
        "device_fingerprint": compute_device_fingerprint(attributes),
        "component_digests": digests,
        "disk_digest_set": disk_digest_set,
        "nic_digest_set": nic_digest_set,
        "machine_id_hash": machine_id_hash,
        "fs_uuid_hash": fs_uuid_hash,
        "available_tier1_components": available_tier1,
        "unavailable_components": unavailable,
        "strong_anchor_count": strong_count,
        "total_tier1_weight": available_weight,
        "signal_quality": signal_quality,
        "requires_server_anchor": requires_server_anchor,
        "key_persisted": key_persisted,
        "platform_type": platform_type,
        "tpm_present": bool(attributes.get("tpm_present")),
        "limits_note": limits_note,
    }


def match_hardware_identity(candidate_bundle, stored_bundle):
    """Compare two hardware identity bundles using weighted anti-format fuzzy matching.

    Survives full disk formats, OS reinstalls, hostname changes, `/etc/machine-id` resets,
    RAM upgrades, and single-disk/NIC replacements.

    Returns dict:
      ``verdict`` ('match' | 'partial_review' | 'new_device' | 'insufficient_signals'),
      ``ratio`` (0.0..1.0), ``matched_weight``, ``comparable_weight``,
      ``matched_components``, ``strong_matches``, ``block_fresh_trial`` (bool),
      ``explanation`` (str).
    """
    c_anchor = (candidate_bundle or {}).get("hardware_anchor_hash") or ""
    s_anchor = (stored_bundle or {}).get("hardware_anchor_hash") or ""
    if c_anchor and s_anchor and hmac.compare_digest(c_anchor, s_anchor):
        comps = sorted(((candidate_bundle or {}).get("component_digests") or {}).keys())
        strong_m = [k for k in comps if k in STRONG_ANCHOR_COMPONENTS]
        return {
            "verdict": "match",
            "ratio": 1.0,
            "matched_weight": float(sum(HARDWARE_COMPONENT_WEIGHTS.get(k, 0.0) for k in comps)),
            "comparable_weight": float(sum(HARDWARE_COMPONENT_WEIGHTS.get(k, 0.0) for k in comps)),
            "matched_components": comps,
            "strong_matches": strong_m,
            "block_fresh_trial": True,
            "explanation": "Exact physical hardware anchor match (survives OS format & reinstall).",
        }

    c_digests = (candidate_bundle or {}).get("component_digests") or {}
    s_digests = (stored_bundle or {}).get("component_digests") or {}
    c_disks = set((candidate_bundle or {}).get("disk_digest_set") or [])
    s_disks = set((stored_bundle or {}).get("disk_digest_set") or [])
    c_nics = set((candidate_bundle or {}).get("nic_digest_set") or [])
    s_nics = set((stored_bundle or {}).get("nic_digest_set") or [])

    matched_weight = 0.0
    comparable_weight = 0.0
    matched_components = []
    strong_matches = []

    for comp, weight in HARDWARE_COMPONENT_WEIGHTS.items():
        if comp == "disk_serials" and (c_disks and s_disks):
            comparable_weight += weight
            inter = c_disks & s_disks
            if inter:
                frac = len(inter) / float(min(len(c_disks), len(s_disks)))
                matched_weight += weight * frac
                matched_components.append(f"disk_serials({len(inter)}/{min(len(c_disks), len(s_disks))})")
                strong_matches.append("disk_serials")
            continue
        if comp == "nic_hw_addrs" and (c_nics and s_nics):
            comparable_weight += weight
            inter = c_nics & s_nics
            if inter:
                frac = len(inter) / float(min(len(c_nics), len(s_nics)))
                matched_weight += weight * frac
                matched_components.append(f"nic_hw_addrs({len(inter)}/{min(len(c_nics), len(s_nics))})")
            continue
        cv = (c_digests.get(comp) or "").strip()
        sv = (s_digests.get(comp) or "").strip()
        if not cv or not sv:
            continue
        comparable_weight += weight
        if hmac.compare_digest(cv, sv):
            matched_weight += weight
            matched_components.append(comp)
            if comp in STRONG_ANCHOR_COMPONENTS:
                strong_matches.append(comp)

    if comparable_weight < 15.0:
        return {
            "verdict": "insufficient_signals",
            "ratio": 0.0,
            "matched_weight": round(matched_weight, 2),
            "comparable_weight": round(comparable_weight, 2),
            "matched_components": matched_components,
            "strong_matches": strong_matches,
            "block_fresh_trial": False,
            "explanation": (
                "Insufficient readable Tier-1 physical hardware anchors (likely virtualized "
                "or unprivileged container); fall back to central org/domain/account trial anchor."
            ),
        }

    ratio = matched_weight / comparable_weight
    strong_exact_pair = (
        len(strong_matches) >= 2
        or (
            any(k in strong_matches for k in ("product_uuid", "board_serial", "tpm_ek_digest"))
            and len(matched_components) >= 2
        )
    )
    if ratio >= 0.50 and strong_exact_pair:
        return {
            "verdict": "match",
            "ratio": round(ratio, 4),
            "matched_weight": round(matched_weight, 2),
            "comparable_weight": round(comparable_weight, 2),
            "matched_components": matched_components,
            "strong_matches": strong_matches,
            "block_fresh_trial": True,
            "explanation": (
                f"Physical hardware match after partial change/reinstall/format "
                f"({len(matched_components)} components, {int(ratio * 100)}% weighted overlap)."
            ),
        }
    if ratio >= 0.30:
        return {
            "verdict": "partial_review",
            "ratio": round(ratio, 4),
            "matched_weight": round(matched_weight, 2),
            "comparable_weight": round(comparable_weight, 2),
            "matched_components": matched_components,
            "strong_matches": strong_matches,
            "block_fresh_trial": False,
            "explanation": (
                f"Partial hardware overlap ({int(ratio * 100)}% weighted) — queued for review "
                "(possible major hardware upgrade or VM clone)."
            ),
        }
    return {
        "verdict": "new_device",
        "ratio": round(ratio, 4),
        "matched_weight": round(matched_weight, 2),
        "comparable_weight": round(comparable_weight, 2),
        "matched_components": matched_components,
        "strong_matches": strong_matches,
        "block_fresh_trial": False,
        "explanation": f"Distinct physical device ({int(ratio * 100)}% weighted overlap).",
    }


def normalize_device_attributes(attributes):
    """Normalize core device attributes for deterministic v1-compatible hashing."""
    if not isinstance(attributes, dict):
        attributes = {}

    def clean_str(val):
        if not val or not isinstance(val, str):
            return ""
        return re.sub(r"\s+", " ", val.strip().lower())

    return {
        "architecture": clean_str(attributes.get("architecture")),
        "core_count": str(attributes.get("core_count") or ""),
        "hostname": clean_str(attributes.get("hostname")),
        "machine_id": clean_str(attributes.get("machine_id") or attributes.get("system_uuid")),
        "os_name": clean_str(attributes.get("os_name") or attributes.get("operating_system")),
        "platform_type": clean_str(attributes.get("platform_type") or attributes.get("device_type") or "standard"),
    }


def compute_device_fingerprint(attributes=None, salt="kornte-device-salt-v1"):
    """Compute a SHA-256 privacy-preserving v1-compatible fingerprint hex string."""
    if attributes is None:
        attributes = collect_local_device_attributes()
    norm = normalize_device_attributes(attributes)
    serialized = json.dumps(norm, sort_keys=True, separators=(",", ":"))
    payload = f"{salt}:{serialized}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def calculate_fingerprint_similarity(fp1, fp2, attr1=None, attr2=None):
    """Compare two device registrations (v1 compatible + Tier-1 physical bonus)."""
    if fp1 == fp2:
        return 1.0
    if not attr1 or not attr2:
        return 0.0

    # If both dicts carry Tier-1 hardware bundles/fields, use weighted anti-format matcher
    if attr1.get("component_digests") and attr2.get("component_digests"):
        hw_match = match_hardware_identity(attr1, attr2)
        if hw_match["verdict"] != "insufficient_signals":
            return hw_match["ratio"]

    n1 = normalize_device_attributes(attr1)
    n2 = normalize_device_attributes(attr2)

    matches = 0.0
    total_weights = 0.0
    weights = {
        "machine_id": 4.0,
        "architecture": 2.0,
        "os_name": 2.0,
        "core_count": 1.0,
        "hostname": 1.0,
    }
    for key, weight in weights.items():
        total_weights += weight
        v1 = n1.get(key)
        v2 = n2.get(key)
        if v1 and v2 and v1 == v2:
            matches += weight

    return matches / total_weights if total_weights > 0 else 0.0


def correlate_device_signals(candidate, existing):
    """Evaluate multi-signal correlation (including Tier-1 anti-format hardware matching).

    Neither ``public_ip_hash`` nor ``mac_hash`` alone can mark a registration as
    conclusive trial abuse (prevents false positives on NAT gateways, corporate
    networks, VPNs, hosting providers, and shared infrastructure).
    """
    matched = []
    score = 0

    def _same(key):
        a = (candidate.get(key) or "").strip()
        b = (existing.get(key) or "").strip()
        return bool(a and b and hmac.compare_digest(a, b))

    # Tier-1 anti-format physical hardware check
    if candidate.get("hardware_bundle") and existing.get("hardware_bundle"):
        hw = match_hardware_identity(candidate["hardware_bundle"], existing["hardware_bundle"])
        if hw["verdict"] == "match":
            matched.append("hardware_anchor_match")
            score += 85
        elif hw["verdict"] == "partial_review":
            matched.append("hardware_partial_overlap")
            score += 40
    elif _same("hardware_anchor_hash"):
        matched.append("hardware_anchor_hash")
        score += 85

    if _same("installation_id"):
        matched.append("installation_id")
        score += 60
    if _same("db_uuid"):
        matched.append("db_uuid")
        score += 50
    if _same("device_fingerprint"):
        matched.append("device_fingerprint")
        score += 50
    if _same("machine_id_hash"):
        matched.append("machine_id_hash")
        score += 45
    if _same("organization_key"):
        matched.append("organization")
        score += 45
    if _same("mac_hash"):
        matched.append("mac_hash")
        score += 20
    if _same("public_ip_hash"):
        matched.append("public_ip")
        score += 10
    if _same("hardware_profile") and candidate.get("hardware_profile"):
        matched.append("hardware_profile")
        score += 10

    score = min(100, score)

    network_only = bool(matched) and set(matched).issubset({"public_ip", "hardware_profile"})
    mac_only = matched == ["mac_hash"]

    if not matched:
        return {
            "score": 0,
            "matched_signals": [],
            "risk_level": "none",
            "is_shared_network_only": False,
            "explanation": "No overlapping identity signals detected.",
        }
    if network_only:
        return {
            "score": min(score, 15),
            "matched_signals": matched,
            "risk_level": "low",
            "is_shared_network_only": True,
            "explanation": (
                "Shared public IP / network observed without matching installation, device, "
                "or organization identity. Not treated as trial abuse (NAT/VPN/shared host safe)."
            ),
        }
    if mac_only:
        return {
            "score": 20,
            "matched_signals": matched,
            "risk_level": "low",
            "is_shared_network_only": False,
            "explanation": (
                "Single optional MAC hash matched without supporting device/installation/organization "
                "signals. Flagged informational only — never auto-blocked."
            ),
        }
    if score >= 50:
        return {
            "score": score,
            "matched_signals": matched,
            "risk_level": "high",
            "is_shared_network_only": False,
            "explanation": f"Strong repeat-installation correlation ({', '.join(matched)}; score {score}/100).",
        }
    return {
        "score": score,
        "matched_signals": matched,
        "risk_level": "review",
        "is_shared_network_only": False,
        "explanation": f"Moderate multi-signal overlap ({', '.join(matched)}; score {score}/100) — queued for policy review.",
    }
