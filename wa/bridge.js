// AGX <-> WhatsApp bridge (linked device, via Baileys).
//
// This is the transport only. It links to your own WhatsApp the same way
// WhatsApp Web / "Linked devices" does: scan a QR once, and from then on it
// stays connected with saved credentials. It speaks newline-delimited JSON:
//
//   stdout  (events for the Python gateway, wabot.py)
//     {"type":"qr","matrix":["0101…",…]}     a login QR (also printed to stderr); rows of dark/light modules
//     {"type":"ready","me":"<your jid>"}    linked and connected
//     {"type":"closed","code":n}            the connection dropped; it is being made again
//     {"type":"message","from":jid,"self":bool,"fromMe":bool,"name":str,"text":str,"id":str}
//     {"type":"late","from":jid,"self":bool,"age":s,"text":str}  arrived 10 min - 6 h late (not acted on)
//     {"type":"unreadable","from":jid,"self":bool,"age":s}  could not be decrypted, and no readable copy came
//     {"type":"sent","to":jid}              a message went out
//     {"type":"senderror","to":jid,"error":str}
//     {"type":"loggedout"}                  the device was unlinked
//     {"type":"fatal","error":str}          could not start
//
//   stdin   (commands from the gateway)
//     {"op":"send","to":jid,"text":"..."}
//     {"op":"sendImage","to":jid,"path":"/abs.png","caption":"..."}
//     {"op":"presence","to":jid,"state":"composing"}
//     {"op":"react","to":jid,"id":msgId,"fromMe":bool,"emoji":"👀"}   ('' removes it)
//     {"op":"logout"}      unlink this device, then exit
//     {"op":"quit"}        save the keys, then exit (so does the end of stdin: the gateway is gone)
//
// It never decides who to answer or what to run; the Python gateway does, with
// the same allow-list and per-command approval as the Telegram gateway. The QR
// goes to stderr so stdout stays clean JSON; human notes go to stderr too.

import makeWASocket, {
  DisconnectReason,
  Browsers,
  fetchLatestBaileysVersion,
  jidNormalizedUser,
  downloadMediaMessage,
  makeCacheableSignalKeyStore,
  normalizeMessageContent,
} from '@whiskeysockets/baileys';
import qrcode from 'qrcode-terminal';
import fs from 'fs';
import path from 'path';
import { tmpdir } from 'os';
import readline from 'readline';
import { createRequire } from 'module';
import { savedLogin } from './store.js';

// qrcode-terminal ships the plain QR encoder it uses; reuse it to hand the
// gateway the module grid, so the web app can draw a scannable code.
const require = createRequire(import.meta.url);
let QRCode = null;
let QRLevel = null;
try {
  QRCode = require('qrcode-terminal/vendor/QRCode');
  QRLevel = require('qrcode-terminal/vendor/QRCode/QRErrorCorrectLevel');
} catch {
  QRCode = null;
}

function qrMatrix(text) {
  if (!QRCode) return null;
  try {
    const q = new QRCode(-1, QRLevel.L);
    q.addData(text);
    q.make();
    return q.modules.map((row) => row.map((dark) => (dark ? '1' : '0')).join(''));
  } catch {
    return null;
  }
}

