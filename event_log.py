"""
event_log.py — every Streamer.bot event, as it arrived, in one SQLite file (data/streamerbot_events.db).

  events  one row per event: when it arrived, Streamer.bot's own timestamp, its source and type
          ("Twitch" "Follow", "Raw" "Action", ...), who it's about and a label (an action's name, a
          reward's title) when the data says, and the whole data object as JSON.

Nothing is dropped or pruned: this is the raw record that later decides what Nami reacts to.
"""
import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, sb_ts TEXT DEFAULT '', source TEXT NOT NULL,
  type TEXT NOT NULL, user TEXT DEFAULT '', label TEXT DEFAULT '', data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_kind ON events(source, type, ts);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS events_user ON events(user, ts);
"""


def who(data):
    """Who an event is about, as a lowercase login, when the data says ("" otherwise)."""
    if not isinstance(data, dict):
        return ""
    user = data.get("user")
    if isinstance(user, dict):
        for k in ("login", "name", "display", "displayName"):
            if user.get(k):
                return str(user[k]).lower()
    for k in ("userName", "user_name", "username", "user", "login", "displayName", "fromUser"):
        if isinstance(data.get(k), str) and data[k]:
            return data[k].lower()
    return ""


def label(data):
    """A name for what happened, when the data has one: the action that ran, the reward redeemed, the command."""
    if not isinstance(data, dict):
        return ""
    reward = data.get("reward")
    if isinstance(reward, dict) and reward.get("title"):
        return str(reward["title"])
    for k in ("name", "rewardTitle", "rewardName", "command", "title"):
        if isinstance(data.get(k), str) and data[k]:
            return data[k]
    return ""


class EventLog:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)

    def add(self, source, type_, data, sb_ts="", ts=None):
        cur = self.db.execute("INSERT INTO events(ts, sb_ts, source, type, user, label, data) VALUES (?, ?, ?, ?, ?, ?, ?)",
                              (ts or time.time(), sb_ts or "", source, type_, who(data), label(data),
                               json.dumps(data, ensure_ascii=False, default=str)))
        return cur.lastrowid

    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    def summary(self, since=None, by_label=False, source="", type_=""):
        """What came through: per source and type (or per label, e.g. which actions ran), how many, from how
        many people, first and last, and the newest one's data as an example."""
        where, args = ["1=1"], []
        if since:
            where.append("ts >= ?"); args.append(since)
        if source:
            where.append("source = ? COLLATE NOCASE"); args.append(source)
        if type_:
            where.append("type = ? COLLATE NOCASE"); args.append(type_)
        group = "source, type, label" if by_label else "source, type"
        rows = self.db.execute(f"""SELECT {group}, COUNT(*) AS n, COUNT(DISTINCT NULLIF(user, '')) AS users,
                                   MIN(ts) AS first, MAX(ts) AS last, MAX(id) AS newest FROM events
                                   WHERE {' AND '.join(where)} GROUP BY {group} ORDER BY n DESC""", args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["example"] = json.loads(self.db.execute("SELECT data FROM events WHERE id=?", (d.pop("newest"),)).fetchone()[0])
            out.append(d)
        return out

    def reward_sounds(self):
        """Each (action, reward) a viewer's redemption has been seen playing a sound for (a Raw "Play sound"
        step with a rewardName; never Nami's own runs): [{"action", "reward", "cost", "step"}], newest first."""
        rows = self.db.execute("""SELECT json_extract(data, '$.arguments.actionName') AS action,
                                  json_extract(data, '$.arguments.rewardName') AS reward,
                                  json_extract(data, '$.arguments.rewardCost') AS cost,
                                  json_extract(data, '$.name') AS step, MAX(id) AS newest
                                  FROM events WHERE source = 'Raw' COLLATE NOCASE AND type = 'SubAction'
                                  AND json_extract(data, '$.type') = 1
                                  AND json_extract(data, '$.arguments.rewardName') IS NOT NULL
                                  AND json_extract(data, '$.arguments.namiRedeem') IS NULL
                                  GROUP BY action, reward ORDER BY newest DESC""").fetchall()
        return [{k: r[k] for k in ("action", "reward", "cost", "step")} for r in rows if r["action"]]

    def events(self, source="", type_="", user="", q="", since=None, before=None, limit=100):
        """Newest first. q searches the data's text."""
        where, args = ["1=1"], []
        for col, val in (("source", source), ("type", type_)):
            if val:
                where.append(f"{col} = ? COLLATE NOCASE"); args.append(val)
        if user:
            where.append("user = ?"); args.append(user.lower().lstrip("@"))
        if q:
            where.append("(data LIKE ? OR label LIKE ?)"); args += [f"%{q}%"] * 2
        if since:
            where.append("ts >= ?"); args.append(since)
        if before:
            where.append("id < ?"); args.append(before)
        rows = self.db.execute(f"SELECT * FROM events WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",
                               (*args, max(1, min(limit, 1000)))).fetchall()
        return [{**dict(r), "data": json.loads(r["data"])} for r in rows]
