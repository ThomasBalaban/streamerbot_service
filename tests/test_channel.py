"""Her title / game changes (channel.py): tags, Otter's rules, DoAction, Twitch's word on it, her clips."""
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import channel as channel_mod  # noqa: E402
import config  # noqa: E402
from channel import Channel, clean, parse_tag  # noqa: E402
from event_log import EventLog  # noqa: E402
from mock_streamerbot import EVENTS, MockStreamerBot  # noqa: E402
from sb_client import StreamerBot  # noqa: E402

config.RETRY_MAX_S = 1
config.HELLO_WAIT_S = 1

# Otter's "Nami's Toys" group as GetActions showed it on 2026-11-29 (real names, made-up ids), and a look-alike elsewhere
ACTIONS = [{"id": "id-title", "name": "Nami Change Title", "group": "Nami's Toys", "enabled": True, "subaction_count": 2},
           {"id": "id-game", "name": "Nami Set Game", "group": "Nami's Toys", "enabled": True, "subaction_count": 2},
           {"id": "id-ttv", "name": "TTV Set Game", "group": "Twitch Control Center", "enabled": True},
           {"id": "id-other", "name": "Nami Set Game", "group": "z_OUTDATED-but-saving", "enabled": False}]


def update(title, game):
    """A Twitch StreamUpdate, shaped like stream 19's (2026-11-27)."""
    return {"channelId": "67874050", "channel": "peepingotter", "status": title, "oldStatus": "",
            "game": {"id": "1", "name": game}, "oldGame": {"id": "0", "name": ""}, "isTest": False}


def log_with(title="REPO WITH CHAT AND FRIENDS", game="R.E.P.O."):
    log = EventLog(Path(tempfile.mkdtemp()) / "events.db")
    log.add("Twitch", "StreamUpdate", update(title, game))
    return log


class FakeBot:
    """Streamer.bot: runs nothing; a DoAction of Otter's title / game action makes Twitch's StreamUpdate (unless twitch_says=False)."""
    connected = True

    def __init__(self, actions=ACTIONS, twitch_says=True, answer="ok"):
        self.actions, self.sent, self.twitch_says, self.answer = actions, [], twitch_says, answer
        self.channel = None

    async def request(self, req):
        self.sent.append(req)
        if req["request"] == "GetActions":
            return {"status": "ok", "actions": self.actions}
        if self.answer != "ok":
            return {"status": "error", "error": self.answer}
        if self.twitch_says and self.channel:
            args, cur = req["args"], dict(self.channel.current)
            new = {"title": args["rawInput"], "game": cur["game"]} if req["action"]["id"] == "id-title" \
                else {"title": cur["title"], "game": {"gta 5": "Grand Theft Auto V"}.get(args["rawInput"].lower(), args["rawInput"])}
            asyncio.get_running_loop().call_later(0.3, self.channel.on_event, "Twitch", "StreamUpdate",
                                                  update(new["title"], new["game"]))
        return {"status": "ok"}


class FakeHub:
    def __init__(self):
        self.sent = []

    async def send(self, event, payload):
        self.sent.append((event, payload))
        return True


def make(bot=None, state=None, log=None):
    bot = bot or FakeBot()
    c = Channel(bot, FakeHub(), log or log_with(), "http://127.0.0.1:1", me="PeepingNami", me_id="1113746697",
                state_path=state or Path(tempfile.mkdtemp()) / "channel_state.json")
    bot.channel = c
    return c, bot


def test_tags():
    assert parse_tag("title: chaos mode") == ("title", "chaos mode")
    assert parse_tag("  Title:  \"otter dies a lot\"  ") == ("title", "otter dies a lot")
    assert parse_tag("change the title to Otter vs the Goblins") == ("title", "Otter vs the Goblins")
    assert parse_tag("set stream title: x") == ("title", "x")
    assert parse_tag("game: Minecraft") == ("game", "Minecraft")
    assert parse_tag("category to Just Chatting") == ("game", "Just Chatting")
    assert parse_tag("set the game = Grand Theft Auto V") == ("game", "Grand Theft Auto V")
    for nothing in ("game over", "title drop", "title:", "game:  ", "redeem brainds", "jump", "draw title @facecam", "", None):
        assert parse_tag(nothing) is None, nothing
    long = parse_tag("title: " + "word " * 60)[1]
    assert len(long) <= 140 and not long.endswith(" ") and long.startswith("word word")
    assert clean("a" * 200, 140) == "a" * 140                        # one long word: cut anyway


