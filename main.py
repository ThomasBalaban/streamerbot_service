"""
streamerbot_service — every Streamer.bot event, captured (port 8024). See README.md.

Connects to Streamer.bot's WebSocket server on the Windows PC, subscribes to every event it can send
(sb_client.py) and keeps each one as it arrived (event_log.py). Viewers' sound commands (a reward or
chat command whose action plays a sound) go on to Nami through the hub as they happen (sounds.py);
everything else is only kept, for now.

HTTP:
  GET /health                         up, connected to Streamer.bot or not (and why), what it's subscribed to,
                                      how many events kept, the hub link and the sound commands passed on
  GET /summary?hours=&by=label&source=&type=   what came through: per source/type (or per label: which
                                      actions ran, which rewards), counts, people, first/last, an example
  GET /events?source=&type=&user=&q=&hours=&before=&limit=   the events themselves, newest first
"""
import asyncio
import time
from contextlib import asynccontextmanager
from typing import Optional

import uvicorn
from fastapi import FastAPI

import config
from event_log import EventLog
from sb_client import StreamerBot
from sounds import SoundRelay

log = EventLog(config.DB_PATH)
sounds = SoundRelay(config.HUB_URL, config.USE_HUB)


def on_event(source, type_, data, ts):
    log.add(source, type_, data, ts)
    sounds.on_event(source, type_, data)


bot = StreamerBot(config.URL, config.PASSWORD, on_event=on_event)


@asynccontextmanager
async def lifespan(app: FastAPI):
    print(f"🤖 [Streamer.bot] {config.DB_PATH} — {log.count()} events kept; connecting to {config.URL}", flush=True)
    tasks = [asyncio.create_task(bot.run()), asyncio.create_task(sounds.run())]
    if not config.USE_HUB:
        print("🔇 [Streamer.bot] NAMI_STREAMERBOT_HUB=0: sound commands stay here, nothing goes to the hub", flush=True)
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="streamerbot_service", lifespan=lifespan)


def _since(hours):
    return time.time() - hours * 3600 if hours else None


@app.get("/health")
async def health():
    return {"status": "ok", "connected": bot.connected, "url": config.URL, "kept": log.count(), **bot.stats,
            **sounds.stats}


@app.get("/summary")
async def summary(hours: float = 0, by: str = "", source: str = "", type: str = ""):
    return {"types": log.summary(_since(hours), by_label=by == "label", source=source, type_=type)}


@app.get("/events")
async def events(source: str = "", type: str = "", user: str = "", q: str = "", hours: float = 0,
                 before: Optional[int] = None, limit: int = 100):
    return {"events": log.events(source, type, user, q, _since(hours), before, limit)}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=config.PORT, log_level="warning")
