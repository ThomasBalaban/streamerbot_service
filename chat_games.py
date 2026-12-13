"""
chat_games.py — chat's games in Streamer.bot, passed on to Nami (hub `chat_game`): Russian roulette, the snowball
fight and the chair timeout (Otter, 2026-12-02: she reacts to them, as their host).

Otter's actions post every result in chat themselves, as her account (Streamer.bot's bot account is PeepingNami;
if it isn't connected, Streamer.bot falls back to Otter's own). Chat sees "💥 BANG! @X ..." from her, but her own
lines never reach her (twitch_service skips them), so she didn't know. This reads those lines from Streamer.bot's
own Twitch.ChatMessage events: only hers or Otter's, so a viewer typing a lookalike counts for nothing. The wording
is their actions' C# (export of 2026-10-30; on 12-02 the live actions were the same): if Otter rewords one, its
pattern below has to follow.

  roulette (the "Russian Roullete" redeem; "auto spin roulette wheel" respins the cylinder every 10 minutes):
    bang      "💥 BANG! @X pulled the trigger and took a bullet to the face! 💀 See you in 1 minute!" (2 MINUTES
              when the barrel was sawed off). A moderator also loses their mod for it ("Mod Sword").
    click     "@X pulls the trigger... *CLICK*! Safe. (Chamber 3/6) 😰". After 5 of 6 the bullet's in the last
              one: the next pull is a sure death.
    survived  "... They survived the final chamber! ..." (can't really happen: the bullet's always in 1-6)
    spin      "🌀 The cylinder is spun! ..." (a viewer's spin redeem or the timer: its action's Raw Action event comes
              half a second before the line and says which, and who: "by", "timer")
    sawed     "🪚 @X tried to peek ... SAWED THE BARREL OFF ..." (the next death is 2 minutes)
    hint      "🔍 @X inspects the mechanism... Chamber N is empty" / "scans the cylinder... ODD|EVEN"
    jammed    "🔍 @X tries to scan ... SCANNER JAMMED"
    mod_back  "@X has returned and regained their Mod Sword! ⚔️"
  snowball (Otter's December event: a random timer or the "SNOWBALL FIGHT REDEEM"; 90 s of !snowball at random
  chatters, 100 HP, a KO freezes them 30 s):
    start     "SNOWBALL FIGHTTTTT!!! ..."           end   "SNOWBALL FIGHT OVER EVERYONE PUT DOWN THEIR BALLS"
    ko        "@T THREW A SNOWBALL ❄️❄️ @V took a BOOM HEADSHOT! 🎯 That's a KO! 💀 Frozen for 30s! (Thrower Kills: 2 🔪)"
    hit       "@T THREW A SNOWBALL ❄️❄️ @V took a solid hit to the chest! ❄️ 50 dmg but is still standing! (HP: 50/100) 🛡️"
    god       "... @peepingotter took ... and hit 0 HP! But they are the GOD of this world and refuse to die!" (Otter)
    self_ko   "@T THREW A SNOWBALL ❄️❄️ ...and knocked THEMSELVES out! 💀 50 dmg taken."
    slip      "@T THREW A SNOWBALL ❄️❄️ ...and slipped and faceplanted! 🍌 They took 50 dmg! (HP: 50/100) ⚠️"
    pile_on   "@T nails @V right in the frozen face! 🧊 Stop it, they're already knocked out!! 🛑"
    melt      "@T THREW A SNOWBALL ❄️❄️ ...but they held it too long and it melted! ..."
    mod_back  "@X has thawed out and regained their Mod Sword! ⚔️"
  chair (the random event timer's 6 or 7):
    chaired   "@X has been chaired. 🪑" (30 s timeout)     back  "@X is no longer concussed" (a mod, re-modded)

Each goes to the hub as `chat_game`: {"game", "kind", "user", "victim"?, "chamber"?, "of"?, "minutes"?, "mod"?,
"hit"?, "hp"?, "damage"?, "kills"?, "empty"? / "parity"?, "by"?, "timer"?, "at", "test"}. "user" is who it happened
to (the thrower in a snowball throw, "victim" who it hit). "mod": a moderator, from the role on their own chat lines or the isModerator
of an action they set off (a redemption: a mod can pull the trigger before saying a word).
"""
import asyncio
import collections
import re
import time
from typing import Dict, Optional

AT = r"@?([^\s@]{1,40})"           # a name: anything up to a space (display names can be in any script)
HIT_KIND = (("headshot", re.compile(r"BOOM HEADSHOT", re.I)), ("chest", re.compile(r"hit to the chest", re.I)),
            ("arm", re.compile(r"clipped in the arm", re.I)), ("slip", re.compile(r"slipped and faceplanted", re.I)))
MODERATOR = 3                       # Streamer.bot's user.role: 1 viewer, 2 VIP, 3 moderator, 4 broadcaster
SPIN_ACTION = re.compile(r"spin.*roulette|roulette.*spin", re.I)   # "roulette spin wheel" (a redeem), "auto spin roulette wheel"
SPIN_WAIT_S = 5.0                   # its spin line comes this soon after the action starts (0.2-0.6 s on stream 19)

