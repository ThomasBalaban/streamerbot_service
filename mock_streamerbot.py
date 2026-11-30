"""
mock_streamerbot.py — a stand-in for Streamer.bot's WebSocket server, for the tests and for trying the
service without the Windows PC. It follows Streamer.bot's docs: Hello on connect (with a salt and
challenge when a password is set), Authenticate, GetEvents (sources spelled lowercase), Subscribe, and
events pushed as {timeStamp, event: {source, type}, data} to whoever subscribed. GetActions lists
`actions`; DoAction runs nothing, it notes the request in `done` and answers like Streamer.bot 1.0.7
("The action '<id>' was not found" for one it doesn't have), then, for an action in `plays`, pushes the
Raw "Play sound" step that action would, with the arguments it was given.

  python mock_streamerbot.py [--port 18080] [--password secret]   pushes a demo event every few seconds
  NAMI_STREAMERBOT_URL=ws://127.0.0.1:18080/ python main.py        then points the service at it
"""
import argparse
import asyncio
import base64
import json
import os
import random
from datetime import datetime, timezone

import websockets

from sb_client import auth_string

EVENTS = {"general": ["Custom"],
          "twitch": ["Follow", "Sub", "ReSub", "GiftSub", "GiftBomb", "Raid", "Cheer", "RewardRedemption",
                     "ChatMessage", "Whisper", "HypeTrainStart"],
          "raw": ["Action", "SubAction", "ActionCompleted"],
          "misc": ["TimedAction"],
          "obs": ["SceneChanged"],
          "command": ["Triggered"]}


class MockStreamerBot:
    def __init__(self, port=0, password="", events=None, case="insensitive", actions=None, plays=None):
        """case: how Subscribe matches source names. "insensitive", "exact" (as GetEvents spells them),
        or "capitalised" (only "Twitch", not "twitch"). actions: GetActions' list; plays: action id ->
        the "Play sound" step's name."""
        self.port, self.password, self.case = port, password, case
        self.events = events or EVENTS
        self.actions = actions or []
        self.plays = plays or {}
        self.done = []                           # DoAction requests: (when, action, args)
        self.clients = {}                        # ws -> {(source lowercased, type)}
        self.server = None

    async def start(self):
        self.server = await websockets.serve(self._handle, "127.0.0.1", self.port)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    @property
    def url(self):
        return f"ws://127.0.0.1:{self.port}/"

    def _matches(self, name):
        for real in self.events:
            if (self.case == "insensitive" and name.lower() == real.lower()) or (self.case == "exact" and name == real) \
                    or (self.case == "capitalised" and name == real[:1].upper() + real[1:]):
                return real
        return None

    async def _handle(self, ws):
        salt, challenge = base64.b64encode(os.urandom(16)).decode(), base64.b64encode(os.urandom(16)).decode()
        hello = {"timestamp": datetime.now(timezone.utc).isoformat(), "session": "mock", "request": "Hello",
                 "info": {"instanceId": "mock", "name": "Mock Streamer.bot", "version": "0.2.5", "os": "windows",
                          "osVersion": "10", "mode": "ui", "darkMode": True, "source": "websocketServer"}}
        if self.password:
            hello["authentication"] = {"salt": salt, "challenge": challenge}
        await ws.send(json.dumps(hello))
        self.clients[ws] = set()
        try:
            async for raw in ws:
                req = json.loads(raw)
                rid, kind = req.get("id"), req.get("request")
                if kind == "Authenticate":
                    ok = req.get("authentication") == auth_string(self.password, salt, challenge)
                    await ws.send(json.dumps({"status": "ok" if ok else "error", "id": rid}))
                elif kind == "GetEvents":
                    await ws.send(json.dumps({"status": "ok", "id": rid, "events": self.events}))
                elif kind == "Subscribe":
                    took = {}
                    for name, types in (req.get("events") or {}).items():
                        real = self._matches(name)
                        if real:
                            got = [t for t in types if t in self.events[real]]
                            self.clients[ws] |= {(real, t) for t in got}
                            took[name] = got
                    await ws.send(json.dumps({"status": "ok", "id": rid, "events": took}))
                elif kind == "GetActions":
                    await ws.send(json.dumps({"status": "ok", "id": rid, "count": len(self.actions), "actions": self.actions}))
                elif kind == "DoAction":
                    act = req.get("action") or {}
                    found = next((a for a in self.actions if a["id"] == act.get("id")), None)
                    if not found:
                        await ws.send(json.dumps({"status": "error", "id": rid,
                                                  "error": f"The action '{act.get('id')}' was not found"}))
                        continue
                    self.done.append((asyncio.get_running_loop().time(), found, req.get("args") or {}))
                    await ws.send(json.dumps({"status": "ok", "id": rid}))
                    if found["id"] in self.plays:
                        run = os.urandom(8).hex()
                        await self.emit("Raw", "SubAction", {
                            "parentId": found["id"], "parentName": found["name"], "type": 1, "id": run,
                            "name": self.plays[found["id"]],
                            "arguments": {**(req.get("args") or {}), "actionName": found["name"], "runningActionId": run}})
                else:
                    await ws.send(json.dumps({"status": "error", "id": rid}))
        except websockets.ConnectionClosed:
            pass
        finally:
            self.clients.pop(ws, None)

    async def emit(self, source, type_, data):
        msg = json.dumps({"timeStamp": datetime.now(timezone.utc).isoformat(),
                          "event": {"source": source, "type": type_}, "data": data})
        for ws, subs in list(self.clients.items()):
            if (source.lower(), type_) in subs:
                await ws.send(msg)


DEMO = [("Twitch", "Follow", {"user": {"login": "mossbyte", "name": "MossByte"}}),
        ("Twitch", "Raid", {"user": {"login": "bigstreamer", "name": "BigStreamer"}, "viewers": 42}),
        ("Twitch", "RewardRedemption", {"user": {"login": "vaanturtle"}, "reward": {"title": "TTS", "cost": 500},
                                        "user_input": "hello nami"}),
        ("Raw", "Action", {"id": "1", "actionId": "a1", "name": "random event timer", "arguments": {},
                           "user": None}),
        ("Raw", "SubAction", {"id": "2", "actionId": "a1", "parentId": "a1", "parentName": "random event timer",
                              "type": 208, "name": "Run Action"}),
        ("Twitch", "Cheer", {"user": {"login": "oncearaccoon"}, "bits": 100, "message": "cheer100 nami"})]


async def demo(port, password):
    mock = await MockStreamerBot(port, password).start()
    print(f"mock Streamer.bot on {mock.url}" + (" (password set)" if password else ""), flush=True)
    while True:
        await asyncio.sleep(3)
        await mock.emit(*random.choice(DEMO))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=18080)
    p.add_argument("--password", default="")
    a = p.parse_args()
    asyncio.run(demo(a.port, a.password))
