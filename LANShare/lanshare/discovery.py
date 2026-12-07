"""Auto-discovery of connected PCs using UDP broadcast + multicast + active probes.

* A running **Receiver** announces itself every ~1.5 s on every physical interface
  and also replies directly (unicast) to any discovery probe it hears.
* A **Sender** listens for beacons AND sends active probes so asymmetric firewalls
  (where the Sender's Windows Firewall allows replies to outbound UDP probes)
  still discover the Receiver immediately.

Because beacons are sent on each interface (including the 169.254.x.x addresses
Windows assigns on a bare Ethernet cable), nobody has to type or configure an IP.
"""
from __future__ import annotations

import json
import socket
import struct
import threading
import time
import uuid
from dataclasses import dataclass, field

from .config import (APP_NAME, BEACON_INTERVAL, DISCOVERY_MULTICAST,
                     DISCOVERY_PORT, PEER_EXPIRY, PROTOCOL_VERSION,
                     TRANSFER_PORT)
from .netutil import is_this_pc, local_interfaces, matching_interface


@dataclass
class Peer:
    id: str
    name: str
    ip: str
    port: int
    last_seen: float = field(default_factory=time.monotonic)
    via: str = ""
    local_override: bool | None = None

    @property
    def is_local(self) -> bool:
        if self.local_override is not None:
            return self.local_override
        return is_this_pc(self.ip)

    @property
    def label(self) -> str:
        if self.is_local:
            return f"{self.name} (this PC)  -  {self.ip}"
        tag = f" ({self.via})" if self.via else ""
        return f"{self.name}  -  {self.ip}{tag}"