PATTERNS = [   # (game, kind, pattern): the first that matches
    ("roulette", "bang", re.compile(rf"BANG!\s*{AT} pulled the trigger.*?See you in (.+?)!", re.I)),
    ("roulette", "survived", re.compile(rf"{AT} pulls the trigger\W+\*?CLICK\*?!? Safe\. They survived the final chamber", re.I)),
    ("roulette", "click", re.compile(rf"{AT} pulls the trigger\W+\*?CLICK\*?!? Safe\. \(Chamber (\d+)/(\d+)\)", re.I)),
    ("roulette", "spin", re.compile(r"The cylinder is spun", re.I)),
    ("roulette", "sawed", re.compile(rf"{AT} tried to peek at the cylinder.*SAWED THE BARREL OFF", re.I)),
    ("roulette", "hint", re.compile(rf"{AT} inspects the mechanism.*?Chamber (\d+) is empty", re.I)),
    ("roulette", "hint", re.compile(rf"{AT} scans the cylinder.*?\b(ODD|EVEN)\b", re.I)),
    ("roulette", "jammed", re.compile(rf"{AT} tries to scan.*SCANNER JAMMED", re.I)),
    ("roulette", "mod_back", re.compile(rf"{AT} has returned and regained their Mod Sword", re.I)),
    ("snowball", "end", re.compile(r"SNOWBALL FIGHT OVER", re.I)),
    ("snowball", "start", re.compile(r"^\W*SNOWBALL FIGHT+\s*!", re.I)),
    ("snowball", "pile_on", re.compile(rf"{AT} nails {AT} right in the frozen face", re.I)),
    ("snowball", "mod_back", re.compile(rf"{AT} has thawed out and regained their Mod Sword", re.I)),
    ("snowball", "melt", re.compile(rf"{AT} THREW A SNOWBALL.*held it too long and it melted", re.I)),
    ("snowball", "self_ko", re.compile(rf"{AT} THREW A SNOWBALL.*knocked THEMSELVES out.*?(\d+) dmg", re.I)),
    ("snowball", "slip", re.compile(rf"{AT} THREW A SNOWBALL\W+\.\.\.and slipped and faceplanted.*?(\d+) dmg.*?HP: (\d+)", re.I)),
    ("snowball", "god", re.compile(rf"{AT} THREW A SNOWBALL\W+{AT} (.+?) They took (\d+) dmg and hit 0 HP.*GOD", re.I)),
    ("snowball", "ko", re.compile(rf"{AT} THREW A SNOWBALL\W+{AT} (.+?) That's a KO.*?Kills: (\d+)", re.I)),
    ("snowball", "hit", re.compile(rf"{AT} THREW A SNOWBALL\W+{AT} (.+?) (\d+) dmg but is still standing.*?HP: (\d+)", re.I)),
    ("chair", "chaired", re.compile(rf"{AT} has been chaired", re.I)),
    ("chair", "back", re.compile(rf"{AT} is no longer concussed", re.I)),
]


def _hit_kind(desc: str) -> str:
    for kind, pat in HIT_KIND:
        if pat.search(desc or ""):
            return kind
    return ""


def parse(text: str) -> Optional[dict]:
    """What one of the games' chat lines says happened, or None."""
    text = " ".join(str(text or "").split())
    for game, kind, pat in PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        g = m.groups()
        e = {"game": game, "kind": kind, "user": g[0] if g and kind not in ("spin", "start", "end") else ""}
        if kind == "bang":
            e["minutes"] = 2 if re.search(r"\b2\s*MIN", g[1], re.I) else 1
        elif kind == "click":
            e["chamber"], e["of"] = int(g[1]), int(g[2])
        elif kind == "hint":
            if g[1].isdigit():
                e["empty"] = int(g[1])
            else:
                e["parity"] = g[1].lower()
        elif kind == "pile_on":
            e["victim"] = g[1]
        elif kind == "self_ko":
            e["victim"], e["damage"] = g[0], int(g[1])
        elif kind == "slip":
            e["victim"], e["damage"], e["hp"] = g[0], int(g[1]), int(g[2])
        elif kind in ("god", "ko", "hit"):
            e["victim"], e["hit"] = g[1], _hit_kind(g[2])
            if kind == "god":
                e["damage"] = int(g[3])
            elif kind == "ko":
                e["kills"] = int(g[3])
            else:
                e["damage"], e["hp"] = int(g[3]), int(g[4])
        return e
    return None


