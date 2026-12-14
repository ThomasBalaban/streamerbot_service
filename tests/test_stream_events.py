"""Follows, subs, gift subs, raids and bits as the hub gets them (stream_events.py). Both shapes: the flat
fields in @streamerbot/client's types, and Streamer.bot 1.0's `user: {id, login, name}` (its chat events,
stream 19's capture). Real ones since: a resub (12-04), a raid and a follow (12-13); no cheer or gift yet."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import asyncio  # noqa: E402
from stream_events import StreamEventRelay, by_hand, stream_event  # noqa: E402

USER = {"id": "41", "login": "tobypasta", "name": "TobyPasta", "type": "twitch", "role": 1, "subscribed": False}


def ev(type_, data, source="Twitch"):
    return stream_event(source, type_, data)


def test_follow_both_shapes():
    flat = ev("Follow", {"user_id": "41", "user_login": "tobypasta", "user_name": "TobyPasta", "followed_at": "x"})
    new = ev("Follow", {"user": USER, "isTest": False})
    for e in (flat, new):
        assert e["kind"] == "follow" and e["user"] == "TobyPasta" and not e["anonymous"] and not e["test"]
    assert ev("Follow", {"user": USER, "isTest": True})["test"]


def test_real_follow_from_streamerbot_1_0_7():
    """The first real follow (12-13) carried the follower only as `targetUser`, and was dropped for it. (Its shape,
    with stand-in names and ids.)"""
    real = {"targetUser": {"id": "77", "login": "newfollower", "name": "newfollower", "type": "twitch"},
            "followedAt": "2026-12-14T01:53:48.4273744Z", "isTest": False,
            "broadcaster": {"id": "1", "login": "peepingotter", "name": "PeepingOtter", "type": "twitch"},
            "isInSharedChat": False, "isSharedChatHost": False, "isFromSharedChatGuest": False,
            "createdAt": "2026-12-14T01:53:48.4273845Z"}
    e = ev("Follow", real)
    assert e["kind"] == "follow" and e["user"] == "newfollower" and not e["anonymous"] and not e["test"]
    assert ev("Follow", {"targetUser": {"name": "x"}, "user": USER})["user"] == "TobyPasta"   # (user still first)
    # only a follow reads it: in a gift's event a target could be who got it, not who gave it
    assert ev("GiftSub", {"targetUser": {"login": "kid", "name": "Kid"}}) is None
    assert ev("Cheer", {"targetUser": {"name": "Someone"}, "bits": 100}) is None


def test_raid_both_shapes_and_every_size():
    flat = ev("Raid", {"from_broadcaster_user_id": "9", "from_broadcaster_user_login": "bigstreamer",
                       "from_broadcaster_user_name": "BigStreamer", "to_broadcaster_user_name": "PeepingOtter", "viewers": 42})
    assert flat["kind"] == "raid" and flat["user"] == "BigStreamer" and flat["viewers"] == 42
    new = ev("Raid", {"user": {"login": "bigstreamer", "name": "BigStreamer"}, "viewers": 42})
    assert new["user"] == "BigStreamer" and new["viewers"] == 42
    one = ev("Raid", {"user": USER, "viewers": 1})          # (passed on: the director ignores it)
    assert one["viewers"] == 1
    assert ev("Raid", {"viewers": 5}) is None                # nobody to name


def test_sub_resub_tiers_and_messages():
    s = ev("Sub", {"subTier": 1, "message": "", "userId": "41", "userName": "tobypasta", "displayName": "TobyPasta"})
    assert s["kind"] == "sub" and s["user"] == "TobyPasta" and s["tier"] == ""     # a bare number: unnamed
    assert ev("Sub", {"user": USER, "subTier": "1000"})["tier"] == "Tier 1"
    assert ev("Sub", {"user": USER, "tier": "prime"})["tier"] == "Prime"
    assert ev("Sub", {"user": USER, "isPrime": True, "subTier": 0})["tier"] == "Prime"
    assert ev("Sub", {"user": USER, "subTier": "3000"})["tier"] == "Tier 3"
    assert ev("Sub", {"user": USER, "isGift": True}) is None                        # GiftSub says that one
    r = ev("ReSub", {"cumulativeMonths": 14, "shareStreak": True, "streakMonths": 6, "subTier": 1,
                     "message": "love the  stream", "displayName": "TobyPasta"})
    assert r["kind"] == "resub" and r["months"] == 14 and r["streak"] == 6 and r["text"] == "love the stream"
    hidden = ev("ReSub", {"user": USER, "cumulativeMonths": 3, "shareStreak": False, "streakMonths": 3})
    assert hidden["streak"] == 0
    new = ev("ReSub", {"user": USER, "cumulativeMonths": 2, "text": "hi nami"})
    assert new["text"] == "hi nami" and new["months"] == 2
    up = ev("GiftPaidUpgrade", {"user": USER})
    assert up["kind"] == "sub" and up["upgrade"] == "gift"
    assert ev("PrimePaidUpgrade", {"user": USER})["upgrade"] == "prime"


def test_gift_subs_and_bombs():
    g = ev("GiftSub", {"isAnonymous": False, "fromSubBomb": True, "subBombCount": 5, "recipientDisplayName": "Mossbyte",
                       "recipientUsername": "mossbyte", "subTier": 1, "displayName": "TobyPasta"})
    assert g["kind"] == "gift_sub" and g["user"] == "TobyPasta" and g["recipient"] == "Mossbyte" and g["from_bomb"]
    assert g["count"] == 1
    new = ev("GiftSub", {"user": USER, "recipient": {"login": "mossbyte", "name": "Mossbyte"}, "fromGiftBomb": False})
    assert new["recipient"] == "Mossbyte" and not new["from_bomb"]
    anon = ev("GiftSub", {"isAnonymous": True, "displayName": "AnAnonymousGifter", "recipientDisplayName": "Mossbyte"})
    assert anon["anonymous"] and anon["user"] == ""
    anon2 = ev("GiftSub", {"user": {"login": "ananonymousgifter", "name": "AnAnonymousGifter"}, "recipient": "Mossbyte"})
    assert anon2["anonymous"] and anon2["user"] == "" and anon2["recipient"] == "Mossbyte"
    b = ev("GiftBomb", {"user": USER, "gifts": 10, "subTier": 1})
    assert b["kind"] == "gift_bomb" and b["count"] == 10 and b["user"] == "TobyPasta"
    b2 = ev("GiftBomb", {"user": USER, "recipients": [{"name": "a"}, {"name": "b"}, {"name": "c"}]})
    assert b2["count"] == 3


def test_cheer_both_shapes():
    flat = ev("Cheer", {"displayName": "TobyPasta", "username": "tobypasta", "bits": 100,
                        "message": "Cheer100 go nami Kappa50", "isAnonymous": False})
    assert flat["kind"] == "cheer" and flat["bits"] == 100 and flat["text"] == "go nami" and flat["user"] == "TobyPasta"
    new = ev("Cheer", {"user": USER, "message": {"bits": 250, "text": "cheer250 hi"}})
    assert new["bits"] == 250 and new["text"] == "hi"
    anon = ev("Cheer", {"isAnonymous": True, "bits": 50, "message": "Cheer50"})
    assert anon["anonymous"] and anon["user"] == "" and anon["text"] == ""


def test_not_stream_events():
    assert ev("ChatMessage", {"user": USER, "text": "hi"}) is None
    assert ev("Follow", {"user": USER}, source="YouTube") is None
    assert ev("Follow", "not a dict") is None
    assert ev("Follow", {}) is None                         # nobody to thank
    assert ev("UpcomingAd", {}) is None                     # (Otter: no ad warnings)


def test_by_hand_for_trying_her_reaction():
    e = by_hand("raid", "SomeStreamer", viewers=12)
    assert e["kind"] == "raid" and e["user"] == "SomeStreamer" and e["viewers"] == 12 and e["test"]
    assert by_hand("follow", "Ann", bits=0, text="")["user"] == "Ann"
    assert by_hand("gift_sub", "", recipient="Mossbyte")["anonymous"]
    assert by_hand("ad", "x") is None and by_hand("follow", "") is None and by_hand("first_chat", "x") is None

    class Hub:
        def __init__(self, up): self.up, self.sent = up, []
        async def send(self, event, data, ack=False):
            self.sent.append((event, data, ack)); return self.up
    up, down = Hub(True), Hub(False)
    assert asyncio.run(StreamEventRelay(up).try_one(e)) is True and up.sent[0][0] == "stream_event"
    assert up.sent[0][2] is True                        # (by hand: ok is the hub's answer, 12-13)
    relay = StreamEventRelay(down)
    assert asyncio.run(relay.try_one(e)) is False and relay.stats["stream_events_passed"] == 0

    async def live_one():                               # a real one doesn't wait on the hub's answer
        hub = Hub(True)
        relay = StreamEventRelay(hub)
        relay.on_event("Twitch", "Follow", {"user_name": "Ann"})
        await asyncio.sleep(0)
        return hub.sent
    sent = asyncio.run(live_one())
    assert sent and sent[0][2] is False


def test_review_fixes():
    # a cheer with the person inside its message; anonymous there too
    c = ev("Cheer", {"message": {"displayName": "TobyPasta", "username": "tobypasta", "bits": 100, "message": "cheer100 hi"}})
    assert c and c["user"] == "TobyPasta" and c["bits"] == 100 and c["text"] == "hi"
    a = ev("Cheer", {"message": {"displayName": "AnAnonymousCheerer", "isAnonymous": True, "bits": 5, "message": "x"}})
    assert a and a["anonymous"] and a["user"] == ""
    # GTA5 / ps5 aren't cheermotes
    assert ev("Cheer", {"user": USER, "bits": 10, "message": "Cheer10 gta5 on ps5 when"})["text"] == "gta5 on ps5 when"
    # months under another name; is_test
    assert ev("ReSub", {"user": USER, "monthsSubscribed": 9})["months"] == 9
    assert ev("Follow", {"user": USER, "is_test": True})["test"]
    # by hand: one gift sub is one
    assert by_hand("gift_sub", "Toby", count=0, recipient="Moss")["count"] == 1
