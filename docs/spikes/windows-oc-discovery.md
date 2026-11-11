# Spike: does MyWhoosh on Windows accept the OpenBikeControl advertisement?

Issue: [#17](https://github.com/tusharpandey13/whoosh-connect/issues/17)
Time: about 30 minutes. Hardware: a Windows PC with Bluetooth, the Click pucks, MyWhoosh.

This decides whether the Windows port happens at all. The macOS build of the game accepts a
locally advertised OpenBikeControl device; nothing guarantees the Windows build does, because the
two clients differ in how they discover the service and in what they do with the frame set. Answer
this before any Windows packaging work.

## What counts as an answer

Not "it looked right on screen". The bridge logs every client that connects and every app-info
handshake, so there are three distinguishable outcomes and only the first is a pass:

| what the log says | what it means |
|---|---|
| `MyWhoosh connected (app … v…, supports: …)` **and** a press moves the gear counter | **PASS.** The game saw the advertisement, accepted the handshake, and acts on the frames. |
| `app connected from (…)` but never the `MyWhoosh connected` line | **PARTIAL.** mDNS works; the handshake or the button list is being rejected. Keep the raw bytes. |
| no `app connected` line at all, while the probe passes | **FAIL (visibility).** The game is not seeing the advertisement. See the branch below. |

If the probe fails, stop: you are debugging Windows networking, not the game.

## Step 1 — probe the machine

Copy `tools/probes/spike_17_mdns.py` to the PC (or clone the repo) and run it:

```bat
py -3 -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\python tools\probes\spike_17_mdns.py
```

Five checks: a routable address, 5353 shareable, the record resolvable by a fresh resolver, a TCP
round trip, and any inbound firewall rule mentioning our port.

Exit 0 means the network stack is not the problem. Exit 1 means it is, and the message names which
check failed.

## Step 2 — start the bridge

```bat
.venv\Scripts\whoosh-connect run -v
```

Press a shifter button to wake a puck. Wait for the line about the puck connecting. Leave this
window open and visible; it is the evidence.

## Step 3 — try it in the game

1. Open MyWhoosh, go to the connection/sensor screen.
2. Tap the **OpenBikeControl** icon.
3. Look for **whoosh-connect** in the list. Give it 20 seconds - mDNS is not instant.
4. If it appears, connect it.
5. Ride, and press `+` / `−` on the shifter a few times.

Record, for each press, whether the gear counter moved.

## Step 4 — record the result

Copy these into the issue:

- Windows version (`winver`), and whether the network profile is **Private** or **Public**
  (Settings → Network & Internet → your connection). Firewall rules are per-profile, and a Public
  profile silently blocks discovery - this is the most common cause of a FAIL here.
- Bluetooth adapter name and driver version (Device Manager → Bluetooth).
- MyWhoosh version.
- Which row of the table above you got.
- The log, from `Click connected` to the last press, **with the token redacted** if any appears.

## If it fails on visibility

In this order, cheapest first:

1. **Network profile.** Set the connection to Private if it is Public, then retry. Re-run the probe
   first; its firewall check reads the same rules Windows will apply.
2. **Firewall rule.** Add an inbound TCP rule for the port the log reports (default 36867), scoped to
   the python executable, for the profile in use. Retry.
3. **Loopback vs LAN.** If the game is on the same PC, confirm it resolves `whoosh-connect.local`
   and not only the service record. `Resolve-DnsName -Name whoosh-connect.local -Type A` is a quick
   check (the record is published by our process, so it only answers while the bridge runs).
4. **Second responder.** If the probe's 5353 check fails, something holds the port exclusively.
   Identify it (`netstat -ano | findstr 5353`) and stop it.
5. **Different discovery entirely.** If mDNS is visibly published on the network and the game still
   cannot see it - check from a phone with an mDNS browser app - then the Windows client is not
   using mDNS for OpenBikeControl. That is a `wontfix` for this design and the answer is no.

## If it passes

Windows is real. Then, in order: #18 (BLE stack behaviour), #14 (ship the firewall rule),
#11/#12 (portability), #15 (installer), #16 (signing and AV).

## If it fails

Record the evidence in the issue and close the Windows track with a note. The macOS app work is
unaffected: #1–#10 do not touch the network beyond `localhost`.
