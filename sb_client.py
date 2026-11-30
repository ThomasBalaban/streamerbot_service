"""
sb_client.py — a client of Streamer.bot's WebSocket server that subscribes to every event it has.

On each connect:
  1. Streamer.bot says Hello (with a salt and challenge when its Authentication is on); with a password
     set, we Authenticate (base64(sha256(base64(sha256(password + salt)) + challenge)), as its docs say).
  2. GetEvents: every event this Streamer.bot can send, grouped by source.
  3. Subscribe to all of them. Its docs spell the sources both "twitch" (GetEvents) and "Twitch" (the
     Subscribe example), so if subscribing the way GetEvents spells them takes nothing, we try again
     capitalised.
Then every event goes to on_event(source, type, data, timestamp) until the connection drops, and we
reconnect (1 s, doubling to RETRY_MAX_S). Asking for the list on every connect picks up event types a
Streamer.bot update adds. Nothing here changes anything in Streamer.bot. on_connect() (async) runs after
each subscribe, and request() sends one more request on the open connection: her redeems (redeems.py)
use them for GetActions and DoAction.

The same works straight to Streamer.bot or through the bridge's relay (windows/server.js), which passes
everything through unchanged; when the bridge can't reach Streamer.bot it closes the connection saying
why, and that reason is what /health shows.
"""
import asyncio
import base64
import hashlib
import itertools
import json
import socket
import time

import websockets

import config


def auth_string(password, salt, challenge):
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


class StreamerBotError(Exception):
    pass