def test_title_whenever_but_once_per_ten_minutes():
    async def go():
        state = Path(tempfile.mkdtemp()) / "channel_state.json"
        c, bot = make(state=state)
        await c.on_connect()
        assert c.actions == {"title": {"id": "id-title", "name": "Nami Change Title"},
                             "game": {"id": "id-game", "name": "Nami Set Game"}}
        assert c.current == {"title": "REPO WITH CHAT AND FRIENDS", "game": "R.E.P.O."}   # (the log's last word)
        assert c.listing()["title"]["wait_s"] == 0

        got = await c.change("title", "otter vs the goblins")
        assert got["ok"] is True and got["now"] == "otter vs the goblins" and got["error"] is None
        run = bot.sent[-1]
        assert run["request"] == "DoAction" and run["action"] == {"id": "id-title", "name": "Nami Change Title"}
        assert run["args"]["rawInput"] == "otter vs the goblins" and run["args"]["title"] == "otter vs the goblins"
        assert run["args"]["user"] == "PeepingNami" and run["args"]["userId"] == "1113746697"
        await asyncio.sleep(0.01)                                       # (the hub's sent on its own task)
        assert c.hub.sent[-1] == ("channel_change", got)
        wait = c.listing()["title"]["wait_s"]
        assert 595 <= wait <= 600

        runs = len(bot.sent)
        got = await c.change("title", "something else")
        assert got["ok"] is False and got["error"].startswith("too soon") and "10 minutes" in got["error"]
        assert len(bot.sent) == runs                                   # nothing ran
        await asyncio.sleep(0.01)
        assert c.hub.sent[-1][1]["ok"] is False                         # (she's told it didn't happen)

        # kept across a restart
        c2, _ = make(state=state)
        await c2.on_connect()
        assert 590 <= c2.title_wait() <= 600

        # ten minutes later: again
        c.last_title_at -= 601
        assert (await c.change("title", "round two"))["ok"] is True
    asyncio.run(go())


def test_title_already_and_a_failed_run_gives_the_time_back():
    async def go():
        c, bot = make(bot=FakeBot(answer="The action was not found"))
        await c.on_connect()
        got = await c.change("title", "REPO with chat and friends!")
        assert got["ok"] is False and "already" in got["error"] and not any(r["request"] == "DoAction" for r in bot.sent)
        got = await c.change("title", "new one")
        assert got["ok"] is False and "Streamer.bot" in got["error"] and c.title_wait() == 0
    asyncio.run(go())


def test_twitch_not_showing_it_is_said():
    async def go():
        channel_mod.CONFIRM_S = 0.5
        try:
            c, _ = make(bot=FakeBot(twitch_says=False))
            await c.on_connect()
            got = await c.change("game", "Not A Real Category", by_hand=True)
            assert got["ok"] is None and "hasn't shown" in got["error"] and "category name" in got["error"]
            assert got["now"] == "R.E.P.O."
        finally:
            channel_mod.CONFIRM_S = 15.0
    asyncio.run(go())


def test_game_only_when_otter_or_a_mod_asked():
    async def go():
        c, bot = make()
        await c.on_connect()
        got = await c.change("game", "Minecraft")
        assert got["ok"] is False and got["error"].startswith("nobody asked") and c.listing()["game"]["asked_by"] is None
        assert not any(r["request"] == "DoAction" for r in bot.sent)

        c.allow_game("mossbyte (a mod)")
        listing = c.listing()["game"]
        assert listing["asked_by"] == "mossbyte (a mod)" and 115 <= listing["asked_left_s"] <= 120
        got = await c.change("game", "gta 5")
        assert got["ok"] is True and got["now"] == "Grand Theft Auto V"      # (what Twitch picked)
        run = bot.sent[-1]
        assert run["action"]["id"] == "id-game" and run["args"]["rawInput"] == "gta 5" and run["args"]["category"] == "gta 5"
        got = await c.change("game", "Minecraft")                              # one change per ask
        assert got["ok"] is False and got["error"].startswith("nobody asked")

        c.allow_game("Otter", for_s=1)
        c.asked["until"] = time.time() - 1                                      # (it ran out)
        assert (await c.change("game", "Minecraft"))["ok"] is False

        assert (await c.change("game", "Minecraft", by_hand=True))["ok"] is True     # Otter, by hand

        c.allow_game("Otter")
        bot.answer = "boom"
        assert (await c.change("game", "Just Chatting"))["ok"] is False
        assert c.listing()["game"]["asked_by"] == "Otter"                       # a failed run doesn't use the ask up
    asyncio.run(go())


