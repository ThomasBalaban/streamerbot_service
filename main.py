"""
streamerbot_service — every Streamer.bot event, captured (port 8024). See README.md.

Connects to Streamer.bot's WebSocket server on the Windows PC, subscribes to every event it can send
(sb_client.py) and keeps each one as it arrived (event_log.py). Viewers' sound commands (a reward or
chat command whose action plays a sound) go on to Nami through the hub as they happen (sounds.py);
everything else is only kept, for now. Nami plays sound redeems herself: [[redeem NAME]] in her line
runs that reward's action at its moment in her clip (redeems.py). The channel's predictions go to the
hub as they start, change, lock and end (predictions.py), for her bets. She changes the stream's title
([[title: X]], once every 10 minutes) and its game ([[game: X]], when Otter or a mod asks) through Otter's
"Nami's Toys" actions (channel.py).

HTTP:
  GET /health                         up, connected to Streamer.bot or not (and why), what it's subscribed to,
                                      how many events kept, the hub link and the sound commands passed on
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
from redeems import GAP_S, Redeemer
from sb_client import StreamerBot
from sounds import SoundRelay

log = EventLog(config.DB_PATH)
sounds = SoundRelay(config.HUB_URL, config.USE_HUB)
predictions = PredictionRelay(sounds)          # (through the same hub link)


def on_event(source, type_, data, ts):
    log.add(source, type_, data, ts)
    sounds.on_event(source, type_, data)
    redeems.on_event(source, type_, data)
    predictions.on_event(source, type_, data)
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
            **sounds.stats, **redeems.stats, **predictions.stats, "channel": channel.listing()}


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


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=config.PORT, log_level="warning")
