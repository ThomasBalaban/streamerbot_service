"""Her own sound redeems (redeems.py): her list, tags, timing, DoAction, and passing hers on as hers."""
import asyncio
import json
import socket
import sys
import tempfile
from pathlib import Path

import socketio
import websockets
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
import redeems as redeems_mod  # noqa: E402
from event_log import EventLog  # noqa: E402
from mock_streamerbot import MockStreamerBot  # noqa: E402
from redeems import Redeemer, parse_tag  # noqa: E402
from sb_client import StreamerBot  # noqa: E402
from sounds import SoundRelay  # noqa: E402

config.RETRY_MAX_S = 1
config.HELLO_WAIT_S = 1

# Streamer.bot's "Twitch Channel Redeems" group as it was on 2026-11-29 (GetActions), with made-up ids
GROUP_NAMES = ["Camera", "Cinema", "Cinema (Stream Streak)", "Coin Flip", "Crotch", "FREE SUB ", "I LIT IT ", "Lurkin",
               "SNOWBALL FIGHT REDEEM", "Scaley And Furry", "Smash", "Trambone", "Twitch TTS Redeem", "braids", "byeah",
               "canoe", "clip (Copy)", "exotic", "hydrate", "idiot", "please", "roulette", "roulette cheat",
               "roulette spin wheel", "screetch", "try again", "yippee"]
ACTIONS = ([{"id": f"id-{i}", "name": n, "group": "Twitch Channel Redeems", "enabled": True, "subaction_count": 3,
             "trigger_count": 1} for i, n in enumerate(GROUP_NAMES)]
           + [{"id": "id-redemptions", "name": "Redemptions ", "group": "Chat Tools", "enabled": True},
              {"id": "id-off", "name": "old airhorn", "group": "Twitch Channel Redeems", "enabled": False}])
ID = {a["name"].strip(): a["id"] for a in ACTIONS}
HERS = {"Camera", "Cinema", "Crotch", "I LIT IT", "Scaley And Furry", "Smash", "Trambone", "brainds", "byeah",
        "Canoe", "exotic", "Hydrate", "idiot", "please", "screech", "Try Again?", "yippee"}     # (never lurk)


def raw_step(action, reward, cost, file, user="vaanturtle", **more):
    """A viewer's redemption's Raw "Play sound" step, shaped like stream 19's (2026-11-27)."""
    return {"parentName": action, "type": 1, "id": f"run-{reward}", "name": f"Play sound at 32% ({file})",
            "arguments": {"actionName": action, "rewardName": reward, "rewardCost": cost, "userName": user,
                          "user": user.title(), "triggerName": "Reward Redemption", **more}}


def fresh_log():
    log = EventLog(Path(tempfile.mkdtemp()) / "events.db")
    for action, reward, cost, file in [("braids", "brainds", 10, "baldwithnobraids.mp3"),
                                       ("screetch", "screech", 200, "roblox-screech-psst.mp3"),
                                       ("Lurkin", "lurk", 1, "SINGLE NOTE SUSPENSE.mp3"),
                                       ("hydrate", "Hydrate", 200, "Seek fluid intake sound bite.mp3"),
                                       ("canoe", "Canoe", 200, "His reward is the canoe.mp3"),
                                       ("try again", "Try Again?", 200, "care_to_try_again.mp3")]:
        log.add("Raw", "SubAction", raw_step(action, reward, cost, file))
    # her own run's step (marked): never taken for a viewer's redemption
    log.add("Raw", "SubAction", raw_step("idiot", "IDIOT FROM HER", 5, "x.mp3", user="peepingnami", namiRedeem=True))
    return log


class FakeBot:
    connected = True

    def __init__(self, actions=ACTIONS):
        self.actions, self.sent = actions, []

    async def request(self, req):
        self.sent.append(req)
        if req["request"] == "GetActions":
            return {"status": "ok", "actions": self.actions}
        return {"status": "ok"}


class FakeRelay:
    def __init__(self):
        self.passed = []

    def pass_on(self, cmd):
        self.passed.append(cmd)


def test_tags():
    assert parse_tag("redeem brainds") == ("brainds", 1)
    assert parse_tag("Redeem screech 3") == ("screech", 3)
    assert parse_tag("redeem screech x3") == ("screech", 3)
    assert parse_tag("redeem screech 2 times") == ("screech", 2)
    assert parse_tag("redeem Try Again?") == ("Try Again?", 1)
    assert parse_tag("redeem \"I LIT IT\"") == ("I LIT IT", 1)
    assert parse_tag("jump") is None and parse_tag("redeemed") is None and parse_tag("redeem") is None
    assert parse_tag("redeem !!") is None


