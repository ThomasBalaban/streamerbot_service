# Streamer.bot Service (port 8024)

Captures every event Otter's Streamer.bot sends (follows, subs, raids, cheers, channel point redeems,
hype trains, every action that runs and its steps, OBS changes, commands) and keeps each one in
`data/streamerbot_events.db` (git-ignored). Viewers' sound commands, predictions, follows, subs, raids
and bits, Otter's "Nami has a gun" random event and chat's games go on to Nami through the hub. She also
uses Streamer.bot herself: **her own sound redeems** and **her title and game changes**. Everything else
is only kept; `GET /summary` shows what Otter's setup sends. Nothing in Streamer.bot is edited, settings
included: this listens to its WebSocket server and runs actions Otter already has.

## Running it

The launcher's **Streamer.bot** entry runs it in the `nami` conda env (`requirements.txt`). By hand:
`~/miniconda3/envs/nami/bin/python main.py`.

Without the Windows PC: `~/miniconda3/envs/nami/bin/python mock_streamerbot.py --port 18080`
(`--password X` to try authentication) is a stand-in Streamer.bot that pushes a demo event every 3
seconds. Point the service at it with `NAMI_STREAMERBOT_URL=ws://127.0.0.1:18080/`.

### Setting up the Windows PC (once)

Streamer.bot's WebSocket server stays local to the PC (`127.0.0.1:8080`), where everything else of
Otter's already connects to it. The Mac can't reach `127.0.0.1` on another machine, so Otter's bridge on
the PC (the `server.js` that feeds otter-points from `otter_profiles.json`, port 8420) relays it:
`windows/server.js` here is that same file with the relay added (the lines marked `(relay)`).

1. Replace the bridge's `server.js` on the PC with `windows/server.js`, and put `windows/filter.js`
   next to it. No new packages: it uses the same `ws` and `chokidar` it already does.
2. Restart the bridge. It now also prints
   `Streamer.bot relay for Nami at ws://<this PC>:8420/streamerbot -> ws://127.0.0.1:8080/`.

The service connects to `ws://peepingotter.local:8420/streamerbot` (the PC's network name, so a new
address from the router doesn't matter; `NAMI_STREAMERBOT_URL` overrides it). For each connection there
the bridge opens its own to Streamer.bot and passes every message through unchanged, both ways: to
Streamer.bot it's one more local client, like any overlay. Everything else on 8420 (otter-points, at
`/`) gets the profiles feed unchanged, and relay connections never get it. If Streamer.bot isn't
running, the bridge closes the connection saying so, `/health` shows that, and the service tries again.

**Filtering:** `filter.js` names the events the relay doesn't pass on (by source, type and name, `*`
for anything), so pure noise never leaves the PC. Its one rule drops the clam characters' blink timers
(`*_blinking`), which fire about once a second. The bridge reads it again whenever it's saved, no
restart, and a `filter.js` with a mistake in it keeps the rules it had (the bridge says so in its
window). Without a `filter.js` everything goes through.

If Streamer.bot's WebSocket **Authentication** is on, put the password in
`director_ui/secrets/streamerbot.env` as `NAMI_STREAMERBOT_PASSWORD=...` (the launcher loads every
`*.env` file there). It goes through the relay like everything else.

(Without the relay, the WebSocket server's **Address** set to `0.0.0.0` lets the Mac connect straight to
`ws://peepingotter.local:8080/`. A *custom* WebSocket server won't do: it only sends what an action
broadcasts.)

## How it works

### Connecting and keeping events

`sb_client.py` connects, says the password if Streamer.bot asks for one (any answer but `ok` counts as
turned down), asks for every event it can send (`GetEvents`) and subscribes to all of them. Its docs
spell source names `twitch` in the event list and `Twitch` in the subscribe example, so it tries the
first, then the second. It asks again on every connect, so event types a Streamer.bot update adds are
picked up. If the PC is off, Streamer.bot isn't running or the connection drops, it retries forever (1 s,
doubling to 30 s), and `/health` says why it isn't connected.

