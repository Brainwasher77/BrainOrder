// Preescucha: 30 segundos de Deezer o, si no la tiene, de Apple Music. Solo se busca cuando tocas ▶.
import { asks, best, appleUrl, appleList } from '../web/elegir.js';

const get = async (url, ms) => {
  const r = await fetch(url, { headers: { 'accept-language': 'es' }, signal: AbortSignal.timeout(ms) }), j = r.ok ? await r.json() : null;
  if (!j || j.error) throw new Error('ocupado');  // Deezer avisa con un 200 cuando recibe demasiadas preguntas
  return j;
};
const deezer = async (q) => ((await get('https://api.deezer.com/search?limit=15&q=' + encodeURIComponent(q), 3500)).data || []).map((x) => ({ title: x.title, artist: x.artist?.name, url: x.preview, from: 'Deezer' }));
const apple = async (q) => appleList(await get(appleUrl(q), 3500));
const SAFE = /^https:\/\/([a-z0-9-]+\.)*(dzcdn\.net|itunes\.apple\.com|mzstatic\.com)\//;

async function look(artist, title) {
  const qs = asks(artist, title);
  let busy = false;
  for (const find of [deezer, apple]) {
    const lists = await Promise.all(qs.map((q) => find(q).catch(() => { busy = true; return []; })));  // las dos búsquedas a la vez
    for (const l of lists) { const c = best(l, artist, title); if (c && SAFE.test(c.url)) return c; }
  }
  if (busy) throw new Error('ocupado');  // no es que no exista: no contestaron
  return null;
}

// El iPhone pide la misma canción varias veces (por partes): se recuerda unos minutos en memoria, sin guardar nada.
const seen = new Map(), KEEP = 10 * 60_000, MAX = 300;
export async function fragment(artist, title, fresh) {
  const k = artist + '\n' + title, old = seen.get(k);
  if (old && !fresh && Date.now() - old.at < KEEP) return old.p;
  const p = look(artist, title); seen.set(k, { at: Date.now(), p });
  if (seen.size > MAX) seen.delete(seen.keys().next().value);
  p.catch(() => { if (seen.get(k)?.p === p) seen.delete(k); });
  return p;
}

/** El audio pasa por aquí: un solo sitio, sin enlaces que vencen y con las partes que pide el iPhone. */
export async function sound(artist, title, range) {
  for (const fresh of [false, true]) {
    const c = await fragment(artist, title, fresh); if (!c) return null;
    const r = await fetch(c.url, { headers: range ? { range } : {}, signal: AbortSignal.timeout(15000) });
    if (!r.ok) { await r.body?.cancel(); continue; }  // el enlace venció: se busca otra vez
    const h = new Headers({ 'content-type': /\.mp3(\?|$)/.test(c.url) ? 'audio/mpeg' : 'audio/mp4', 'accept-ranges': 'bytes', 'cache-control': 'private, max-age=3600', 'x-content-type-options': 'nosniff' });
    for (const n of ['content-length', 'content-range']) if (r.headers.get(n)) h.set(n, r.headers.get(n));
    return new Response(r.body, { status: r.status, headers: h });
  }
  throw new Error('ocupado');
}
