const fs = require('fs');
const path = require('path');
const WebSocket = require('ws');
const chokidar = require('chokidar');

const PROFILES_PATH = 'C:/Users/timos/OneDrive/Desktop/Streamer.bot-x64-0.2.1/ConversationHistory/otter-profiles/otter_profiles.json';
const PORT = 8420;

// (relay) Streamer.bot's own WebSocket server, as this PC sees it. Nothing in Streamer.bot changes.
const STREAMERBOT_URL = 'ws://127.0.0.1:8080/';
const RELAY_PATH = '/streamerbot';
// (relay) What the relay doesn't pass on: the rules in filter.js, next to this file.
const FILTER_PATH = path.join(__dirname, 'filter.js');

const wss = new WebSocket.Server({ port: PORT, host: '0.0.0.0' });

function loadProfiles() {
    try {
        if (!fs.existsSync(PROFILES_PATH)) return {};
        const raw = fs.readFileSync(PROFILES_PATH, 'utf8');
        if (!raw.trim()) return {};
        return JSON.parse(raw);
    } catch (err) {
        console.error('Failed to load profiles:', err.message);
        return {};
    }
}

function broadcastProfiles() {
    const profiles = loadProfiles();
    const message = JSON.stringify({ type: 'profiles', data: profiles });

    let sentCount = 0;
    wss.clients.forEach((client) => {
        // (relay) Streamer.bot relay clients don't get the profiles feed.
        if (client.readyState === WebSocket.OPEN && !client.isStreamerbotRelay) {
            client.send(message);
            sentCount++;
        }
    });

    console.log(`Broadcast profiles update to ${sentCount} client(s).`);
}

// (relay) Streamer.bot relay for Nami.
//
// Streamer.bot's WebSocket server only takes connections from this PC (127.0.0.1), and that stays as it
// is. A client that connects to this bridge at /streamerbot (Nami's streamerbot_service on the Mac, at
// ws://peepingotter.local:8420/streamerbot) gets its own connection to Streamer.bot from here, and every
// message goes through unchanged, both ways. To Streamer.bot it's one more local client, like any
// overlay. If Streamer.bot isn't running, the client is told so and tries again later. Events that
// filter.js names (noise like the blink timers) are dropped instead of passed on.
let relayFilter = [];

