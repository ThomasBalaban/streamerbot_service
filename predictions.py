"""
predictions.py — the channel's predictions, passed on to Nami (through the hub, to the director, which
decides her bets: director_engine/services/predictions.py).

Streamer.bot reports each one (Twitch PredictionCreated, PredictionUpdated as people bet,
PredictionLocked, PredictionCompleted, and a cancel) with its outcomes and their totals. Each goes to
the hub as `prediction`:
  {"phase": "created" | "updated" | "locked" | "completed" | "canceled", "id", "title",
   "outcomes": [{"id", "title", "users", "points"}], "started_at", "locks_at", "winning_outcome_id",
   "at": <when it arrived here>}
Coin Flip (the 1-point reward) makes one too: Otter's action creates "HEADS OR TAILS", 30 s, and flips
the coin itself about 35 s in (stream 18's test, 2026-11-26).
"""
import asyncio
import time
from typing import Optional


def prediction(source: str, type_: str, data) -> Optional[dict]:
    """The hub's `prediction` for this event, or None."""
    if source.lower() != "twitch" or not type_.startswith("Prediction") or not isinstance(data, dict) or not data.get("id"):
        return None
    phase = type_[len("Prediction"):].lower() or "?"
    status = str(data.get("status") or "").lower()
    if phase in ("completed", "ended") and status in ("canceled", "cancelled"):
        phase = "canceled"
    if phase == "cancelled":
        phase = "canceled"
    outcomes = [{"id": str(o.get("id") or ""), "title": str(o.get("title") or "").strip(),
                 "users": int(o.get("users") or 0), "points": int(o.get("channel_points") or o.get("points") or 0)}
                for o in data.get("outcomes") or [] if isinstance(o, dict)]
    winner = data.get("winning_outcome_id") or (data.get("winning_outcome") or {}).get("id")
    return {"phase": phase, "id": str(data["id"]), "title": str(data.get("title") or "").strip(), "outcomes": outcomes,
            "started_at": data.get("started_at"), "locks_at": data.get("locks_at") or data.get("locked_at"),
            "winning_outcome_id": winner, "status": status, "at": time.time()}


class PredictionRelay:
    def __init__(self, hub):
        self.hub = hub
        self.stats = {"predictions_passed": 0, "last_prediction": None}

    def on_event(self, source, type_, data):
        p = prediction(source, type_, data)
        if not p:
            return
        print(f"🔮 [Streamer.bot] prediction {p['phase']}: {p['title']} "
              + " / ".join(f"{o['title']} {o['points']} ({o['users']})" for o in p["outcomes"]), flush=True)
        asyncio.get_running_loop().create_task(self._send(p))

    async def _send(self, p):
        if await self.hub.send("prediction", p):
            self.stats["predictions_passed"] += 1
            self.stats["last_prediction"] = {"phase": p["phase"], "title": p["title"], "at": p["at"]}
