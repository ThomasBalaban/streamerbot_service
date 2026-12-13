"""Otter's "NAMI HAS A GUN" random event as the hub gets it (gun.py), from the steps Streamer.bot reports as their
actions run (their export of 2026-10-30): the random event timer's run, then one gun action run per chat message."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gun as gun_mod  # noqa: E402
from gun import GunRelay  # noqa: E402

TIMER = "random event timer "
GUN = "NAMI HAS A GUN EVERYONE GET DOWN - RET "


class Hub:
    def __init__(self):
        self.sent = []

    async def send(self, event, data):
        self.sent.append((event, data))
        return True


def step(parent, kind, name, run="t1", **args):
    return {"id": run, "actionId": "x", "parentId": None, "parentName": parent, "type": kind, "name": name,
            "arguments": {"actionName": parent, "runningActionId": run, **args}}


def chat(user, text, msg_id):
    return {"user": user, "userName": user.lower(), "message": text, "rawInput": text, "msgId": msg_id}


def gun_run(run, user, text, hit):
    a = chat(user, text, run + "-msg")
    steps = [step(GUN, 1003, "Random number between 1 and 3", run, **a),
             step(GUN, 120, 'if ("%user%" Does Not Equal "PeepingNami")', run, **a),
             step(GUN, 99901, "True Result", run, **a),
             step(GUN, 1, "Play sound (Gun - sound effect - for edit.mp3)", run, **a),
             step(GUN, 120, 'if ("%randomNumber%" Does Not Equal "3")', run, **a)]
    if hit:
        steps += [step(GUN, 99902, "False Result", run, **a), step(GUN, 10, f"Twitch Message (nami shot {user} :( sad)", run, **a),
                  step(GUN, 20, f"Timeout User ({user} :: 60)", run, **a)]
    else:
        steps += [step(GUN, 99901, "True Result", run, **a), step(GUN, 10, f"Twitch Message (nami shot at {user} and missed)", run, **a)]
    return steps


def feed(relay, steps):
    for s in steps:
        relay.on_event("Raw", "SubAction", s)


def test_his_event_start_shots_end():
    async def go():
        hub = Hub()
        relay = GunRelay(hub)
        feed(relay, [step(TIMER, 4, "Action (Check For Enough Active Chatters)"),
                     step(TIMER, 1003, "Random number between 0 and 16"),
                     step(TIMER, 120, 'if ("%randomNumber%" Equals "5")'),
                     step(TIMER, 99901, "True Result"),
                     step(TIMER, 10, "Twitch Message (NAMI HAS A GUN EVERYONE GET DOWN AND HID…)"),
                     step(TIMER, 8, "Timer (random actions :: Disabled)"),
                     step(TIMER, 1004, f"Action State ({GUN} :: Enabled)")])
        feed(relay, gun_run("r1", "TobyPasta", "lol what", hit=False))
        feed(relay, gun_run("r2", "Mossbyte", "nami no", hit=True))
        await asyncio.sleep(0.05)
        feed(relay, [step(TIMER, 1002, "Delay (60000 ms)"), step(TIMER, 8, "Timer (random actions :: Enabled)"),
                     step(TIMER, 1004, f"Action State ({GUN} :: Disabled)"),
                     step(TIMER, 10, "Twitch Message (Nami's tits have chilled out)")])
        await asyncio.sleep(0.05)
        got = [(e, d["phase"], d["user"], d["hit"]) for e, d in hub.sent]
        assert got == [("nami_gun", "start", "", None), ("nami_gun", "shot", "TobyPasta", False),
                       ("nami_gun", "shot", "Mossbyte", True), ("nami_gun", "end", "", None)], got
        shot = hub.sent[2][1]
        assert shot["text"] == "nami no" and shot["msg_id"] == "r2-msg" and not shot["test"]
        assert relay.stats["gun_shots"] == 2 and relay.stats["gun_hits"] == 1 and not relay.on
    asyncio.run(go())


def test_turned_on_by_hand_and_ends_after_quiet():
    async def go():
        old = gun_mod.LAST_SHOT_S, gun_mod.END_AFTER_S
        gun_mod.LAST_SHOT_S, gun_mod.END_AFTER_S = 0.2, 0.1
        try:
            hub = Hub()
            relay = GunRelay(hub)
            feed(relay, gun_run("r9", "Luna", "hi", hit=True))      # no timer run: Otter turned the action on themself
            await asyncio.sleep(0.05)
            assert [d["phase"] for _, d in hub.sent] == ["start", "shot"] and relay.on
            await asyncio.sleep(0.4)
            assert [d["phase"] for _, d in hub.sent] == ["start", "shot", "end"] and not relay.on
        finally:
            gun_mod.LAST_SHOT_S, gun_mod.END_AFTER_S = old
    asyncio.run(go())


def test_a_shot_with_no_answer_goes_anyway_and_steps_after_are_ignored():
    async def go():
        old = gun_mod.RESULT_WAIT_S
        gun_mod.RESULT_WAIT_S = 0.05
        try:
            hub = Hub()
            relay = GunRelay(hub)
            relay.start("test")
            feed(relay, gun_run("r5", "Ann", "yo", hit=True)[:4])          # up to the bang, no answer
            await asyncio.sleep(0.15)
            feed(relay, gun_run("r5", "Ann", "yo", hit=True)[4:])          # (the late answer: already sent)
            await asyncio.sleep(0.02)
            shots = [d for _, d in hub.sent if d["phase"] == "shot"]
            assert len(shots) == 1 and shots[0]["user"] == "Ann" and shots[0]["hit"] is None
        finally:
            gun_mod.RESULT_WAIT_S = old
    asyncio.run(go())


def test_never_her_own_lines_and_not_other_actions():
    async def go():
        hub = Hub()
        relay = GunRelay(hub)
        feed(relay, gun_run("r6", "PeepingNami", "nami shot X", hit=True))
        relay.on_event("Raw", "SubAction", step("Cheap JUG INVASION - RET", 10, "Twitch Message (THE JUG INSPECTORS ARE INVADING!!!)"))
        relay.on_event("Raw", "SubAction", step("braids", 1, "Play sound (brainds.mp3)", "r7", **chat("Toby", "!braids", "m")))
        relay.on_event("Twitch", "ChatMessage", {"text": "NAMI HAS A GUN"})
        relay.on_event("Raw", "SubAction", "junk")
        await asyncio.sleep(0.05)
        assert hub.sent == [] and not relay.on
    asyncio.run(go())


def test_by_hand_start_shot_end():
    async def go():
        hub = Hub()
        relay = GunRelay(hub)
        assert relay.start("by hand", test=True)["phase"] == "start"
        assert relay.start("again", test=True) == {}                       # already on
        e = relay.shot("SomeViewer", "hello?", "", True, test=True)
        assert e["phase"] == "shot" and e["hit"] is True and e["test"]
        assert relay.end("by hand", test=True)["phase"] == "end" and relay.end("again") == {}
        await asyncio.sleep(0.02)
        assert [d["phase"] for _, d in hub.sent] == ["start", "shot", "end"]
    asyncio.run(go())


def test_her_account_is_the_one_given():
    """Her login comes from config.ME (NAMI_STREAMERBOT_ME), like the rest of the service; it was hard-coded here (12-12)."""
    async def go():
        hub = Hub()
        relay = GunRelay(hub, me="NamiAlt")
        feed(relay, gun_run("r1", "NamiAlt", "nami shot X", hit=True))       # her own line: never a shot
        feed(relay, gun_run("r2", "PeepingNami", "hi", hit=False))           # (not her account here: a viewer like any)
        await asyncio.sleep(0.05)
        assert [(d["phase"], d["user"]) for _, d in hub.sent] == [("start", ""), ("shot", "PeepingNami")]
        relay.end("test")
    asyncio.run(go())


class AckHub:
    """The hub link as by_hand uses it: the hub answers each send (up) or doesn't (down); keeps whether it was waited on."""
    def __init__(self, up=True):
        self.up, self.sent = up, []

    async def send(self, event, data, ack=False):
        self.sent.append((event, data, ack))
        return self.up(data) if callable(self.up) else self.up


