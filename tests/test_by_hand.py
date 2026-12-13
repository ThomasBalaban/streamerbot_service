"""The by-hand routes' answers (POST /gun, POST /chat_game), through the service's own app and hub link, against a
stand-in hub: ok only once the hub has taken the event (12-12: they said ok whenever the hub was connected)."""
import asyncio
import socket
import sys
import tempfile
from pathlib import Path

import httpx
import socketio
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
import sounds as sounds_mod  # noqa: E402
from gun import GunRelay  # noqa: E402

# main.py builds everything as it's imported: never against the real event log, Streamer.bot, her voice or the hub
assert "main" not in sys.modules, "main was imported before its settings were pointed away from the real ones"
_tmp = Path(tempfile.mkdtemp())
_kept = {k: getattr(config, k) for k in ("DB_PATH", "CHANNEL_STATE", "URL", "TTS_URL", "HUB_URL", "USE_HUB", "REDEEMS",
                                          "CHANNEL", "ME")}
config.DB_PATH, config.CHANNEL_STATE = _tmp / "events.db", _tmp / "channel_state.json"
config.URL, config.TTS_URL, config.HUB_URL = "ws://127.0.0.1:1/", "http://127.0.0.1:1", "http://127.0.0.1:1"
config.USE_HUB, config.REDEEMS, config.CHANNEL = True, False, False
config.ME = "NamiAlt"
import main  # noqa: E402
WIRED_GUN = main.gun
for _k, _v in _kept.items():
    setattr(config, _k, _v)

CHAIRED = "@Bob has been chaired. 🪑"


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


async def stand_in_hub(takes=True):
    """A hub on a free port. Taking: handlers for nami_gun / chat_game, so it answers like the real hub's relay
    handlers do. Not taking: none (a hub that doesn't relay them), so it never answers."""
    got = []
    hub = socketio.AsyncServer(async_mode="aiohttp")
    if takes:
        hub.on("nami_gun", lambda sid, data: got.append(("nami_gun", data)))
        hub.on("chat_game", lambda sid, data: got.append(("chat_game", data)))
    app = web.Application()
    hub.attach(app)
    runner = web.AppRunner(app)
    await runner.setup()
    port = _free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return f"http://127.0.0.1:{port}", got, runner


def with_service(hub_url, body, runner=None):
    """main's hub link pointed at hub_url, a fresh gun (off), and a client for main's routes (no lifespan: nothing
    connects to Streamer.bot or her voice)."""
    async def go():
        main.gun = GunRelay(main.sounds, "NamiAlt")
        main.sounds.hub_url = hub_url
        task = asyncio.create_task(main.sounds.run())
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://streamerbot")
        try:
            await body(client)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await client.aclose()
            if main.gun._ender:
                main.gun._ender.cancel()
            if runner:
                await runner.cleanup()
    return go()


def test_ok_once_the_hub_has_taken_it():
    async def go():
        url, got, runner = await stand_in_hub(takes=True)

        async def body(c):
            assert await until(lambda: main.sounds.stats["hub"])
            r = (await c.post("/gun", json={"phase": "shot", "user": "SomeViewer", "text": "hello?", "hit": True})).json()
            assert r["ok"] is True and r["why"] == "" and r["event"]["phase"] == "shot" and r["on"] is True
            assert [(ev, d["phase"], d["test"]) for ev, d in got] == [("nami_gun", "start", True), ("nami_gun", "shot", True)]
            r = (await c.post("/gun", json={"phase": "start"})).json()
            assert r == {"ok": False, "why": "it's already on", "event": {"already": "on"}, "on": True}   # nothing sent
            r = (await c.post("/gun", json={"phase": "end"})).json()
            assert r["ok"] is True and r["event"]["phase"] == "end" and r["on"] is False
            r = (await c.post("/chat_game", json={"text": CHAIRED})).json()
            assert r["ok"] is True and r["event"]["kind"] == "chaired" and got[-1][0] == "chat_game"
            assert len(got) == 4
            assert (await c.post("/chat_game", json={"text": "hi chat"})).json()["ok"] is False
            assert (await c.post("/gun", json={"phase": "aim"})).json()["ok"] is False
        await with_service(url, body, runner)
    asyncio.run(go())


def test_not_ok_when_the_hub_doesnt_take_it():
    """Connected the whole time, but the hub never takes the event (one without these handlers; a frozen one is the
    same): the old answer said ok, since it only looked at the connection."""
    async def go():
        url, got, runner = await stand_in_hub(takes=False)
        old = sounds_mod.ACK_WAIT_S
        sounds_mod.ACK_WAIT_S = 0.3

        async def body(c):
            assert await until(lambda: main.sounds.stats["hub"])
            for req in ({"phase": "start"}, {"phase": "shot", "user": "SomeViewer"}, {"phase": "end"}):
                r = (await c.post("/gun", json=req)).json()
                assert r["ok"] is False and r["why"] == "the hub didn't answer", (req, r)
            r = (await c.post("/chat_game", json={"text": "SNOWBALL FIGHTTTTT!!!"})).json()
            assert r["ok"] is False and r["why"] == "the hub didn't answer" and r["event"]["kind"] == "start"
            assert main.sounds.stats["hub"] is True and got == []
        try:
            await with_service(url, body, runner)
        finally:
            sounds_mod.ACK_WAIT_S = old
    asyncio.run(go())


def test_not_ok_without_a_hub():
    async def go():
        async def body(c):
            await asyncio.sleep(0.2)
            r = (await c.post("/gun", json={"phase": "start"})).json()
            assert r["ok"] is False and r["why"] == "the hub isn't connected" and r["on"] is True
            r = (await c.post("/chat_game", json={"text": CHAIRED})).json()
            assert r["ok"] is False and r["why"] == "the hub isn't connected"
            assert (await c.post("/gun", json={"phase": "end"})).json()["on"] is False
        await with_service(f"http://127.0.0.1:{_free_port()}", body)        # (nothing listening there)
    asyncio.run(go())


def test_her_account_is_config_me():
    """main.py hands the gun her login from config.ME (NAMI_STREAMERBOT_ME), as it does chat's games (12-12)."""
    assert WIRED_GUN.me == "namialt" and main.chat_games.me == "namialt"