class StreamerBot:
    def __init__(self, url, password="", on_event=None, on_connect=None):
        self.url, self.password = url, password
        self.on_event = on_event or (lambda source, type_, data, ts: None)
        self.on_connect = on_connect
        self.connected = False
        self._ws = None
        self._ids = itertools.count(1)
        self._pending = {}
        self.stats = {"instance": None, "subscribed": 0, "sources": [], "events": 0, "last_event": None,
                      "connects": 0, "last_error": None, "since": None}

    async def run(self):
        """Forever: connect, subscribe to everything, take events; back off and retry when it fails."""
        wait = 1
        while True:
            try:
                # IPv4 only: the PC's .local name also gives an IPv6 address it never answers on, and
                # trying that first would use up the whole open_timeout.
                async with websockets.connect(self.url, max_size=2 ** 24, ping_interval=30, ping_timeout=30,
                                              open_timeout=10, family=socket.AF_INET) as ws:
                    await self._session(ws)
                    wait = 1
            except asyncio.CancelledError:
                raise
            except websockets.ConnectionClosed as e:
                reason = e.rcvd.reason if e.rcvd else ""
                self._error(reason or f"{type(e).__name__}: {e}")
            except Exception as e:
                self._error(f"{type(e).__name__}: {e}" if str(e) else type(e).__name__)
            self.connected = False
            await asyncio.sleep(wait)
            wait = min(wait * 2, config.RETRY_MAX_S)

    def _error(self, text):
        if text != self.stats["last_error"]:
            print(f"⚠️  [Streamer.bot] {text}", flush=True)
        self.stats["last_error"] = text

    async def _session(self, ws):
        hello = asyncio.get_running_loop().create_future()
        reader = asyncio.create_task(self._read(ws, hello))
        try:
            try:
                greeting = await asyncio.wait_for(asyncio.shield(hello), config.HELLO_WAIT_S)
            except asyncio.TimeoutError:
                greeting = {}
            info = greeting.get("info") or {}
            self.stats["instance"] = {k: info.get(k) for k in ("name", "version", "os")} if info else None
            if greeting.get("authentication"):
                if self.password:
                    a = greeting["authentication"]
                    r = await self._request(ws, {"request": "Authenticate",
                                                 "authentication": auth_string(self.password, a.get("salt", ""), a.get("challenge", ""))})
                    if r.get("status") != "ok":
                        raise StreamerBotError(f"Streamer.bot turned down the password: {r.get('error') or r}")
                else:
                    self._error("Streamer.bot's authentication is on: set NAMI_STREAMERBOT_PASSWORD (trying without)")
            r = await self._request(ws, {"request": "GetEvents"})
            available = r.get("events") if isinstance(r.get("events"), dict) else {}
            if not available:
                raise StreamerBotError(f"GetEvents gave no events: {r}")
            subscribed = await self._subscribe(ws, available)
            self._ws, self.connected = ws, True
            self.stats.update(subscribed=subscribed, sources=sorted(available), connects=self.stats["connects"] + 1,
                              since=time.time(), last_error=None)
            print(f"🤖 [Streamer.bot] connected to {self.stats['instance'] or self.url}: subscribed to {subscribed} "
                  f"events from {', '.join(sorted(available))}", flush=True)
            if self.on_connect:
                asyncio.get_running_loop().create_task(self._connected_hook())
            await reader                                        # until the connection drops
            raise StreamerBotError(f"connection closed: {ws.close_reason}" if ws.close_reason else "connection closed")
        finally:
            reader.cancel()
            self._ws, self.connected = None, False

    async def _connected_hook(self):
        try:
            await self.on_connect()
        except Exception as e:
            self._error(f"after connecting: {type(e).__name__}: {e}")

    async def request(self, req):
        """One request on the open connection ({"request": "DoAction", ...}); Streamer.bot's answer.
        StreamerBotError when there's no connection (or it closes before the answer)."""
        ws = self._ws
        if not self.connected or ws is None:
            raise StreamerBotError("not connected to Streamer.bot")
        return await self._request(ws, req)

    async def _subscribe(self, ws, available):
        """Subscribe to everything GetEvents listed; returns how many event types it took."""
        for spelling in (available, {k[:1].upper() + k[1:]: v for k, v in available.items()}):
            r = await self._request(ws, {"request": "Subscribe", "events": spelling})
            got = r.get("events")
            n = sum(len(v) for v in got.values() if isinstance(v, list)) if isinstance(got, dict) else 0
            if r.get("status") == "ok" and n:
                return n
        raise StreamerBotError(f"Streamer.bot took none of the subscriptions: {r}")

    async def _request(self, ws, req):
        rid = f"nami-{next(self._ids)}"
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            await ws.send(json.dumps({**req, "id": rid}))
            return await asyncio.wait_for(fut, config.REQUEST_WAIT_S)
        finally:
            self._pending.pop(rid, None)
            if fut.done() and not fut.cancelled():
                fut.exception()          # (the connection closed under it: seen, so asyncio doesn't warn)
            else:
                fut.cancel()

    async def _read(self, ws, hello):
        try:
            async for raw in self._messages(ws):
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if isinstance(msg.get("event"), dict):
                    self._event(msg)
                elif msg.get("request") == "Hello":
                    if not hello.done():
                        hello.set_result(msg)
                elif msg.get("id") in self._pending and not self._pending[msg["id"]].done():
                    self._pending[msg["id"]].set_result(msg)
        finally:
            if not hello.done():
                hello.set_result({})
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_exception(StreamerBotError(f"connection closed: {ws.close_reason}" if ws.close_reason
                                                       else "connection closed"))

    @staticmethod
    async def _messages(ws):
        """The connection's messages until it closes, however it closes (the reason is on ws)."""
        try:
            async for raw in ws:
                yield raw
        except websockets.ConnectionClosed:
            return

    def _event(self, msg):
        ev = msg["event"]
        source, type_ = str(ev.get("source") or "?"), str(ev.get("type") or "?")
        self.stats["events"] += 1
        self.stats["last_event"] = {"source": source, "type": type_, "at": time.time()}
        try:
            self.on_event(source, type_, msg.get("data"), msg.get("timeStamp") or "")
        except Exception as e:                                   # (one bad event never drops the connection)
            self._error(f"couldn't keep a {source}.{type_} event: {e!r}")