def test_her_list_is_otters_rules():
    async def go():
        r = Redeemer(FakeBot(), fresh_log(), FakeRelay(), "http://127.0.0.1:1")
        await r.on_connect()
        names = {s["name"] for s in r.sounds}
        assert names == HERS, (names - HERS, HERS - names)
        # never: TTS, the snowball fight, the roulettes, the ones that aren't sounds, another group, a disabled one
        for no in ("Twitch TTS Redeem", "SNOWBALL FIGHT REDEEM", "roulette", "roulette cheat", "roulette spin wheel",
                   "Coin Flip", "FREE SUB", "clip (Copy)", "Cinema (Stream Streak)", "Redemptions", "old airhorn",
                   "Lurkin"):
            assert no not in names and not any(s["action"] == no for s in r.sounds)
        brainds = r.resolve("brainds")
        assert brainds["action"] == "braids" and brainds["cost"] == 10 and brainds["sound"] == "baldwithnobraids"
        idiot = r.resolve("idiot")                            # her own run taught nothing (name, cost)
        assert idiot["name"] == "idiot" and idiot["cost"] is None and "idiot" not in r.rewards
        assert r.stats["redeem_sounds"] == len(HERS)
    asyncio.run(go())


def test_names_match_loosely():
    async def go():
        r = Redeemer(FakeBot(), fresh_log(), FakeRelay(), "http://127.0.0.1:1")
        await r.on_connect()
        for said, action in [("brainds", "braids"), ("braids", "braids"), ("BRAINDS", "braids"), ("screech", "screetch"),
                             ("screetch", "screetch"), ("try again", "try again"), ("Try Again?", "try again"),
                             ("i lit it!", "I LIT IT"), ("exotic butters", "exotic"),
                             ("scaley and furry", "Scaley And Furry"), ("trambone", "Trambone")]:
            got = r.resolve(said)
            assert got and got["action"] == action, (said, got)
        for nothing in ("roulette", "tts", "snowball", "coin flip", "free sub", "airhorn", "", "c", "lurk", "Lurkin"):
            assert r.resolve(nothing) is None, nothing
    asyncio.run(go())


def test_a_new_sound_reward_joins_her_list_when_a_viewer_redeems_it():
    async def go():
        actions = ACTIONS + [{"id": "id-new", "name": "vine boom", "group": "Twitch Channel Redeems", "enabled": True}]
        r = Redeemer(FakeBot(actions), fresh_log(), FakeRelay(), "http://127.0.0.1:1")
        await r.on_connect()
        assert r.resolve("vine boom") is None
        r.on_event("Raw", "SubAction", raw_step("vine boom", "Vine Boom!", 50, "vine-boom.mp3"))
        assert r.resolve("vine boom")["name"] == "Vine Boom!"
        # her own (marked) and a roulette that plays a sound never do
        r.on_event("Raw", "SubAction", raw_step("roulette", "Russian Roullete", 25, "click.mp3"))
        assert r.resolve("roulette") is None
    asyncio.run(go())


def test_never_whatever_the_spelling_or_a_sound_inside():
    """Otter's no's, spelled however Streamer.bot or Twitch has them, even once one plays a sound."""
    assert redeems_mod.never("Text-To-Speech") and redeems_mod.never("Snow Ball Fight") and redeems_mod.never("TTS")
    assert redeems_mod.never("ok name", "Russian Roullete") and redeems_mod.never("Spin Russian Roulette Wheel")
    assert redeems_mod.never("Coin Flip") and redeems_mod.never("FREE SUB ") and redeems_mod.never("clip (Copy)")
    assert not any(redeems_mod.never(n) for n in ("braids", "screetch", "Trambone", "Scaley And Furry", "I LIT IT ",
                                                  "try again", "Cinema", "hydrate", "exotic", "yippee"))

    async def go():
        acts = ACTIONS + [{"id": "id-rr", "name": "gamble", "group": "Twitch Channel Redeems", "enabled": True}]
        r = Redeemer(FakeBot(acts), fresh_log(), FakeRelay(), "http://127.0.0.1:1")
        await r.on_connect()
        # a sound added inside Coin Flip (its sub-actions log under "Coin Flip"), and a renamed roulette whose
        # reward is still "Russian Roullete": neither becomes hers
        r.on_event("Raw", "SubAction", raw_step("Coin Flip", "Coin Flip", 1, "coin.mp3"))
        r.on_event("Raw", "SubAction", raw_step("gamble", "Russian Roullete", 25, "click.mp3"))
        assert r.resolve("coin flip") is None and r.resolve("gamble") is None and r.resolve("russian") is None
        assert {s["name"] for s in r.sounds} == HERS
    asyncio.run(go())


