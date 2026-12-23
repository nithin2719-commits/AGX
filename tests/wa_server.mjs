// A stand-in for WhatsApp's server and for your phone, on this computer. The real bridge (wa/bridge.js) logs in to it over the
// real protocol (the Noise handshake, binary nodes, Signal encryption), so what is tested is what runs; nothing here talks to
// WhatsApp, and the login is made up. It is strict where WhatsApp is:
//   - the keys of the account's own devices are given out by private id (LID) only; asked by phone number, the answer is "bad-request";
//   - a message nobody acknowledged comes again, on every connection.
//
//   node tests/wa_server.mjs <folder of the bridge> [scenario ...]      one JSON line per scenario: {name, ok, ms, why}
//   node tests/wa_server.mjs <folder of the bridge> serve               only the server and the phone, for a test of the whole gateway:
//                                                                       {"say": "hi"} on stdin is typed on the phone, {"read": ...} is what it got
import { spawn } from 'child_process';
import { randomBytes } from 'crypto';
import fs from 'fs';
import os from 'os';
import path from 'path';
import { createInterface } from 'readline';
import { createRequire } from 'module';
import { pathToFileURL } from 'url';

const DIR = path.resolve(process.argv[2] || 'wa');
const LIB = path.join(DIR, 'node_modules/@whiskeysockets/baileys/lib/index.js');
const B = await import(pathToFileURL(LIB));
const { WebSocketServer } = createRequire(LIB)('ws');

const PN = '15550000001';                 // no one's number
const LID = '100000000000001';
const SELF = `${LID}@lid`;                // the "message yourself" chat
const FRIEND = '15550000002@s.whatsapp.net';
for (const k of ['log', 'info', 'warn', 'error']) console[k] = () => {};      // the encryption library prints whole sessions
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const child = (node, tag) => (Array.isArray(node.content) ? node.content.find((c) => c.tag === tag) : undefined);
const now = () => Math.floor(Date.now() / 1000);
const number = (bytes) => Buffer.from(bytes).reduce((n, b) => n * 256 + b, 0);