const AUTH_DIR = process.argv[2] || process.env.AGX_WA_AUTH || './auth';
// Self-chat ids the gateway has seen before (your "message yourself" chat can
// arrive under a LID that WhatsApp only tells a new link about later).
const KNOWN_SELF = new Set((process.env.AGX_WA_SELF || '').split(',').map((s) => s.trim()).filter(Boolean));
// A message delivered late (a resend after a decrypt failure, or sent while we
// were reconnecting) keeps its original time. Up to FRESH_S old it is handled;
// up to LATE_S the gateway is told so it can ask you to resend; older is history.
const FRESH_S = 600;
const LATE_S = 6 * 3600;
// A live link gets an inbound frame at least every keepAliveIntervalMs (a message, or the keep-alive response). After a
// network change (Wi-Fi/hotspot switch, new IP) the socket can stay "connected" with nothing flowing; if no frame arrives
// for this long it is treated as dead and remade at once, instead of waiting many minutes for Baileys to notice.
const STALE_MS = Number(process.env.AGX_WA_STALE_MS) || 60000;
// Message ids already handed over (a resend can repeat one). Kept on disk too:
// WhatsApp delivers again what was not acknowledged before the laptop went off,
// and with only an in-memory set a "shut down" ran again on every boot.
const SEEN_FILE = process.env.AGX_WA_SEEN || path.join(path.dirname(path.resolve(AUTH_DIR)), 'seen.json');
const SEEN_MAX = 500;
const seen = new Set(loadList(SEEN_FILE, SEEN_MAX));
function loadList(file, max) {
  try {
    const rows = JSON.parse(fs.readFileSync(file, 'utf8'));
    return Array.isArray(rows) ? rows.slice(-max) : [];
  } catch {
    return [];
  }
}
function saveList(file, rows) {
  try {
    const tmp = file + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(Array.from(rows)), { mode: 0o600 });
    fs.renameSync(tmp, file);
  } catch (e) {
    note(`could not save ${path.basename(file)}:`, e.message);
  }
}
function markSeen(id) {
  seen.add(id);
  if (seen.size > SEEN_MAX) seen.delete(seen.values().next().value);
  saveList(SEEN_FILE, seen);            // written before the gateway acts on it
}

// How often each unreadable message was asked for again, for Baileys (its msgRetryCounterCache). The count starts at 1, not 0:
// on what it takes for the first try Baileys also asks the phone for a copy, addressed by phone number. WhatsApp refuses that
// ("bad-request") for an account it knows by a private id, and the failure takes the real request down with it: the message was
// never sent again and never acknowledged, so it came back, unreadable, on every connection. On disk, so a restart goes on
// from where it was.
const ASK_MAX = 5;
const ASKED_FILE = path.join(path.dirname(path.resolve(AUTH_DIR)), 'asked-again.json');
const asked = new Map(loadList(ASKED_FILE, 200).filter((r) => Array.isArray(r) && r[1] && r[1].n));       // id -> {n, told}
function keepAsked(id, row) {
  asked.delete(id);
  asked.set(id, { ...row });
  if (asked.size > 200) asked.delete(asked.keys().next().value);
  saveList(ASKED_FILE, asked);
}
const idOf = (key) => String(key).split(':')[0];          // Baileys' key is "<message id>:<sender, in a group>"
const timesAsked = (id) => (seen.has(id) ? ASK_MAX : (asked.get(id) || { n: 1 }).n);     // handled before: no need for another copy
const askedAgain = {
  get: (key) => timesAsked(idOf(key)),
  set: (key, n) => {
    keepAsked(idOf(key), { ...asked.get(idOf(key)), n });
    return true;
  },
  del: () => 0,                         // Baileys forgets the count at the limit, and would begin again on the next delivery
  flushAll: () => asked.clear(),
};

const clock = () => new Date().toISOString().slice(11, 23); // HH:MM:SS.mmm
const note = (...a) => process.stderr.write(`[wa ${clock()}] ` + a.join(' ') + '\n');
const emit = (obj) => process.stdout.write(JSON.stringify(obj) + '\n');

// The encryption library prints a stack trace for every message it cannot read, and whole sessions (with their keys) for the
// rest. Here it is one line a minute with a count; the sessions are never written anywhere.
const muffled = { n: 0, at: 0 };
function muffle(...a) {
  if (!/decrypt|Session error|Bad MAC/i.test(String(a[0] || ''))) return;
  muffled.n++;
  if (Date.now() - muffled.at < 60000) return;
  note(`${muffled.n} message part(s) could not be decrypted; a resend is asked for each`);
  muffled.at = Date.now();
  muffled.n = 0;
}
for (const k of ['log', 'info', 'warn', 'error', 'debug', 'trace']) console[k] = muffle;

