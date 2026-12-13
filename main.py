"""
streamerbot_service — every Streamer.bot event, captured (port 8024). See README.md.

Connects to Streamer.bot's WebSocket server on the Windows PC, subscribes to every event it can send
(sb_client.py) and keeps each one as it arrived (event_log.py). Viewers' sound commands (a reward or
chat command whose action plays a sound) go on to Nami through the hub as they happen (sounds.py);
everything else is only kept, for now. Nami plays sound redeems herself: [[redeem NAME]] in her line
runs that reward's action at its moment in her clip (redeems.py). The channel's predictions go to the
hub as they start, change, lock and end (predictions.py), for her bets. Follows, subs, gift subs, raids and
bits go to the hub as they happen (stream_events.py), for her reactions. Otter's "NAMI HAS A GUN" random event goes to
the hub as it starts, shoots at each chat message and ends (gun.py): her avatar pulls a gun. Chat's games (Russian roulette,
the snowball fight, the chair timeout) go to the hub as their results post in chat under her name (chat_games.py), for her
reactions as their host. She changes the stream's title
([[title: X]], once every 10 minutes) and its game ([[game: X]], when Otter or a mod asks) through Otter's
"Nami's Toys" actions (channel.py).

HTTP:
  GET /health                         up, connected to Streamer.bot or not (and why), what it's subscribed to,
                                      how many events kept, the hub link, the sound commands and stream events
                                      passed on
  GET /summary?hours=&by=label&source=&type=   what came through: per source/type (or per label: which
                                      actions ran, which rewards), counts, people, first/last, an example
  GET /events?source=&type=&user=&q=&hours=&before=&limit=   the events themselves, newest first
  GET /redeems                        her sound redeems: on or not, connected or not, the list
                                      ({name, action, cost, sound}); the director puts it in her prompt
  POST /redeem {"name", "times"?}     plays one of hers now, as she would (to try one by hand)
  GET /channel                        her title / game changes: whether she can change the title now (or in how
                                      long), whether someone's asked for a game change, Twitch's title and game
  POST /channel/asked {"by", "for_s"?}   Otter or a mod just talked to her: a game change is allowed (the director)
  POST /channel/title {"title"}       changes the title now, by her rules (to try it by hand: it starts her 10 minutes)
  POST /channel/game {"game"}         changes the game now (by hand: Otter's asking, so no ask needed)
  POST /stream_event {"kind", "user", "viewers"?, "bits"?, "count"?, "months"?, "text"?, ...}   a made-up follow /
                                      sub / resub / gift_sub / gift_bomb / raid / cheer to her now, to try her
                                      reaction (marked as a test)
  POST /gun {"phase": "start" | "shot" | "end", "user"?, "text"?, "hit"?}   Otter's "Nami has a gun" event by hand: her
                                      avatar pulls the gun, shoots at a made-up chat message, puts it away (a test)
  POST /chat_game {"text"}            one of the games' chat lines, pasted ("💥 BANG! @X pulled the trigger..."): passed
                                      on to her as if it had just posted (a test)
"""
import asyncio
import time
from contextlib import asynccontextmanager
from typing import Optional

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel

import config
from event_log import EventLog
from channel import Channel
from predictions import PredictionRelay
from stream_events import StreamEventRelay, by_hand
from gun import GunRelay
from chat_games import ChatGameRelay
from redeems import GAP_S, Redeemer
from sb_client import StreamerBot
from sounds import SoundRelay

log = EventLog(config.DB_PATH)
sounds = SoundRelay(config.HUB_URL, config.USE_HUB)
predictions = PredictionRelay(sounds)          # (through the same hub link)
stream_events = StreamEventRelay(sounds)
gun = GunRelay(sounds, config.ME)
chat_games = ChatGameRelay(sounds, config.ME)


def on_event(source, type_, data, ts):
    log.add(source, type_, data, ts)
    sounds.on_event(source, type_, data)
    redeems.on_event(source, type_, data)
    predictions.on_event(source, type_, data)
    stream_events.on_event(source, type_, data)
    gun.on_event(source, type_, data)
    chat_games.on_event(source, type_, data)
    channel.on_event(source, type_, data)


async def on_connect():
    for part in (redeems, channel):
        try:
            await part.on_connect()
        except Exception as e:
            print(f"⚠️  [Streamer.bot] couldn't read the actions on connect: {e}", flush=True)


bot = StreamerBot(config.URL, config.PASSWORD, on_event=on_event)
redeems = Redeemer(bot, log, sounds, config.TTS_URL, config.REDEEMS, config.ME, config.ME_ID)
channel = Channel(bot, sounds, log, config.TTS_URL, config.CHANNEL, config.ME, config.ME_ID, config.CHANNEL_STATE)
bot.on_connect = on_connect


