"""Viewers' sound commands (sounds.py): which Streamer.bot events are one, and passing them on to the hub."""
import asyncio
import socket
import sys
from pathlib import Path

import socketio
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from mock_streamerbot import MockStreamerBot  # noqa: E402
from sb_client import StreamerBot  # noqa: E402
from sounds import SoundRelay, sound_command, sound_words  # noqa: E402

config.RETRY_MAX_S = 1
config.HELLO_WAIT_S = 1


def step(name, run="run-1", **args):
    """A Raw SubAction event shaped like Streamer.bot 1.0.7's (stream 19, 2026-11-27)."""
    return {"parentName": "screetch", "type": 1, "id": run, "name": name,
            "arguments": {"runningActionId": run, **args}}


REWARD = dict(rewardName="screech", triggerName="Reward Redemption", user="TobyPasta", userName="tobypasta")
SCREECH = "Play sound, and finish before continuing at 68% (roblox-screech-psst-sound-(doors)-made-with-Voicemod.mp3)"


def test_a_reward_or_command_that_plays_a_sound_is_one():
    assert sound_command("Raw", "SubAction", step(SCREECH, **REWARD)) == {
        "user": "TobyPasta", "username": "tobypasta", "name": "screech", "sound": "roblox screech psst (doors)",
        "via": "reward", "run": "run-1"}
    cmd = sound_command("raw", "SubAction", step("Play sound at 50% (airhorn.wav)", command="!airhorn",
                                                 triggerName="Command Triggered", userName="mossbyte"))
    assert (cmd["user"], cmd["name"], cmd["sound"], cmd["via"]) == ("mossbyte", "!airhorn", "airhorn", "command")


def test_sounds_nobody_asked_for_are_not():
    # the random event timer, a watch streak's sting, a websocket message: no viewer's reward or command
    assert sound_command("Raw", "SubAction", step("Play sound at 32% (baldwithnobraids.mp3)",
                                                  triggerName="Timed Actions", timerName="random actions")) is None
    assert sound_command("Raw", "SubAction", step("Play sound (Inception Horn.mp3)", triggerName="Watch Streak",
                                                  userName="dcw_3400")) is None
    assert sound_command("Raw", "SubAction", step("Play sound (Inception Horn.mp3)",
                                                  triggerName="Websocket Client Message")) is None
    # a step that isn't "Play sound", and other events
    assert sound_command("Raw", "SubAction", {**step("Delay for 7000ms", **REWARD), "type": 1002}) is None
    assert sound_command("Twitch", "RewardRedemption", step(SCREECH, **REWARD)) is None
    assert sound_command("Raw", "SubAction", None) is None
    # hers (redeems.py passes those on itself): marked, or from her account even if the mark got lost
    assert sound_command("Raw", "SubAction", step(SCREECH, **REWARD, namiRedeem=True)) is None
    assert sound_command("Raw", "SubAction", step(SCREECH, **{**REWARD, "user": "PeepingNami",
                                                              "userName": "peepingnami", "userId": config.ME_ID})) is None
    assert sound_command("Raw", "SubAction", step(SCREECH, **REWARD, userId="12345")) is not None


def test_sound_words():
    assert sound_words("Play sound, and finish before continuing at 30% "
                       "(C_Freddy_-_Engage_the_camera_motherfucker (1).ogg)") == "C Freddy Engage the camera motherfucker"
    assert sound_words("Play sound at 35% (Inception Horn Sound Effect HD Angry Boat.mp3)") == "Inception Horn Angry Boat"
    assert sound_words(r"Play sound (C:\Users\otter\sounds\Seek fluid intake sound bite.mp3)") == "Seek fluid intake"
    assert sound_words("Play sound") == ""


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


def test_passed_on_to_the_hub_once_per_run():
    async def go():
        got = []
        hub = socketio.AsyncServer(async_mode="aiohttp")
        hub.on("sound_command", lambda sid, data: got.append(data))
        app = web.Application()
        hub.attach(app)
        runner = web.AppRunner(app)
        await runner.setup()
        port = _free_port()
        await web.TCPSite(runner, "127.0.0.1", port).start()

        mock = await MockStreamerBot().start()
        relay = SoundRelay(f"http://127.0.0.1:{port}")
        bot = StreamerBot(mock.url, on_event=lambda s, t, d, ts: relay.on_event(s, t, d))
        tasks = [asyncio.create_task(bot.run()), asyncio.create_task(relay.run())]
        try:
            assert await until(lambda: bot.connected and relay.stats["hub"])
            await mock.emit("Raw", "SubAction", step(SCREECH, run="a", **REWARD))
            await mock.emit("Raw", "SubAction", step("Play sound (second.mp3)", run="a", **REWARD))   # same run
            await mock.emit("Raw", "SubAction", step("Play sound (x.mp3)", run="b", triggerName="Timed Actions"))
            await mock.emit("Raw", "SubAction", step(SCREECH, run="c", **REWARD))
            assert await until(lambda: len(got) == 2)
            await asyncio.sleep(0.2)
            assert len(got) == 2
            assert got[0]["user"] == "TobyPasta" and got[0]["name"] == "screech" and got[0]["timestamp"]
            assert "run" not in got[0]
            assert relay.stats["sounds_passed"] == 2 and relay.stats["last_sound"]["name"] == "screech"
        finally:
            for t in tasks:
                t.cancel()
            await mock.stop()
            await runner.cleanup()
    asyncio.run(go())


def test_no_hub_no_trouble():
    async def go():
        relay = SoundRelay(f"http://127.0.0.1:{_free_port()}")       # nothing listening there
        task = asyncio.create_task(relay.run())
        relay.on_event("Raw", "SubAction", step(SCREECH, **REWARD))     # dropped, nothing raised
        await asyncio.sleep(0.3)
        assert relay.stats["hub"] is False and relay.stats["sounds_passed"] == 0
        task.cancel()
    asyncio.run(go())
