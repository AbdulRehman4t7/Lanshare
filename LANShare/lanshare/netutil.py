"""Local network helpers: find this PC's IPv4 addresses, broadcast targets, and firewall checks.

A direct Ethernet cable between two PCs usually gives both of them an
"automatic private" address (169.254.x.x, a.k.a. APIPA / link-local).  That is
why LANShare can work with *zero IP configuration*: discovery packets are
broadcast on every interface, including link-local ones.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

try:  # psutil gives exact netmasks; everything still works without it
    import psutil  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    psutil = None

_VIRTUAL_KEYWORDS = (
    "vethernet", "hyper-v", "virtual", "vmware", "vbox", "wsl", "docker",
    "loopback", "npcap", "teredo", "isatap", "bluetooth", "tailscale",
    "zerotier", "hamachi", "radmin", "vpn", "tap-", "tun", "wg",
)
_WIFI_KEYWORDS = ("wi-fi", "wifi", "wlan", "wireless")
_ETH_KEYWORDS = ("ethernet", "eth", "en", "lan", "realtek", "gigabit", "pcie")


def _classify_interface(name: str, ip: str) -> tuple[str, bool]:
    low = name.lower()
    if any(k in low for k in _VIRTUAL_KEYWORDS):
        return "virtual", True
    if any(k in low for k in _WIFI_KEYWORDS):
        return "wifi", False
    if any(k in low for k in _ETH_KEYWORDS) or ip.startswith("169.254."):
        return "ethernet", False
    return "lan", False


@dataclass(frozen=True)
class Interface:
    name: str
    ip: str
    netmask: str
    kind: str = "lan"          # "ethernet" | "wifi" | "lan" | "virtual"
    is_virtual: bool = False

    @property
    def broadcast(self) -> str:
        try:
            net = ipaddress.IPv4Network(f"{self.ip}/{self.netmask}", strict=False)
            return str(net.broadcast_address)
        except ValueError:
            return "255.255.255.255"

    @property
    def is_link_local(self) -> bool:
        return self.ip.startswith("169.254.")

    @property
    def short_tag(self) -> str:
        tags = []
        if self.kind == "ethernet":
            tags.append("Ethernet")
        elif self.kind == "wifi":
            tags.append("Wi-Fi")
        elif self.is_virtual:
            tags.append("Virtual")
        if self.is_link_local:
            tags.append("auto IP")
        return ", ".join(tags)

def hostname() -> str:
    try:
        return socket.gethostname() or "This PC"
    except OSError:
        return "This PC"


def _windows_ipconfig_interfaces() -> list[Interface]:
    """Parse `ipconfig` on Windows when psutil is unavailable (works offline, finds 169.254.x.x)."""
    if not sys.platform.startswith("win"):
        return []
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        res = subprocess.run(["ipconfig"], capture_output=True, text=True,
                             timeout=3, creationflags=flags)
        out = res.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return []

    found: list[Interface] = []
    cur_name = "LAN"
    cur_ip: str | None = None
    cur_mask: str | None = None

    def flush():
        nonlocal cur_ip, cur_mask
        if cur_ip and not cur_ip.startswith("127.") and cur_ip != "0.0.0.0":
            mask = cur_mask or ("255.255.0.0" if cur_ip.startswith("169.254.") else "255.255.255.0")
            kind, is_virt = _classify_interface(cur_name, cur_ip)
            found.append(Interface(cur_name, cur_ip, mask, kind, is_virt))
        cur_ip = cur_mask = None

    for raw in out.splitlines():
        line = raw.rstrip()
        if not line:
            continue
        if not line[0].isspace() and line.endswith(":"):
            flush()
            cur_name = line[:-1].strip()
            for prefix in ("Ethernet adapter ", "Wireless LAN adapter ", "Unknown adapter "):
                if cur_name.startswith(prefix):
                    cur_name = cur_name[len(prefix):]
                    break
            continue
        m_ip = re.search(r"IPv4 Address[^:]*:\s*([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)", line)
        if m_ip:
            cur_ip = m_ip.group(1)
            continue
        m_mask = re.search(r"Subnet Mask[^:]*:\s*([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)", line)
        if m_mask:
            cur_mask = m_mask.group(1)
    flush()
    return found


def local_interfaces(include_virtual: bool = True) -> list[Interface]:
    """All non-loopback IPv4 interfaces that are up, sorted with physical Ethernet first."""
    found: list[Interface] = []
    if psutil is not None:
        try:
            stats = psutil.net_if_stats()
            for name, addrs in psutil.net_if_addrs().items():
                if name in stats and not stats[name].isup:
                    continue
                for a in addrs:
                    ip = a.address
                    if (a.family == socket.AF_INET and ip
                            and not ip.startswith("127.") and ip != "0.0.0.0"):
                        mask = a.netmask or ("255.255.0.0" if ip.startswith("169.254.") else "255.255.255.0")
                        kind, is_virt = _classify_interface(name, ip)
                        found.append(Interface(name, ip, mask, kind, is_virt))
        except Exception:
            found = []
    if not found:
        found = _windows_ipconfig_interfaces()
    if not found:  # last-resort generic fallback
        ips: set[str] = set()
        try:
            ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
        except OSError:
            pass
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ips.add(info[4][0])
        except OSError:
            pass
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
            s.close()
        except OSError:
            pass
        for ip in sorted(ips):
            if ip and not ip.startswith("127.") and ip != "0.0.0.0":
                mask = "255.255.0.0" if ip.startswith("169.254.") else "255.255.255.0"
                kind, is_virt = _classify_interface("lan", ip)
                found.append(Interface("lan", ip, mask, kind, is_virt))

    order = {"ethernet": 0, "lan": 1, "wifi": 2, "virtual": 3}
    found.sort(key=lambda i: (order.get(i.kind, 1), not i.is_link_local, i.ip))
    if not include_virtual:
        return [i for i in found if not i.is_virtual]
    return found


def local_ips(include_virtual: bool = True) -> list[str]:
    return [i.ip for i in local_interfaces(include_virtual=include_virtual)]


def is_this_pc(ip: str) -> bool:
    return ip.startswith("127.") or ip in local_ips(include_virtual=True)


def same_subnet(ip1: str, ip2: str, netmask: str) -> bool:
    try:
        n1 = ipaddress.IPv4Network(f"{ip1}/{netmask}", strict=False)
        n2 = ipaddress.IPv4Network(f"{ip2}/{netmask}", strict=False)
        return n1.network_address == n2.network_address
    except ValueError:
        return False


def matching_interface(peer_ip: str) -> Interface | None:
    """Return the local Interface on the same IPv4 subnet as `peer_ip`, if any."""
    for iface in local_interfaces(include_virtual=True):
        if same_subnet(iface.ip, peer_ip, iface.netmask):
            return iface
    return None


def describe_link() -> str:
    """Human readable one-liner for the status bar."""
    ifaces = local_interfaces(include_virtual=False)
    if not ifaces:
        ifaces = local_interfaces(include_virtual=True)
    if not ifaces:
        return "No network connection - plug in the LAN cable"
    parts = []
    for i in ifaces:
        tag = f" ({i.short_tag})" if i.short_tag else ""
        parts.append(f"{i.ip}{tag}")
    return "This PC: " + "  |  ".join(parts)


# ----------------------------------------------------------------- Windows firewall
def firewall_rules_ok() -> bool | None:
    """Return True if LANShare inbound firewall rules exist on Windows, False if missing, None if N/A."""
    if not sys.platform.startswith("win"):
        return None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        for rule in ("LANShare TCP 50506", "LANShare UDP 50505"):
            res = subprocess.run(
                ["netsh", "advfirewall", "firewall", "show", "rule", f"name={rule}"],
                capture_output=True, text=True, timeout=2, creationflags=flags)
            if res.returncode != 0:
                return False
        return True
    except (OSError, subprocess.SubprocessError):
        return None


def install_firewall_rules_elevated() -> tuple[bool, str]:
    """Prompt UAC on Windows to add inbound TCP 50506 + UDP 50505 firewall rules."""
    if not sys.platform.startswith("win"):
        return False, "Automatic firewall setup is only needed on Windows."
    try:
        import ctypes
        exe = sys.executable
        root_dir = Path(__file__).resolve().parent.parent
        bat = root_dir / "setup_firewall.bat"
        cmds = [
            'netsh advfirewall firewall delete rule name="LANShare TCP 50506" >nul 2>&1',
            'netsh advfirewall firewall delete rule name="LANShare UDP 50505" >nul 2>&1',
            'netsh advfirewall firewall add rule name="LANShare TCP 50506" dir=in action=allow protocol=TCP localport=50506 profile=any',
            'netsh advfirewall firewall add rule name="LANShare UDP 50505" dir=in action=allow protocol=UDP localport=50505 profile=any',
        ]
        if os.path.isfile(exe):
            cmds.append('netsh advfirewall firewall delete rule name="LANShare App" >nul 2>&1')
            cmds.append(f'netsh advfirewall firewall add rule name="LANShare App" dir=in action=allow program="{exe}" profile=any')
        arg = "/c " + " & ".join(cmds)
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", arg, str(root_dir), 0)
        if int(ret) <= 32:
            hint = f"Run {bat} as Administrator." if bat.exists() else "Allow TCP 50506 and UDP 50505 in Windows Firewall."
            return False, f"Elevation cancelled or failed. {hint}"
        return True, "Firewall prompt launched. Click Yes to allow LANShare on all networks."
    except Exception as exc:
        return False, f"Could not launch firewall setup: {exc}"