`event_log.py` keeps each event: when it arrived, Streamer.bot's timestamp, its source and type, who
it's about and a label (the action's name, the reward's title) when the data has them, and the whole
data. Nothing is pruned.

### Sound commands

`sounds.py`. A sound command is a channel point reward or a chat command whose action plays a sound.
Streamer.bot reports every step an action runs (Raw `SubAction` events), and type 1 is "Play sound",
with the sound file in its name. So any step that plays a sound in an action a viewer's reward or
command started is one, and a sound reward Otter adds later is picked up with nothing to list. Sounds
Streamer.bot plays on its own (the random event timer, a watch streak's sting, a websocket message)
aren't anyone's command and aren't passed on.

Each goes to the hub as `sound_command`, once per action run; `sound` is the sound file's name as words
("roblox screech psst (doors)"). The director keeps them, shows them in her conversation log
(`director_engine/services/sound_commands.py`) and notices when chat spams them
(`director_engine/systems/correlation_engine.py`).

### Her sound redeems

`redeems.py`. `[[redeem brainds]]` in one of her lines runs that reward's own Streamer.bot action
(`DoAction`) at the tag's moment in her clip, as her account (PeepingNami). It's the same action a
viewer's redemption runs, so it plays exactly like theirs. `[[redeem screech 3]]` plays it three times,
and tags that land together go off 0.6 s apart. A line that's cut off drops the ones it didn't reach. Only the first 10 in one line go off (a bug guard, not a limit on her). The moments come
from the TTS service's `/ws` (`speech_start` cues), the same feed her avatar acts on (the avatar leaves
`redeem` tags alone).

**Which ones** (Otter's rules): free, no limit. Every sound redeem except the TTS one; not the snowball
fight or the roulettes (they can get her timed out in chat); not the ones that aren't sounds (Coin Flip,
FREE SUB, clip). Never lurk: its action also posts "Thank you for lurking <her>!!" in chat and saves her
as a lurker.

