"""macOS key injection via osascript.

Two uses: the whole output with ``run --sink keyboard``, and steering next to
OpenBikeControl (``steer_keys``). MyWhoosh 6.4 acts on OBC shift ids only and
ignores OBC steer/nav/camera ids, but it steers on held A/D keys (12-Dec-2026).
"""
from __future__ import annotations

import asyncio
import logging
import re
import subprocess

from . import messages

log = logging.getLogger(__name__)
_FRONT = 'tell application "System Events" to get name of first application process whose frontmost is true'


class KeyboardSink:
    def __init__(self, runner=subprocess.run, frontmost=None, only=None):
        self._run = runner
        self._frontmost = frontmost or self._osa_frontmost
        self._only = only  # Action -> bool; None = every action with a key
        self._denied_warned = False

    def _osa(self, script: str):
        return self._run(["osascript", "-e", script], capture_output=True, text=True, timeout=5)

    def _osa_frontmost(self) -> str:
        return (self._osa(_FRONT).stdout or "").strip()

    def _press(self, script: str) -> None:
        r = self._osa(script)
        if getattr(r, "returncode", 0) and not self._denied_warned:
            self._denied_warned = True
            log.info("details: osascript: %s", (getattr(r, "stderr", "") or "").strip())
            log.warning(messages.KEYS_DENIED.text)

    def _send_sync(self, changes) -> None:
        for a, down in changes:
            if self._only is not None and not self._only(a):
                continue
            if not a.key or not re.fullmatch(r"[a-z0-9]", a.key):
                log.debug("no keyboard key for %s", a.name)
                continue
            if not a.hold and not down:
                continue  # taps fire on press only
            # never skip a key-up: that would leave the key stuck down
            if down and "mywhoosh" not in self._frontmost().lower():
                log.warning("MyWhoosh not frontmost; dropped %s", a.name)
                continue
            verb = "keystroke" if not a.hold else ("key down" if down else "key up")
            self._press(f'tell application "System Events" to {verb} "{a.key}"')

    async def send(self, changes):
        # osascript takes ~100 ms; off the event loop so OBC frames and pings are not held up.
        # Frames are processed one at a time, so key down/up order is kept.
        await asyncio.to_thread(self._send_sync, changes)

    async def status(self, battery, connected):
        pass

    async def close(self):
        pass


def steer_keys(**kw) -> KeyboardSink:
    """Held-key steering (A/D) to run next to the OBC sink."""
    return KeyboardSink(only=lambda a: a.hold, **kw)
