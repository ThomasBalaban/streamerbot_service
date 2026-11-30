"""
redeems.py — her own sound redeems: Nami sets off Otter's channel point sounds herself.

She puts [[redeem brainds]] in a line. The TTS service turns the tag into a cue at its moment in her
clip (speech_start on its /ws, the same way her avatar's tags work), and at that moment this runs the
reward's own Streamer.bot action (DoAction) as her account. It's the same action a viewer's redemption
runs, unchanged, so it plays on stream exactly like theirs. It's free (no points spent) and there's no
limit (Otter, 2026-11-28/29). [[redeem brainds 3]] (or "x3") plays it three times in a row; tags that
land together (a line of nothing but tags) go off GAP_S apart, like a spam. A line cut off midway
(speech_end interrupted) drops the ones it didn't reach, like the avatar's.

Which ones (Otter, 2026-11-29): every sound redeem except the TTS one; not the snowball fight or the
roulettes (they can get her timed out in chat); not the ones that aren't sounds (Coin Flip, FREE SUB,
clip); never lurk (Otter, 11-29: it posts in chat, see NEVER). So her list is the enabled actions in Streamer.bot's "Twitch Channel Redeems" group that are on
Otter's list below or have been seen playing a sound for a viewer's redemption (a Raw "Play sound" step
with a rewardName: this service's event log, then live), and never one NEVER names. A sound reward Otter
adds later joins her list the first time someone redeems it. The group is read (GetActions) on every
connect and every REFRESH_S.

Names: the reward's when a redemption has shown it ("brainds", not the action's "braids"), else the
action's. A tag matches either, loosely: capitals, spaces and punctuation don't matter, and a unique
start works ("exotic butters" finds "exotic").

Each one she plays goes to the hub as a sound_command with via "nami", so the director shows it in her
log as hers and never counts it toward chat's spam. The steps her run sets off carry the MARK argument,
and sounds.py doesn't pass those on a second time.
"""
import asyncio
import re
import time
from typing import Dict, List, Optional, Tuple

import tts_link
from sounds import MARK, sound_words

GROUP = "Twitch Channel Redeems"
# Otter, 2026-11-29: "all sound redeems are fine except tts". These are the sound ones nobody's redeemed
# while this service has been listening yet (and the ones they have); written as norm() of the action's name.
OTTER_OK = {"braids", "screetch", "smash", "idiot", "byeah", "ilitit", "please", "exotic", "crotch", "yippee",
            "camera", "canoe", "cinema", "tryagain", "hydrate", "trambone", "scaleyandfurry"}
# Never hers, whatever plays a sound, matched inside norm() of the action's and the reward's names (so
# "Text-To-Speech", "Snow Ball" and the roulette reward's real spelling, "Russian Roullete", all count):
# TTS, the snowball fight and the roulettes (Otter: they can get her timed out); the ones that aren't
# sounds (Coin Flip starts a prediction, FREE SUB, clip: Streamer.bot logs a sub-action's steps under the
# top action's name, so a sound added deep inside one would otherwise teach it to her); and lurk
# (Otter, 2026-11-29: she should never lurk; its action also posts "Thank you for lurking <her>!!" in
# chat and saves her as a lurker).
NEVER = ("tts", "texttospeech", "roul", "snowball", "coinflip", "headsortails", "predict", "freesub", "clip",
         "lurk")


def never(*names) -> bool:
    return any(w in norm(n) for n in names for w in NEVER)
PER_LINE = 10          # a bug guard (a line that's fifty tags), not a limit on her: Otter wants none
GAP_S = 0.6
REFRESH_S = 300
TAG = re.compile(r"^\s*redeem\s+(.+?)\s*$", re.I)
TIMES = re.compile(r"^(.*?)\s+(?:x\s*)?(\d{1,2})(?:\s*(?:x|times))?$", re.I)