// A request WhatsApp refuses (asking again for a message it no longer has, say) is no reason to go down: the restart would get
// the same message, ask again and go down again, all night. The connection itself has its own reconnect below.
const refused = new Map();
function survive(e) {
  const why = String((e && e.message) || e);
  const n = (refused.get(why) || 0) + 1;
  refused.set(why, n);
  if (n < 4 || n % 100 === 0) note(`carried on after: ${why}${n > 1 ? ` (${n} times)` : ''}`);
}
process.on('unhandledRejection', survive);
process.on('uncaughtException', (e) => {
  survive(e);
  if (!(e && e.isBoom)) process.exit(1);          // not WhatsApp saying no but a fault of ours: start again clean
});

// Baileys wants a pino-shaped logger; a silent one keeps stdout clean. One thing it says is worth hearing: a message whose key
// was used up before (the laptop went off just after reading it) is refused without a word to anyone else.
const logger = {
  level: 'silent',
  child: () => logger,
  trace() {}, debug() {}, info() {}, warn() {}, fatal() {},
  error(about) {
    if (about && about.key && about.err && about.err.message === 'Key used already or never filled') unread(about.key);
  },
};

let sock = null;
let stopping = false;

// Message ids this bridge sent. In the "message yourself" chat our own replies
// come back as fromMe too, so without this the bot would answer itself in a loop.
const recentlySent = new Set();
function markSent(id) {
  if (!id) return;
  recentlySent.add(id);
  if (recentlySent.size > 200) {
    const keep = Array.from(recentlySent).slice(-100);
    recentlySent.clear();
    for (const k of keep) recentlySent.add(k);
  }
}

