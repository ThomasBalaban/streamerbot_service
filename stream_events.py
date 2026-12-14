"""
stream_events.py — follows, subs, gift subs, raids and bits, passed on to Nami (through the hub, to the
director, which decides how she reacts: director_engine/services/stream_events.py).

Each goes to the hub as `stream_event`, as it arrives:
  {"kind": "follow" | "sub" | "resub" | "gift_sub" | "gift_bomb" | "raid" | "cheer",
   "user": "TobyPasta" (who did it; "" when anonymous), "anonymous": bool,
   "count": gifts in a gift bomb (1 for one gift sub), "viewers": a raid's, "bits": a cheer's,
   "tier": "Prime" | "Tier 1" | "Tier 2" | "Tier 3" | "", "months": a resub's (cumulative), "streak": its streak,
   "text": a resub's or cheer's message, "recipient": a gift sub's, "from_bomb": a gift sub that's part
   of a gift bomb, "upgrade": "prime" | "gift" (someone kept a Prime or gifted sub going), "test": Streamer.bot's
   test trigger, "at": when it arrived here}
Every raid goes on, a 1-viewer one too: the director decides (it ignores those). First-time chatters
don't come from here: twitch_service marks them on the chat line itself (Twitch's own flag).

Streamer.bot 1.0's chat events carry the person as `user: {id, login, name}` (stream 19's capture); the
older flat fields (`displayName`, `userName`, `user_name`, Raid's `from_broadcaster_user_name`, ...) from
@streamerbot/client's types are read too. Real ones so far (Streamer.bot 1.0.7): a ReSub (12-04) carries the
person as `user`; a Raid (12-13) the flat `from_broadcaster_user_*` fields; a Follow (12-13) the follower as
`targetUser` (and nothing else: that first real follow was dropped for having no one in it). No cheer, gift
or new sub yet.
"""
import asyncio
import re
import time
from typing import Any, Optional

KINDS = {"Follow": "follow", "Sub": "sub", "ReSub": "resub", "GiftSub": "gift_sub", "GiftBomb": "gift_bomb",
         "Raid": "raid", "Cheer": "cheer", "PrimePaidUpgrade": "sub", "GiftPaidUpgrade": "sub"}
ANONYMOUS = {"ananonymousgifter", "an anonymous gifter", "anonymous"}
# Twitch's own cheermotes ("Cheer100", "Kappa50"): the bits, not words ("GTA5" and "ps5" stay)
CHEERMOTE = re.compile(r"\b(?:cheer|doodlecheer|biblethump|cheerwhal|corgo|uni|showlove|party|seemsgood|pride|kappa|"
                       r"frankerz|heyguys|dansgame|elegiggle|trihard|kreygasm|4head|swiftrage|notlikethis|failfish|"
                       r"vohiyo|pjsalt|mrdestructoid|bday|ripcheer|shamrock|bitboss|streamlabs|muxy|holidaycheer|"
                       r"goal|anon|charity)\d+\b", re.I)


def _first(d: Any, *keys) -> Any:
    """The first of these keys that's set in d (a dict), or None."""
    if not isinstance(d, dict):
        return None
    for k in keys:
        v = d.get(k)
        if v not in (None, "", [], {}):
            return v
    return None


def _name(d: Any) -> str:
    """A person's display name from a user-shaped dict (1.0's `user`, or the older flat fields)."""
    if isinstance(d, str):
        return d.strip()
    v = _first(d, "name", "displayName", "display_name", "userName", "user_name", "username", "login", "user_login")
    return str(v).strip() if v is not None else ""


def _who(data: dict) -> str:
    user = data.get("user")
    if isinstance(user, (dict, str)) and _name(user):
        return _name(user)
    msg = data.get("message")                      # (a cheer can carry the person inside its message)
    return _name(data) or (_name(msg) if isinstance(msg, dict) else "")