// ---------------------------------------------------------------- one connection: the server's end of the encrypted line
const iv = (n) => {
  const b = Buffer.alloc(12);
  b.writeUInt32BE(n, 8);
  return b;
};
class Line {
  constructor(ws, on) {
    Object.assign(this, { ws, on, buf: Buffer.alloc(0), step: 'intro', rx: 0, tx: 0, queue: Promise.resolve() });
    ws.on('message', (d) => {
      this.queue = this.queue.then(() => this.feed(Buffer.from(d))).catch((e) => on.fault(e));
    });
    ws.on('close', () => on.closed(this));
    ws.on('error', () => {});
  }
  mix(data) { this.hash = B.sha256(Buffer.concat([this.hash, data])); }
  async mixKey(shared) {
    const k = await B.hkdf(shared, 64, { salt: this.salt, info: '' });
    [this.salt, this.key, this.n] = [k.subarray(0, 32), k.subarray(32), 0];
  }
  seal(data) {
    const out = B.aesEncryptGCM(data, this.key, iv(this.n++), this.hash);
    this.mix(out);
    return out;
  }
  open(data) {
    const out = B.aesDecryptGCM(data, this.key, iv(this.n++), this.hash);
    this.mix(data);
    return out;
  }
  raw(data) {
    const head = Buffer.alloc(3);
    head.writeUIntBE(data.length, 0, 3);
    if (this.ws.readyState === 1) this.ws.send(Buffer.concat([head, data]));
  }
  async feed(data) {
    this.buf = Buffer.concat([this.buf, data]);
    if (this.step === 'intro') {
      this.buf = this.buf.subarray(4);                           // "WA", the protocol's version, the dictionary's version
      this.step = 'hello';
    }
    while (this.buf.length >= 3 && this.buf.length >= 3 + this.buf.readUIntBE(0, 3)) {
      const size = this.buf.readUIntBE(0, 3);
      const frame = this.buf.subarray(3, 3 + size);
      this.buf = this.buf.subarray(3 + size);
      if (this.step === 'hello') await this.hello(frame);
      else if (this.step === 'finish') await this.finish(frame);
      else await this.on.node(this, await B.decodeBinaryNode(B.aesDecryptGCM(frame, this.rxKey, iv(this.rx++), Buffer.alloc(0))));
    }
  }
  async hello(frame) {
    const theirs = B.proto.HandshakeMessage.decode(frame).clientHello.ephemeral;
    this.eph = B.Curve.generateKeyPair();
    const fixed = B.Curve.generateKeyPair();
    this.hash = this.salt = this.key = Buffer.from(B.NOISE_MODE);
    this.n = 0;
    for (const x of [B.NOISE_WA_HEADER, theirs, this.eph.public]) this.mix(x);
    await this.mixKey(B.Curve.sharedKey(this.eph.private, theirs));
    const sealed = this.seal(fixed.public);
    await this.mixKey(B.Curve.sharedKey(fixed.private, theirs));
    const details = B.proto.CertChain.NoiseCertificate.Details.encode({ issuerSerial: 0, serial: 1 }).finish();
    const cert = { details, signature: Buffer.alloc(64) };
    const payload = this.seal(B.proto.CertChain.encode({ intermediate: cert, leaf: cert }).finish());
    this.raw(B.proto.HandshakeMessage.encode({ serverHello: { ephemeral: this.eph.public, static: sealed, payload } }).finish());
    this.step = 'finish';
  }
  async finish(frame) {
    const { clientFinish } = B.proto.HandshakeMessage.decode(frame);
    await this.mixKey(B.Curve.sharedKey(this.eph.private, this.open(clientFinish.static)));
    const who = B.proto.ClientPayload.decode(this.open(clientFinish.payload));
    const k = await B.hkdf(Buffer.alloc(0), 64, { salt: this.salt, info: '' });
    [this.rxKey, this.txKey, this.step] = [k.subarray(0, 32), k.subarray(32), 'open'];
    await this.on.login(this, String(who.username));
  }
  send(node) {
    this.raw(B.aesEncryptGCM(Buffer.from(B.encodeBinaryNode(node)), this.txKey, iv(this.tx++), Buffer.alloc(0)));
  }
  close(code) {
    if (code) this.send({ tag: 'stream:error', attrs: { code: String(code) }, content: [] });
    setTimeout(() => this.ws.close(), code ? 50 : 0);
  }
}

