"""
gun.py — Otter's random event "NAMI HAS A GUN EVERYONE GET DOWN", passed on to Nami so her avatar pulls a gun
and shoots at chat, and the director knows (hub `nami_gun`).

How their event works (their Streamer.bot export of 2026-10-30; the action still had the same 11 steps on 11-29):
  - The "random event timer " action picks a number; 5 is the gun. That run posts "NAMI HAS A GUN EVERYONE GET
    DOWN AND HIDE", pauses the random actions timer, turns the action "NAMI HAS A GUN EVERYONE GET DOWN - RET "
    on, waits 60 s, turns it back off and posts "Nami's tits have chilled out".
  - While it's on, every chat message runs it (a Chat Message trigger), from anyone but PeepingNami (Streamer.bot
    posts as her, so it doesn't shoot its own "nami shot ..." lines): their gun sound plays, then 1 in 3 is a hit
    ("nami shot X :( sad" and a 60 s timeout, "shot by nami"), the rest "nami shot at X and missed".

Nothing in Streamer.bot changes. This only watches the steps it reports as they run (Raw SubAction events: each
carries its action run's id and the chat message that set it off):
  - start: the step turning the gun action on (an Action State step naming it, "Enabled"), or the run's
    "NAMI HAS A GUN ..." chat message, or a shot while it wasn't on (Otter turned the action on by hand);
  - end: the step turning it off ("Disabled"), or "... chilled out", or no sign of it for a while
    (END_AFTER_S after the start, LAST_SHOT_S after the last shot);
  - a shot: the gun action's own run. Its Play sound step is the bang; its chat message ("... missed" or
    not) or its timeout step says hit or miss. A shot whose answer doesn't come within RESULT_WAIT_S goes
    without one (hit None).

Each goes to the hub as `nami_gun`:
  {"phase": "start" | "shot" | "end", "user": who was shot at ("" for start / end), "text": their message,
   "msg_id": its Twitch id, "hit": True | False | None, "at": when, "test": a made-up one (POST /gun)}
"""
import asyncio
import re
import time
from typing import Dict, Optional

GUN = re.compile(r"has\s+a\s+gun", re.I)          # the gun action's name, and the event's first chat message
CHILLED = re.compile(r"chilled\s+out", re.I)        # the event's last chat message
ON = re.compile(r"\benabled?\b", re.I)
OFF = re.compile(r"\bdisabled?\b", re.I)
MISSED = re.compile(r"\bmissed\b", re.I)
PLAY_SOUND, TWITCH_MESSAGE, TIMEOUT, ACTION_STATE = 1, 10, 20, 1004    # Streamer.bot's sub-action types
RESULT_WAIT_S = 0.4
END_AFTER_S = 75.0          # their event lasts 60 s
LAST_SHOT_S = 20.0          # turned on by hand: it's over this long after the last shot


