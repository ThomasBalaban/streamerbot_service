# Streamer.bot Service

Captures every event Otter's Streamer.bot sends: follows, subs, gift subs, raids, cheers, channel
point redeems, hype trains, every action that runs (random events, snowball fight, chair timeout...)
and its steps, OBS changes, commands, everything. Nothing in Streamer.bot changes: none of its
actions or commands are edited, it just reports what happens over its own WebSocket server.

Events are kept (`data/streamerbot_events.db`, git-ignored). **Viewers' sound commands and the
channel's predictions go on to Nami** as they happen, and she uses Streamer.bot herself: **her own sound
redeems** and **her title and game changes** (all below). Everything else is only kept for now.
`/summary` shows what Otter's setup really sends, and that decides what she reacts to next.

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

## Her sound redeems

`redeems.py`. Nami sets off Otter's channel point sounds herself: `[[redeem brainds]]` in one of her
lines runs that reward's own Streamer.bot action (`DoAction`) at the tag's moment in her clip, as her
account (PeepingNami). It's the same action a viewer's redemption runs, unchanged, so it plays exactly
like theirs. Nothing in Streamer.bot is edited; Otter OK'd running his existing actions (2026-11-28).
Free, no limit (Otter's call). `[[redeem screech 3]]` plays it three times, and tags that land together
go off 0.6 s apart. A line that's cut off drops the ones it didn't reach. Only the first 10 in one line
go off (a bug guard, not a limit on her).

The timing comes from the TTS service: its `/ws` announces each clip with her tags as timed cues
(`NAMI_TTS_URL`, default `http://localhost:8004`), the same feed her avatar acts on (the avatar
leaves `redeem` tags alone).

**Which ones** (Otter, 2026-11-29): every sound redeem except the TTS one; not the snowball fight or the
roulettes (they can get her timed out in chat); not the ones that aren't sounds (Coin Flip, FREE SUB,
clip). Never lurk (Otter, 11-29): its action also posts "Thank you for lurking <her>!!" in chat and saves
her as a lurker. Her list is the enabled actions in Streamer.bot's "Twitch Channel Redeems" group that
are on Otter's list (`OTTER_OK`) or have been seen playing a sound for a viewer's redemption, and never
one whose action or reward name holds a `NEVER` word (checked with spaces, capitals and punctuation
taken out, so "Text-To-Speech" and the roulette reward's spelling "Russian Roullete" count). A sound
reward added later joins the first time someone redeems it. Pausing a reward on Twitch doesn't stop
her: Streamer.bot runs the action either way. Disabling the action in Streamer.bot does, within 5
minutes. The group is
read with `GetActions` on every connect and every 5 minutes. Names are the reward's ("brainds") once a
redemption has shown it, else the action's ("Smash"); a tag matches either, loosely.

Each one she plays goes to the hub as a `sound_command` with `"via": "nami"`; the director shows it in
her conversation log as hers and never counts it toward chat's spam. The Play sound steps her run
sets off carry the `namiRedeem` argument, so they aren't passed on a second time as a viewer's.

The director puts the list in her prompt (`GET /redeems`, `director_engine/services/sound_redeems.py`)
and, when chat spams one she has, says she can join in. `NAMI_STREAMERBOT_REDEEMS=0` turns it all off.

## Predictions → Nami

`predictions.py`. Each channel prediction goes to the hub as `prediction` as Streamer.bot reports it:
created, updated (someone bet), locked, completed, canceled. Each carries its sides' names and totals
(`{"phase", "id", "title", "outcomes": [{"id", "title", "users", "points"}], "started_at", "locks_at",
"winning_outcome_id", "status", "at"}`). The director decides her bets with them (`director_engine/services/predictions.py`),
and `points_service` places them. The 1-point Coin Flip reward makes one too: "HEADS OR TAILS", 30 s.

## Her title and game

`channel.py`. She changes the stream's title and game through Otter's two actions in his **"Nami's Toys"**
group: **Nami Change Title** and **Nami Set Game** (found by name, on every connect and every 5 min). She
puts `[[title: NEW TITLE]]` or `[[game: NAME]]` in a line (`category: NAME` works too; a colon or "to" is
needed, so "game over" isn't one); like her sound redeems it goes off at its moment in her clip, and a clip
cut off before it changes nothing. The action is run (DoAction) with the new text as `rawInput`, the same
argument his `!setgame` command gives "TTV Set Game", and also as `title` / `game` / `category`.

Otter's rules (2026-11-29), kept here, not just told to her:
- **Title:** whenever she wants, once every 10 minutes at most (a run counts; a failed run gives the time
  back; kept across restarts in `data/channel_state.json`). Her prompt says when the next one is allowed.
- **Game:** only when Otter or a mod asks. The director calls `POST /channel/asked` when one of them talks
  to her (a mod or Otter @-ing her in chat; Otter on the mic saying her name or talking about the game);
  one game change is allowed for 2 minutes after that.

Twitch's StreamUpdate says what actually happened: after a run this waits up to 15 s for it, then sends the
hub `channel_change` `{"what", "asked", "now", "ok", "error"}` (`ok` null: Streamer.bot ran it but Twitch
didn't show a change, e.g. a game name that isn't a Twitch category). The director puts it in her log.
`NAMI_STREAMERBOT_CHANNEL=0` turns it off.

## API (port 8024)

| Route | |
|---|---|
| `GET /health` | connected or not (and the last error), Streamer.bot's name and version, how many event types it's subscribed to, events kept, the hub link (`hub`), sound commands passed on (`sounds_passed`, `last_sound`), her redeems (`redeem_sounds`, `redeemed`, `last_redeem`, `redeem_error`), predictions passed on (`predictions_passed`, `last_prediction`), and `channel` (as `GET /channel`) |
| `GET /summary?hours=&by=label&source=&type=` | what came through: per source and type, or per label (`by=label&source=raw&type=Action`: which actions ran), with counts, how many people, first and last, and the newest one as an example |
| `GET /events?source=&type=&user=&q=&hours=&before=&limit=` | the events themselves, newest first |
| `GET /redeems` | her sound redeems: `on`, `connected`, `tts_link`, `me`, and `sounds` (`name`, `action`, `cost`, `sound`) |
| `POST /redeem {"name": "brainds", "times": 1}` | plays one of hers now, as she would (`times` 1-10; to try one by hand: it really plays on stream) |
| `GET /channel` | her title / game changes: `on`, `connected`, `tts_link`, `title` (`can`, `wait_s`, `last_at`), `game` (`can`, `asked_by`, `asked_left_s`), Twitch's `now`, the `last` try |
| `POST /channel/asked {"by", "for_s"}` | Otter or a mod just talked to her: a game change is allowed for a while (the director) |
| `POST /channel/title {"title"}` | changes the title now, by her rules (by hand: it really changes it, and starts her 10 minutes) |
| `POST /channel/game {"game"}` | changes the game now (by hand counts as Otter asking) |

## Running it

The launcher runs it in the `nami` conda env (`requirements.txt`). By hand:
`~/miniconda3/envs/nami/bin/python main.py`.

Environment variables: `NAMI_STREAMERBOT_URL`, `NAMI_STREAMERBOT_PASSWORD`, `NAMI_STREAMERBOT_PORT`
(8024), `NAMI_STREAMERBOT_DB`, `NAMI_HUB_URL` (`http://localhost:8002`), `NAMI_STREAMERBOT_HUB=0`,
`NAMI_STREAMERBOT_REDEEMS=0`, `NAMI_STREAMERBOT_CHANNEL=0`, `NAMI_TTS_URL` (`http://localhost:8004`),
`NAMI_STREAMERBOT_ME` (PeepingNami), `NAMI_STREAMERBOT_ME_ID`. Her last title change time is kept in
`data/channel_state.json`.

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
Streamer.bot not running is reported and picked up once it is. Her redeems (`test_redeems.py`): her list
from the real group's names (Otter's rules), loose names, a new sound reward joining, the tag grammar,
spacing and the bug guard, off and not connected, and end to end: a stand-in TTS clip's cues to
DoAction on the stand-in Streamer.bot on time and as her, to the stand-in hub as hers, once. Predictions
(`test_predictions.py`): Streamer.bot 1.0.7's own prediction events as the hub gets them. Her title and game
(`test_channel.py`): the tags, Otter's rules, DoAction, Twitch's StreamUpdate on it, her clips. The relay
tests need `npm install` in `windows/` once (they're skipped without it).

## Handled both ways

It has run against Otter's real Streamer.bot (1.0.7) since 2026-11-25. Its docs leave a few things open,
and the client still handles both ways:
- source names are spelled `twitch` in its event list and `Twitch` in its subscribe example
  (it tries the first, then the second);
- what an Authenticate failure looks like (anything but `ok` counts as turned down).