// ---------------------------------------------------------------- the phone: writes to the "message yourself" chat, reads what the bridge answers
class Phone {
  constructor(world) {
    this.world = world;
    this.creds = B.initAuthCreds();
    const kept = new Map();
    this.repo = B.DEFAULT_CONNECTION_CONFIG.makeSignalRepository({
      creds: this.creds,
      keys: {
        get: async (type, ids) => Object.fromEntries(ids.map((id) => [id, kept.get(`${type}-${id}`)])),
        set: async (data) => {
          for (const type in data) for (const id in data[type]) kept.set(`${type}-${id}`, data[type][id]);
        },
      },
    });
    this.pre = B.Curve.generateKeyPair();
    kept.set('pre-key-1', this.pre);
    this.on = true;                       // off: it answers nothing
    this.said = new Map();
    this.read = [];
  }
  keys() {
    return [
      { tag: 'registration', attrs: {}, content: B.encodeBigEndian(this.creds.registrationId) },
      { tag: 'type', attrs: {}, content: B.KEY_BUNDLE_TYPE },
      { tag: 'identity', attrs: {}, content: this.creds.signedIdentityKey.public },
      B.xmppSignedPreKey(this.creds.signedPreKey),
      B.xmppPreKey(this.pre, 1),
    ];
  }
  async meet(bundle) {                    // a fresh session with the bridge, from its keys
    const part = (node) => node && { keyId: number(child(node, 'id').content), publicKey: B.generateSignalPubKey(Buffer.from(child(node, 'value').content)),
      signature: child(node, 'signature') && Buffer.from(child(node, 'signature').content) };
    await this.repo.injectE2ESession({ jid: this.world.device, session: { registrationId: bundle.registration,
      identityKey: B.generateSignalPubKey(Buffer.from(bundle.identity)), signedPreKey: part(bundle.skey), preKey: part(bundle.key) } });
    this.met = true;
  }
  // how: what goes wrong on the way: 'spoiled' = it arrives, but cannot be decrypted
  async say(text, { how = '', id = '3EB0' + randomBytes(8).toString('hex').toUpperCase(), age = 0, wrap = false } = {}) {
    let message = { conversation: text };
    if (wrap) message = { ephemeralMessage: { message: { extendedTextMessage: { text } } } };
    this.said.set(id, { message, age });
    await this.post(id, how);
    return id;
  }
  async post(id, how = '') {
    if (!this.met) await this.meet(this.world.bundle());
    const { message, age } = this.said.get(id);
    const data = B.encodeWAMessage({ deviceSentMessage: { destinationJid: SELF, message } });
    const { type, ciphertext } = await this.repo.encryptMessage({ jid: this.world.device, data });
    const body = Buffer.from(ciphertext);
    if (how === 'spoiled') body[body.length - 12] ^= 0xff;
    this.world.deliver({ tag: 'message', attrs: { id, from: SELF, recipient: SELF, type: 'text', t: String(now() - age), notify: 'Me' },
      content: [{ tag: 'enc', attrs: { v: '2', type }, content: body }] });
  }
  async askedAgain(receipt) {
    if (!this.on || !this.said.has(receipt.attrs.id)) return;
    const keys = child(receipt, 'keys');
    await this.meet(keys ? { registration: number(child(receipt, 'registration').content), identity: child(keys, 'identity').content,
      skey: child(keys, 'skey'), key: child(keys, 'key') } : this.world.bundle());
    await this.post(receipt.attrs.id);
  }
  async receive(node) {
    const to = (child(node, 'participants') || { content: [] }).content.find((t) => t.attrs.jid === SELF);
    if (!to) return;
    const enc = child(to, 'enc');
    const plain = await this.repo.decryptMessage({ jid: this.world.device, type: enc.attrs.type, ciphertext: Buffer.from(enc.content) });
    const m = B.proto.Message.decode(B.unpadRandomMax16(plain));
    const got = (m.deviceSentMessage && m.deviceSentMessage.message) || m;
    this.read.push({ id: node.attrs.id, text: got.conversation || (got.extendedTextMessage && got.extendedTextMessage.text) || '',
      reaction: got.reactionMessage && got.reactionMessage.text });
  }
  async cannotRead(id) {                  // your phone shows "Waiting for this message" and asks for it again
    this.world.push({ tag: 'receipt', attrs: { id, from: SELF, recipient: SELF, type: 'retry', t: String(now()) }, content: [
      { tag: 'retry', attrs: { count: '1', id, t: String(now()), v: '1' } },
      { tag: 'registration', attrs: {}, content: B.encodeBigEndian(this.creds.registrationId) }] });
  }
}

