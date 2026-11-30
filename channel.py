"""
channel.py — Nami changes the stream's title and game herself, through Otter's two Streamer.bot actions
in his "Nami's Toys" group: "Nami Change Title" and "Nami Set Game" (2026-11-29). Each is run (DoAction)
with the new text as rawInput (and as title / game), like his !setgame command's %rawInput%.

Otter's rules (2026-11-29):
  - The title: whenever she wants, but once every TITLE_GAP_S (10 minutes) at most. She's told when her
    next one is allowed (GET /channel, in her prompt), and one that comes too soon doesn't happen.
  - The game: only when Otter or a mod asks her. The director tells this service when one of them has
    just talked to her (POST /channel/asked); for ASK_S after that, one game change is allowed.

She puts [[title: NEW TITLE]] or [[game: NAME]] in a line; like her sound redeems, it goes off at its
moment in her clip (the TTS service's cues), and a clip cut off before it never changes anything.

Twitch says what actually happened: Streamer.bot sends a StreamUpdate (title and game) on every change.
After a run this waits up to CONFIRM_S for one and passes the outcome to the hub as `channel_change`
{what, asked, now, ok, error, at} (ok None: Streamer.bot ran it, but Twitch didn't show a change yet), so
the director tells her what she did, or that it didn't work.
"""
import asyncio
import json
import re
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sounds import MARK

GROUP = "Nami's Toys"
ACTIONS = {"title": "namichangetitle", "game": "namisetgame"}     # norm() of Otter's action names
TITLE_GAP_S = 600.0
ASK_S = 120.0
CONFIRM_S = 15.0
REFRESH_S = 300
TITLE_MAX = 140          # Twitch's limit
GAME_MAX = 100
# [[title: X]], [[title to X]], [[change title to X]], [[set the stream title: X]], [[game: X]], [[category: X]].
# A colon or "to" is needed, so "game over" or "title drop" isn't one.
TAG = re.compile(r"^\s*(?:(?:set|change)\s+(?:the\s+)?(?:stream\s+)?)?(title|game|category)\s*(?::|=|\s+to\s+)\s*(.+?)\s*$",
                 re.I | re.S)