@asynccontextmanager
async def lifespan(app: FastAPI):
    print(f"🤖 [Streamer.bot] {config.DB_PATH} — {log.count()} events kept; connecting to {config.URL}", flush=True)
    tasks = [asyncio.create_task(x) for x in (bot.run(), sounds.run(), redeems.run(), channel.run())]
    if not config.USE_HUB:
        print("🔇 [Streamer.bot] NAMI_STREAMERBOT_HUB=0: sound commands stay here, nothing goes to the hub", flush=True)
    if not config.REDEEMS:
        print("🔇 [Streamer.bot] NAMI_STREAMERBOT_REDEEMS=0: she can't play sound redeems", flush=True)
    if not config.CHANNEL:
        print("🔇 [Streamer.bot] NAMI_STREAMERBOT_CHANNEL=0: she can't change the title or game", flush=True)
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="streamerbot_service", lifespan=lifespan)


def _since(hours):
    return time.time() - hours * 3600 if hours else None


@app.get("/health")
async def health():
    return {"status": "ok", "connected": bot.connected, "url": config.URL, "kept": log.count(), **bot.stats,
            **sounds.stats, **redeems.stats, **predictions.stats, **stream_events.stats, **gun.stats, **chat_games.stats,
            "channel": channel.listing()}


@app.get("/summary")
async def summary(hours: float = 0, by: str = "", source: str = "", type: str = ""):
    return {"types": log.summary(_since(hours), by_label=by == "label", source=source, type_=type)}


@app.get("/events")
async def events(source: str = "", type: str = "", user: str = "", q: str = "", hours: float = 0,
                 before: Optional[int] = None, limit: int = 100):
    return {"events": log.events(source, type, user, q, _since(hours), before, limit)}


@app.get("/redeems")
async def list_redeems():
    return redeems.listing()


class RedeemRequest(BaseModel):
    name: str
    times: int = 1


@app.post("/redeem")
async def redeem(req: RedeemRequest):
    times = max(1, min(req.times, 10))
    first = await redeems.redeem(req.name)
    if first["ok"] and times > 1:
        redeems.schedule(f"by-hand-{time.time()}", [(GAP_S, req.name)] * (times - 1))   # (the first just went)
    return {**first, "times": times if first["ok"] else 0}


@app.get("/channel")
async def channel_listing():
    return channel.listing()


class AskedRequest(BaseModel):
    by: str = "Otter"
    for_s: float = 120.0


@app.post("/channel/asked")
async def channel_asked(req: AskedRequest):
    channel.allow_game(req.by, req.for_s)
    return {"ok": True, "asked_by": req.by}


class TitleRequest(BaseModel):
    title: str


@app.post("/channel/title")
async def channel_title(req: TitleRequest):
    return await channel.change("title", req.title, by_hand=True)


class GameRequest(BaseModel):
    game: str


@app.post("/channel/game")
async def channel_game(req: GameRequest):
    return await channel.change("game", req.game, by_hand=True)


class StreamEventRequest(BaseModel):
    kind: str
    user: str = ""
    viewers: int = 0
    bits: int = 0
    count: int = 0
    months: int = 0
    streak: int = 0
    text: str = ""
    recipient: str = ""
    tier: str = ""


@app.post("/stream_event")
async def stream_event_by_hand(req: StreamEventRequest):
    e = by_hand(**req.model_dump())
    if not e:
        return {"ok": False, "why": "kind must be follow, sub, resub, gift_sub, gift_bomb, raid or cheer (with a user)"}
    sent = await stream_events.try_one(e)
    return {"ok": sent, "why": "" if sent else _not_sent_why(), "event": e}


class GunRequest(BaseModel):
    phase: str
    user: str = "SomeViewer"
    text: str = "hello?"
    hit: Optional[bool] = None


def _not_sent_why() -> str:
    """Why a by-hand event didn't reach the hub (its ok is the hub's answer, 12-12)."""
    return "the hub didn't answer" if sounds.stats.get("hub") else "the hub isn't connected"


@app.post("/gun")
async def gun_by_hand(req: GunRequest):
    if req.phase not in ("start", "shot", "end"):
        return {"ok": False, "why": "phase must be start, shot or end"}
    e, sent = await gun.by_hand(req.phase, req.user, req.text, req.hit)
    if not e:                                   # (nothing sent)
        already = "on" if req.phase == "start" else "off"
        return {"ok": False, "why": f"it's already {already}", "event": {"already": already}, "on": gun.on}
    return {"ok": sent, "why": "" if sent else _not_sent_why(), "event": e, "on": gun.on}


class ChatGameRequest(BaseModel):
    text: str


@app.post("/chat_game")
async def chat_game_by_hand(req: ChatGameRequest):
    e, sent = await chat_games.by_hand(req.text)
    if not e:
        return {"ok": False, "why": "that isn't one of the roulette / snowball fight / chair lines"}
    return {"ok": sent, "why": "" if sent else _not_sent_why(), "event": e}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=config.PORT, log_level="warning")
