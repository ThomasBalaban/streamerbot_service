"""streamerbot_service settings. Environment variables (the launcher also loads director_ui/secrets/*.env)."""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent

PORT = int(os.environ.get("NAMI_STREAMERBOT_PORT", "8024"))
# Streamer.bot on the Windows PC, through Otter's bridge there (windows/server.js, port 8420): at /streamerbot
# it passes everything to and from Streamer.bot's own WebSocket server at 127.0.0.1:8080, so no Streamer.bot
# setting changes. By the PC's network name, not its address: the router hands it a new one now and then
# (192.168.1.166, then .68.50, then .68.54). Straight to Streamer.bot instead, if its address is ever set to
# 0.0.0.0: ws://peepingotter.local:8080/
URL = os.environ.get("NAMI_STREAMERBOT_URL", "ws://peepingotter.local:8420/streamerbot")
PASSWORD = os.environ.get("NAMI_STREAMERBOT_PASSWORD", "")      # only if its Authentication is turned on
DB_PATH = Path(os.environ.get("NAMI_STREAMERBOT_DB") or HERE / "data" / "streamerbot_events.db")
# Viewers' sound commands go on to Nami through the hub (sounds.py); NAMI_STREAMERBOT_HUB=0 keeps them here
HUB_URL = os.environ.get("NAMI_HUB_URL", "http://localhost:8002").rstrip("/")
USE_HUB = os.environ.get("NAMI_STREAMERBOT_HUB", "1") != "0"

HELLO_WAIT_S = 3          # Streamer.bot greets a new connection; older versions don't
REQUEST_WAIT_S = 10
RETRY_MAX_S = 30          # reconnect back-off, doubling from 1 s