def _chat(data: dict):
    """(poster's login, the broadcaster's login, the text, message id, the poster's role) from a Twitch.ChatMessage,
    Streamer.bot 1.0's shape or the older flat one."""
    user = data.get("user") if isinstance(data.get("user"), dict) else {}
    msg = data.get("message") if isinstance(data.get("message"), dict) else {}
    login = str(user.get("login") or msg.get("username") or data.get("userName") or "").strip().lower()
    caster = data.get("broadcaster") if isinstance(data.get("broadcaster"), dict) else {}
    text = data.get("text") if isinstance(data.get("text"), str) else msg.get("message") if isinstance(msg.get("message"), str) \
        else data.get("message") if isinstance(data.get("message"), str) else ""
    role = user.get("role") if user.get("role") is not None else msg.get("role")
    return (login, str(caster.get("login") or "").strip().lower(), text or "",
            str(data.get("messageId") or msg.get("msgId") or ""), role)


class ChatGameRelay:
    def __init__(self, hub, me: str = "PeepingNami", broadcaster: str = "peepingotter"):
        self.hub = hub
        self.me = (me or "").lower()
        self.broadcaster = (broadcaster or "").lower()
        self.roles: Dict[str, int] = {}                       # login -> Streamer.bot role, from their own chat lines
        self._seen = collections.deque(maxlen=300)            # message ids already passed on
        self._spin = (0.0, "", False)                         # the last spin action: (when, who, the timer's)
        self.stats = {"chat_games": 0, "last_chat_game": None}

    def on_event(self, source, type_, data):
        if not isinstance(data, dict):
            return
        if (source or "").lower() == "raw" and type_ == "Action":
            self._action(data)
            return
        if (source or "").lower() != "twitch" or type_ != "ChatMessage":
            return
        login, caster, text, msg_id, role = _chat(data)
        if not login:
            return
        if isinstance(role, int):
            self._role(login, role)
        if login not in (self.me, caster or self.broadcaster):
            return                                            # (a viewer's lookalike counts for nothing)
        if msg_id:
            if msg_id in self._seen:
                return
            self._seen.append(msg_id)
        e = parse(text)
        if e:
            if e["kind"] == "spin" and time.time() - self._spin[0] < SPIN_WAIT_S:
                e["by"], e["timer"] = self._spin[1], self._spin[2]
            self.send(e)

    def _role(self, login: str, role: int):
        if len(self.roles) > 5000:
            self.roles.clear()
        self.roles[login] = role

    def _action(self, data: dict):
        """An action starting (Raw Action): a redeemer's mod status, and a roulette spin's who. (Streamer.bot 1.0's
        top-level "user" is an object, {display, name, role, ...}; the arguments carry the plain names.)"""
        args = data.get("arguments") if isinstance(data.get("arguments"), dict) else {}
        u = data.get("user") if isinstance(data.get("user"), dict) else {}
        login = str(args.get("userName") or u.get("name") or "").strip().lower()
        if login:
            if isinstance(u.get("role"), int):
                self._role(login, u["role"])
            elif isinstance(args.get("isModerator"), bool):
                if args["isModerator"]:
                    self._role(login, MODERATOR)
                elif login not in self.roles:
                    self._role(login, 1)
        if SPIN_ACTION.search(str(data.get("name") or "")):
            who = str(args.get("user") or u.get("display") or u.get("name")
                      or (data.get("user") if isinstance(data.get("user"), str) else "") or "").strip()
            timer = not who or str(args.get("triggerName") or "").lower().startswith("timed")
            self._spin = (time.time(), "" if timer else who, timer)

    async def by_hand(self, text: str):
        """One of the games' chat lines, pasted (POST /chat_game): passed on as a test. (the event or None, whether
        the hub took it.) Sent here, waiting for the hub's answer, so the route says what really happened (12-12: it
        said ok whenever the hub was connected)."""
        e = parse(text)
        if not e:
            return None, False
        e = self._event(e, test=True)
        return e, await self.hub.send("chat_game", e, ack=True)

    def send(self, e: dict, test: bool = False) -> dict:
        e = self._event(e, test)
        try:
            asyncio.get_running_loop().create_task(self.hub.send("chat_game", e))
        except RuntimeError:                                  # (no loop: a test calling it directly)
            pass
        return e

    def _event(self, e: dict, test: bool) -> dict:
        """The hub's chat_game for what parse() found (a moderator marked), counted and logged."""
        who = (e.get("victim") if e["game"] == "snowball" and e.get("victim") else e.get("user") or "").lower()
        if who and e["kind"] in ("bang", "ko", "pile_on", "chaired"):
            e["mod"] = self.roles.get(who) == MODERATOR
        e = {**e, "at": time.time(), "test": test}
        self.stats["chat_games"] += 1
        self.stats["last_chat_game"] = {"game": e["game"], "kind": e["kind"], "user": e.get("user", ""), "at": e["at"]}
        print(f"🎲 [Streamer.bot] {e['game']} {e['kind']}" + (f" {e['user']}" if e.get("user") else "")
              + (f" -> {e['victim']}" if e.get("victim") and e.get("victim") != e.get("user") else "")
              + (" (test)" if test else ""), flush=True)
        return e