def test_by_hand_repeats_are_spaced_and_old_timers_let_go():
    async def go():
        r = Redeemer(FakeBot(), fresh_log(), FakeRelay(), "http://127.0.0.1:1")
        await r.on_connect()
        r.schedule("by-hand-1", [(redeems_mod.GAP_S, "brainds")] * 2)
        loop = asyncio.get_running_loop()
        whens = sorted(h.when() - loop.time() for h in r._timers["by-hand-1"])
        assert 0.5 < whens[0] < 0.7 and 1.1 < whens[1] < 1.3, whens          # (0.6 s after the first, then 0.6)
        r.schedule("clip-gone", [(0.0, "brainds")])
        await asyncio.sleep(1.4)
        r.schedule("next", [(5.0, "screech")])
        assert set(r._timers) == {"next"}, set(r._timers)
        for h in r._timers["next"]:
            h.cancel()
        assert r.listing()["tts_link"] is False
    asyncio.run(go())


def test_timing_spacing_and_the_bug_guard():
    r = Redeemer(FakeBot(), fresh_log(), FakeRelay(), "http://127.0.0.1:1")
    assert r.plan([(0, "a"), (0, "b"), (0, "c")]) == [(0, "a"), (0.6, "b"), (1.2, "c")]
    assert r.plan([(2.0, "b"), (0.5, "a")]) == [(0.5, "a"), (2.0, "b")]
    assert len(r.plan([(0, "a")] * 50)) == redeems_mod.PER_LINE


def test_off_or_not_connected():
    async def go():
        bot = FakeBot()
        r = Redeemer(bot, fresh_log(), FakeRelay(), "http://127.0.0.1:1", enabled=False)
        await r.on_connect()
        got = await r.redeem("brainds")
        assert not got["ok"] and "off" in got["error"] and bot.sent == [] and r.relay.passed == []

        bot = FakeBot()
        r = Redeemer(bot, fresh_log(), FakeRelay(), "http://127.0.0.1:1")
        await r.on_connect()
        bot.connected = False

        async def refuse(req):
            raise RuntimeError("not connected to Streamer.bot")
        bot.request = refuse
        got = await r.redeem("brainds")
        assert not got["ok"] and "not connected" in got["error"] and r.relay.passed == []
        assert r.stats["redeem_error"]["name"] == "brainds"
        got = await r.redeem("roulette")
        assert not got["ok"] and got["error"] == "not one of her sounds"
    asyncio.run(go())


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def until(cond, timeout=5.0):
    for _ in range(int(timeout / 0.02)):
        if cond():
            return True
        await asyncio.sleep(0.02)
    return False