// ---------------------------------------------------------------- WhatsApp's server, as much of it as a linked device needs
class World {
  constructor() {
    this.home = fs.mkdtempSync(path.join(os.tmpdir(), 'agx-wa-'));
    this.auth = path.join(this.home, 'auth');
    fs.mkdirSync(this.auth);
    this.device = `${LID}:7@lid`;
    this.creds = B.initAuthCreds();
    Object.assign(this.creds, { me: { id: `${PN}:7@s.whatsapp.net`, lid: this.device, name: 'Test' }, registered: true, platform: 'android',
      account: { details: randomBytes(20), accountSignatureKey: randomBytes(32), accountSignature: randomBytes(64), deviceSignature: randomBytes(64) } });
    fs.writeFileSync(path.join(this.auth, 'creds.json'), JSON.stringify(this.creds, B.BufferJSON.replacer));
    this.stored = [];                     // the bridge's one-time keys, as it uploaded them
    this.waiting = new Map();             // messages nobody acknowledged yet
    this.sentTimes = new Map();
    this.receipts = [];
    this.acks = [];
    this.refusals = 0;
    this.logins = 0;
    this.faults = [];
    this.bridges = [];
    this.phone = new Phone(this);
    this.line = null;
  }
  async listen() {
    this.wss = new WebSocketServer({ host: '127.0.0.1', port: 0 });
    await new Promise((r) => this.wss.on('listening', r));
    this.port = this.wss.address().port;
    this.wss.on('connection', (ws) => new Line(ws, {
      node: (l, n) => this.node(l, n),
      login: (l, who) => this.login(l, who),
      closed: (l) => { if (this.line === l) this.line = null; },
      fault: (e) => this.faults.push(String((e && e.stack) || e)),
    }));
    return this;
  }
  bundle() {                              // what WhatsApp hands out about the bridge
    if (!this.stored.length) throw new Error('the bridge has uploaded no keys');
    return { registration: this.creds.registrationId, identity: this.creds.signedIdentityKey.public, skey: B.xmppSignedPreKey(this.creds.signedPreKey), key: this.stored.shift() };
  }
  async login(line, who) {
    if (who !== PN) throw new Error(`logged in as ${who}`);
    this.logins++;
    line.send({ tag: 'success', attrs: { lid: this.device, t: String(now()) }, content: [] });
    setTimeout(() => {
      const again = [...this.waiting.values()];
      this.line = line;
      again.forEach((n, i) => this.push({ ...n, attrs: { ...n.attrs, offline: String(i + 1) } }));
      line.send({ tag: 'ib', attrs: { from: 's.whatsapp.net' }, content: [{ tag: 'offline', attrs: { count: String(again.length) } }] });
    }, 150);
  }
  push(node) { if (this.line) this.line.send(node); }
  deliver(node) {
    this.waiting.set(node.attrs.id, node);
    this.sentTimes.set(node.attrs.id, (this.sentTimes.get(node.attrs.id) || 0) + 1);
    this.push(node);
  }
  async node(line, n) {
    const answer = (content, type = 'result') => line.send({ tag: 'iq', attrs: { id: n.attrs.id, from: 's.whatsapp.net', type }, content });
    if (n.tag === 'iq') {
      const { xmlns, type } = n.attrs;
      if (xmlns === 'encrypt' && type === 'get' && child(n, 'count')) return answer([{ tag: 'count', attrs: { value: String(this.stored.length) } }]);
      if (xmlns === 'encrypt' && type === 'set') {
        this.stored.push(...child(n, 'list').content);
        return answer([]);
      }
      if (xmlns === 'encrypt' && type === 'get') {
        const who = child(n, 'key').content.map((u) => u.attrs.jid);
        if (who.some((jid) => jid.startsWith(PN))) {
          this.refusals++;
          return answer([{ tag: 'error', attrs: { code: '400', text: 'bad-request' } }], 'error');
        }
        return answer([{ tag: 'list', attrs: {}, content: who.map((jid) => ({ tag: 'user', attrs: { jid }, content: this.phone.keys() })) }]);
      }
      if (xmlns === 'usync') {
        const users = child(child(n, 'usync'), 'list').content.map((u) => u.attrs.jid);
        const devices = [{ tag: 'device', attrs: { id: '0' } }, { tag: 'device', attrs: { id: '7', 'key-index': '1' } }];
        return answer([{ tag: 'usync', attrs: {}, content: [{ tag: 'list', attrs: {}, content: users.map((jid) => ({ tag: 'user', attrs: { jid },
          content: [{ tag: 'devices', attrs: {}, content: [{ tag: 'device-list', attrs: {}, content: devices }] }] })) }] }]);
      }
      return answer([]);
    }
    if (n.tag === 'receipt') {
      this.receipts.push({ id: n.attrs.id, type: n.attrs.type || 'read', keys: !!child(n, 'keys'), count: child(n, 'retry') && child(n, 'retry').attrs.count });
      if (n.attrs.type === 'retry') await this.phone.askedAgain(n);
      else this.waiting.delete(n.attrs.id);
    } else if (n.tag === 'ack' && n.attrs.class === 'message') {
      this.acks.push(n.attrs.id);
      this.waiting.delete(n.attrs.id);
    } else if (n.tag === 'message') {
      line.send({ tag: 'ack', attrs: { class: 'message', id: n.attrs.id, from: n.attrs.to, t: String(now()) } });
      await this.phone.receive(n);
    }
  }
  async start(env = {}) {
    const b = new Bridge(this, env);
    this.bridges.push(b);
    await b.until((e) => e.type === 'ready', 12000, 'the bridge never got ready');
    for (let i = 0; i < 100 && !(this.line && this.stored.length); i++) await sleep(25);
    return b;
  }
  drop(code) { if (this.line) this.line.close(code); }
  async over() {
    for (const b of this.bridges) b.proc.kill('SIGKILL');
    for (const ws of this.wss.clients) ws.terminate();
    this.wss.close();
    fs.rmSync(this.home, { recursive: true, force: true });
  }
}

