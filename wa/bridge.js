// AGX <-> WhatsApp bridge (linked device, via Baileys).
//
// This is the transport only. It links to your own WhatsApp the same way
// WhatsApp Web / "Linked devices" does: scan a QR once, and from then on it
// stays connected with saved credentials. It speaks newline-delimited JSON:
//
//   stdout  (events for the Python gateway, wabot.py)
//     {"type":"qr","matrix":["0101…",…]}     a login QR (also printed to stderr); rows of dark/light modules
//     {"type":"ready","me":"<your jid>"}    linked and connected
//     {"type":"message","from":jid,"self":bool,"fromMe":bool,"name":str,"text":str,"id":str}
//     {"type":"late","from":jid,"self":bool,"age":s,"text":str}  arrived 10 min - 6 h late (not acted on)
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
//     {"op":"quit"}        just exit
//
// It never decides who to answer or what to run; the Python gateway does, with
// the same allow-list and per-command approval as the Telegram gateway. The QR
// goes to stderr so stdout stays clean JSON; human notes go to stderr too.

import makeWASocket, {
  useMultiFileAuthState,
  DisconnectReason,
  Browsers,
  fetchLatestBaileysVersion,
  jidNormalizedUser,
  downloadMediaMessage,
  makeCacheableSignalKeyStore,
} from '@whiskeysockets/baileys';
import qrcode from 'qrcode-terminal';
import fs from 'fs';
import path from 'path';
import { tmpdir } from 'os';
import readline from 'readline';
import { createRequire } from 'module';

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
// Message ids already handed over (a resend can repeat one). Kept on disk too:
// WhatsApp delivers again what was not acknowledged before the laptop went off,
// and with only an in-memory set a "shut down" ran again on every boot.
const SEEN_FILE = process.env.AGX_WA_SEEN || path.join(path.dirname(path.resolve(AUTH_DIR)), 'seen.json');
const SEEN_MAX = 500;
const seen = new Set(loadSeen());
function loadSeen() {
  try {
    const ids = JSON.parse(fs.readFileSync(SEEN_FILE, 'utf8'));
    return Array.isArray(ids) ? ids.slice(-SEEN_MAX) : [];
  } catch {
    return [];
  }
}
function markSeen(id) {
  seen.add(id);
  if (seen.size > SEEN_MAX) seen.delete(seen.values().next().value);
  try {                                 // written before the gateway acts on it
    const tmp = SEEN_FILE + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(Array.from(seen)), { mode: 0o600 });
    fs.renameSync(tmp, SEEN_FILE);
  } catch (e) {
    note('could not save seen ids:', e.message);
  }
}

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