def norm(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def parse_tag(text) -> Optional[Tuple[str, int]]:
    """'redeem brainds 3' -> ('brainds', 3); None for a tag that isn't a redeem."""
    m = TAG.match(str(text or ""))
    if not m:
        return None
    name, times = m.group(1).strip(" \"'"), 1
    c = TIMES.match(name)
    if c and c.group(1).strip(" \"'"):
        name, times = c.group(1).strip(" \"'"), max(1, int(c.group(2)))
    return (name, times) if norm(name) else None


class Redeemer:
    def __init__(self, bot, log, relay, tts_url: str, enabled: bool = True, me: str = "PeepingNami", me_id: str = ""):
        self.bot, self.log, self.relay = bot, log, relay
        self.tts_url, self.enabled, self.me, self.me_id = tts_url, enabled, me, me_id
        self.actions: List[dict] = []            # the redeem group, from GetActions
        self.rewards: Dict[str, dict] = {}       # norm(action) -> {"reward", "cost", "sound"}, from redemptions
        self.sounds: List[dict] = []             # her list: {"name", "action", "id", "cost", "sound"}
        self._timers: Dict[str, list] = {}       # clip id -> its redeems still to go off
        self.stats = {"redeems_on": enabled, "redeem_sounds": 0, "tts_link": False, "redeemed": 0,
                      "last_redeem": None, "redeem_error": None}
        for r in reversed(log.reward_sounds()):  # (oldest first, so the newest name wins)
            self._learn(r["action"], r["reward"], r["cost"], r["step"])

    # ── her list ──────────────────────────────────────────────────────────────
    def _learn(self, action, reward, cost, step) -> bool:
        key = norm(action)
        if not key or not reward:
            return False
        new = {"reward": str(reward).strip(), "cost": cost, "sound": sound_words(str(step or ""))}
        if self.rewards.get(key) == new:
            return False
        self.rewards[key] = new
        return True

    def on_event(self, source, type_, data):
        """Live: a viewer's redemption playing a sound teaches her that one (from the Streamer.bot client)."""
        if source.lower() != "raw" or type_ != "SubAction" or not isinstance(data, dict) or data.get("type") != 1:
            return
        args = data.get("arguments") or {}
        if not args.get(MARK) and self._learn(args.get("actionName"), args.get("rewardName"), args.get("rewardCost"),
                                              data.get("name")):
            self._build()

    async def on_connect(self):
        if self.enabled:
            await self.refresh()

    async def refresh(self):
        """The redeem group, from Streamer.bot (on connect, then every REFRESH_S)."""
        r = await self.bot.request({"request": "GetActions"})
        if r.get("status") != "ok":
            raise RuntimeError(f"GetActions: {r.get('error') or r}")
        self.actions = [a for a in r.get("actions") or [] if isinstance(a, dict) and a.get("group") == GROUP and a.get("id")]
        self._build()

    def _build(self):
        sounds = []
        for a in self.actions:
            name, key = str(a.get("name") or "").strip(), norm(a.get("name"))
            learned = self.rewards.get(key) or {}
            if not a.get("enabled", True) or never(name, learned.get("reward", "")):
                continue
            if key in OTTER_OK or learned:
                sounds.append({"name": learned.get("reward") or name, "action": name, "id": a["id"],
                               "cost": learned.get("cost"), "sound": learned.get("sound", "")})
        sounds.sort(key=lambda s: s["name"].lower())
        if [s["id"] for s in sounds] != [s["id"] for s in self.sounds]:
            print(f"🔊 [Streamer.bot] her sound redeems ({len(sounds)}): {', '.join(s['name'] for s in sounds)}", flush=True)
        self.sounds = sounds
        self.stats["redeem_sounds"] = len(sounds)

    def resolve(self, name) -> Optional[dict]:
        key = norm(name)
        if not key:
            return None
        for s in self.sounds:
            if key in (norm(s["name"]), norm(s["action"])):
                return s
        if len(key) >= 4:
            hits = [s for s in self.sounds
                    if any(len(k) >= 4 and (k.startswith(key) or key.startswith(k)) for k in (norm(s["name"]), norm(s["action"])))]
            if len(hits) == 1:
                return hits[0]
        return None

    # ── running one ───────────────────────────────────────────────────────────
    async def redeem(self, name) -> dict:
        """Runs one now. {"ok": True, "name"} or {"ok": False, "error"}."""
        if not self.enabled:
            return self._failed(name, "her redeems are off (NAMI_STREAMERBOT_REDEEMS=0)")
        s = self.resolve(name)
        if not s:
            return self._failed(name, "not one of her sounds")
        args = {"user": self.me, "userName": self.me.lower(), "userId": self.me_id, "userType": "twitch",
                "rewardName": s["name"], MARK: True}
        if s["cost"] is not None:
            args["rewardCost"] = s["cost"]
        try:
            r = await self.bot.request({"request": "DoAction", "action": {"id": s["id"], "name": s["action"]}, "args": args})
        except Exception as e:
            return self._failed(name, str(e) or type(e).__name__)
        if r.get("status") != "ok":
            return self._failed(name, f"Streamer.bot: {r.get('error') or r}")
        self.stats["redeemed"] += 1
        self.stats["last_redeem"] = {"name": s["name"], "at": time.time()}
        self.relay.pass_on({"user": self.me, "username": self.me.lower(), "name": s["name"], "sound": s["sound"],
                            "via": "nami"})
        return {"ok": True, "name": s["name"]}

    def _failed(self, name, why) -> dict:
        print(f"⚠️  [Streamer.bot] her [[redeem {name}]]: {why}", flush=True)
        self.stats["redeem_error"] = {"name": str(name), "error": why, "at": time.time()}
        return {"ok": False, "error": why}

    def plan(self, names_at: List[Tuple[float, str]]) -> List[Tuple[float, str]]:
        """[(seconds into the clip, name)] -> when each goes off: in order, GAP_S apart at least, PER_LINE at most."""
        out, free = [], 0.0
        for at, name in sorted(names_at, key=lambda x: x[0])[:PER_LINE]:
            t = max(at, free)
            out.append((t, name))
            free = t + GAP_S
        return out

    def schedule(self, key: str, names_at: List[Tuple[float, str]]):
        loop = asyncio.get_running_loop()
        now = loop.time()                        # (clips that never ended and by-hand runs: let go once done)
        self._timers = {k: v for k, v in self._timers.items() if any(h.when() > now and not h.cancelled() for h in v)}
        self._timers[key] = [loop.call_later(t, lambda n=name: loop.create_task(self.redeem(n)))
                             for t, name in self.plan(names_at)]

    # ── her voice's clips (TTS /ws) ──────────────────────────────────────────
    def on_tts(self, msg: dict):
        kind, clip = msg.get("type"), str(msg.get("id") or "")
        if kind == "speech_start":
            names_at = []
            for c in msg.get("cues") or []:
                tag = parse_tag(c.get("text")) if isinstance(c, dict) else None
                if tag:
                    names_at += [(int(c.get("at_ms") or 0) / 1000, tag[0])] * tag[1]
            if names_at:
                self.schedule(clip, names_at)
        elif kind == "speech_end":
            timers = self._timers.pop(clip, [])
            if msg.get("interrupted"):
                for h in timers:
                    h.cancel()

    async def tts_loop(self):
        await tts_link.listen(self.tts_url, self.on_tts, self.stats, "[[redeem ...]]")

    async def run(self):
        """Listens to her clips, and reads the redeem group again every REFRESH_S."""
        if not self.enabled:
            return
        listen = asyncio.create_task(self.tts_loop())
        try:
            while True:
                await asyncio.sleep(REFRESH_S)
                if self.bot.connected:
                    try:
                        await self.refresh()
                    except Exception as e:
                        print(f"⚠️  [Streamer.bot] couldn't read the redeem actions: {e}", flush=True)
        finally:
            listen.cancel()

    def listing(self) -> dict:
        return {"on": self.enabled, "connected": self.bot.connected, "tts_link": self.stats["tts_link"], "me": self.me,
                "sounds": [{k: s[k] for k in ("name", "action", "cost", "sound")} for s in self.sounds]}