class Bridge {
  constructor(world, env) {
    this.events = [];
    this.log = '';
    this.proc = spawn(process.execPath, [path.join(DIR, 'bridge.js'), world.auth], { stdio: ['pipe', 'pipe', 'pipe'],
      env: { ...process.env, AGX_WA_TEST_URL: `ws://127.0.0.1:${world.port}`, AGX_WA_SEEN: path.join(world.home, 'seen.json'), AGX_WA_UNREAD_S: '2', ...env } });
    let rest = '';
    this.proc.stdout.on('data', (d) => {
      const lines = (rest + d).split('\n');
      rest = lines.pop();
      for (const l of lines) if (l.trim()) this.events.push(JSON.parse(l));
    });
    this.proc.stderr.on('data', (d) => { this.log += d; });
    this.exit = new Promise((r) => this.proc.on('exit', (code, signal) => r({ code, signal })));
  }
  say(op) { this.proc.stdin.write(JSON.stringify(op) + '\n'); }
  async until(is, ms, why) {
    const end = Date.now() + ms;
    for (;;) {
      const found = typeof is === 'function' && this.events.find(is);
      if (found) return found;
      if (Date.now() > end) throw new Error(`${why}; its log: ${this.log.slice(-400)}`);
      await sleep(20);
    }
  }
  heard(text) { return this.until((e) => e.type === 'message' && e.text === text, 9000, `"${text}" never reached the gateway`); }
  count(text) { return this.events.filter((e) => e.type === 'message' && e.text === text).length; }
  async leave(how) {
    const t0 = Date.now();
    if (how === 'quit') this.say({ op: 'quit' });
    else if (how === 'end') this.proc.stdin.end();
    else this.proc.kill(how);
    const over = await Promise.race([this.exit, sleep(6000)]);
    if (!over) throw new Error(`did not leave on ${how}`);
    return { ...over, ms: Date.now() - t0 };
  }
}
async function settles(is, ms, why) {
  const end = Date.now() + ms;
  while (!is()) {
    if (Date.now() > end) throw new Error(typeof why === 'function' ? why() : why);
    await sleep(20);
  }
}
const must = (ok, why) => { if (!ok) throw new Error(why); };

