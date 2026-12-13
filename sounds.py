"""
sounds.py — viewers' sound commands, passed on to Nami (through the hub, to the director).

A sound command is a channel point reward or a chat command whose Streamer.bot action plays a sound.
Streamer.bot says so itself, step by step: each step that runs is a Raw SubAction event, and type 1
is "Play sound" (its name ends in the sound's file). So a sound reward Otter adds later is picked up
with nothing to list or set. Sounds Streamer.bot plays on its own (the random event timer, a watch
streak's sting, a websocket message) aren't anyone's command and aren't passed on.

Each one goes to the hub as `sound_command`, once per action run:
  {"user": "TobyPasta", "username": "tobypasta", "name": "screech",
   "sound": "roblox screech psst (doors)", "via": "reward", "timestamp": 1795853392.3}
Nami's own (redeems.py, via "nami") go the same way, sent when she runs one; the steps her run sets
off carry the MARK argument and aren't passed on again.
"""
import asyncio
import collections
import os
import re
import time
from typing import Optional

import socketio

import config

PLAY_SOUND = 1                      # Streamer.bot's sub-action type for "Play sound"
MARK = "namiRedeem"                  # an argument on the actions Nami runs herself (redeems.py)
ACK_WAIT_S = 3.0                     # a send that waits for the hub's answer (the by-hand routes) gives up after this
# words in sound files' names that say nothing about the sound
NOISE = re.compile(r"\((?:\d+)\)|\b(?:sound\s+effects?|sound\s+bites?|sfx|hd|made\s+with\s+voicemod|sound)\b", re.I)


def sound_words(step_name: str) -> str:
    """The sound a 'Play sound ... (file.mp3)' step plays, as words: "roblox screech psst (doors)"."""
    m = re.search(r"\((.+)\)\s*$", step_name or "")
    if not m:
        return ""
    stem = os.path.splitext(re.split(r"[\\/]", m.group(1))[-1])[0]
    words = NOISE.sub(" ", re.sub(r"[_-]+", " ", stem))
    words = re.sub(r"\(\s*\)", " ", words)
    return " ".join(words.split()).strip(" -")


def sound_command(source: str, type_: str, data) -> Optional[dict]:
    """The sound command this event is, or None: a "Play sound" step in an action that a viewer's
    reward or chat command started."""
    if source.lower() != "raw" or type_ != "SubAction" or not isinstance(data, dict) or data.get("type") != PLAY_SOUND:
        return None
    args = data.get("arguments") or {}
    if args.get(MARK) or (config.ME_ID and str(args.get("userId") or "") == config.ME_ID):
        return None                  # hers: redeems.py passed it on when she ran it (her account's id too,
                                     # in case Streamer.bot ever doesn't hand the mark back)
    username = str(args.get("userName") or "").strip()
    reward = str(args.get("rewardName") or "").strip()
    command = str(args.get("command") or args.get("commandName") or "").strip()
    if not username or not (reward or command):
        return None
    return {"user": str(args.get("user") or username).strip(), "username": username,
            "name": reward or command, "sound": sound_words(str(data.get("name") or "")),
            "via": "reward" if reward else "command", "run": str(data.get("id") or args.get("runningActionId") or "")}


class SoundRelay:
    """Passes viewers' sound commands to the hub (NAMI_HUB_URL) as they happen. One per action run
    (an action that plays two sounds is still one command). While the hub can't be reached they're
    dropped: a sound from minutes ago isn't news."""

    def __init__(self, hub_url: str, enabled: bool = True):
        self.hub_url = hub_url
        self.enabled = enabled
        self.sio: Optional[socketio.AsyncClient] = None
        self._runs = collections.deque(maxlen=200)
        self.stats = {"hub": False, "sounds_passed": 0, "last_sound": None}

    def on_event(self, source, type_, data):
        """From the Streamer.bot client (inside the event loop)."""
        cmd = sound_command(source, type_, data)
        if not cmd:
            return
        run = cmd.pop("run")
        if run and run in self._runs:
            return
        self._runs.append(run)
        self.pass_on(cmd)

    def pass_on(self, cmd):
        """One sound command to the hub, now (inside the event loop)."""
        cmd["timestamp"] = time.time()
        print(f"🔊 [Streamer.bot] {cmd['user']}: {cmd['name']}" + (f" ({cmd['sound']})" if cmd.get("sound") else ""),
              flush=True)
        if self.enabled:
            asyncio.get_running_loop().create_task(self._emit(cmd))

    async def _emit(self, cmd):
        if await self.send("sound_command", cmd):
            self.stats["sounds_passed"] += 1
            self.stats["last_sound"] = {k: cmd[k] for k in ("user", "name", "timestamp")}

    async def send(self, event, data, ack: bool = False) -> bool:
        """Any event to the hub (predictions.py uses it too); False when the hub isn't there. With ack, True only
        once the hub answers that it took it (12-12: an emit is only queued, and dropped without a word when the
        link is going down, so the by-hand routes wait for this before they say ok)."""
        sio = self.sio
        if not self.enabled or sio is None or not sio.connected:
            return False
        try:
            if ack:
                await sio.call(event, data, timeout=ACK_WAIT_S)
            else:
                await sio.emit(event, data)
            return True
        except Exception as e:
            print(f"⚠️  [Streamer.bot] couldn't pass a {event} on to the hub: {str(e) or type(e).__name__}", flush=True)
            return False

    async def run(self):
        """Stays connected to the hub: a fresh client per try, retrying 1 s doubling to 30 s."""
        if not self.enabled:
            return
        wait, said = 1.0, None
        while True:
            sio = socketio.AsyncClient(reconnection=False, logger=False, engineio_logger=False)
            try:
                await sio.connect(self.hub_url, transports=["websocket"], wait_timeout=10)
                self.sio, wait, said = sio, 1.0, None
                self.stats["hub"] = True
                print(f"🔌 [Streamer.bot] passing sound commands on to the hub at {self.hub_url}", flush=True)
                await sio.wait()                       # (until the connection drops)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                err = str(e) or type(e).__name__
                if err != said:
                    print(f"⚠️  [Streamer.bot] hub at {self.hub_url} not reachable ({err}); retrying", flush=True)
                    said = err
            finally:
                self.sio = None
                self.stats["hub"] = False
                try:
                    await sio.disconnect()
                except Exception:
                    pass
            await asyncio.sleep(wait)
            wait = min(30.0, wait * 2)
