"""The service against a stand-in Streamer.bot (mock_streamerbot.py): it subscribes to everything and keeps it."""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from event_log import EventLog, label, who  # noqa: E402
from mock_streamerbot import EVENTS, MockStreamerBot  # noqa: E402
from sb_client import StreamerBot  # noqa: E402

config.RETRY_MAX_S = 1
config.HELLO_WAIT_S = 1


async def until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return False


def capture(tmp_path, password="", mock_password=None, case="insensitive", events=None):
    """Runs a mock and the client; returns (log, bot, mock) inside the coroutine given."""
    async def go(body):
        mock = await MockStreamerBot(password=password if mock_password is None else mock_password, case=case,
                                     events=events).start()
        log = EventLog(tmp_path / "e.db")
        bot = StreamerBot(mock.url, password, on_event=lambda s, t, d, ts: log.add(s, t, d, ts))
        task = asyncio.create_task(bot.run())
        try:
            return await body(log, bot, mock)
        finally:
            task.cancel()
            await mock.stop()
    return go


def test_subscribes_to_every_event_and_keeps_them(tmp_path):
    async def body(log, bot, mock):
        assert await until(lambda: bot.connected)
        assert bot.stats["subscribed"] == sum(len(v) for v in EVENTS.values())
        await mock.emit("Twitch", "Follow", {"user": {"login": "MossByte"}})
        await mock.emit("Raw", "Action", {"name": "random event timer", "user": None})
        await mock.emit("OBS", "SceneChanged", {"scene": {"sceneName": "BRB"}})
        await mock.emit("Twitch", "RewardRedemption", {"user": {"login": "vaan"}, "reward": {"title": "TTS"}})
        assert await until(lambda: log.count() == 4)
        rows = log.events()
        assert [(r["source"], r["type"]) for r in rows][::-1] == [
            ("Twitch", "Follow"), ("Raw", "Action"), ("OBS", "SceneChanged"), ("Twitch", "RewardRedemption")]
        assert rows[-1]["user"] == "mossbyte" and rows[-2]["label"] == "random event timer"
        assert rows[0]["sb_ts"]
        s = {(t["source"], t["type"]): t for t in log.summary()}
        assert s[("Twitch", "Follow")]["n"] == 1 and s[("Twitch", "Follow")]["example"]["user"]["login"] == "MossByte"
        assert [t["label"] for t in log.summary(by_label=True, source="twitch", type_="RewardRedemption")] == ["TTS"]
        assert [r["type"] for r in log.events(user="@Vaan")] == ["RewardRedemption"]
        assert [r["type"] for r in log.events(q="random event")] == ["Action"]
    asyncio.run(capture(tmp_path)(body))


def test_password(tmp_path):
    async def body(log, bot, mock):
        assert await until(lambda: bot.connected)
        await mock.emit("Twitch", "Raid", {"user": {"login": "big"}})
        assert await until(lambda: log.count() == 1)
    asyncio.run(capture(tmp_path, password="hunter2")(body))


def test_wrong_password_says_so_and_keeps_trying(tmp_path):
    async def body(log, bot, mock):
        assert await until(lambda: "password" in (bot.stats["last_error"] or ""))
        assert not bot.connected
        mock.password = "hunter2"                                 # (the next connection's challenge uses this)
        bot.password = "hunter2"
        assert await until(lambda: bot.connected, timeout=6)
    asyncio.run(capture(tmp_path, password="wrong", mock_password="hunter2")(body))


def test_source_names_spelled_either_way(tmp_path):
    async def body(log, bot, mock):
        assert await until(lambda: bot.connected)                 # GetEvents says "twitch", Subscribe wants "Twitch"
        assert bot.stats["subscribed"] == sum(len(v) for v in EVENTS.values())
        await mock.emit("Twitch", "Follow", {})
        assert await until(lambda: log.count() == 1)
    asyncio.run(capture(tmp_path, case="capitalised")(body))


def test_reconnects_and_subscribes_again(tmp_path):
    async def body(log, bot, mock):
        assert await until(lambda: bot.connected)
        for ws in list(mock.clients):
            await ws.close()
        assert await until(lambda: bot.stats["connects"] == 2, timeout=6)
        await mock.emit("Twitch", "Follow", {})
        assert await until(lambda: log.count() == 1)
    asyncio.run(capture(tmp_path)(body))


def test_new_event_types_are_picked_up_on_connect(tmp_path):
    events = {k: list(v) for k, v in EVENTS.items()}

    async def body(log, bot, mock):
        assert await until(lambda: bot.connected)
        events["kick"] = ["Follow"]                                # a Streamer.bot update adds a source
        for ws in list(mock.clients):
            await ws.close()
        assert await until(lambda: bot.stats["connects"] == 2 and "kick" in bot.stats["sources"], timeout=6)
        await mock.emit("Kick", "Follow", {})
        assert await until(lambda: log.count() == 1)
    asyncio.run(capture(tmp_path, events=events)(body))


def test_who_and_label():
    assert who({"user": {"login": "Moss", "name": "MossByte"}}) == "moss"
    assert who({"userName": "Pip"}) == "pip" and who({"user": None}) == "" and who(None) == ""
    assert label({"reward": {"title": "TTS"}}) == "TTS" and label({"name": "chair timeout"}) == "chair timeout"
    assert label({"viewers": 4}) == ""