function globToRegExp(pattern) {
    const escaped = pattern.replace(/[.+?^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*');
    return new RegExp(`^${escaped}$`, 'i');
}

// Read at start and again whenever filter.js is saved; a filter.js with a mistake in it keeps the rules
// it had.
function loadFilter() {
    if (!fs.existsSync(FILTER_PATH)) {
        relayFilter = [];
        console.log('Streamer.bot relay: no filter.js, passing everything on.');
        return;
    }
    try {
        delete require.cache[require.resolve(FILTER_PATH)];
        const rules = require(FILTER_PATH);
        if (!Array.isArray(rules)) throw new Error('it should be a list of rules: module.exports = [ ... ];');
        relayFilter = rules
            .filter((r) => r && (r.source || r.type || r.name))
            .map((r) => ({
                source: r.source ? String(r.source).toLowerCase() : null,
                type: r.type ? String(r.type).toLowerCase() : null,
                name: r.name ? globToRegExp(String(r.name)) : null,
            }));
        console.log(`Streamer.bot relay: filter.js read, ${relayFilter.length} rule(s).`);
    } catch (err) {
        console.error(`Streamer.bot relay: filter.js has a problem, still using the rules it had (${err.message})`);
    }
}

// An event's name: the timer's or action's name, the reward's title, the command.
function eventName(data) {
    if (!data || typeof data !== 'object') return '';
    if (data.reward && data.reward.title) return String(data.reward.title);
    for (const k of ['name', 'rewardTitle', 'rewardName', 'command', 'title']) {
        if (typeof data[k] === 'string' && data[k]) return data[k];
    }
    return '';
}

// Whether a message from Streamer.bot is an event filter.js says not to pass on. Anything that isn't an
// event (Streamer.bot's greeting, its answers to requests) always goes through.
function filteredOut(raw) {
    if (!relayFilter.length) return false;
    let msg;
    try {
        msg = JSON.parse(raw.toString());
    } catch (err) {
        return false;
    }
    const ev = msg && msg.event;
    if (!ev || typeof ev !== 'object') return false;
    const source = String(ev.source || '').toLowerCase();
    const type = String(ev.type || '').toLowerCase();
    const name = eventName(msg.data);
    return relayFilter.some((r) =>
        (!r.source || r.source === source) && (!r.type || r.type === type) && (!r.name || r.name.test(name)));
}

loadFilter();

function relayToStreamerbot(client) {
    client.isStreamerbotRelay = true;
    const sb = new WebSocket(STREAMERBOT_URL);
    const waiting = [];          // what the client sends before Streamer.bot has answered
    let clientGone = false;
    console.log('Streamer.bot relay: client connected.');

    sb.on('open', () => {
        waiting.splice(0).forEach((m) => sb.send(m.data, { binary: m.isBinary }));
    });
    sb.on('message', (data, isBinary) => {
        if (filteredOut(data)) return;
        if (client.readyState === WebSocket.OPEN) client.send(data, { binary: isBinary });
    });
    sb.on('close', () => {
        if (client.readyState === WebSocket.OPEN) client.close(1001, 'Streamer.bot closed the connection');
    });
    sb.on('error', (err) => {
        if (clientGone) return;
        console.error(`Streamer.bot relay: can't reach Streamer.bot (${err.message})`);
        if (client.readyState === WebSocket.OPEN) client.close(1011, `Streamer.bot isn't answering on ${STREAMERBOT_URL}`);
    });

    client.on('message', (data, isBinary) => {
        if (sb.readyState === WebSocket.OPEN) sb.send(data, { binary: isBinary });
        else if (sb.readyState === WebSocket.CONNECTING) waiting.push({ data, isBinary });
    });
    client.on('close', () => {
        clientGone = true;
        console.log('Streamer.bot relay: client disconnected.');
        if (sb.readyState === WebSocket.OPEN || sb.readyState === WebSocket.CONNECTING) sb.terminate();
    });
    client.on('error', () => {});
}

wss.on('connection', (ws, req) => {
    // (relay) /streamerbot is the relay; everything else is the profiles feed, as before.
    if ((req.url || '').startsWith(RELAY_PATH)) {
        relayToStreamerbot(ws);
        return;
    }

    console.log('Client connected.');

    // Send current state immediately on connect, so the site doesn't
    // have to wait for the next file change to show anything.
    ws.send(JSON.stringify({ type: 'profiles', data: loadProfiles() }));

    ws.on('close', () => {
        console.log('Client disconnected.');
    });
});

const watcher = chokidar.watch(PROFILES_PATH, {
    awaitWriteFinish: {
        stabilityThreshold: 200,
        pollInterval: 50
    }
});

watcher.on('change', () => {
    console.log('otter_profiles.json changed - broadcasting.');
    broadcastProfiles();
});

watcher.on('error', (err) => {
    console.error('Watcher error:', err.message);
});

// (relay) filter.js is read again whenever it's saved (or added, or removed).
chokidar.watch(FILTER_PATH, {
    ignoreInitial: true,
    awaitWriteFinish: {
        stabilityThreshold: 200,
        pollInterval: 50
    }
})
    .on('add', () => loadFilter())
    .on('change', () => loadFilter())
    .on('unlink', () => loadFilter())
    .on('error', (err) => console.error('Filter watcher error:', err.message));

console.log(`WebSocket bridge listening on port ${PORT}`);
console.log(`Streamer.bot relay for Nami at ws://<this PC>:${PORT}${RELAY_PATH} -> ${STREAMERBOT_URL}`);
