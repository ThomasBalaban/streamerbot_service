// What the Streamer.bot relay in server.js does NOT pass on to Nami. Keep this file next to server.js.
//
// Each rule names any of:
//   source  where the event comes from: 'Twitch', 'Misc', 'Raw', 'Obs', 'Elgato'...
//   type    which event it is: 'Follow', 'TimedAction', 'Action', 'SceneChanged'...
//   name    the event's name (a timer's or action's name, a reward's title); * matches anything
// An event matching every part of any rule is dropped. Parts a rule leaves out match anything, so
// { source: 'Elgato' } would drop every Elgato event. Capital letters don't matter.
//
// The bridge reads this again whenever it's saved, no restart needed. If a change breaks it, the bridge
// says so in its window and keeps using the rules it had.

module.exports = [
    // The clam characters' blink timers: they fire about once a second and say nothing.
    { source: 'Misc', type: 'TimedAction', name: '*_blinking' },
];
