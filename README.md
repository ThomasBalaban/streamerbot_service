# Streamer.bot Service

Captures every event Otter's Streamer.bot sends: follows, subs, gift subs, raids, cheers, channel
point redeems, hype trains, every action that runs (random events, snowball fight, chair timeout...)
and its steps, OBS changes, commands, everything. Nothing in Streamer.bot changes: none of its
actions or commands are edited, it just reports what happens over its own WebSocket server.

Events are kept (`data/streamerbot_events.db`, git-ignored). **Viewers' sound commands go on to
Nami** as they happen (below); everything else is only kept for now. `/summary` shows what Otter's
setup really sends, and that decides what she reacts to next.

## Setting up the Windows PC (once)

Nothing in Streamer.bot changes, settings included. Its WebSocket server stays local to the PC
(`127.0.0.1:8080`), where everything else of Otter's already connects to it.

The Mac can't reach `127.0.0.1` on another machine, so Otter's bridge on the PC (the `server.js` that
feeds otter-points from `otter_profiles.json`, port 8420) relays it: `windows/server.js` here is that
same file with the relay added (the lines marked `(relay)`).

1. Replace the bridge's `server.js` on the PC with `windows/server.js`, and put `windows/filter.js`
   next to it. No new packages: it uses the same `ws` and `chokidar` it already does.
2. Restart the bridge. It now also prints
   `Streamer.bot relay for Nami at ws://<this PC>:8420/streamerbot -> ws://127.0.0.1:8080/`.

The Mac connects to `ws://peepingotter.local:8420/streamerbot`. For each connection there the bridge
opens one of its own to Streamer.bot and passes every message through unchanged, both ways. To
Streamer.bot it's one more local client, like any overlay. Everything else on 8420 (otter-points, at
`/`) gets the profiles feed exactly as before, and relay connections never get it. If Streamer.bot
isn't running, the bridge closes the connection saying so, `/health` shows that, and the service
tries again.

**Filtering:** `filter.js` names the events the relay doesn't pass on (by source, type and name, `*`
for anything), so pure noise never leaves the PC. For now that's the clam characters' blink timers
(`*_blinking`), which fire about once a second. The bridge reads it again whenever it's saved, no
restart, and a `filter.js` with a mistake in it keeps the rules it had (the bridge says so in its
window). Without a `filter.js` everything goes through.

`peepingotter.local` is the PC's network name, so this keeps working when the router gives the PC a
new address (it has: 192.168.1.166, then 192.168.68.50, then .54). `NAMI_STREAMERBOT_URL` overrides
it.

If Streamer.bot's WebSocket **Authentication** is on, put the password in
`director_ui/secrets/streamerbot.env` as `NAMI_STREAMERBOT_PASSWORD=...` (the launcher loads every
file there). It goes through the relay like everything else.

(Without the relay: setting the WebSocket server's **Address** to `0.0.0.0` lets the Mac connect
straight to `ws://peepingotter.local:8080/`. A *custom* WebSocket server won't do either way: it
only sends what an action broadcasts.)

## How it works

`sb_client.py` connects, says the password if Streamer.bot asks for one, asks for the list of every
event it can send (`GetEvents`) and subscribes to all of them. It asks again on every connect, so
event types a Streamer.bot update adds are picked up. If the PC is off, Streamer.bot isn't running or
the connection drops, it retries (1 s, doubling to 30 s) forever, and `/health` says why it isn't
connected.

`event_log.py` keeps each event: when it arrived, Streamer.bot's timestamp, its source and type,
who it's about and a label (the action's name, the reward's title) when the data has them, and the
whole data. Nothing is pruned.

## Sound commands → Nami

`sounds.py`. A sound command is a channel point reward or a chat command whose action plays a
sound. Streamer.bot reports every step an action runs (Raw `SubAction` events), and type 1 is "Play
sound", with the sound file in its name. So any step that plays a sound in an action a viewer's
reward or command started is one, and a sound reward Otter adds later is picked up with nothing to
list. Sounds Streamer.bot plays on its own (the random event timer, a watch streak's sting, a
websocket message) aren't anyone's command and aren't passed on.

Each one goes to the hub (`NAMI_HUB_URL`, default `http://localhost:8002`) as `sound_command`, once
per action run:

```json
{"user": "TobyPasta", "username": "tobypasta", "name": "screech",
 "sound": "roblox screech psst (doors)", "via": "reward", "timestamp": 1795853392.3}
```

`sound` is the sound file's name as words. The director keeps them, shows them in her conversation
log and notices when chat spams them (`director_engine/services/sound_commands.py`). While the hub
can't be reached they're dropped (a sound from minutes ago isn't news); the service keeps retrying.
`NAMI_STREAMERBOT_HUB=0` keeps everything here.

## API (port 8024)

| Route | |
|---|---|
| `GET /health` | connected or not (and the last error), Streamer.bot's name and version, how many event types it's subscribed to, events kept, the hub link (`hub`), sound commands passed on (`sounds_passed`, `last_sound`) |
| `GET /summary?hours=&by=label&source=&type=` | what came through: per source and type, or per label (`by=label&source=raw&type=Action`: which actions ran), with counts, how many people, first and last, and the newest one as an example |
| `GET /events?source=&type=&user=&q=&hours=&before=&limit=` | the events themselves, newest first |

## Running it

The launcher runs it in the `nami` conda env (`requirements.txt`). By hand:
`~/miniconda3/envs/nami/bin/python main.py`.

Environment variables: `NAMI_STREAMERBOT_URL`, `NAMI_STREAMERBOT_PASSWORD`, `NAMI_STREAMERBOT_PORT`
(8024), `NAMI_STREAMERBOT_DB`, `NAMI_HUB_URL` (`http://localhost:8002`), `NAMI_STREAMERBOT_HUB=0`.

Without the Windows PC: `python mock_streamerbot.py --port 18080` is a stand-in Streamer.bot that
pushes a demo event every few seconds; point the service at it with
`NAMI_STREAMERBOT_URL=ws://127.0.0.1:18080/`.

Tests: `~/miniconda3/envs/nami/bin/python -m pytest -q tests/`. Against the stand-in: subscribing to
everything, the password, both spellings of source names, reconnecting, new event types. Sound
commands (`test_sounds.py`): which steps are one (a reward's or a command's sound, not the timer's or
a watch streak's), the sound file's words, and passing them to a stand-in hub once per action run. Through the
bridge's relay (`test_relay.py`, which runs the real `windows/server.js` under Node): everything
passes through but what `filter.js` names, `filter.js` is read again when saved (and a broken one
keeps the rules it had), the profiles feed is unchanged and never reaches relay clients, and
Streamer.bot not running is reported and picked up once it is. The relay tests need `npm install` in `windows/` once
(they're skipped without it).

## Not known until it meets the real Streamer.bot

Its docs leave a few things open, so the client handles both ways where it can:
- source names are spelled `twitch` in its event list and `Twitch` in its subscribe example
  (it tries the first, then the second);
- what an Authenticate failure looks like (anything but `ok` counts as turned down).
