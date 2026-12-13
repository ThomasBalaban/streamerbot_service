"""Chat's games as the hub gets them (chat_games.py): Otter's roulette / snowball fight / chair actions' chat lines,
posted as her account. Roulette's are stream 19's real lines (2026-11-27), the rest their C# (export of 2026-10-30)."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from chat_games import ChatGameRelay, parse  # noqa: E402

SNOW = "THREW A SNOWBALL ❄️❄️"


class Hub:
    def __init__(self):
        self.sent, self.acks, self.up = [], [], True

    async def send(self, event, data, ack=False):
        self.sent.append((event, data))
        self.acks.append(ack)
        return self.up


def msg(login, text, msg_id="", role=1):
    """A Twitch.ChatMessage the way Streamer.bot 1.0 sends it."""
    return {"user": {"login": login, "name": login, "role": role, "type": "twitch"}, "messageId": msg_id or text[:30],
            "text": text, "broadcaster": {"login": "peepingotter", "name": "PeepingOtter"}}


def test_roulette_lines():
    e = parse("💥 BANG! @SomeViewer pulled the trigger and took a bullet to the face! 💀 See you in 1 minute!")
    assert e == {"game": "roulette", "kind": "bang", "user": "SomeViewer", "minutes": 1}
    assert parse("💥 BANG! @Ann_99 pulled the trigger and took a bullet to the face! 💀 See you in 2 MINUTES!")["minutes"] == 2
    e = parse("@SomeViewer pulls the trigger... *CLICK*! Safe. (Chamber 5/6) 😰")
    assert e == {"game": "roulette", "kind": "click", "user": "SomeViewer", "chamber": 5, "of": 6}
    assert parse("@Ann pulls the trigger... *CLICK*! Safe. They survived the final chamber! 😰 Spinning for a new round...")["kind"] == "survived"
    assert parse("🌀 The cylinder is spun! The chamber is fresh. Who's first? 😰") == {"game": "roulette", "kind": "spin", "user": ""}
    e = parse("🪚 @Ann tried to peek at the cylinder but got reckless and **SAWED THE BARREL OFF**! The next person to hit "
              "the bullet is gone for **2 MINUTES**. 🩸")
    assert (e["kind"], e["user"]) == ("sawed", "Ann")
    assert parse("🔍 @Ann inspects the mechanism... You're certain **Chamber 5 is empty**. 🕵️‍♂️")["empty"] == 5
    assert parse("🔍 @Ann scans the cylinder... The bullet is resting in an **ODD** numbered chamber. 🧲")["parity"] == "odd"
    assert parse("🔍 @Ann tries to scan, but the magnetic pull is too strong this late in the round! **SCANNER JAMMED**. ⚠️")["kind"] == "jammed"
    e = parse("@SomeViewer has returned and regained their Mod Sword! ⚔️")
    assert (e["game"], e["kind"], e["user"]) == ("roulette", "mod_back", "SomeViewer")


def test_snowball_lines():
    assert parse("SNOWBALL FIGHTTTTT!!! peepin3Shake peepin3Shake peepin3Dance ")["kind"] == "start"
    assert parse("SNOWBALL FIGHT OVER EVERYONE PUT DOWN THEIR BALLS ")["kind"] == "end"
    e = parse(f"@Tom {SNOW} @Ann took a BOOM HEADSHOT! 🎯 That's a KO! 💀 Frozen for 30s! (Thrower Kills: 3 🔪)")
    assert e == {"game": "snowball", "kind": "ko", "user": "Tom", "victim": "Ann", "hit": "headshot", "kills": 3}
    e = parse(f"@Tom {SNOW} @Ann got clipped in the arm! 💪 40 dmg but is still standing! (HP: 60/100) 🛡️")
    assert e == {"game": "snowball", "kind": "hit", "user": "Tom", "victim": "Ann", "hit": "arm", "damage": 40, "hp": 60}
    e = parse(f"@Tom {SNOW} @peepingotter took a solid hit to the chest! ❄️ They took 50 dmg and hit 0 HP! But they are the "
              "GOD of this world and refuse to die!")
    assert (e["kind"], e["victim"], e["hit"], e["damage"]) == ("god", "peepingotter", "chest", 50)
    e = parse(f"@Tom {SNOW} ...and knocked THEMSELVES out! 💀 50 dmg taken.")
    assert (e["kind"], e["user"], e["victim"], e["damage"]) == ("self_ko", "Tom", "Tom", 50)
    e = parse(f"@Tom {SNOW} ...and slipped and faceplanted! 🍌 They took 50 dmg! (HP: 50/100) ⚠️")
    assert (e["kind"], e["user"], e["hp"]) == ("slip", "Tom", 50)
    e = parse("@Tom nails @Ann right in the frozen face! 🧊 Stop it, they're already knocked out!! 🛑")
    assert (e["kind"], e["user"], e["victim"]) == ("pile_on", "Tom", "Ann")
    assert parse(f"@Tom {SNOW} ...but they held it too long and it melted! 💧 No one was harmed.")["kind"] == "melt"
    e = parse("@Ann has thawed out and regained their Mod Sword! ⚔️")
    assert (e["game"], e["kind"]) == ("snowball", "mod_back")


def test_chair_lines():
    assert parse("@Ann has been chaired. 🪑") == {"game": "chair", "kind": "chaired", "user": "Ann"}
    assert parse("@Ann is no longer concussed")["kind"] == "back"


def test_other_lines_are_nothing():
    for text in ("THE JUG INSPECTORS ARE INVADING!!! peepin3Hatejug", "nami shot at Ann and missed", "lol BANG",
                 "FLASH SALE ON TITTS!! peepin3Shake", "hi chat", ""):
        assert parse(text) is None, text


def test_only_her_lines_or_otters_count():
    async def go():
        hub = Hub()
        r = ChatGameRelay(hub, "PeepingNami")
        bang = "💥 BANG! @Ann pulled the trigger and took a bullet to the face! 💀 See you in 1 minute!"
        r.on_event("Twitch", "ChatMessage", msg("ann", "hi", "m0", role=3))         # (Ann's a mod: her own line says)
        r.on_event("Twitch", "ChatMessage", msg("troll", bang, "m1"))                # a viewer's lookalike: nothing
        r.on_event("Twitch", "ChatMessage", msg("peepingnami", bang, "m2", role=3))
        r.on_event("Twitch", "ChatMessage", msg("peepingnami", bang, "m2", role=3))  # the same message twice: once
        r.on_event("Twitch", "ChatMessage", msg("peepingotter", "@Bob has been chaired. 🪑", "m3", role=4))   # (the fallback)
        r.on_event("Raw", "SubAction", {"name": bang})                                # not a chat line
        await asyncio.sleep(0)
        return hub.sent
    sent = asyncio.run(go())
    assert [(ev, d["game"], d["kind"], d["user"]) for ev, d in sent] == [
        ("chat_game", "roulette", "bang", "Ann"), ("chat_game", "chair", "chaired", "Bob")]
    assert sent[0][1]["mod"] is True and sent[1][1]["mod"] is False and sent[0][1]["test"] is False


def test_older_flat_shape():
    async def go():
        hub = Hub()
        r = ChatGameRelay(hub, "PeepingNami")
        r.on_event("Twitch", "ChatMessage", {"message": {"username": "peepingnami", "message": "@Ann has been chaired. 🪑",
                                                         "msgId": "x1"}})
        await asyncio.sleep(0)
        return hub.sent
    assert [(d["game"], d["user"]) for _, d in asyncio.run(go())] == [("chair", "Ann")]


def test_by_hand_is_a_test():
    async def go():
        hub = Hub()
        r = ChatGameRelay(hub, "PeepingNami")
        e, ok = await r.by_hand("SNOWBALL FIGHTTTTT!!!")
        assert await r.by_hand("hello") == (None, False)
        hub.up = False
        _, down = await r.by_hand("@Ann has been chaired. 🪑")       # sent, but the hub didn't take it: not ok (12-12)
        return e, ok, down, hub
    e, ok, down, hub = asyncio.run(go())
    assert e["test"] is True and ok is True and down is False
    assert [d["kind"] for _, d in hub.sent] == ["start", "chaired"] and hub.acks == [True, True]


def test_who_spun():
    """The spin line doesn't say who spun; the spin action's Raw Action event, half a second before it, does."""
    import time as _time
    spin = "🌀 The cylinder is spun! The chamber is fresh. Who's first? 😰"

    async def go():
        hub = Hub()
        r = ChatGameRelay(hub, "PeepingNami")
        r.on_event("Raw", "Action", {"name": "roulette spin wheel",                  # (Streamer.bot 1.0's shape)
                                     "user": {"display": "Ann", "name": "ann", "role": 1, "type": "twitch"},
                                     "arguments": {"user": "Ann", "userName": "ann", "triggerName": "Reward Redemption"}})
        r.on_event("Twitch", "ChatMessage", msg("peepingnami", spin, "s1"))
        r.on_event("Raw", "Action", {"name": "auto spin roulette wheel", "arguments": {"triggerName": "Timed Actions"}})
        r.on_event("Twitch", "ChatMessage", msg("peepingnami", spin, "s2"))
        r._spin = (_time.time() - 60, "Old", False)                 # an action from a minute ago says nothing
        r.on_event("Twitch", "ChatMessage", msg("peepingnami", spin, "s3"))
        await asyncio.sleep(0)
        return [d for _, d in hub.sent]
    a, b, c = asyncio.run(go())
    assert (a.get("by"), a.get("timer")) == ("Ann", False)
    assert (b.get("by"), b.get("timer")) == ("", True)
    assert "by" not in c and "timer" not in c


def test_mod_from_their_redemption():
    """A mod who pulls the trigger before saying a word: their redemption's action says they're a moderator."""
    bang = "💥 BANG! @Quiet pulled the trigger and took a bullet to the face! 💀 See you in 1 minute!"

    async def go():
        hub = Hub()
        r = ChatGameRelay(hub, "PeepingNami")
        r.on_event("Raw", "Action", {"name": "roulette", "user": {"display": "Quiet", "name": "quiet", "role": 3},
                                     "arguments": {"user": "Quiet", "userName": "quiet", "isModerator": True,
                                                   "rewardName": "Russian Roullete"}})
        r.on_event("Twitch", "ChatMessage", msg("peepingnami", bang, "b1"))
        r.on_event("Raw", "Action", {"name": "roulette", "user": "Pleb", "arguments": {
            "user": "Pleb", "userName": "pleb", "isModerator": False}})
        r.on_event("Twitch", "ChatMessage", msg("peepingnami", bang.replace("Quiet", "Pleb"), "b2"))
        await asyncio.sleep(0)
        return [d for _, d in hub.sent]
    a, b = asyncio.run(go())
    assert a["mod"] is True and b["mod"] is False