class Discovery:
    def __init__(self, device_name: str, transfer_port: int = TRANSFER_PORT,
                 discovery_port: int = DISCOVERY_PORT):
        self.device_name = device_name
        self.transfer_port = transfer_port
        self.discovery_port = discovery_port
        self.instance_id = uuid.uuid4().hex
        self.listen_error: str | None = None
        self._peers: dict[str, Peer] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._listening = False
        self._announcing = False
        self._listen_sock: socket.socket | None = None
        self._send_lock = threading.Lock()

    # ------------------------------------------------------------- control
    def start_listening(self) -> None:
        if self._listening:
            return
        self._listening = True
        self._stop.clear()
        t = threading.Thread(target=self._listen_loop, name="lanshare-discover", daemon=True)
        t.start()
        self._threads.append(t)

    def start_announcing(self) -> None:
        if self._announcing:
            return
        self._announcing = True
        self._stop.clear()
        t = threading.Thread(target=self._announce_loop, name="lanshare-announce", daemon=True)
        t.start()
        self._threads.append(t)

    def stop_announcing(self) -> None:
        self._announcing = False

    def stop(self) -> None:
        self._stop.set()
        self._listening = False
        self._announcing = False
        sock = self._listen_sock
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        for t in self._threads:
            t.join(timeout=2)
        self._threads.clear()

    def peers(self, include_local: bool = True) -> list[Peer]:
        now = time.monotonic()
        with self._lock:
            for key in [k for k, p in self._peers.items() if now - p.last_seen > PEER_EXPIRY]:
                del self._peers[key]
            items = list(self._peers.values())
        if not include_local:
            items = [p for p in items if not p.is_local]

        def sort_key(p: Peer):
            iface = matching_interface(p.ip)
            kind_rank = 0 if (iface and iface.kind == "ethernet") else (
                1 if (iface and iface.kind == "lan") else (
                2 if (iface and iface.kind == "wifi") else 3))
            return (p.is_local, kind_rank, p.name.lower(), p.ip)

        return sorted(items, key=sort_key)

    def probe_now(self) -> None:
        """Send an active discovery probe on all LAN interfaces (non-blocking)."""
        threading.Thread(target=self._send_probe, name="lanshare-probe", daemon=True).start()

    # ----------------------------------------------------------- packets
    def _beacon(self) -> bytes:
        ifaces = local_interfaces(include_virtual=False) or local_interfaces(include_virtual=True)
        return json.dumps({
            "app": APP_NAME,
            "v": PROTOCOL_VERSION,
            "type": "beacon",
            "id": self.instance_id,
            "name": self.device_name,
            "port": self.transfer_port,
            "ips": [i.ip for i in ifaces],
        }).encode("utf-8")

    def _probe_packet(self) -> bytes:
        return json.dumps({
            "app": APP_NAME,
            "v": PROTOCOL_VERSION,
            "type": "probe",
            "id": self.instance_id,
            "name": self.device_name,
        }).encode("utf-8")

    def _broadcast_packet(self, payload: bytes, include_loopback: bool = False) -> None:
        ifaces = local_interfaces(include_virtual=False)
        if not ifaces:
            ifaces = local_interfaces(include_virtual=True)

        # 1) Send from our bound listen socket so stateful firewalls allow replies back to it
        ls = self._listen_sock
        if ls is not None:
            with self._send_lock:
                for dst in {i.broadcast for i in ifaces} | {"255.255.255.255", DISCOVERY_MULTICAST}:
                    try:
                        ls.sendto(payload, (dst, self.discovery_port))
                    except OSError:
                        pass

        # 2) Also bind per-interface so multi-NIC hosts (Wi-Fi + Ethernet cable) send out EVERY NIC
        targets: list[tuple[str, str, bool]] = []
        if include_loopback:
            targets.append(("", "127.0.0.1", False))
        for iface in ifaces:
            targets.append((iface.ip, iface.broadcast, False))
            targets.append((iface.ip, "255.255.255.255", False))
            targets.append((iface.ip, DISCOVERY_MULTICAST, True))

        for src_ip, dst, is_mcast in targets:
            s = None
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                if is_mcast and src_ip:
                    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(src_ip))
                    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
                if src_ip:
                    s.bind((src_ip, 0))
                s.sendto(payload, (dst, self.discovery_port))
            except OSError:
                pass
            finally:
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass

    def _send_probe(self) -> None:
        self._broadcast_packet(self._probe_packet(), include_loopback=False)

    # ----------------------------------------------------------- announcer
    def _announce_loop(self) -> None:
        while not self._stop.is_set() and self._announcing:
            self._broadcast_packet(self._beacon(), include_loopback=True)
            self._stop.wait(BEACON_INTERVAL)

    # ------------------------------------------------------------ listener
    def _join_multicast(self, sock: socket.socket) -> None:
        mcast_bytes = socket.inet_aton(DISCOVERY_MULTICAST)
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                            struct.pack("=4s4s", mcast_bytes, socket.inet_aton("0.0.0.0")))
        except OSError:
            pass
        for iface in local_interfaces(include_virtual=False):
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                                struct.pack("=4s4s", mcast_bytes, socket.inet_aton(iface.ip)))
            except OSError:
                pass

    def _listen_loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", self.discovery_port))
        except OSError as exc:
            self.listen_error = f"Auto-discovery unavailable: {exc}"
            sock.close()
            return
        self._join_multicast(sock)
        self._listen_sock = sock
        sock.settimeout(0.5)
        self.probe_now()
        while not self._stop.is_set() and self._listening:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            self._handle(data, addr)
        self._listen_sock = None
        try:
            sock.close()
        except OSError:
            pass

    def _reply_unicast(self, addr: tuple[str, int]) -> None:
        data = self._beacon()
        targets = {addr, (addr[0], self.discovery_port)}
        ls = self._listen_sock
        if ls is not None:
            with self._send_lock:
                for dst in targets:
                    try:
                        ls.sendto(data, dst)
                    except OSError:
                        pass

    def _handle(self, data: bytes, addr: tuple[str, int]) -> None:
        ip = addr[0]
        try:
            msg = json.loads(data.decode("utf-8"))
            if msg.get("app") != APP_NAME:
                return
            pid = str(msg["id"])
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            return

        if msg.get("type") == "probe":
            if pid != self.instance_id and self._announcing:
                self._reply_unicast(addr)
            return

        try:
            name, port = str(msg["name"]), int(msg["port"])
        except (ValueError, KeyError, TypeError):
            return

        iface = matching_interface(ip)
        # Skip packets from virtual switches that don't match any local interface when we
        # already have a reachable interface for the same peer, or vice-versa.
        via = iface.short_tag if iface else ""
        is_self_instance = (pid == self.instance_id)
        now = time.monotonic()

        with self._lock:
            if ip.startswith("127."):
                # Hide 127.0.0.1 if we already know a real LAN address for this instance
                if any(p.id == pid and not p.ip.startswith("127.") for p in self._peers.values()):
                    return
            else:
                # Remove any stale 127.0.0.1 duplicate for this same instance
                for k in [k for k, p in self._peers.items()
                          if p.id == pid and p.ip.startswith("127.")]:
                    del self._peers[k]
                # If this IP is on a virtual adapter with no matching local subnet, skip if a
                # same-subnet peer entry already exists for this instance.
                if iface is None and any(
                    p.id == pid and matching_interface(p.ip) is not None
                    for p in self._peers.values()
                ):
                    return

            key = f"{pid}@{ip}"
            self._peers[key] = Peer(
                id=pid, name=name, ip=ip, port=port, last_seen=now,
                via=via, local_override=True if is_self_instance else None,
            )
