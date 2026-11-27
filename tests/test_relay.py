"""The bridge's Streamer.bot relay (windows/server.js, run under Node) between the service and a stand-in
Streamer.bot: everything passes through but what filter.js names, the profiles feed is the same as before,
and a Streamer.bot that isn't running is reported as such. Needs node and `npm install` in windows/ (skipped
otherwise)."""
import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import websockets

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import config  # noqa: E402
from event_log import EventLog  # noqa: E402
from mock_streamerbot import EVENTS, MockStreamerBot  # noqa: E402
from sb_client import StreamerBot  # noqa: E402

config.RETRY_MAX_S = 1
config.HELLO_WAIT_S = 1

WINDOWS = HERE / "windows"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE or not (WINDOWS / "node_modules" / "ws").exists(),
                                reason="needs node and `npm install` in streamerbot_service/windows")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return False


class Bridge:
    """windows/server.js as it is, with only its profiles file, port and Streamer.bot address swapped."""

    def __init__(self, tmp_path, sb_port):
        self.port = free_port()
        self.profiles = tmp_path / "otter_profiles.json"
        self.profiles.write_text(json.dumps({"mossbyte": {"TotalChatMessages": 3}}))
        src = (WINDOWS / "server.js").read_text()
        for pattern, value in ((r"const PROFILES_PATH = '[^']*';", f"const PROFILES_PATH = {json.dumps(str(self.profiles))};"),
                               (r"const PORT = \d+;", f"const PORT = {self.port};"),
                               (r"const STREAMERBOT_URL = '[^']*';", f"const STREAMERBOT_URL = 'ws://127.0.0.1:{sb_port}/';")):
            src, n = re.subn(pattern, value, src)
            assert n == 1, pattern
        self.script = tmp_path / "server.js"
        self.script.write_text(src)
        self.filter = tmp_path / "filter.js"                           # (next to it, as on the PC)
        self.filter.write_text((WINDOWS / "filter.js").read_text())
        self.proc, self.out = None, ""

    async def __aenter__(self):
        self.proc = subprocess.Popen([NODE, str(self.script)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     env={**os.environ, "NODE_PATH": str(WINDOWS / "node_modules")})

        def listening():
            with socket.socket() as s:
                return s.connect_ex(("127.0.0.1", self.port)) == 0
        assert await until(listening, timeout=10), "the bridge didn't start"
        await asyncio.sleep(0.3)                          # (chokidar's watch getting ready)
        return self

    async def __aexit__(self, *exc):
        self.proc.terminate()
        self.proc.wait(timeout=5)
        self.out = self.proc.stdout.read().decode(errors="replace")

    def url(self, path=""):
        return f"ws://127.0.0.1:{self.port}{path}"


async def recv_json(ws, timeout=3):
    return json.loads(await asyncio.wait_for(ws.recv(), timeout))


def test_relay_passes_everything_and_the_profiles_feed_is_unchanged(tmp_path):
    async def go():
        mock = await MockStreamerBot(password="hunter2").start()
        try:
            async with Bridge(tmp_path, mock.port) as bridge:
                game = await websockets.connect(bridge.url())                 # what otter-points does
                first = await recv_json(game)
                assert first == {"type": "profiles", "data": {"mossbyte": {"TotalChatMessages": 3}}}

                raw = await websockets.connect(bridge.url("/streamerbot"))    # the relay greets like Streamer.bot
                assert (await recv_json(raw))["request"] == "Hello"

                log = EventLog(tmp_path / "e.db")
                bot = StreamerBot(bridge.url("/streamerbot"), "hunter2",
                                  on_event=lambda s, t, d, ts: log.add(s, t, d, ts))
                task = asyncio.create_task(bot.run())
                try:
                    assert await until(lambda: bot.connected), bot.stats
                    assert bot.stats["subscribed"] == sum(len(v) for v in EVENTS.values())
                    assert bot.stats["instance"]["name"] == "Mock Streamer.bot"
                    await mock.emit("Twitch", "Raid", {"user": {"login": "BigStreamer"}, "viewers": 42})
                    await mock.emit("Raw", "Action", {"name": "random event timer", "user": None})
                    assert await until(lambda: log.count() == 2)
                    assert [r["type"] for r in log.events()][::-1] == ["Raid", "Action"]
                    assert log.events(type_="Raid")[0]["data"]["viewers"] == 42

                    bridge.profiles.write_text(json.dumps({"mossbyte": {"TotalChatMessages": 4}}))
                    update = await recv_json(game, timeout=5)                  # the feed still goes out
                    assert update["data"]["mossbyte"]["TotalChatMessages"] == 4
                    with pytest.raises(asyncio.TimeoutError):                  # but never to relay clients
                        await asyncio.wait_for(raw.recv(), 1)
                finally:
                    task.cancel()
                await game.close()
                await raw.close()
        finally:
            await mock.stop()
    asyncio.run(go())


def test_streamerbot_not_running_is_reported_and_picked_up_when_it_is(tmp_path):
    async def go():
        sb_port = free_port()
        async with Bridge(tmp_path, sb_port) as bridge:
            bot = StreamerBot(bridge.url("/streamerbot"), "", on_event=lambda *a: None)
            task = asyncio.create_task(bot.run())
            try:
                assert await until(lambda: "isn't answering" in (bot.stats["last_error"] or "")), bot.stats
                assert not bot.connected
                game = await websockets.connect(bridge.url())                 # the bridge itself is fine
                assert (await recv_json(game))["type"] == "profiles"
                await game.close()

                mock = await MockStreamerBot(port=sb_port).start()            # Streamer.bot starts
                try:
                    assert await until(lambda: bot.connected, timeout=8), bot.stats
                    for ws in list(mock.clients):                             # and closes it later
                        await ws.close()
                    assert await until(lambda: bot.stats["connects"] == 2, timeout=8), bot.stats
                finally:
                    await mock.stop()
            finally:
                task.cancel()
    asyncio.run(go())


def test_filter_js_drops_what_it_names_and_is_read_again_when_saved(tmp_path):
    async def go():
        mock = await MockStreamerBot().start()
        try:
            async with Bridge(tmp_path, mock.port) as bridge:
                log = EventLog(tmp_path / "e.db")
                bot = StreamerBot(bridge.url("/streamerbot"), "", on_event=lambda s, t, d, ts: log.add(s, t, d, ts))
                task = asyncio.create_task(bot.run())
                try:
                    assert await until(lambda: bot.connected), bot.stats  # (answers to requests always pass)
                    for name in ("shelldon_blinking", "shellkor_blinking", "Shelly_Blinking"):
                        await mock.emit("Misc", "TimedAction", {"id": "x", "name": name, "counter": 1})
                    await mock.emit("Misc", "TimedAction", {"name": "Present Viewers Tracker Timer", "counter": 1})
                    await mock.emit("Raw", "Action", {"name": "shelly_blinking"})      # only the timer is noise
                    await mock.emit("Twitch", "Follow", {"user": {"login": "mossbyte"}})
                    assert await until(lambda: log.count() == 3)
                    await asyncio.sleep(0.3)
                    assert sorted((r["type"], r["label"]) for r in log.events()) == [
                        ("Action", "shelly_blinking"), ("Follow", ""), ("TimedAction", "Present Viewers Tracker Timer")]

                    # saved with different rules: used from then on, no restart
                    bridge.filter.write_text("module.exports = [{ source: 'twitch', type: 'follow' }];")
                    end = time.time() + 8
                    while True:                                    # (until a blink gets through again)
                        n = log.count()
                        await mock.emit("Misc", "TimedAction", {"name": "shelly_blinking"})
                        await asyncio.sleep(0.15)
                        if log.count() > n:
                            break
                        assert time.time() < end, "filter.js wasn't read again"
                    await mock.emit("Twitch", "Follow", {"user": {"login": "pip"}})
                    await mock.emit("Twitch", "Raid", {"user": {"login": "big"}})
                    assert await until(lambda: log.events(type_="Raid"))
                    assert not log.events(user="pip")

                    # a mistake in it keeps the rules it had
                    bridge.filter.write_text("module.exports = [ { source: 'twitch' ")
                    await asyncio.sleep(1.5)
                    await mock.emit("Twitch", "Follow", {"user": {"login": "pip"}})
                    await mock.emit("Twitch", "Cheer", {"user": {"login": "big"}})
                    assert await until(lambda: log.events(type_="Cheer"))
                    assert not log.events(user="pip")
                finally:
                    task.cancel()
            assert "filter.js read, 1 rule(s)" in bridge.out and "filter.js has a problem" in bridge.out, bridge.out
        finally:
            await mock.stop()
    asyncio.run(go())
