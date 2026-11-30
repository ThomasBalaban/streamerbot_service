"""The channel's predictions as the hub gets them (predictions.py), from Streamer.bot 1.0.7's own events."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from predictions import prediction  # noqa: E402

# stream 18's test coin flip (2026-11-26), as Streamer.bot sent it
OUTCOMES = [{"id": "6e2d", "title": "Heads", "color": "blue", "users": 2, "channel_points": 3000},
            {"id": "ac1f", "title": "Tails", "color": "pink", "users": 1, "channel_points": 500}]
BASE = {"id": "92f5", "title": "HEADS OR TAILS", "outcomes": OUTCOMES, "started_at": "2026-11-27T00:20:01.5900971Z",
        "broadcaster_user_login": "peepingotter"}


def test_created_updated_locked():
    p = prediction("Twitch", "PredictionCreated", {**BASE, "locks_at": "2026-11-27T00:20:31.5900971Z"})
    assert p["phase"] == "created" and p["title"] == "HEADS OR TAILS" and p["locks_at"].startswith("2026-11-27T00:20:31")
    assert p["outcomes"] == [{"id": "6e2d", "title": "Heads", "users": 2, "points": 3000},
                             {"id": "ac1f", "title": "Tails", "users": 1, "points": 500}]
    assert prediction("Twitch", "PredictionUpdated", BASE)["phase"] == "updated"
    assert prediction("Twitch", "PredictionLocked", {**BASE, "locked_at": "x"})["phase"] == "locked"


def test_completed_and_canceled():
    p = prediction("Twitch", "PredictionCompleted", {**BASE, "status": "resolved", "winning_outcome_id": "ac1f",
                                                     "winning_outcome": {"id": "ac1f", "title": "Tails"}})
    assert p["phase"] == "completed" and p["winning_outcome_id"] == "ac1f"
    assert prediction("Twitch", "PredictionCompleted", {**BASE, "status": "canceled"})["phase"] == "canceled"
    assert prediction("Twitch", "PredictionCanceled", BASE)["phase"] == "canceled"


def test_not_predictions():
    assert prediction("Twitch", "Follow", BASE) is None
    assert prediction("Raw", "PredictionCreated", BASE) is None
    assert prediction("Twitch", "PredictionCreated", {"title": "no id"}) is None
