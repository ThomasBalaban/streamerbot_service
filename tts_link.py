"""
tts_link.py — listening to her voice's clips (the TTS service's /ws), where the [[tags]] in her lines
arrive as cues at their moment: speech_start {id, cues: [{text, at_ms}]}, then speech_end {id, interrupted}.
Her sound redeems (redeems.py) and her title / game changes (channel.py) both go off from these.
"""
import asyncio
import json
import re
from typing import Callable, Dict


async def listen(tts_url: str, on_msg: Callable[[dict], None], stats: Dict, what: str):
    """Forever: every message from the TTS /ws goes to on_msg; stats["tts_link"] says whether it's connected."""
    import websockets
    url = re.sub(r"^http", "ws", tts_url) + "/ws"
    said = None
    while True:
        try:
            async with websockets.connect(url, ping_interval=20, open_timeout=5) as ws:
                stats["tts_link"], said = True, None
                print(f"🔌 [Streamer.bot] listening to her voice's clips at {url} for {what}", flush=True)
                async for raw in ws:
                    try:
                        msg = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(msg, dict):
                        on_msg(msg)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            err = str(e) or type(e).__name__
            if err != said:
                print(f"⚠️  [Streamer.bot] her voice's clips at {url} not reachable ({err}); retrying", flush=True)
                said = err
        finally:
            stats["tts_link"] = False
        await asyncio.sleep(3)
