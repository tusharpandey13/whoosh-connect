# Spike: how Windows BLE treats the Click pucks

Issue: [#18](https://github.com/tusharpandey13/whoosh-connect/issues/18)
Time: about 20 minutes with a puck awake. Hardware: Windows PC with Bluetooth, one Click v2.
Do this **after** [#17](windows-oc-discovery.md) passes — if the game cannot see the adapter's
advertisement, the BLE details are academic.

## Why this can invalidate the design

The app feels effortless on macOS because the link re-opens silently: scan, match the manufacturer id,
connect, handshake, done. WinRT is stricter. If it insists on pairing, or hands out a new address every
reconnect, or refuses `connect()` while the game holds a device, then "it just reconnects" is not true
on Windows and the menu-bar model has to change (for example: show the pairing step, or stop
auto-reconnecting and wait for a button press).

Answer these four, in order. The probe answers the first two.

## Step 1 — probe

```bat
.venv\Scripts\pip install -e .
.venv\Scripts\python tools\probes\spike_18_ble.py
```

Press a shifter button when it says to scan. Exit 0 means the puck behaved; exit 2 means it was never
found, and the message says why.

What it checks: the adapter scans; the puck advertises with manufacturer id `0x094A`; `parse_adv`
identifies left vs right; the address survives a second scan; `connect()` succeeds **without
pairing**; `RideOn` is echoed; `ff 04 00` goes out; and button frames (`23 08 …`) arrive on `0002`
when you press.

It also reports any `ff 03` challenge shape it sees (`82` / `94` / `100` bytes) — useful for
[#19](https://github.com/tusharpandey13/whoosh-connect/issues/19), which is why the shape is worth
recording even though the unlock itself is out of scope.

## Step 2 — pairing, by hand

If `connect()` failed in step 1, try once more with the puck paired in Windows Settings →
Bluetooth & devices → Add device, then re-run. Record which of the two works:

- connects unpaired → nothing to do, the app stays frictionless
- needs pairing → the app must show a pairing step in onboarding ([#8](https://github.com/tusharpandey13/whoosh-connect/issues/8)), and re-pairing after a puck's battery change is a support case

## Step 3 — with the game running

The case that decides whether reconnection can be silent:

1. Start the bridge and let MyWhoosh connect to it.
2. Stop only the bridge (Ctrl-C), leave the game open.
3. Start the bridge again and watch the reconnect.

Record what happens. If `BleakClient.connect()` raises because the game still holds the puck, write
down the exact exception — the class name matters, not the traceback.

## Step 4 — three reconnects

Press a button, let it connect, stop the bridge, repeat three times. Record:

- whether the address changes each time (`AA:BB:…` vs a new value)
- whether the second and third connects are slower than the first
- any notification that arrives *before* the handshake (a stale `ff 05 00 ea 05` from the previous boot)

## What to put in the issue

Windows version and network profile, adapter name and driver version, MyWhoosh version, the probe
output, and the answer to each of the four questions above. Then the Windows decision is a table, not
an argument.
