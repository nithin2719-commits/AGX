// The saved WhatsApp login: one file per key, the same files Baileys' useMultiFileAuthState makes, so an existing link keeps
// working. Two things differ, and both keep a link healthy:
//   - a file is replaced in one step, so a kill or a power cut cannot leave half a key behind (half a creds.json is a lost link);
//   - settled() tells when everything is written, so the bridge can wait for it before it exits. A key that was used but not
//     saved is what makes later messages unreadable.
import { BufferJSON, initAuthCreds, proto } from '@whiskeysockets/baileys';
import fs from 'fs/promises';
import path from 'path';

const CREDS = 'creds.json';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function savedLogin(folder) {
  await fs.mkdir(folder, { recursive: true, mode: 0o700 });
  for (const f of await fs.readdir(folder)) {
    if (f.endsWith('.tmp')) await fs.rm(path.join(folder, f), { force: true });     // a write that was cut off
  }
  const at = (name) => path.join(folder, name.replace(/\//g, '__').replace(/:/g, '-'));
  const writing = new Map();                            // file -> its last write, so writes to one file stay in order
  let count = 0;

  function write(name, value) {
    const file = at(name);
    const text = value ? JSON.stringify(value, BufferJSON.replacer) : null;          // as it is now, not when its turn comes
    const job = (writing.get(file) || Promise.resolve()).catch(() => {}).then(async () => {
      if (text === null) return fs.rm(file, { force: true });
      const tmp = `${file}.${++count}.tmp`;
      const fh = await fs.open(tmp, 'w', 0o600);
      try {
        await fh.writeFile(text);
        if (name === CREDS) await fh.sync();
      } finally {
        await fh.close();
      }
      await fs.rename(tmp, file);
    });
    writing.set(file, job);
    const done = () => {
      if (writing.get(file) === job) writing.delete(file);
    };
    job.then(done, done);
    return job;
  }

  async function read(name) {
    const file = at(name);
    await (writing.get(file) || Promise.resolve()).catch(() => {});
    try {
      return JSON.parse(await fs.readFile(file, 'utf8'), BufferJSON.reviver);
    } catch {
      return null;
    }
  }

  const creds = (await read(CREDS)) || initAuthCreds();
  return {
    state: {
      creds,
      keys: {
        get: async (type, ids) => {
          const out = {};
          await Promise.all(ids.map(async (id) => {
            const value = await read(`${type}-${id}.json`);
            out[id] = type === 'app-state-sync-key' && value ? proto.Message.AppStateSyncKeyData.fromObject(value) : value;
          }));
          return out;
        },
        set: async (data) => {
          const jobs = [];
          for (const type in data) for (const id in data[type]) jobs.push(write(`${type}-${id}.json`, data[type][id]));
          await Promise.all(jobs);
        },
      },
    },
    saveCreds: () => write(CREDS, creds),
    // Everything written, and nothing new for a moment (a message being read saves its key at the end).
    settled: async (quiet = 150, atMost = 3000) => {
      const end = Date.now() + atMost;
      for (let still = 0; still < quiet && Date.now() < end; still = writing.size ? 0 : still + 25) await sleep(25);
    },
  };
}