// What this bridge sent lately, by id: a device that could not read one of our messages asks for it again. Without an answer
// your phone shows "Waiting for this message" for good.
const sentLately = new Map();
function keepSent(r) {
  if (!r || !r.key || !r.key.id) return;
  markSent(r.key.id);
  if (r.message) sentLately.set(r.key.id, r.message);
  if (sentLately.size > 200) sentLately.delete(sentLately.keys().next().value);
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// The WhatsApp Web version to announce, looked up once. The lookup may hang on a network that is only half there, and used to
// hold up every reconnect for minutes; without it the version built into Baileys does.
let version;
async function newestVersion() {
  if (!version && !TEST_URL) {
    const found = await Promise.race([fetchLatestBaileysVersion().catch(() => null), sleep(6000)]);
    if (found && found.isLatest) version = found.version;
  }
  return version;
}

// A stand-in server for the tests, on this computer only (tests/wa_server.mjs).
const TEST_URL = /^ws:\/\/127\.0\.0\.1:\d+\/?$/.test(process.env.AGX_WA_TEST_URL || '') ? process.env.AGX_WA_TEST_URL : '';

let login = null;                        // the saved login (store.js)
let online = false;
let drops = 0;                           // connections in a row that did not last
function reconnect(code) {
  if (stopping) return;
  // 515: WhatsApp asks for a new connection (right after linking). 440: another copy of this login took over; do not fight it.
  const wait = code === DisconnectReason.restartRequired ? 0 : code === DisconnectReason.connectionReplaced ? 60 : Math.min(3 * 2 ** drops++, 60);
  if (code === 405) version = undefined;                  // the version is too old by now: look it up again
  note(`connection closed (${code}); reconnecting in ${wait}s`);
  setTimeout(() => connect().catch((e) => {
    note('reconnect failed:', e.message);
    reconnect('failed');
  }), wait * 1000);
}

async function connect() {
  if (login) await login.settled();                       // the last connection may still be saving a key
  login = await savedLogin(AUTH_DIR);
  const { state, saveCreds } = login;
  const v = await newestVersion();

  sock = makeWASocket({
    auth: {
      creds: state.creds,
      // caching the signal keys keeps decryption consistent and fast (fewer
      // "Bad MAC" session races on the self chat).
      keys: makeCacheableSignalKeyStore(state.keys, logger),
    },
    ...(v ? { version: v } : {}),
    ...(TEST_URL ? { waWebSocketUrl: TEST_URL } : {}),
    logger,
    printQRInTerminal: false,      // we render it ourselves, to stderr
    markOnlineOnConnect: false,    // do not steal presence from your phone
    syncFullHistory: false,
    shouldSyncHistoryMessage: () => false,
    emitOwnEvents: false,          // what we send is no news to us
    browser: Browsers.appropriate('AGX'),
    keepAliveIntervalMs: 15000,    // ping often so WhatsApp doesn't drop us (the 408 loop)
    connectTimeoutMs: 60000,
    retryRequestDelayMs: 500,
    maxMsgRetryCount: ASK_MAX,
    msgRetryCounterCache: askedAgain,
    getMessage: async (key) => sentLately.get(key && key.id),
  });
  // Baileys collects what comes in and hands it over with the next message. What arrives in the first moments of a connection
  // (all you wrote while the laptop was asleep) lay there, acknowledged and unread, until you wrote again: hand it over now.
  const mine = sock;
  const pump = setInterval(() => mine.ev.flush(), 150);
  // Watch for a dead-but-"connected" socket (see STALE_MS): every inbound frame refreshes lastRx, and if the gap grows
  // past STALE_MS the socket is torn down, which the close handler below turns into an immediate reconnect.
  let lastRx = Date.now();
  sock.ws.on('message', () => { lastRx = Date.now(); });
  const watchdog = setInterval(() => {
    if (stopping || sock !== mine || !online) return;
    if (Date.now() - lastRx > STALE_MS) {
      note(`no traffic for ${Math.round((Date.now() - lastRx) / 1000)}s (network change?); remaking the connection`);
      lastRx = Date.now();                 // don't fire again before the close/reconnect lands
      try { sock.end(new Error('stale connection')); } catch {}
    }
  }, Math.max(5000, Math.floor(STALE_MS / 3)));
  sock.ws.on('CB:message', (node) => {
    arrived.set(node.attrs.id, { node, asked: timesAsked(node.attrs.id) });
    if (arrived.size > 100) arrived.delete(arrived.keys().next().value);
  });

  sock.ev.on('creds.update', saveCreds);

  sock.ev.on('connection.update', (u) => {
    const { connection, lastDisconnect, qr } = u;
    if (qr) {
      emit({ type: 'qr', matrix: qrMatrix(qr) });
      // Draw it only for a person at a terminal (agx whatsapp pair); under the
      // service stderr is the log file, and a login code has no place there.
      if (process.stderr.isTTY) {
        process.stderr.write('\nScan this in WhatsApp -> Settings -> Linked devices -> Link a device:\n\n');
        qrcode.generate(qr, { small: true }, (art) => process.stderr.write(art + '\n'));
      } else {
        note('waiting for the QR to be scanned');
      }
    }
    if (connection === 'open') {
      lastRx = Date.now();                  // a fresh connection starts the clock clean
      const me = sock.user && sock.user.id ? jidNormalizedUser(sock.user.id) : '';
      emit({ type: 'ready', me });
      note('connected as', me, '| lid=' + (sock.user && sock.user.lid ? sock.user.lid : '(none)'));
      online = true;
      setTimeout(() => {
        if (sock === mine && online) drops = 0;
      }, 60000);
      sendWaiting();
    }
    if (connection === 'close') {
      clearInterval(pump);
      clearInterval(watchdog);
      mine.ev.flush();
      const code =
        lastDisconnect && lastDisconnect.error && lastDisconnect.error.output
          ? lastDisconnect.error.output.statusCode
          : undefined;
      if (code === DisconnectReason.loggedOut) {
        // The saved login is dead (unlinked from the phone, or by WhatsApp).
        // Exit with 3 so the gateway knows not to start us again on it.
        emit({ type: 'loggedout' });
        note('logged out; the device was unlinked');
        process.exit(3);
      }
      online = false;
      if (!stopping) emit({ type: 'closed', code });
      reconnect(code);
    }
  });

  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    // 'notify' = fresh incoming; 'append' = your own message mirrored here from
    // another device (your "message yourself" chat lands here). Accept both, but
    // ignore anything older than 90 s so an initial history sync never replays.
    if (type !== 'notify' && type !== 'append') return;
    const now = Math.floor(Date.now() / 1000);
    for (const m of messages) {
      try {
        if (!m.key || !m.key.remoteJid) continue;
        if (!m.message) {
          if (m.messageStubType) unread(m.key);
          continue;
        }
        if (m.key.id && recentlySent.has(m.key.id)) continue; // our own reply echoed back
        if (m.key.id && seen.has(m.key.id)) continue;         // already handed over once
        const age = ageOf(m.messageTimestamp, now);
        if (age > LATE_S) continue;                           // history, never acted on
        const jid = m.key.remoteJid;
        // Only one-to-one chats: never groups, status, or broadcasts.
        if (jid === 'status@broadcast' || jid.endsWith('@g.us') || jid.endsWith('@broadcast')) continue;
        const msg = normalizeMessageContent(m.message) || {};  // out of its wrapper (disappearing messages have one)
        const hasImage = !!msg.imageMessage;
        const text =
          msg.conversation ||
          (msg.extendedTextMessage && msg.extendedTextMessage.text) ||
          (msg.imageMessage && msg.imageMessage.caption) ||
          (msg.videoMessage && msg.videoMessage.caption) ||
          '';
        if (!text && !hasImage) continue;                     // nothing we can act on
        const isSelf = isSelfChat(jid);
        const fromMe = !!m.key.fromMe;
        // Messages you send to OTHER people from your phone are your normal
        // chats - never touch them. Only your "message yourself" chat and
        // messages other people send you reach the gateway.
        if (fromMe && !isSelf) {
          if (jid.endsWith('@lid') && !(sock.user && sock.user.lid)) note('skip fromMe on a LID before ours is known');
          continue;
        }
        if (m.key.id) markSeen(m.key.id);
        if (age > FRESH_S) {                                  // arrived late: say so, never run it
          note('late', 'age=' + age + 's');
          emit({ type: 'late', from: jid, self: isSelf, fromMe, age, text: text.slice(0, 80), id: m.key.id });
          continue;
        }
        let image = null;                                     // a photo: download it for the vision model
        if (hasImage) {
          try {
            const buf = await downloadMediaMessage(m, 'buffer', {},
              { logger, reuploadRequest: sock.updateMediaMessage });
            image = path.join(tmpdir(), `agx-wa-img-${Date.now()}.jpg`);
            fs.writeFileSync(image, buf);
          } catch (e) {
            note('image download failed:', e.message);
          }
        }
        note('recv', text.length + 'ch' + (image ? '+img' : ''), 'age=' + age + 's', 'id=…' + String(m.key.id || '').slice(-6)); // metadata only, never content
        emit({
          type: 'message',
          from: jid,
          self: isSelf,
          fromMe,
          name: m.pushName || '',
          id: m.key.id,
          text,
          image,
        });
      } catch (e) {
        note('message parse error:', e.message);
      }
    }
  });
}