// ---------------------------------------------------------------- what has to work
const SCENARIOS = {
  async 'a message is read and acknowledged'(w) {
    const b = await w.start();
    await w.phone.say('hello agx');
    const e = await b.heard('hello agx');
    must(e.self && e.fromMe && e.from === SELF, `it came as ${JSON.stringify(e)}`);
    await settles(() => !w.waiting.size, 3000, 'it was never acknowledged');
  },
  async 'a message in a chat with disappearing messages is read'(w) {
    const b = await w.start();
    await w.phone.say('lock it', { wrap: true });
    await b.heard('lock it');
  },
  // The fault behind "sometimes it does not get it": the first copy cannot be decrypted.
  async 'a message that cannot be decrypted is asked for again and read'(w) {
    const b = await w.start();
    const id = await w.phone.say('lock my laptop', { how: 'spoiled' });
    await b.heard('lock my laptop');
    const ask = w.receipts.find((r) => r.id === id && r.type === 'retry');
    must(ask && ask.keys, `the request carried no keys: ${JSON.stringify(ask)}`);
    await settles(() => !w.waiting.size, 3000, 'it was never acknowledged');
    await sleep(2500);
    must(!b.events.some((e) => e.type === 'unreadable'), 'it was read, and reported as unreadable all the same');
    must(b.count('lock my laptop') === 1, 'it was handed over more than once');
    must(b.proc.exitCode === null, 'the bridge went down');
  },
  async 'messages after a broken one are read too'(w) {
    const b = await w.start();
    await w.phone.say('one', { how: 'spoiled' });
    await w.phone.say('two');
    await w.phone.say('three', { how: 'spoiled' });
    await w.phone.say('four');
    for (const t of ['one', 'two', 'three', 'four']) await b.heard(t);
  },
  async 'a lost session heals by itself'(w) {
    let b = await w.start();
    await w.phone.say('before');
    const e = await b.heard('before');
    b.say({ op: 'send', to: e.from, text: 'yes?' });                 // now both sides have a session, and no longer send keys along
    await settles(() => w.phone.read.length, 5000, 'the answer never came');
    await w.phone.say('still there');
    await b.heard('still there');
    await b.leave('quit');
    for (const f of fs.readdirSync(w.auth)) if (f.startsWith('session-')) fs.rmSync(path.join(w.auth, f));
    b = await w.start();
    await w.phone.say('after');
    await b.heard('after');
  },
  // The phone is off: nobody can send a readable copy. You are told, once, and WhatsApp is not left waiting for ever.
  async 'when no copy comes you are told once and it stops coming back'(w) {
    const b = await w.start();
    w.phone.on = false;
    const id = await w.phone.say('gone', { how: 'spoiled' });
    const e = await b.until((x) => x.type === 'unreadable', 6000, 'nobody was told');
    must(e.self && e.id === id && !('text' in e), `it said ${JSON.stringify(e)}`);
    for (let i = 0; i < 7 && w.waiting.size; i++) {
      const before = w.logins;
      w.drop(515);
      await settles(() => w.logins > before && w.line, 6000, 'it did not connect again');
      await sleep(900);
    }
    must(!w.waiting.size, `WhatsApp still brings it back after ${w.logins} connections`);
    must(b.events.filter((x) => x.type === 'unreadable').length === 1, 'you were told more than once');
  },
  async 'a message delivered twice is handled once and acknowledged'(w) {
    const b = await w.start();
    const id = await w.phone.say('shutdown');
    await b.heard('shutdown');
    await settles(() => !w.waiting.size, 3000, 'it was never acknowledged');
    await w.phone.post(id);                                          // again, readable
    await w.phone.post(id, 'spoiled');                               // and again, not
    await settles(() => !w.waiting.size, 4000, 'the second copy was never acknowledged');
    await sleep(2600);
    must(b.count('shutdown') === 1, 'it ran again');
    must(!b.events.some((e) => e.type === 'unreadable'), 'a message that was handled was reported as unreadable');
  },
  async 'an answer the phone could not read is sent again'(w) {
    const b = await w.start();
    await w.phone.say('hi');
    const e = await b.heard('hi');
    b.say({ op: 'send', to: e.from, text: 'Hello! What can I do?' });
    await settles(() => w.phone.read.length === 1, 5000, 'the answer never came');
    must(w.phone.read[0].text === 'Hello! What can I do?', `it read ${JSON.stringify(w.phone.read[0])}`);
    await w.phone.cannotRead(w.phone.read[0].id);
    await settles(() => w.phone.read.length === 2, 6000, 'it was not sent again');
    must(w.phone.read[1].text === w.phone.read[0].text, 'something else came');
    must(b.count('Hello! What can I do?') === 0, 'the bridge answered itself');
  },
  async 'an answer written while the connection was down still goes out'(w) {
    const b = await w.start();
    await w.phone.say('how are you');
    const e = await b.heard('how are you');
    w.drop();
    await b.until((x) => x.type === 'closed', 4000, 'it did not notice');
    b.say({ op: 'send', to: e.from, text: 'Fine, thanks.' });
    await settles(() => w.phone.read.some((r) => r.text === 'Fine, thanks.'), 9000, 'the answer was lost');
    must(!b.events.some((x) => x.type === 'senderror'), 'and it said it had failed');
    await w.phone.say('good');
    await b.heard('good');
  },
  // WhatsApp acknowledges what the library decrypts, so a message the library keeps to itself is lost for good.
  async 'messages sent while the laptop was away are handed over at once'(w) {
    let b = await w.start();
    await w.phone.say('first');
    await b.heard('first');
    await b.leave('quit');
    for (const t of ['volume 40', 'and lock it', 'thanks']) await w.phone.say(t);
    b = await w.start();
    const t0 = Date.now();
    for (const t of ['volume 40', 'and lock it', 'thanks']) await b.heard(t);
    must(Date.now() - t0 < 2500, `it took ${Date.now() - t0} ms`);
    must(b.count('thanks') === 1, 'one came twice');
  },
  async 'leaving on "quit" loses no key'(w) { await leaves(w, 'quit'); },
  async 'leaving on SIGTERM loses no key'(w) { await leaves(w, 'SIGTERM'); },
  async 'the bridge leaves when the gateway is gone'(w) { await leaves(w, 'end'); },
  async 'a late message is reported, not run'(w) {
    const b = await w.start();
    await w.phone.say('reboot', { age: 1200 });
    const e = await b.until((x) => x.type === 'late', 6000, 'nobody was told');
    must(e.self && e.age >= 1200 && e.text === 'reboot', `it said ${JSON.stringify(e)}`);
    must(b.count('reboot') === 0, 'it was handed over');
  },
};
// Messages and answers right up to the end, then again with the same login: everything is readable at the first try.
async function leaves(w, how) {
  let b = await w.start();
  for (let i = 0; i < 6; i++) {
    await w.phone.say(`m${i}`);
    const e = await b.heard(`m${i}`);
    b.say({ op: 'send', to: e.from, text: `a${i}` });
  }
  const over = await b.leave(how);
  must(over.code === 0, `it ended with ${JSON.stringify(over)}`);
  must(over.ms < 4000, `it took ${over.ms} ms`);
  must(w.phone.read.some((r) => r.text === 'a5'), 'the last answer was not sent');
  must(!fs.readdirSync(w.auth).some((f) => f.endsWith('.tmp')), 'half a file was left behind');
  JSON.parse(fs.readFileSync(path.join(w.auth, 'creds.json'), 'utf8'));
  must((fs.statSync(path.join(w.auth, 'creds.json')).mode & 0o077) === 0, 'others can read the login');
  const asks = w.receipts.filter((r) => r.type === 'retry').length;
  b = await w.start();
  await w.phone.say('good morning');
  await b.heard('good morning');
  must(w.receipts.filter((r) => r.type === 'retry').length === asks, 'the first message after a restart was not readable');
  must(b.count('m5') === 0, 'an old message was handled again');
}

