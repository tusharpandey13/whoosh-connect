#!/usr/bin/env python3
"""Spike for issue #17: does this machine's network stack actually publish us?

Runs on any OS (Windows is the target, macOS works too, so the probe itself can be
trusted before it is run on the machine that matters). It answers the half of #17
that a script can answer:

  1. a Bluetooth-independent identity: which address the bridge would advertise
  2. can we bind UDP 5353 (the mDNS port) at all
  3. can the record be registered without a name collision
  4. can a *fresh* resolver find the record afterwards
  5. can a TCP client reach the port and read the opening status frame

It cannot answer the other half - whether MyWhoosh's Windows build sees and
accepts the device. That needs the game, and it is answered by watching the
bridge's log for "MyWhoosh connected (app ...)" - see the runbook.

Usage:  python3 tools/probes/spike_17_mdns.py
Exit:   0 every check passed, 1 something failed, 2 prerequisites missing.
"""
from __future__ import annotations

import asyncio
import platform
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from whoosh_connect import obc  # noqa: E402
from whoosh_connect.obc_server import (  # noqa: E402
    DEFAULT_PORT, SERVICE_TYPE, AlreadyRunning, ObcServer, PortsBusy, primary_ip,
)

TIMEOUT = 5.0


def rule(t: str) -> None:
    print(f"\n== {t} " + "=" * max(0, 62 - len(t)))


def ok(t: str) -> None:
    print(f"  PASS  {t}")


def bad(t: str) -> None:
    print(f"  FAIL  {t}")


def note(t: str) -> None:
    print(f"        {t}")


def socket_free_5353() -> tuple[bool, str]:
    """Can we share the mDNS port the way python-zeroconf does?

    5353 is normally *already held* by the OS responder (Bonjour on macOS, the
    Windows mDNS responder, avahi on Linux). zeroconf binds it with SO_REUSEADDR
    and SO_REUSEPORT for exactly that reason, so a plain bind failing means
    nothing. Only a failure with the same options zeroconf uses is a problem.
    """
    for family, addr in ((socket.AF_INET, ("0.0.0.0", 5353)), (socket.AF_INET6, ("::", 5353))):
        s = socket.socket(family, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
        try:
            s.bind(addr)
        except OSError as e:
            return False, f"{addr[0]}:5353 cannot be shared ({e.strerror or e})"
        finally:
            try:
                s.close()
            except OSError:
                pass
    return True, "5353 can be shared with the OS responder"


async def resolve_after_register(name: str) -> tuple[bool, str]:
    """Register, then look the record up with a fresh resolver that shares nothing."""
    from zeroconf import ServiceInfo, Zeroconf
    from zeroconf.asyncio import AsyncZeroconf

    ip = primary_ip()
    info = ServiceInfo(
        SERVICE_TYPE, f"{name}.{SERVICE_TYPE}", port=DEFAULT_PORT,
        addresses=[socket.inet_aton(ip)], properties=obc.txt_record(name, name),
        server=f"{name}.local.",
    )
    az = AsyncZeroconf()
    try:
        await az.async_register_service(info)
    except Exception as e:  # noqa: BLE001 - report, never crash the probe
        await az.async_close()
        return False, f"register failed: {type(e).__name__}: {e}"

    await asyncio.sleep(1.0)
    zc = Zeroconf()
    try:
        found = await asyncio.to_thread(zc.get_service_info, SERVICE_TYPE,
                                        f"{name}.{SERVICE_TYPE}", 4000)
    finally:
        zc.close()
        await az.async_unregister_service(info)
        await az.async_close()

    if not found:
        return False, "registered, but a fresh resolver could not find the record"
    if found.port != DEFAULT_PORT:
        return False, f"resolved, but on port {found.port}, not {DEFAULT_PORT}"
    if socket.inet_ntoa(found.addresses[0]) != ip:
        return False, f"resolved, but pointing at {socket.inet_ntoa(found.addresses[0])} not {ip}"
    attrs = {k.decode(): (v.decode() if v else "") for k, v in (found.properties or {}).items()}
    return True, f"resolved to {ip}:{found.port}, txt={attrs}"


async def tcp_roundtrip(port: int) -> tuple[bool, str]:
    """The game's first move: connect, get the status frame, ping, get another."""
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), TIMEOUT)
    except (OSError, asyncio.TimeoutError) as e:
        return False, f"TCP connect to 127.0.0.1:{port} failed: {e}"
    try:
        first = await asyncio.wait_for(r.readexactly(3), TIMEOUT)
        w.write(bytes([obc.MSG_PING]))
        await w.drain()
        second = await asyncio.wait_for(r.readexactly(3), TIMEOUT)
    except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError) as e:
        return False, f"connected but the protocol stalled: {e}"
    finally:
        w.close()
    if first[0] != obc.MSG_STATUS or second[0] != obc.MSG_STATUS:
        return False, f"unexpected frames: {first.hex()} then {second.hex()}"
    return True, f"status {first.hex()} on connect, {second.hex()} after ping"


