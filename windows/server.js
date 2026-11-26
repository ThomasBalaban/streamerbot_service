const fs = require('fs');
const path = require('path');
const WebSocket = require('ws');
const chokidar = require('chokidar');

const PROFILES_PATH = 'C:/Users/timos/OneDrive/Desktop/Streamer.bot-x64-0.2.1/ConversationHistory/otter-profiles/otter_profiles.json';
const PORT = 8420;

// (relay) Streamer.bot's own WebSocket server, as this PC sees it. Nothing in Streamer.bot changes.
const STREAMERBOT_URL = 'ws://127.0.0.1:8080/';
const RELAY_PATH = '/streamerbot';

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
// overlay. If Streamer.bot isn't running, the client is told so and tries again later.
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

console.log(`WebSocket bridge listening on port ${PORT}`);
console.log(`Streamer.bot relay for Nami at ws://<this PC>:${PORT}${RELAY_PATH} -> ${STREAMERBOT_URL}`);