const want = process.argv.slice(3);
if (want[0] === 'serve') {
  const w = await new World().listen();
  const print = (o) => process.stdout.write(JSON.stringify(o) + '\n');
  print({ port: w.port, home: w.home });
  let shown = 0;
  setInterval(() => { while (shown < w.phone.read.length) print({ read: w.phone.read[shown++] }); }, 20);
  for await (const line of createInterface({ input: process.stdin })) {
    const o = JSON.parse(line);
    if (o.drop) w.drop(o.drop);
    else await settles(() => w.phone.met || w.stored.length, 8000, 'no helper came').then(() => w.phone.say(o.say, o));
  }
  await w.over();
  process.exit(0);
}
const names = Object.keys(SCENARIOS).filter((n) => !want.length || want.some((x) => n.includes(x)));
let bad = 0;
async function run(name) {
  const w = await new World().listen();
  const t0 = Date.now();
  let why = '';
  try {
    await SCENARIOS[name](w);
    if (w.faults.length) why = `the server could not follow: ${w.faults[0]}`;
  } catch (e) {
    why = String((e && e.message) || e) + (w.faults.length ? ` | the server: ${w.faults[0]}` : '');
  }
  if (why) bad++;
  process.stdout.write(JSON.stringify({ name, ok: !why, ms: Date.now() - t0, why, ...(why ? { refusals: w.refusals, receipts: w.receipts.slice(-6) } : {}) }) + '\n');
  await w.over();
}
const at = 5;                             // each has a server and a bridge of its own: a few at a time
const todo = [...names];
await Promise.all(Array.from({ length: at }, async () => {
  while (todo.length) await run(todo.shift());
}));
process.exit(bad ? 1 : 0);