So her list is the enabled actions in Streamer.bot's "Twitch Channel Redeems" group that are on Otter's
list (`OTTER_OK`) or have been seen playing a sound for a viewer's redemption, and never one whose action
or reward name holds a `NEVER` word (checked with spaces, capitals and punctuation taken out, so
"Text-To-Speech" and the roulette reward's spelling "Russian Roullete" count). A sound reward added
later joins the first time someone redeems it. The group is read with `GetActions` on every connect and
every 5 minutes, so disabling an action in Streamer.bot takes it off her list; pausing a reward on Twitch
doesn't (Streamer.bot runs the action either way). Names are the reward's ("brainds") once a redemption
has shown it, else the action's ("Smash"); a tag matches either, loosely.

Each one she plays goes to the hub as a `sound_command` with `"via": "nami"`; the director shows it as
hers and never counts it toward chat's spam. The Play sound steps her run sets off carry the
`namiRedeem` argument, so they aren't passed on a second time as a viewer's. The director puts her list
in her prompt (`GET /redeems`, `director_engine/services/sound_redeems.py`) and, when chat spams one she
has, tells her she can join in.

### Predictions

`predictions.py`. Each channel prediction goes to the hub as `prediction` as Streamer.bot reports it:
created, updated (someone bet), locked, completed, canceled, with its sides' names and totals. The
director decides her bets with them (`director_engine/services/predictions.py`), and `points_service`
places them. The 1-point Coin Flip reward makes one too: "HEADS OR TAILS", 30 s.

### Follows, subs, raids and bits

`stream_events.py`. Twitch's Follow, Sub, ReSub, GiftSub, GiftBomb, Raid and Cheer (and PrimePaidUpgrade
/ GiftPaidUpgrade, as subs) go to the hub as `stream_event` as they arrive. Every raid goes on, a
1-viewer one too; the director decides how she reacts (`director_engine/services/stream_events.py`
ignores raids under 2 viewers and never reads out a follow flood's names). A sub Twitch also reports as
a gift isn't passed on twice. Ads aren't passed on (Otter's rule: no ad warnings). First-time chatters
don't come from here: `twitch_service` marks them on the chat line (Twitch's own flag).

Each is read in both shapes Streamer.bot may send: 1.0's `user: {id, login, name}` (its chat events) and
the older flat fields in `@streamerbot/client`'s types (`user_name`, Raid's `from_broadcaster_user_name`,
GiftSub's `recipientDisplayName`, ...). `GET /events?type=Sub` (and Follow, Raid, ...) shows which way
real ones came. A sub's tier is only named when it's unmistakable ("prime", 1000/2000/3000):
Streamer.bot's bare numbers could count from Prime or from Tier 1.

### "Nami has a gun"

`gun.py`. Otter's random event (their "Chat Random Events" group): the "random event timer " run posts
"NAMI HAS A GUN EVERYONE GET DOWN AND HIDE", turns the action "NAMI HAS A GUN EVERYONE GET DOWN - RET "
on for 60 s, then off ("Nami's tits have chilled out"). While it's on, every chat message (not
PeepingNami's: it's Streamer.bot's own account) runs it: their gun sound, then 1 in 3 is a hit ("nami
shot X :( sad" and a 60 s timeout), the rest "nami shot at X and missed".

This watches the steps Streamer.bot reports as they run (Raw `SubAction`, each with its run's id and the
chat message that set it off). Start: the step turning the gun action on, or the run's "NAMI HAS A GUN"
message, or a shot while it was off (the action turned on by hand). End: the step turning it off, or
"chilled out", or no sign of it for a while (75 s after the start, 20 s after the last shot). A shot: the
gun action's own run; its Play sound step is the bang, its message ("missed" or not) or its timeout
says hit or miss (no answer in 0.4 s: it goes as unknown). Each goes to the hub as `nami_gun`. Her
avatar pulls a gun and shoots at chat (`nami_avatar/gun.py`); the director gives her a line at the start
and the end, with every shot in her log.

### Chat's games

`chat_games.py`. Otter's Russian roulette (the "Russian Roullete" redeem, plus "auto spin roulette wheel"
every 10 minutes), the snowball fight (their December event: its own random timer or the "SNOWBALL FIGHT
REDEEM"; 90 s of `!snowball`) and the chair timeout (the random event timer's 6 or 7) post every result
in chat themselves, as Streamer.bot's bot account, PeepingNami (or Otter's, if the bot isn't connected).
Her own lines never reach her (`twitch_service` skips them), so this reads them from Streamer.bot's
`Twitch.ChatMessage` events, only hers or Otter's (a viewer's lookalike counts for nothing), by their
wording in Otter's C#. If Otter rewords one, its pattern in `chat_games.py` has to follow; the module's
docstring lists every line.

Each goes to the hub as `chat_game`, with a `kind`: roulette `bang`, `click`, `survived`, `spin`,
`sawed`, `hint`, `jammed`, `mod_back`; snowball `start`, `end`, `ko`, `hit`, `god`, `self_ko`, `slip`,
`pile_on`, `melt`, `mod_back`; chair `chaired`, `back`. `mod` (on `bang`, `ko`, `pile_on`, `chaired`)
marks a moderator, from the role on their own chat lines or the isModerator of a redemption they made. A
spin's `by` / `timer`: who spun it, or Otter's 10-minute auto-spin, from the spin action's Raw `Action`
event just before. The director picks what she reacts to, as their host
(`director_engine/services/chat_games.py`).

### Her title and game

`channel.py`. She changes the stream's title and game through Otter's two actions in his **"Nami's
Toys"** group: **Nami Change Title** and **Nami Set Game** (found by name, enabled ones only, on every
connect and every 5 minutes). She puts `[[title: NEW TITLE]]` or `[[game: NAME]]` in a line (`category:
NAME` works too; a colon or "to" is needed, so "game over" isn't one); one title and one game per line
at most. Like her sound redeems it goes off at its moment in her clip, and a clip cut off before it
changes nothing. The action is run (`DoAction`) with the new text as `rawInput`, the same argument his
`!setgame` command gives "TTV Set Game", and also as `title` / `game` / `category`. A title is cut to
140 characters (Twitch's limit), a game to 100.

Otter's rules, kept here, not just told to her:
- **Title:** whenever she wants, once every 10 minutes at most (a run counts; a failed run gives the time
  back; kept across restarts in `data/channel_state.json`). Her prompt says when the next one is allowed
  (`director_engine/services/channel_toys.py`).
- **Game:** only when Otter or a mod asks. The director calls `POST /channel/asked` when one of them talks
  to her (a mod or Otter @-ing her in chat; Otter on the mic saying her name or talking about the game);
  one game change is allowed for 2 minutes after that.

Twitch's StreamUpdate says what actually happened: after a run this waits up to 15 s for it. Every try,
refused ones included, goes to the hub as `channel_change`: `ok` true when Twitch shows the change, null
when Streamer.bot ran it but Twitch didn't show a change (e.g. a game name that isn't a Twitch
category), false when it was refused or failed (`error` says why). The director puts it in her log.

## Hub events

Sent to the hub (`NAMI_HUB_URL`) as they happen. While the hub can't be reached they're dropped, not
queued (a sound from minutes ago isn't news), and the service keeps retrying.

| Event | Read by | Payload |
|---|---|---|
| `sound_command` | director | `{"user", "username", "name", "sound", "via": "reward" \| "command" \| "nami", "timestamp"}` |
| `prediction` | director | `{"phase", "id", "title", "outcomes": [{"id", "title", "users", "points"}], "started_at", "locks_at", "winning_outcome_id", "status", "at"}` |
| `stream_event` | director | `{"kind": "follow" \| "sub" \| "resub" \| "gift_sub" \| "gift_bomb" \| "raid" \| "cheer", "user", "anonymous", "count", "viewers", "bits", "tier", "months", "streak", "text", "recipient", "from_bomb", "upgrade", "test", "at"}` (the module's docstring has each field) |
| `nami_gun` | nami_avatar, director | `{"phase": "start" \| "shot" \| "end", "user", "text", "msg_id", "hit", "at", "test"}` |
| `chat_game` | director | `{"game": "roulette" \| "snowball" \| "chair", "kind", "user", "victim"?, "chamber"?, "of"?, "minutes"?, "mod"?, "hit"?, "hp"?, "damage"?, "kills"?, "empty"?, "parity"?, "by"?, "timer"?, "at", "test"}` (`user` is who it happened to, or the thrower; `victim` who a snowball hit) |
| `channel_change` | director | `{"what": "title" \| "game", "asked", "now", "ok", "error", "at"}` |

## HTTP endpoints

| Route | |
|---|---|
| `GET /health` | `connected` (and `last_error`), Streamer.bot's `instance`, `subscribed` event types, events `kept`, the hub link (`hub`), each part's counts and last one (sound commands, her redeems, predictions, stream events, the gun, chat's games), and `channel` (as `GET /channel`) |
| `GET /summary?hours=&by=label&source=&type=` | what came through: per source and type, or per label (`by=label&source=raw&type=Action`: which actions ran), with counts, how many people, first and last, and the newest one as an example |
| `GET /events?source=&type=&user=&q=&hours=&before=&limit=` | the events themselves, newest first (`q` searches the data; `before` is an event id; `limit` 100 by default, 1000 at most) |
| `GET /redeems` | her sound redeems: `on`, `connected`, `tts_link`, `me`, and `sounds` (`name`, `action`, `cost`, `sound`) |
| `POST /redeem {"name": "brainds", "times": 1}` | plays one of hers now, as she would (`times` 1-10; to try one by hand: it really plays on stream) |
| `GET /channel` | her title / game changes: `on`, `connected`, `tts_link`, `title` (`can`, `wait_s`, `gap_s`, `last_at`), `game` (`can`, `asked_by`, `asked_left_s`), Twitch's `now`, the `last` try |
| `POST /channel/asked {"by", "for_s"}` | Otter or a mod just talked to her (the director calls it): a game change is allowed for `for_s` seconds (default 120, at most 600) |
| `POST /channel/title {"title"}` | changes the title now, by her rules (by hand: it really changes it, and starts her 10 minutes) |
| `POST /channel/game {"game"}` | changes the game now (by hand counts as Otter asking) |
| `POST /gun {"phase": "start" \| "shot" \| "end", "user"?, "text"?, "hit"?}` | the gun event by hand, through the hub like the real one (marked as a test; a shot is at a made-up chat message); `ok` only once the hub has taken it, `why` if not |
| `POST /stream_event {"kind", "user", "viewers"?, "bits"?, "count"?, "months"?, "streak"?, "text"?, "recipient"?, "tier"?}` | a made-up follow / sub / resub / gift_sub / gift_bomb / raid / cheer, marked as a test, to try her reaction (e.g. `{"kind": "raid", "user": "SomeStreamer", "viewers": 12}`) |
| `POST /chat_game {"text"}` | one of the games' chat lines, pasted ("💥 BANG! @X pulled the trigger..."), passed on as a test; `ok` only once the hub has taken it |

## Settings

Environment variables (the launcher also loads `director_ui/secrets/*.env`):

| Variable | Default | |
|---|---|---|
| `NAMI_STREAMERBOT_URL` | `ws://peepingotter.local:8420/streamerbot` | |
| `NAMI_STREAMERBOT_PASSWORD` | empty | only if its Authentication is on |
| `NAMI_STREAMERBOT_PORT` | `8024` | |
| `NAMI_STREAMERBOT_DB` | `data/streamerbot_events.db` | `channel_state.json` (her last title change) goes next to it |
| `NAMI_HUB_URL` | `http://localhost:8002` | |
| `NAMI_STREAMERBOT_HUB` | `1` | `0`: nothing goes to the hub |
| `NAMI_STREAMERBOT_REDEEMS` | `1` | `0`: no sound redeems |
| `NAMI_STREAMERBOT_CHANNEL` | `1` | `0`: no title or game changes |
| `NAMI_TTS_URL` | `http://localhost:8004` | her clips' cues |
| `NAMI_STREAMERBOT_ME` | `PeepingNami` | her Twitch account |
| `NAMI_STREAMERBOT_ME_ID` | in `config.py` | its Twitch user id |

## Files

Besides the files named above: `main.py` (the API), `config.py`, `tts_link.py` (her clips' cues, for
redeems and channel), `mock_streamerbot.py` (the stand-in) and `windows/` (the bridge). `sounds.py` also
holds the hub link every part sends through.

## Tests

`~/miniconda3/envs/nami/bin/python -m pytest -q tests/`. The relay tests need `npm install` in
`windows/` once (they're skipped without it).
- `test_capture.py`, against the stand-in: subscribing to everything, the password, both spellings of
  source names, reconnecting, new event types.
- `test_sounds.py`: which steps are one (not the timer's or a watch streak's), the sound file's words,
  passing them to a stand-in hub once per action run.
- `test_relay.py`, running the real `windows/server.js` under Node: everything passes but what
  `filter.js` names, `filter.js` re-read when saved (a broken one keeps the old rules), the profiles feed
  unchanged and never sent to relay clients, Streamer.bot not running reported and picked up once it is.
- `test_redeems.py`: her list (Otter's rules), loose names, a new sound reward joining, the tag grammar,
  spacing and the bug guard, off and not connected, and end to end: a stand-in TTS clip's cues to
  DoAction on the stand-in Streamer.bot on time and as her, to the stand-in hub as hers, once.
- `test_predictions.py`: Streamer.bot 1.0.7's prediction events.
- `test_stream_events.py`: both payload shapes, gift bombs, anonymous gifts, tiers, cheermotes stripped,
  what isn't one, and the by-hand route.
- `test_gun.py`: their event's real step sequence (start, a miss, a hit, end), turned on by hand and
  ending on its own, a shot with no answer, never her own lines (her account as configured) or other
  actions, by hand only ok when the hub took it.
- `test_by_hand.py`: `POST /gun` and `POST /chat_game` through the service's own app and hub link: `ok`
  only once a stand-in hub has taken the event (not when it's connected but never takes it, or isn't there).
- `test_chat_games.py`: each game's lines, only her or Otter's lines counting, the older flat shape, by
  hand, who spun, a mod from their redemption.
- `test_channel.py`: the tags, Otter's rules, DoAction, Twitch's StreamUpdate on it, her clips.