// The account's own identity has two forms: the phone-number JID and the newer "LID" (@lid). The self chat can use either.
function isSelfChat(jid) {
  const id = jidNormalizedUser(jid);
  const me = (sock && sock.user) || {};
  return (!!me.id && id === jidNormalizedUser(me.id)) || (!!me.lid && id === jidNormalizedUser(me.lid)) || KNOWN_SELF.has(id);
}

function ageOf(t, now = Math.floor(Date.now() / 1000)) {
  const ts = t && typeof t.toNumber === 'function' ? t.toNumber() : Number(t) || 0;
  return ts ? now - ts : 0;
}

// A message that could not be decrypted. Baileys asks its sender for another copy (askedAgain), which nearly always comes
// within seconds and is read like any other. Once it has asked enough, or when the message was handled before, the message is
// acknowledged, or WhatsApp would bring it back on every connection. If no copy came, you are told: silence looks like a crash.
const UNREAD_S = Number(process.env.AGX_WA_UNREAD_S) || 25;
const arrived = new Map();               // the last messages as they came in, and how often each had been asked for by then
const missing = new Set();
function unread(key) {
  const { node, asked: before } = arrived.get(key.id) || { node: null, asked: ASK_MAX };
  const enough = before >= ASK_MAX;
  if (enough && node) sock.sendMessageAck(node).catch(() => {});
  if (seen.has(key.id) || missing.has(key.id)) return;
  missing.add(key.id);
  setTimeout(() => {
    missing.delete(key.id);
    const row = asked.get(key.id) || { n: 1 };
    if (seen.has(key.id) || row.told) return;             // a readable copy came, or you know
    const jid = key.remoteJid;
    const age = ageOf(node && node.attrs.t);
    const self = isSelfChat(jid);
    if (age > LATE_S || (key.fromMe && !self) || !/@(s\.whatsapp\.net|lid)$/.test(jid)) return;
    keepAsked(key.id, { ...row, told: true });
    note('gave up on a message nobody could read', 'age=' + age + 's');
    emit({ type: 'unreadable', from: jid, self, fromMe: !!key.fromMe, age, id: key.id });
  }, enough ? 0 : UNREAD_S * 1000);
}