def test_end_to_end_her_clip_to_streamerbot_to_the_hub():
    """Her clip's cues (a stand-in TTS /ws) -> DoAction on a stand-in Streamer.bot, on time, as her ->
    the hub gets each as hers (via "nami"), and the Play sound steps her runs set off aren't passed on
    again as a viewer's. A clip cut off drops the ones it didn't reach."""
    async def go():
        got = []
        hub = socketio.AsyncServer(async_mode="aiohttp")
        hub.on("sound_command", lambda sid, data: got.append(data))
        app = web.Application()
        hub.attach(app)
        runner = web.AppRunner(app)
        await runner.setup()
        hub_port = _free_port()
        await web.TCPSite(runner, "127.0.0.1", hub_port).start()

        tts_clients = set()

        async def tts_ws(ws):
            tts_clients.add(ws)
            try:
                await ws.wait_closed()
            finally:
                tts_clients.discard(ws)
        tts = await websockets.serve(tts_ws, "127.0.0.1", 0)
        tts_port = tts.sockets[0].getsockname()[1]

        async def clip(msg):
            for ws in list(tts_clients):
                await ws.send(json.dumps(msg))

        mock = await MockStreamerBot(actions=ACTIONS, plays={ID["braids"]: "Play sound at 32% (baldwithnobraids.mp3)",
                                                             ID["screetch"]: "Play sound (screech.mp3)"}).start()
        log = fresh_log()
        relay = SoundRelay(f"http://127.0.0.1:{hub_port}")
        bot = StreamerBot(mock.url)
        r = Redeemer(bot, log, relay, f"http://127.0.0.1:{tts_port}", me="PeepingNami", me_id="1113746697")

        def on_event(s, t, d, ts):
            log.add(s, t, d, ts)
            relay.on_event(s, t, d)
            r.on_event(s, t, d)
        bot.on_event, bot.on_connect = on_event, r.on_connect
        tasks = [asyncio.create_task(x) for x in (bot.run(), relay.run(), r.run())]
        try:
            assert await until(lambda: bot.connected and relay.stats["hub"] and r.stats["tts_link"] and r.sounds)
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            await clip({"type": "speech_start", "id": "c1", "text": "eat that otter", "duration_ms": 2500,
                        "cues": [{"text": "redeem brainds", "at_ms": 300}, {"text": "jump", "at_ms": 400},
                                 {"text": "redeem screech 2", "at_ms": 1000}, {"text": "redeem roulette", "at_ms": 1100}]})
            assert await until(lambda: len(mock.done) == 3)
            when = [round(t - t0, 1) for t, _, _ in mock.done]
            assert [a["name"] for _, a, _ in mock.done] == ["braids", "screetch", "screetch"]
            assert abs(when[0] - 0.3) <= 0.15 and abs(when[1] - 1.0) <= 0.15 and abs(when[2] - 1.6) <= 0.15, when
            args = mock.done[0][2]
            assert args["user"] == "PeepingNami" and args["userName"] == "peepingnami" and args["userId"] == "1113746697"
            assert args["rewardName"] == "brainds" and args["rewardCost"] == 10 and args["namiRedeem"] is True
            assert await until(lambda: len(got) == 3)
            await asyncio.sleep(0.3)
            assert len(got) == 3, got                         # her runs' Play sound steps weren't passed on again
            assert all(g["via"] == "nami" and g["user"] == "PeepingNami" for g in got)
            assert [g["name"] for g in got] == ["brainds", "screech", "screech"]
            assert got[0]["sound"] == "baldwithnobraids"
            assert await until(lambda: r.stats["redeem_error"])       # (roulette's turn came at 2.2 s)
            assert r.stats["redeemed"] == 3 and r.stats["redeem_error"]["name"] == "roulette"
            await clip({"type": "speech_end", "id": "c1", "interrupted": False})

            # cut off: the ones it didn't reach never go off
            mock.done.clear()
            await clip({"type": "speech_start", "id": "c2", "text": "", "duration_ms": 0,
                        "cues": [{"text": "redeem brainds 5", "at_ms": 0}]})
            assert await until(lambda: len(mock.done) == 1)
            await clip({"type": "speech_end", "id": "c2", "interrupted": True})
            await asyncio.sleep(3.0)
            assert len(mock.done) == 1

            # a line of nothing but tags, not cut off: they all go off, GAP_S apart
            mock.done.clear()
            t0 = loop.time()
            await clip({"type": "speech_start", "id": "c3", "text": "", "duration_ms": 0,
                        "cues": [{"text": "redeem brainds", "at_ms": 0}, {"text": "redeem brainds", "at_ms": 0},
                                 {"text": "redeem screech", "at_ms": 0}]})
            await clip({"type": "speech_end", "id": "c3", "interrupted": False})
            assert await until(lambda: len(mock.done) == 3)
            when = [round(t - t0, 1) for t, _, _ in mock.done]
            assert abs(when[1] - 0.6) <= 0.15 and abs(when[2] - 1.2) <= 0.15, when
        finally:
            for t in tasks:
                t.cancel()
            await mock.stop()
            tts.close()
            await runner.cleanup()
    asyncio.run(go())


def test_a_viewers_redemption_still_counts_as_theirs():
    """sounds.py: a viewer's step is passed on; one with her mark isn't."""
    from sounds import sound_command
    assert sound_command("Raw", "SubAction", raw_step("braids", "brainds", 10, "b.mp3"))["user"] == "Vaanturtle"
    assert sound_command("Raw", "SubAction", raw_step("braids", "brainds", 10, "b.mp3", user="peepingnami",
                                                      namiRedeem=True)) is None
