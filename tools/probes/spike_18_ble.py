#!/usr/bin/env python3
"""Spike for issue #18: how does this machine's BLE stack treat the Click pucks?

Runs on any OS with Bleak (Windows is the target; macOS works, so the parsing and
the report can be trusted before they run on the machine that matters). It answers
what a script can answer:

  1. does the adapter scan at all
  2. do the pucks advertise, and does `manufacturer_data[0x094A]` identify left/right
  3. is the address stable across scans and across connects
  4. does `BleakClient.connect()` succeed without pairing, or does the stack demand it
  5. does the handshake still work: `RideOn`, a `RideOn` echo, then `ff 04 00`
  6. what arrives on `0002` after a press

It cannot answer whether the *game* holding a puck open blocks us - do that by hand,
with the game running, and record what `BleakClient` raises.

Usage:  python3 tools/probes/spike_18_ble.py [--address ADDR] [--seconds 20]
Exit:   0 the puck behaved, 1 something failed, 2 no puck found.
"""
from __future__ import annotations

import argparse
import asyncio
import platform
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from whoosh_connect.zwift import (  # noqa: E402
    ASYNC, MANUFACTURER_ID, POST_HANDSHAKE, RIDE_ON, SYNC_RX, SYNC_TX, parse_adv, parse_frame,
)

SCAN_SECONDS = 20.0
LISTEN_SECONDS = 8.0


def rule(t: str) -> None:
    print(f"\n== {t} " + "=" * max(0, 62 - len(t)))


def ok(t: str) -> None:
    print(f"  PASS  {t}")


def bad(t: str) -> None:
    print(f"  FAIL  {t}")


def note(t: str) -> None:
    print(f"        {t}")


async def scan(seconds: float) -> dict[str, tuple[object, object]]:
    """Every device the adapter reports, filtered to our manufacturer id."""
    from bleak import BleakScanner

    devices: dict[str, tuple[object, object]] = {}
    seen_count = [0]

    def cb(device, adv):
        seen_count[0] += 1
        info = parse_adv(adv.manufacturer_data)
        if info:
            devices[device.address] = (device, info)
            side = getattr(info, "side", "?")
            print(f"        {device.address}  {side:5s}  rssi {adv.rssi:4d}  "
                  f"mfr {adv.manufacturer_data[MANUFACTURER_ID].hex()}")

    print(f"  scanning {seconds:.0f}s - press a shifter button now")
    async with BleakScanner(cb):
        await asyncio.sleep(seconds)
    note(f"{seen_count[0]} devices seen in total, {len(devices)} with manufacturer id 0x094A")
    return devices


async def handshake(address: str) -> int:
    """The real session open, with every step reported. Returns a failure count."""
    from bleak import BleakClient

    failures = 0
    frames: list[bytes] = []
    rideon_echo = asyncio.Event()

    def on_notify(_char, data):
        data = bytes(data)
        frames.append(data)
        if data[:6] == RIDE_ON:
            rideon_echo.set()
        print(f"        rx {data.hex()}")

    client = BleakClient(address)
    try:
        await asyncio.wait_for(client.connect(), 30)
    except Exception as e:  # noqa: BLE001 - the point is the exception type
        bad(f"connect failed: {type(e).__name__}: {e}")
        note("on Windows, 'Element not found' or a pairing error here means the stack wants the"
             " device paired in Settings first - record the exact message")
        return 1

    try:
        ok("connected without pairing")
        await client.start_notify(ASYNC, on_notify)
        await client.start_notify(SYNC_TX, on_notify)
        ok("subscribed to both characteristics")

        await client.write_gatt_char(SYNC_RX, RIDE_ON, response=False)
        note("wrote RideOn")
        try:
            await asyncio.wait_for(rideon_echo.wait(), 6)
            ok("RideOn echoed back")
        except asyncio.TimeoutError:
            bad("no RideOn echo within 6 s")
            failures += 1

        await client.write_gatt_char(SYNC_RX, POST_HANDSHAKE, response=False)
        note(f"wrote {POST_HANDSHAKE.hex()}")

        print(f"  listening {LISTEN_SECONDS:.0f}s - press buttons on this puck now")
        frames.clear()
        await asyncio.sleep(LISTEN_SECONDS)
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            pass

    buttons = [f for f in frames if f[:2] == bytes([0x23, 0x08])]
    stopped = [f for f in frames if f[:2] == bytes([0xFF, 0x05])]
    challenge = [f for f in frames if f[:2] == bytes([0xFF, 0x03])]

    rule("what arrived")
    note(f"{len(frames)} notifications, {len(buttons)} button frames, "
         f"{len(challenge)} unlock challenge(s), {len(stopped)} stopped frame(s)")
    if buttons:
        ok("button frames are flowing")
        for f in buttons[:6]:
            parsed = parse_frame(f)
            note(f"{f.hex()}  ->  {parsed!r}")
    else:
        bad("no button frames - a press that produces nothing proves nothing if you did not press")
        failures += 1
    if challenge:
        note(f"challenge shape: {len(challenge[-1])} bytes (82 = f3=40, 94 = f3=52, 100 = f3=58;"
             f" only the last is signable)")
    return failures


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--address", help="skip scanning and use this address")
    ap.add_argument("--seconds", type=float, default=SCAN_SECONDS)
    args = ap.parse_args()

    failures = 0
    print("whoosh-connect spike #18 - how does this BLE stack treat the pucks?")
    print(f"platform: {platform.platform()}  python: {platform.python_version()}")

    rule("0. adapter")
    try:
        from bleak import BleakScanner as _S
        await asyncio.wait_for(_S.discover(timeout=3), 10)
        ok("the adapter scans")
    except Exception as e:  # noqa: BLE001
        bad(f"scan failed: {type(e).__name__}: {e}")
        note("on Windows: Bluetooth off, adapter asleep, or the WinRT backend missing")
        return 1

    address = args.address
    if not address:
        rule("1. scan")
        devices = await scan(args.seconds)
        if not devices:
            bad("no Click found")
            note("press a button on the puck: it only advertises after a press")
            return 2
        left = [a for a, (_d, i) in devices.items() if getattr(i, "side", "") == "left"]
        address = left[0] if left else next(iter(devices))
        note(f"using {address}")

        rule("2. address stability")
        devices2 = await scan(5)
        if address in devices2:
            ok(f"same address on a second scan ({address})")
        elif devices2:
            bad(f"address changed: {address} then {sorted(devices2)}")
            failures += 1
            note("randomised addresses would make silent reconnection unreliable - record this")

    rule("3. session")
    failures += await handshake(address)

    rule("verdict")
    if failures:
        print(f"  {failures} check(s) failed. Record the exact messages in issue #18.")
        return 1
    print("  the puck behaved on this stack.")
    print("  Still to do by hand: connect while MyWhoosh holds the pucks, and record what")
    print("  BleakClient raises. That case is what decides whether reconnection can be silent.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        sys.exit(130)