class GunRelay:
    def __init__(self, hub, me: str = "PeepingNami"):
        self.hub = hub
        self.me = (me or "").lower()               # Streamer.bot's account, config.ME (their action never shoots her)
        self.on = False
        self.since = 0.0
        self.last_shot = 0.0
        self.pending: Dict[str, dict] = {}         # run id -> a shot waiting for its hit / miss
        self.done: Dict[str, float] = {}           # run ids already sent (a hit's timeout step comes after its message)
        self.stats = {"gun_on": False, "gun_shots": 0, "gun_hits": 0, "last_gun": None}
        self._ender: Optional[asyncio.Task] = None
        self._by_hand: Optional[list] = None       # while by_hand runs: the events it made, for it to send

    # ── Streamer.bot's events ──────────────────────────────────────────────
    def on_event(self, source, type_, data):
        if (source or "").lower() != "raw" or type_ != "SubAction" or not isinstance(data, dict):
            return
        kind = data.get("type")
        name = str(data.get("name") or "")
        args = data.get("arguments") if isinstance(data.get("arguments"), dict) else {}
        parent = str(data.get("parentName") or args.get("actionName") or "")
        if GUN.search(parent):                                  # the gun action's own run: a shot
            self._shot_step(kind, name, args, str(data.get("id") or args.get("runningActionId") or ""))
        elif kind == ACTION_STATE and GUN.search(name):         # the event's run turning the gun action on / off
            if OFF.search(name):
                self.end("turned off")
            elif ON.search(name):
                self.start("turned on")
        elif kind == TWITCH_MESSAGE and GUN.search(name):
            self.start("announced")
        elif kind == TWITCH_MESSAGE and CHILLED.search(name) and self.on:
            self.end("chilled out")

    def _shot_step(self, kind, name, args, run):
        if not run or run in self.done:
            return
        user = str(args.get("user") or args.get("userName") or "").strip()
        if not user or user.lower() == self.me:
            return
        if kind == PLAY_SOUND:
            if run not in self.pending:
                self.pending[run] = {"user": user, "text": str(args.get("message") or args.get("rawInput") or "").strip(),
                                     "msg_id": str(args.get("msgId") or ""), "at": time.time()}
                asyncio.get_running_loop().call_later(RESULT_WAIT_S, self._give_up, run)
        elif kind == TWITCH_MESSAGE:
            self._answer(run, user, args, hit=not MISSED.search(name))
        elif kind == TIMEOUT:
            self._answer(run, user, args, hit=True)

    def _answer(self, run, user, args, hit):
        shot = self.pending.pop(run, None) or {"user": user, "text": str(args.get("message") or "").strip(),
                                               "msg_id": str(args.get("msgId") or ""), "at": time.time()}
        self._shoot(run, shot, hit)

    def _give_up(self, run):
        shot = self.pending.pop(run, None)
        if shot:
            self._shoot(run, shot, None)

    def _shoot(self, run, shot, hit):
        self.done[run] = time.time()
        if len(self.done) > 500:
            cut = time.time() - 600
            self.done = {r: t for r, t in self.done.items() if t > cut}
        if not self.on:
            self.start("a shot")
        self.shot(shot["user"], shot["text"], shot["msg_id"], hit)

    # ── what Nami gets ─────────────────────────────────────────────────────
    def start(self, why: str, test: bool = False) -> dict:
        if self.on:
            return {}
        self.on, self.since, self.last_shot = True, time.time(), 0.0
        self.stats["gun_on"] = True
        print(f"🔫 [Streamer.bot] Nami has a gun ({why})", flush=True)
        self._arm_ender()
        return self._send({"phase": "start", "user": "", "text": "", "msg_id": "", "hit": None, "test": test})

    def shot(self, user: str, text: str = "", msg_id: str = "", hit=None, test: bool = False) -> dict:
        if not self.on:
            self.start("a shot", test)
        self.last_shot = time.time()
        self.stats["gun_shots"] += 1
        self.stats["gun_hits"] += 1 if hit else 0
        print(f"🔫 [Streamer.bot] shot at {user}: {'hit' if hit else 'missed' if hit is False else '?'}", flush=True)
        self._arm_ender()
        return self._send({"phase": "shot", "user": user, "text": text[:300], "msg_id": msg_id, "hit": hit, "test": test})

    def end(self, why: str, test: bool = False) -> dict:
        if not self.on:
            return {}
        self.on = False
        self.stats["gun_on"] = False
        if self._ender:
            self._ender.cancel()
            self._ender = None
        print(f"🔫 [Streamer.bot] Nami's gun is away ({why})", flush=True)
        return self._send({"phase": "end", "user": "", "text": "", "msg_id": "", "hit": None, "test": test})

    def _arm_ender(self):
        if self._ender:
            self._ender.cancel()
        self._ender = asyncio.get_running_loop().create_task(self._end_later())

    async def _end_later(self):
        while self.on:
            now = time.time()
            due = max(self.since + END_AFTER_S, (self.last_shot + LAST_SHOT_S) if self.last_shot else 0)
            if now >= due:
                self._ender = None
                self.end("no sign of it for a while")
                return
            await asyncio.sleep(due - now + 0.05)

    async def by_hand(self, phase: str, user: str = "", text: str = "", hit=None):
        """One phase made up, as a test (POST /gun; phase "start" | "shot" | "end"): (the event, {} when it was already
        on / off; whether the hub took everything it sent: a shot while it's off sends a start first). Sent here,
        waiting for the hub's answer, so the route says what really happened (12-12: it said ok whenever the hub was
        connected)."""
        self._by_hand = []
        try:
            e = (self.start("by hand", test=True) if phase == "start" else
                 self.shot(user, text, "", hit, test=True) if phase == "shot" else self.end("by hand", test=True))
        finally:
            made, self._by_hand = self._by_hand, None
        # (all sent before any answer is awaited: each send queues its packet at once, so they go out back to
        # back, in order; one at a time let another gun event land between a start and its shot, 12-13)
        sent = await asyncio.gather(*(self.hub.send("nami_gun", m, ack=True) for m in made))
        return e, bool(sent) and all(sent)

    def _send(self, e: dict) -> dict:
        e = {**e, "at": time.time()}
        self.stats["last_gun"] = {"phase": e["phase"], "user": e["user"], "hit": e["hit"], "at": e["at"]}
        if self._by_hand is not None:
            self._by_hand.append(e)                 # (by_hand sends it, waiting for the hub's answer)
        else:
            asyncio.get_running_loop().create_task(self.hub.send("nami_gun", e))
        return e
