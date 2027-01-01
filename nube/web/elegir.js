// Escoge, entre lo que devuelve Deezer o Apple Music, la que de verdad es esa canción. Lo usan la nube y el celular.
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

export const plain = (s) => String(s || '').replace(/[[(][^\])]*[\])]/g, ' ').replace(/\s-\s.*$/, ' ').replace(/\b(ft|feat|featuring)\b.*$/i, ' ').replace(/\s+/g, ' ').trim();
const first = (artist) => String(artist || '').split(/,|&| x /i)[0].trim();
export const asks = (artist, title) => [...new Set([`${first(artist)} ${title}`, `${first(artist)} ${plain(title)}`].map((q) => q.replace(/\s+/g, ' ').trim()))];
export const appleUrl = (q) => 'https://itunes.apple.com/search?entity=song&limit=10&country=CO&term=' + encodeURIComponent(q);
export const appleList = (j) => (j.results || []).map((x) => ({ title: x.trackName, artist: x.artistName, url: x.previewUrl, from: 'Apple Music' }));