def test_actions_missing_or_off():
    async def go():
        c, bot = make(bot=FakeBot(actions=[a for a in ACTIONS if a["id"] != "id-title"]))
        await c.on_connect()
        got = await c.change("title", "x")
        assert got["ok"] is False and "Nami Change Title" in got["error"]
        assert c.listing()["title"]["can"] is False and c.listing()["game"]["can"] is True

        c = Channel(FakeBot(), FakeHub(), log_with(), "http://127.0.0.1:1", enabled=False)
        await c.on_connect()
        assert (await c.change("title", "x"))["error"].startswith("her channel changes are off")
        assert c.listing()["on"] is False
    asyncio.run(go())


def test_her_clips_one_of_each_on_time_and_cut_off_drops_it():
    async def go():
        c, bot = make()
        await c.on_connect()
        c.allow_game("Otter")
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        c.on_tts({"type": "speech_start", "id": "c1", "cues": [
            {"text": "jump", "at_ms": 100}, {"text": "title: otter's last stand", "at_ms": 400},
            {"text": "title: a second one", "at_ms": 500}, {"text": "game: Minecraft", "at_ms": 700},
            {"text": "redeem brainds", "at_ms": 800}]})
        for _ in range(100):
            if sum(r["request"] == "DoAction" for r in bot.sent) == 2:
                break
            await asyncio.sleep(0.02)
        runs = [r for r in bot.sent if r["request"] == "DoAction"]
        assert [r["args"]["rawInput"] for r in runs] == ["otter's last stand", "Minecraft"]
        await asyncio.sleep(1.0)
        assert sum(r["request"] == "DoAction" for r in bot.sent) == 2           # (the second title tag: no)

        c.last_title_at = 0
        c.on_tts({"type": "speech_start", "id": "c2", "cues": [{"text": "title: never said", "at_ms": 400}]})
        await asyncio.sleep(0.1)
        c.on_tts({"type": "speech_end", "id": "c2", "interrupted": True})
        await asyncio.sleep(0.6)
        assert sum(r["request"] == "DoAction" for r in bot.sent) == 2
        assert loop.time() - t0 < 5
    asyncio.run(go())


def test_end_to_end_her_clip_to_streamerbot():
    """A stand-in TTS /ws and a stand-in Streamer.bot: her clip's [[title: ...]] runs Otter's action, and Twitch's
    StreamUpdate settles it."""
    async def go():
        clients = set()

        async def tts_ws(ws):
            clients.add(ws)
            try:
                await ws.wait_closed()
            finally:
                clients.discard(ws)
        tts = await websockets.serve(tts_ws, "127.0.0.1", 0)
        tts_url = f"http://127.0.0.1:{tts.sockets[0].getsockname()[1]}"
        mock = await MockStreamerBot(actions=ACTIONS, events={**EVENTS, "twitch": EVENTS["twitch"] + ["StreamUpdate"]}).start()
        bot = StreamerBot(mock.url)
        hub = FakeHub()
        c = Channel(bot, hub, log_with(), tts_url, state_path=Path(tempfile.mkdtemp()) / "s.json")
        bot.on_event = lambda s, t, d, ts: c.on_event(s, t, d)
        bot.on_connect = c.on_connect
        tasks = [asyncio.create_task(bot.run()), asyncio.create_task(c.run())]
        try:
            for _ in range(250):
                if bot.connected and c.stats["tts_link"] and c.actions:
                    break
                await asyncio.sleep(0.02)
            assert bot.connected and c.stats["tts_link"] and set(c.actions) == {"title", "game"}
            for ws in list(clients):
                await ws.send(json.dumps({"type": "speech_start", "id": "e1", "text": "new title time",
                                          "cues": [{"text": "title: Otter fights a goblin", "at_ms": 200}]}))
            for _ in range(150):
                if mock.done:
                    break
                await asyncio.sleep(0.02)
            assert len(mock.done) == 1 and mock.done[0][1]["name"] == "Nami Change Title"
            assert mock.done[0][2]["rawInput"] == "Otter fights a goblin"
            await mock.emit("Twitch", "StreamUpdate", update("Otter fights a goblin", "R.E.P.O."))
            for _ in range(150):
                if hub.sent:
                    break
                await asyncio.sleep(0.02)
            assert hub.sent and hub.sent[0][0] == "channel_change" and hub.sent[0][1]["ok"] is True
            assert hub.sent[0][1]["now"] == "Otter fights a goblin"
        finally:
            for t in tasks:
                t.cancel()
            await mock.stop()
            tts.close()
    asyncio.run(go())
