// Preescucha: 30 segundos de Deezer o, si no la tiene, de Apple Music. Solo se busca cuando tocas ▶.
const STOP = new Set('ft feat featuring x y and the el la los las de remix mix edit original version official oficial audio video extended radio remastered'.split(' '));
const norm = (s) => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
const words = (s) => { const w = norm(s).split(' ').filter(Boolean), k = w.filter((x) => !STOP.has(x)); return new Set(k.length ? k : w); };
const share = (a, b) => { let n = 0; for (const x of a) if (b.has(x)) n++; return a.size ? n / a.size : 0; };
const VER = /\b(remix|rmx|edit|bootleg|mashup|dub|live|en vivo|acoustic|instrumental|acapella|extended|radio|original)\b/gi;
const vers = (s) => new Set((norm(s).match(VER) || []).filter((x) => x !== 'original'));

/** El resultado que de verdad es esa canción, o null: mejor no sonar nada que sonar otra. */
export function best(list, artist, title) {
  const t = words(title), a = words(artist), v = vers(title);
  let top = null, pts = 0;
  for (const c of list) {
    if (!c.url) continue;
    const ct = words(c.title), ca = words(c.artist), all = new Set([...ct, ...ca]);
    const st = share(t, all), sa = a.size ? share(ca, new Set([...a, ...t])) : 1, back = share(ct, new Set([...t, ...a]));
    if (st < 0.6 || sa < 0.34 || back < 0.5) continue;
    const cv = vers(c.title), same = [...v].every((x) => cv.has(x)) && [...cv].every((x) => v.has(x));
    const p = st * 2 + sa + back + (same ? 1 : 0);
    if (p > pts) { pts = p; top = c; }
  }
  return top;
}

const plain = (s) => String(s || '').replace(/[[(][^\])]*[\])]/g, ' ').replace(/\s-\s.*$/, ' ').replace(/\b(ft|feat|featuring)\b.*$/i, ' ').replace(/\s+/g, ' ').trim();
const get = async (url, ms) => {
  const r = await fetch(url, { headers: { 'accept-language': 'es' }, signal: AbortSignal.timeout(ms) }), j = r.ok ? await r.json() : null;
  if (!j || j.error) throw new Error('ocupado');  // Deezer avisa con un 200 cuando recibe demasiadas preguntas
  return j;
};
const deezer = async (q) => ((await get('https://api.deezer.com/search?limit=15&q=' + encodeURIComponent(q), 3500)).data || []).map((x) => ({ title: x.title, artist: x.artist?.name, url: x.preview, from: 'Deezer' }));
const apple = async (q) => ((await get('https://itunes.apple.com/search?entity=song&limit=10&country=CO&term=' + encodeURIComponent(q), 3500)).results || []).map((x) => ({ title: x.trackName, artist: x.artistName, url: x.previewUrl, from: 'Apple Music' }));
const SAFE = /^https:\/\/([a-z0-9-]+\.)*(dzcdn\.net|itunes\.apple\.com|mzstatic\.com)\//;

async function look(artist, title) {
  const first = String(artist || '').split(/,|&| x /i)[0].trim(), qs = [...new Set([`${first} ${title}`, `${first} ${plain(title)}`].map((q) => q.replace(/\s+/g, ' ').trim()))];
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