def firewall_rules() -> list[str]:
    """Windows only: show any rule mentioning our port. Read-only, no admin needed."""
    if platform.system() != "Windows":
        return []
    import subprocess
    try:
        out = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", "name=all", "dir=in", "verbose"],
            capture_output=True, text=True, timeout=20,
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        return [f"could not read firewall rules: {e}"]
    hits: list[str] = []
    blocks = out.split("\n\n")
    for b in blocks:
        if str(DEFAULT_PORT) in b or "5353" in b:
            name = next((l.split(":", 1)[1].strip() for l in b.splitlines()
                         if l.startswith("Rule Name")), "?")
            action = next((l.split(":", 1)[1].strip() for l in b.splitlines()
                           if l.startswith("Action")), "?")
            hits.append(f"{name} -> {action}")
    return hits


async def main() -> int:
    failures = 0
    print("whoosh-connect spike #17 - will Windows publish us?")
    print(f"platform: {platform.platform()}  python: {platform.python_version()}")

    rule("1. identity")
    ip = primary_ip()
    print(f"  address the bridge would advertise: {ip}")
    if ip.startswith("127."):
        bad("no routable address; mDNS would point at loopback")
        failures += 1
        note("connect to Wi-Fi or Ethernet and re-run")
    else:
        ok("routable address")

    rule("2. mDNS port")
    free, msg = socket_free_5353()
    (ok if free else bad)(msg)
    if not free:
        failures += 1
        note("another responder is holding 5353 exclusively; advertising will fail")

    rule("3. register + fresh resolve")
    name = "whoosh-connect-spike"
    resolved, msg = await resolve_after_register(name)
    (ok if resolved else bad)(msg)
    if not resolved:
        failures += 1

    rule("4. TCP round trip")
    server = ObcServer(port=DEFAULT_PORT)
    try:
        port = await server.start()
    except (PortsBusy, AlreadyRunning) as e:
        bad(f"could not serve: {type(e).__name__}: {e}")
        failures += 1
        port = 0
    if port:
        ok(f"listening on {port}")
        good, msg = await tcp_roundtrip(port)
        (ok if good else bad)(msg)
        if not good:
            failures += 1
        await server.stop()

    if platform.system() == "Windows":
        rule("5. inbound firewall rules mentioning 36867 or 5353")
        hits = firewall_rules()
        if hits:
            for h in hits[:10]:
                print(f"        {h}")
        else:
            bad("no inbound rule mentions our port")
            note("the game's connection will be dropped by Windows Firewall")
            failures += 1

    rule("verdict")
    if failures:
        print(f"  {failures} check(s) failed - fix these before blaming the game")
        print("  next: docs/spikes/windows-oc-discovery.md, step 2")
        return 1
    print("  every network check passed on this machine.")
    print("  That does NOT prove MyWhoosh will see us. Do the game step:")
    print("  docs/spikes/windows-oc-discovery.md, step 3")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        sys.exit(130)