// Baileys wants a pino-shaped logger; a silent no-op keeps stdout clean.
const logger = {
  level: 'silent',
  child: () => logger,
  trace() {}, debug() {}, info() {}, warn() {}, error() {}, fatal() {},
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

async function connect() {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  let version;
  try {
    ({ version } = await fetchLatestBaileysVersion());
  } catch {
    version = undefined; // fall back to the version baked into the library
  }

  sock = makeWASocket({
    auth: {
      creds: state.creds,
      // caching the signal keys keeps decryption consistent and fast (fewer
      // "Bad MAC" session races on the self chat).
      keys: makeCacheableSignalKeyStore(state.keys, logger),
    },
    version,
    logger,
    printQRInTerminal: false,      // we render it ourselves, to stderr
    markOnlineOnConnect: false,    // do not steal presence from your phone
    syncFullHistory: false,
    shouldSyncHistoryMessage: () => false,
    browser: Browsers.appropriate('AGX'),
    keepAliveIntervalMs: 15000,    // ping often so WhatsApp doesn't drop us (the 408 loop)
    connectTimeoutMs: 60000,
    retryRequestDelayMs: 2000,
    maxMsgRetryCount: 5,
    getMessage: async () => undefined,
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
      const me = sock.user && sock.user.id ? jidNormalizedUser(sock.user.id) : '';
      emit({ type: 'ready', me });
      note('connected as', me, '| lid=' + (sock.user && sock.user.lid ? sock.user.lid : '(none)'));
    }
    if (connection === 'close') {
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
      if (!stopping) {
        note('connection closed (' + code + '); reconnecting in 3s');
        setTimeout(() => connect().catch((e) => note('reconnect failed:', e.message)), 3000);
      }
    }
  });

  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    // 'notify' = fresh incoming; 'append' = your own message mirrored here from
    // another device (your "message yourself" chat lands here). Accept both, but
    // ignore anything older than 90 s so an initial history sync never replays.
    if (type !== 'notify' && type !== 'append') return;
    // The account's own identity has two forms: the phone-number JID and the
    // newer "LID" (@lid). The self chat can use either, so match both.
    const meUser = sock.user && sock.user.id ? jidNormalizedUser(sock.user.id) : '';
    const meLid = sock.user && sock.user.lid ? jidNormalizedUser(sock.user.lid) : '';
    const now = Math.floor(Date.now() / 1000);
    for (const m of messages) {
      try {
        if (!m.key || !m.key.remoteJid) continue;
        if (!m.message) {                                     // could not be decrypted (yet): WhatsApp resends it
          if (m.messageStubType) note('skip undecrypted; a resend was requested');
          continue;
        }
        if (m.key.id && recentlySent.has(m.key.id)) continue; // our own reply echoed back
        if (m.key.id && seen.has(m.key.id)) continue;         // already handed over once
        const tsRaw = m.messageTimestamp;
        const ts = typeof tsRaw === 'number' ? tsRaw
          : (tsRaw && typeof tsRaw.toNumber === 'function' ? tsRaw.toNumber() : Number(tsRaw) || 0);
        const age = ts ? now - ts : 0;
        if (age > LATE_S) continue;                           // history, never acted on
        const jid = m.key.remoteJid;
        // Only one-to-one chats: never groups, status, or broadcasts.
        if (jid === 'status@broadcast' || jid.endsWith('@g.us') || jid.endsWith('@broadcast')) continue;
        const msg = m.message;
        const hasImage = !!msg.imageMessage;
        const text =
          msg.conversation ||
          (msg.extendedTextMessage && msg.extendedTextMessage.text) ||
          (msg.imageMessage && msg.imageMessage.caption) ||
          (msg.videoMessage && msg.videoMessage.caption) ||
          '';
        if (!text && !hasImage) continue;                     // nothing we can act on
        const normJid = jidNormalizedUser(jid);
        const isSelf = (!!meUser && normJid === meUser) || (!!meLid && normJid === meLid) || KNOWN_SELF.has(normJid);
        const fromMe = !!m.key.fromMe;
        // Messages you send to OTHER people from your phone are your normal
        // chats - never touch them. Only your "message yourself" chat and
        // messages other people send you reach the gateway.
        if (fromMe && !isSelf) {
          if (jid.endsWith('@lid') && !meLid) note('skip fromMe on a LID before ours is known');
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

// One JSON command per line on stdin.
const rl = readline.createInterface({ input: process.stdin });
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
    if (op.op === 'quit') {
      stopping = true;
      process.exit(0);
    }
    if (op.op === 'logout') {
      stopping = true;
      try {
        if (sock) await sock.logout();
      } catch {}
      emit({ type: 'loggedout' });
      process.exit(0);
    }
    if (!sock) {
      emit({ type: 'senderror', to: op.to, error: 'not connected' });
      return;
    }
    if (op.op === 'send') {
      const r = await sock.sendMessage(op.to, { text: String(op.text || '') });
      if (r && r.key && r.key.id) markSent(r.key.id);
      note('sent reply');
      emit({ type: 'sent', to: op.to });
    } else if (op.op === 'sendImage') {
      const r = await sock.sendMessage(op.to, { image: fs.readFileSync(op.path), caption: op.caption || '' });
      if (r && r.key && r.key.id) markSent(r.key.id);
      emit({ type: 'sent', to: op.to });
    } else if (op.op === 'sendFile') {
      const r = await sock.sendMessage(op.to, {
        document: fs.readFileSync(op.path),
        fileName: op.name || path.basename(op.path),
        mimetype: op.mimetype || 'application/octet-stream',
        caption: op.caption || '',
      });
      if (r && r.key && r.key.id) markSent(r.key.id);
      emit({ type: 'sent', to: op.to });
    } else if (op.op === 'react') {
      // a reaction on one of your messages: 👀 = got it, '' removes it
      const key = { remoteJid: op.to, id: op.id, fromMe: !!op.fromMe };
      const r = await sock.sendMessage(op.to, { react: { text: op.emoji || '', key } });
      if (r && r.key && r.key.id) markSent(r.key.id);
    } else if (op.op === 'presence') {
      try {
        await sock.sendPresenceUpdate(op.state || 'composing', op.to);
      } catch {}
    }
  } catch (e) {
    emit({ type: 'senderror', to: op.to, error: String((e && e.message) || e) });
  }
});

process.on('SIGTERM', () => {
  stopping = true;
  process.exit(0);
});
process.on('SIGINT', () => {
  stopping = true;
  process.exit(0);
});

connect().catch((e) => {
  note('startup failed:', (e && e.message) || e);
  emit({ type: 'fatal', error: String((e && e.message) || e) });
  process.exit(1);
});