def _int(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _tier(data: dict) -> str:
    """Only when it's unmistakable: Streamer.bot's bare numbers (subTier 0-3) could be counted from Prime or
    from Tier 1, and no real sub has come through yet to say which, so those stay unnamed ("")."""
    if _first(data, "isPrime", "is_prime"):
        return "Prime"
    t = _first(data, "subTier", "sub_tier", "tier", "subPlan", "sub_plan", "plan")
    s = str(t).strip().lower() if t is not None else ""
    if s == "prime":
        return "Prime"
    for n in ("1", "2", "3"):
        if s in (n + "000", f"tier {n}", f"tier{n}"):
            return f"Tier {n}"
    return ""


def _text(data: dict) -> str:
    """A resub's or cheer's message, without the cheermotes."""
    m = data.get("message")
    text = m if isinstance(m, str) else _first(m, "text", "message") if isinstance(m, dict) else None
    text = text if isinstance(text, str) else data.get("text") if isinstance(data.get("text"), str) else ""
    return " ".join(CHEERMOTE.sub(" ", text).split())


def _bits(data: dict) -> int:
    m = data.get("message")
    return _int(_first(data, "bits", "amount")) or (_int(m.get("bits")) if isinstance(m, dict) else 0)


def _test(data: dict) -> bool:
    meta = data.get("meta")
    return bool(data.get("isTest") or data.get("is_test") or (isinstance(meta, dict) and (meta.get("isTest") or meta.get("is_test"))))


def stream_event(source: str, type_: str, data) -> Optional[dict]:
    """The hub's `stream_event` for this Streamer.bot event, or None."""
    kind = KINDS.get(type_) if (source or "").lower() == "twitch" else None
    if not kind or not isinstance(data, dict):
        return None
    if kind == "sub" and type_ == "Sub" and _first(data, "isGift", "is_gift"):
        return None              # (a gifted sub: GiftSub says it, with who gave it)
    user = _who(data)
    if kind == "follow" and not user and isinstance(data.get("targetUser"), (dict, str)):
        user = _name(data["targetUser"])   # (1.0.7's Follow: the follower is its targetUser; only there, since in
                                           #  a gift's event a target could be who got it, not who gave it)
    msg = data.get("message") if isinstance(data.get("message"), dict) else {}
    anonymous = bool(_first(data, "isAnonymous", "is_anonymous", "anonymous") or _first(msg, "isAnonymous", "is_anonymous")) \
        or user.lower() in ANONYMOUS
    out = {"kind": kind, "user": "" if anonymous else user, "anonymous": anonymous, "count": 0, "viewers": 0,
           "bits": 0, "tier": _tier(data), "months": 0, "streak": 0, "text": "", "recipient": "",
           "from_bomb": False, "upgrade": "", "test": _test(data), "at": time.time()}
    if kind == "raid":
        out["user"] = _name(_first(data, "from_broadcaster_user_name", "from_broadcaster_user_login")
                            or data.get("from_broadcaster") or data.get("fromBroadcaster") or "") or user
        out["viewers"] = _int(_first(data, "viewers", "viewerCount", "viewer_count"))
    elif kind == "resub":
        out["months"] = _int(_first(data, "cumulativeMonths", "cumulative_months", "cumulative", "months", "monthsSubscribed",
                                    "months_subscribed"))
        out["streak"] = _int(_first(data, "streakMonths", "streak_months")) if data.get("shareStreak", True) else 0
        out["text"] = _text(data)
    elif kind == "sub" and type_ != "Sub":
        out["upgrade"] = "prime" if type_ == "PrimePaidUpgrade" else "gift"
    elif kind == "gift_sub":
        out["recipient"] = (_name(data.get("recipient")) if isinstance(data.get("recipient"), (dict, str)) else "") or \
            _name({"name": _first(data, "recipientDisplayName", "recipient_display_name", "recipientUsername",
                                  "recipient_user_name", "recipientUserName", "recipient_user_login")})
        out["from_bomb"] = bool(_first(data, "fromSubBomb", "fromGiftBomb", "isFromGiftBomb", "fromCommunitySubGift",
                                       "from_gift_bomb", "communitySubGiftId", "community_gift_id"))
        out["count"] = 1
    elif kind == "gift_bomb":
        recipients = data.get("recipients")
        out["count"] = _int(_first(data, "gifts", "total", "count", "subBombCount", "amount")) or \
            (len(recipients) if isinstance(recipients, list) else 0)
    elif kind == "cheer":
        out["bits"] = _bits(data)
        out["text"] = _text(data)
    if kind != "raid" and not out["user"] and not anonymous:
        return None
    if kind == "raid" and not out["user"]:
        return None
    return out


def describe(e: dict) -> str:
    who = e["user"] or "someone anonymous"
    return {"follow": f"{who} followed", "sub": f"{who} subscribed" + (f" ({e['tier']})" if e["tier"] else ""),
            "resub": f"{who} resubscribed, {e['months']} months", "gift_sub": f"{who} gifted a sub to {e['recipient'] or '?'}"
            + (" (part of a gift bomb)" if e["from_bomb"] else ""), "gift_bomb": f"{who} gifted {e['count']} subs",
            "raid": f"{who} raided with {e['viewers']} viewers", "cheer": f"{who} cheered {e['bits']} bits"}[e["kind"]] \
        + (" [test]" if e["test"] else "")


def by_hand(kind: str, user: str = "", **fields) -> Optional[dict]:
    """A made-up one to try her reaction (POST /stream_event), marked as a test; None for a kind she
    doesn't react to."""
    if kind not in set(KINDS.values()) or (not user and kind != "gift_sub" and kind != "cheer"):
        return None
    e = {"kind": kind, "user": user, "anonymous": not user, "count": 1 if kind == "gift_sub" else 0, "viewers": 0,
         "bits": 0, "tier": "", "months": 0, "streak": 0, "text": "", "recipient": "", "from_bomb": False,
         "upgrade": "", "test": True, "at": time.time()}
    e.update({k: v for k, v in fields.items() if k in e and v not in (None, "")})
    if kind == "gift_sub":
        e["count"] = max(1, int(e["count"] or 0))
    return e


class StreamEventRelay:
    def __init__(self, hub):
        self.hub = hub
        self.stats = {"stream_events_passed": 0, "last_stream_event": None}

    async def try_one(self, e: dict) -> bool:
        """A made-up one (by_hand), to the hub now."""
        print(f"🧪 [Streamer.bot] by hand: {describe(e)}", flush=True)
        return await self._send(e, ack=True)     # (its ok is the hub's answer; the live ones don't wait, 12-13)

    def on_event(self, source, type_, data):
        e = stream_event(source, type_, data)
        if not e:
            return
        print(f"🎉 [Streamer.bot] {describe(e)}", flush=True)
        asyncio.get_running_loop().create_task(self._send(e))

    async def _send(self, e, ack: bool = False) -> bool:
        if not await self.hub.send("stream_event", e, ack=ack):
            return False
        self.stats["stream_events_passed"] += 1
        self.stats["last_stream_event"] = {"kind": e["kind"], "user": e["user"], "at": e["at"]}
        return True
