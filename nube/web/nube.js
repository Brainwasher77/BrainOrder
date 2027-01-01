// Cifrado y nube. La llave viene en el código QR, después del «#»: el navegador nunca la manda a ningún servidor.
import { chacha20poly1305 } from './chacha.js';

const enc = new TextEncoder(), dec = new TextDecoder();
const hex = (b) => [...b].map((x) => x.toString(16).padStart(2, '0')).join('');
export const randomHex = (n) => hex(crypto.getRandomValues(new Uint8Array(n)));

export function b64(u) { let s = ''; for (let i = 0; i < u.length; i += 32768) s += String.fromCharCode(...u.subarray(i, i + 32768)); return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''); }
export function unb64(t) { const s = atob(t.replace(/-/g, '+').replace(/_/g, '/')), u = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i); return u; }

/** La llave de un link o código pegado, o null. */
export function keyFrom(text) { const m = /(?:#k=|^\s*)([A-Za-z0-9_-]{43})\s*$/.exec(String(text || '')); return m ? m[1] : null; }

export async function keys(key) {
  const k = await crypto.subtle.importKey('raw', unb64(key), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const h = async (w) => new Uint8Array(await crypto.subtle.sign('HMAC', k, enc.encode('brainorder-movil-1:' + w)));
  const sha = async (t) => hex(new Uint8Array(await crypto.subtle.digest('SHA-256', enc.encode(t)))), token = hex(await h('entrada'));
  return { box: hex(await h('buzon')).slice(0, 32), token, enc: await h('cifrado'), ear: await sha('escuchar:' + await sha(token)) };  // ear: pase que solo sirve para escuchar
}

export function seal(key, data, name) {
  const nonce = crypto.getRandomValues(new Uint8Array(12)), ct = chacha20poly1305(key, nonce, enc.encode(name)).encrypt(enc.encode(data));
  const out = new Uint8Array(12 + ct.length); out.set(nonce); out.set(ct, 12); return b64(out);
}
export function unseal(key, text, name) { const u = unb64(text); return chacha20poly1305(key, u.subarray(0, 12), enc.encode(name)).decrypt(u.subarray(12)); }
const inflate = async (u) => dec.decode(await new Response(new Blob([u]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());

export class Nube {
  constructor(k) { this.k = k; }
  async call(method, path = '', body) {
    let r;
    try {
      r = await fetch(`/api/${this.k.box}${path}`, { method, body, headers: { authorization: 'Bearer ' + this.k.token }, cache: 'no-store', signal: AbortSignal.timeout(60000) });
    } catch (e) { throw Object.assign(new Error('sin conexión'), { code: 0 }); }
    if (!r.ok) throw Object.assign(new Error('nube ' + r.status), { code: r.status });
    return r;
  }
  async status() { return (await this.call('GET')).json(); }
  async get(name, [v, n]) {
    const parts = [];
    for (let i = 0; i < n; i++) parts.push(await (await this.call('GET', `/paquete/${name}?v=${v}&i=${i}`)).text());
    return JSON.parse(await inflate(unseal(this.k.enc, parts.join(''), `${name}:${v}`)));
  }
  async send(o) {
    const { k, t, to, from, n, after, name, sp } = o;
    await this.call('PUT', '/cambios/' + o.id, seal(this.k.enc, JSON.stringify({ k, t, to, from, n, after, sp: sp && sp.did ? 1 : undefined, name: String(name || '').slice(0, 200) }), 'cambio:' + o.id));
  }
  sound(a, t) { return `/api/${this.k.box}/sonido?e=${this.k.ear}&a=${encodeURIComponent(a || '')}&t=${encodeURIComponent(t)}`; }
  async withdraw(id) { await this.call('DELETE', '/cambios/' + id); }
}

// ---------- lo guardado en el celular ----------
const open = () => new Promise((ok, no) => { const r = indexedDB.open('brainorder', 1); r.onupgradeneeded = () => r.result.createObjectStore('kv'); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
let dbp;
const run = async (mode, fn) => { const db = await (dbp ||= open()); return new Promise((ok, no) => { const t = db.transaction('kv', mode), q = fn(t.objectStore('kv')); t.oncomplete = () => ok(q.result); t.onerror = t.onabort = () => no(t.error); }); };
export const guarda = { get: (k) => run('readonly', (s) => s.get(k)), set: (k, v) => run('readwrite', (s) => s.put(v, k)), clear: () => run('readwrite', (s) => s.clear()) };