// What is to be sent, one after another. Kept while the connection is down (a reply that was being written when it dropped
// used to be lost), for as long as it still makes sense.
const outbox = [];
const KEEP_S = 600;
let sending = false;
async function sendWaiting() {
  if (sending) return;
  sending = true;
  try {
    while (outbox.length && online) {
      const op = outbox[0];
      let error = '';
      if (Date.now() - op.at > KEEP_S * 1000) error = 'the connection was down too long';
      else {
        try {
          keepSent(await sock.sendMessage(op.to, content(op)));
          if (op.op === 'send') note('sent reply');
          emit({ type: 'sent', to: op.to });
        } catch (e) {
          error = String((e && e.message) || e);
          op.tries = (op.tries || 0) + 1;
          if (op.tries < 3 && /closed|lost|timed out|terminated/i.test(error)) {      // the connection, not the message
            await sleep(1000);
            continue;
          }
        }
      }
      outbox.shift();
      if (error) {
        note('could not send:', error);
        emit({ type: 'senderror', to: op.to, error });
      }
    }
  } finally {
    sending = false;
  }
}

function content(op) {
  if (op.op === 'send') return { text: String(op.text || '') };
  if (op.op === 'sendImage') return { image: fs.readFileSync(op.path), caption: op.caption || '' };
  return {
    document: fs.readFileSync(op.path),
    fileName: op.name || path.basename(op.path),
    mimetype: op.mimetype || 'application/octet-stream',
    caption: op.caption || '',
  };
}

// Leave without losing anything: what is being sent goes out, then every key in use is saved.
let leaving = false;
async function leave() {
  if (leaving) return;
  leaving = stopping = true;
  for (let i = 0; i < 80 && online && (outbox.length || sending); i++) await sleep(25);
  try {
    if (sock) sock.end(undefined);
  } catch {}
  if (login) await login.settled();
  process.stdout.write('', () => process.exit(0));        // what was said last is out, too
}

// One JSON command per line on stdin.
const rl = readline.createInterface({ input: process.stdin });
rl.on('close', leave);                                    // the gateway is gone: do not hold its login
rl.on('line', async (line) => {
  line = line.trim();
  if (!line) return;
  let op;
  try {
    op = JSON.parse(line);
  } catch {
    return;
  }
  try {
    if (op.op === 'quit') return leave();
    if (op.op === 'logout') {
      stopping = true;
      try {
        if (sock) await sock.logout();
      } catch {}
      emit({ type: 'loggedout' });
      process.exit(0);
    }
    if (op.op === 'send' || op.op === 'sendImage' || op.op === 'sendFile') {
      op.at = Date.now();
      outbox.push(op);
      return sendWaiting();
    }
    if (!sock || !online) return;                         // the rest is only worth something right now
    if (op.op === 'react') {
      // a reaction on one of your messages: 👀 = got it, '' removes it
      const key = { remoteJid: op.to, id: op.id, fromMe: !!op.fromMe };
      keepSent(await sock.sendMessage(op.to, { react: { text: op.emoji || '', key } }));
    } else if (op.op === 'presence') {
      await sock.sendPresenceUpdate(op.state || 'composing', op.to);
    }
  } catch (e) {
    emit({ type: 'senderror', to: op.to, error: String((e && e.message) || e) });
  }
});

process.on('SIGTERM', leave);
process.on('SIGINT', leave);

connect().catch((e) => {
  note('startup failed:', (e && e.message) || e);
  emit({ type: 'fatal', error: String((e && e.message) || e) });
  process.exit(1);
});