def test_by_hand_says_whether_the_hub_took_it():
    """POST /gun's answer: everything it sent, each waiting for the hub's answer (12-12: it said ok whenever the hub
    was connected, even when nothing was sent)."""
    async def go():
        hub = AckHub()
        relay = GunRelay(hub)
        e, ok = await relay.by_hand("shot", "SomeViewer", "hello?", True)          # off: a start goes first
        assert ok and e["phase"] == "shot" and e["user"] == "SomeViewer" and e["test"] and relay.on
        assert [(d["phase"], ack) for _, d, ack in hub.sent] == [("start", True), ("shot", True)]
        assert await relay.by_hand("start") == ({}, False) and len(hub.sent) == 2  # already on: nothing sent
        hub.up = False
        e, ok = await relay.by_hand("end")
        assert e["phase"] == "end" and ok is False and not relay.on                # sent, but the hub didn't take it
        assert await relay.by_hand("end") == ({}, False) and len(hub.sent) == 3
        hub.up = lambda d: d["phase"] != "start"                                  # the start lost, the shot taken
        e, ok = await relay.by_hand("shot", "Ann", "yo", False)
        assert e["phase"] == "shot" and ok is False
        hub.up = True
        relay.end("test")                                                          # (Streamer.bot's own: not waited on)
        await asyncio.sleep(0.02)
        assert hub.sent[-1][1]["phase"] == "end" and hub.sent[-1][2] is False
    asyncio.run(go())