def norm(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def parse_tag(text) -> Optional[Tuple[str, str]]:
    """'title: chaos mode' -> ('title', 'chaos mode'); 'category: Minecraft' -> ('game', 'Minecraft'); else None."""
    m = TAG.match(str(text or ""))
    if not m:
        return None
    what = "title" if m.group(1).lower() == "title" else "game"
    value = clean(m.group(2), TITLE_MAX if what == "title" else GAME_MAX)
    return (what, value) if value else None


def clean(text, limit: int) -> str:
    """One line, no wrapping quotes, at most `limit` characters (cut at a word)."""
    text = " ".join(str(text or "").split()).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'“”":
        text = text[1:-1].strip()
    text = text.strip("\"“”").strip()
    if len(text) > limit:
        head = text[:limit + 1]
        cut = head.rsplit(" ", 1)[0] if " " in head else ""
        text = (cut if len(cut) >= limit // 2 else text[:limit]).rstrip(" ,;:-")
    return text


def _ago(seconds: float) -> str:
    m = max(1, round(seconds / 60))
    return f"{m} minute{'s' if m != 1 else ''}"


class Channel:
    def __init__(self, bot, hub, log, tts_url: str, enabled: bool = True, me: str = "PeepingNami", me_id: str = "",
                 state_path: Optional[Path] = None):
        self.bot, self.hub, self.tts_url, self.enabled = bot, hub, tts_url, enabled
        self.me, self.me_id, self.state_path = me, me_id, state_path
        self.actions: Dict[str, dict] = {}                  # "title" / "game" -> {"id", "name"} (enabled ones)
        self.current = {"title": "", "game": ""}            # Twitch's, from StreamUpdate events
        self.last_title_at = 0.0                            # her last title change (kept across restarts)
        self.asked: Optional[dict] = None                   # {"by", "until"}: Otter or a mod just talked to her
        self._timers: Dict[str, list] = {}
        self._tasks: set = set()
        self.stats = {"channel_on": enabled, "channel_actions": [], "tts_link": False, "channel_last": None}
        self._load()
        last = (log.events(source="Twitch", type_="StreamUpdate", limit=1) if log else [])
        if last:
            self._note_update(last[0]["data"])

    # ── what's kept ───────────────────────────────────────────────────────────
    def _load(self):
        try:
            self.last_title_at = float(json.loads(self.state_path.read_text()).get("last_title_at") or 0)
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    def _save(self):
        if not self.state_path:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps({"last_title_at": self.last_title_at}))
        except OSError as e:
            print(f"⚠️  [Streamer.bot] couldn't keep her last title change time: {e}", flush=True)

    # ── Streamer.bot ──────────────────────────────────────────────────────────
    async def on_connect(self):
        if self.enabled:
            await self.refresh()

    async def refresh(self):
        """Otter's two actions, from Streamer.bot (on connect, then every REFRESH_S)."""
        r = await self.bot.request({"request": "GetActions"})
        if r.get("status") != "ok":
            raise RuntimeError(f"GetActions: {r.get('error') or r}")
        found = {}
        for a in r.get("actions") or []:
            if not isinstance(a, dict) or not a.get("id") or norm(a.get("group")) != norm(GROUP) or not a.get("enabled", True):
                continue
            for what, key in ACTIONS.items():
                if norm(a.get("name")) == key:
                    found[what] = {"id": a["id"], "name": a.get("name")}
        if sorted(found) != self.stats["channel_actions"]:
            print(f"📺 [Streamer.bot] her channel actions: {', '.join(found[w]['name'] for w in sorted(found)) or 'none'}"
                  f" (group {GROUP!r})", flush=True)
        self.actions = found
        self.stats["channel_actions"] = sorted(found)

    def on_event(self, source, type_, data):
        """Twitch's StreamUpdate: the title and game now (from the Streamer.bot client)."""
        if source.lower() == "twitch" and type_ == "StreamUpdate" and isinstance(data, dict):
            self._note_update(data)

    def _note_update(self, data: dict):
        if data.get("status") is not None:
            self.current["title"] = str(data.get("status") or "")
        game = data.get("game")
        if isinstance(game, dict) and game.get("name") is not None:
            self.current["game"] = str(game.get("name") or "")

    # ── who may ───────────────────────────────────────────────────────────────
    def allow_game(self, by: str, for_s: float = ASK_S):
        """Otter or a mod just talked to her (the director says so): a game change is allowed for a while."""
        self.asked = {"by": str(by or "Otter")[:40], "until": time.time() + max(1.0, min(float(for_s), 600.0))}

    def _asked_by(self) -> Optional[str]:
        return self.asked["by"] if self.asked and time.time() < self.asked["until"] else None

    def title_wait(self) -> float:
        """Seconds until she may change the title again (0: now)."""
        return max(0.0, self.last_title_at + TITLE_GAP_S - time.time())

    # ── doing it ──────────────────────────────────────────────────────────────
    async def change(self, what: str, value: str, by_hand: bool = False) -> dict:
        """Runs Otter's action now, by his rules. {"ok": True/None, "now"} or {"ok": False, "error"}."""
        value = clean(value, TITLE_MAX if what == "title" else GAME_MAX)
        why = self._why_not(what, value, by_hand)
        if why:
            return self._done(what, value, False, why)
        act = self.actions[what]
        args = {"rawInput": value, what: value, "user": self.me, "userName": self.me.lower(), "userId": self.me_id,
                "userType": "twitch", MARK: True}
        if what == "game":
            args["category"] = value
        # taken before the run (two lines close together can't both get through), given back if it fails
        held = (self.last_title_at, self.asked)
        if what == "title":
            self.last_title_at = time.time()        # (a run counts, even if Twitch never shows the change)
        else:
            self.asked = None                       # (one change per ask)
        before = dict(self.current)
        try:
            r = await self.bot.request({"request": "DoAction", "action": {"id": act["id"], "name": act["name"]}, "args": args})
            error = None if r.get("status") == "ok" else f"Streamer.bot: {r.get('error') or r}"
        except Exception as e:
            error = f"Streamer.bot: {str(e) or type(e).__name__}"
        if error:
            if what == "title":
                self.last_title_at = held[0]
            elif self.asked is None:
                self.asked = held[1]
            return self._done(what, value, False, error)
        if what == "title":
            self._save()
        print(f"📺 [Streamer.bot] she's changing the {what} to {value!r}", flush=True)
        return await self._confirm(what, value, before)

    def _why_not(self, what: str, value: str, by_hand: bool) -> Optional[str]:
        if what not in ACTIONS:
            return f"no such thing to change: {what}"
        if not self.enabled:
            return "her channel changes are off (NAMI_STREAMERBOT_CHANNEL=0)"
        if not value:
            return f"no {what} given"
        if what not in self.actions:
            return f"Otter's \"{'Nami Change Title' if what == 'title' else 'Nami Set Game'}\" action isn't in Streamer.bot's {GROUP!r} group (or it's off)"
        if norm(value) and norm(value) == norm(self.current[what]):
            return f"that's already the {what}"
        if what == "title" and self.title_wait() > 0:
            return (f"too soon: you changed the title {_ago(time.time() - self.last_title_at)} ago, and the next change "
                    f"is allowed in {_ago(self.title_wait())}")
        if what == "game" and not by_hand and not self._asked_by():
            return "nobody asked: the game only changes when Otter or a mod asks you to"
        return None

    async def _confirm(self, what: str, value: str, before: dict) -> dict:
        """Waits for Twitch to show the change (a StreamUpdate) up to CONFIRM_S."""
        deadline = time.time() + CONFIRM_S
        while self.current[what] == before[what] and time.time() < deadline:
            await asyncio.sleep(0.2)
        now = self.current[what]
        if now != before[what]:
            return self._done(what, value, True, None, now)
        return self._done(what, value, None, "Streamer.bot ran it, but Twitch hasn't shown the change"
                          + (" (that may not be a Twitch category name)" if what == "game" else ""), now)

    def _done(self, what, value, ok, error, now=None) -> dict:
        out = {"what": what, "asked": value, "now": self.current[what] if now is None else now, "ok": ok,
               "error": error, "at": time.time()}
        self.stats["channel_last"] = out
        if ok is not True:
            print(f"⚠️  [Streamer.bot] her [[{what}: {value}]]: {error}", flush=True)
        else:
            print(f"📺 [Streamer.bot] the {what} is now {out['now']!r}", flush=True)
        if self.hub:
            self._keep(asyncio.get_running_loop().create_task(self.hub.send("channel_change", out)))
        return out

    def _keep(self, task):
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # ── her voice's clips (TTS /ws) ──────────────────────────────────────────
    def on_tts(self, msg: dict):
        kind, clip = msg.get("type"), str(msg.get("id") or "")
        if kind == "speech_start":
            todo: Dict[str, Tuple[float, str]] = {}
            for c in msg.get("cues") or []:
                tag = parse_tag(c.get("text")) if isinstance(c, dict) else None
                if tag and tag[0] not in todo:              # (one title and one game per line: the first)
                    todo[tag[0]] = (int(c.get("at_ms") or 0) / 1000, tag[1])
            if todo:
                loop = asyncio.get_running_loop()
                now = loop.time()
                self._timers = {k: v for k, v in self._timers.items() if any(h.when() > now and not h.cancelled() for h in v)}
                self._timers[clip] = [loop.call_later(at, lambda w=what, v=value: self._keep(loop.create_task(self.change(w, v))))
                                      for what, (at, value) in todo.items()]
        elif kind == "speech_end":
            timers = self._timers.pop(clip, [])
            if msg.get("interrupted"):
                for h in timers:
                    h.cancel()

    async def run(self):
        """Listens to her clips, and reads the actions again every REFRESH_S."""
        if not self.enabled:
            return
        import tts_link
        listen = asyncio.create_task(tts_link.listen(self.tts_url, self.on_tts, self.stats, "[[title: ...]] / [[game: ...]]"))
        try:
            while True:
                await asyncio.sleep(REFRESH_S)
                if self.bot.connected:
                    try:
                        await self.refresh()
                    except Exception as e:
                        print(f"⚠️  [Streamer.bot] couldn't read her channel actions: {e}", flush=True)
        finally:
            listen.cancel()

    def listing(self) -> dict:
        """For the director (her prompt): what she can change right now."""
        wait = self.title_wait()
        return {"on": self.enabled, "connected": self.bot.connected, "tts_link": self.stats["tts_link"],
                "title": {"can": "title" in self.actions, "wait_s": round(wait), "gap_s": TITLE_GAP_S,
                          "last_at": self.last_title_at or None},
                "game": {"can": "game" in self.actions, "asked_by": self._asked_by(),
                         "asked_left_s": round(max(0.0, self.asked["until"] - time.time())) if self._asked_by() else 0},
                "now": dict(self.current), "last": self.stats["channel_last"]}
