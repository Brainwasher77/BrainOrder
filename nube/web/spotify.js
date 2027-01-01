// Spotify directo desde el celular (opcional): mover y quitar se ven allá al instante. El computador hace después el
// resto (archivos y programas de DJ) y relee la playlist, así nada queda repetido. El permiso solo vive en este celular.
import { b64, guarda } from './nube.js';

const SCOPE = 'playlist-modify-public playlist-modify-private', API = 'https://api.spotify.com/v1';
const TRACK = /^[A-Za-z0-9]{22}$/;
const back = () => location.origin + '/';
const rnd = () => b64(crypto.getRandomValues(new Uint8Array(48)));
let tok = null;

export const load = async () => { tok = (await guarda.get('sp')) || null; };
export const on = (client) => !!tok && tok.client === client;
export const off = async () => { tok = null; await guarda.set('sp', null); };

/** Manda a Spotify a pedir permiso; vuelve a esta misma app. */
export async function connect(client) {
  const verifier = rnd(), state = rnd();
  const challenge = b64(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))));
  await guarda.set('spask', { verifier, state, client });
  location.href = 'https://accounts.spotify.com/authorize?' + new URLSearchParams({ client_id: client, response_type: 'code', redirect_uri: back(), code_challenge_method: 'S256', code_challenge: challenge, scope: SCOPE, state });
}

async function token(client, body) {
  const r = await fetch('https://accounts.spotify.com/api/token', { method: 'POST', body: new URLSearchParams({ client_id: client, ...body }), signal: AbortSignal.timeout(20000) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error('spotify'), { code: r.status, why: d.error });
  tok = { client, access: d.access_token, until: Date.now() + (d.expires_in - 60) * 1000, refresh: d.refresh_token || body.refresh_token };
  await guarda.set('sp', tok);
}

/** Al volver de Spotify. -> null (no venía de allá) | 'ok' | 'no' | 'otra' (se abrió en otro navegador) */
export async function returned() {
  const q = new URLSearchParams(location.search); if (!q.has('state')) return null;
  const ask = await guarda.get('spask'); history.replaceState(null, '', '/' + location.hash);
  if (!ask || ask.state !== q.get('state')) return 'otra';
  await guarda.set('spask', null);
  if (!q.get('code')) return 'no';
  try { await token(ask.client, { grant_type: 'authorization_code', code: q.get('code'), redirect_uri: back(), code_verifier: ask.verifier }); return 'ok'; } catch (e) { console.error(e); return 'no'; }
}

async function call(method, path, body) {
  if (Date.now() > tok.until) try { await token(tok.client, { grant_type: 'refresh_token', refresh_token: tok.refresh }); } catch (e) { if (e.why === 'invalid_grant') await off(); throw e; }
  const r = await fetch(API + path, { method, body: JSON.stringify(body), headers: { authorization: 'Bearer ' + tok.access, 'content-type': 'application/json' }, signal: AbortSignal.timeout(20000) });
  if (!r.ok) throw Object.assign(new Error('spotify ' + r.status), { code: r.status });
}

/** Qué le toca a Spotify de un cambio: {add: playlist, del: playlist, at: puesto donde estaba} o null. Con canciones repetidas
 *  o que no son de Spotify, mejor lo hace el computador. v: la vista ANTES del cambio. */
export function part(v, o) {
  if ((o.k !== 'mv' && o.k !== 'rm') || !TRACK.test(o.t)) return null;
  const A = v.pl.get(o.from), B = o.k === 'mv' ? v.pl.get(o.to) : null, pos = A ? A.t.flatMap((x, i) => (v.songs[x][0] === o.t ? [i] : [])) : [];
  if (pos.length !== 1) return null;
  const p = { del: A.s ? A.i : '', add: B && B.s && !B.t.some((x) => v.songs[x][0] === o.t) ? B.i : '', at: pos[0] };
  return p.del || p.add ? p : null;
}
export async function apply(t, p) {  // primero entra y después sale: si se corta a la mitad, no se pierde
  const uri = 'spotify:track:' + t;
  if (p.add && !p.added) { await call('POST', `/playlists/${p.add}/items`, { uris: [uri] }); p.added = 1; }
  if (p.del && !p.gone) { await call('DELETE', `/playlists/${p.del}/items`, { items: [{ uri }] }); p.gone = 1; }
}
export async function revert(t, p) {
  const uri = 'spotify:track:' + t;
  if (p.gone) { await call('POST', `/playlists/${p.del}/items`, { uris: [uri], position: p.at }).catch((e) => { if (e.code !== 400) throw e; return call('POST', `/playlists/${p.del}/items`, { uris: [uri] }); }); p.gone = 0; }
  if (p.added) { await call('DELETE', `/playlists/${p.add}/items`, { items: [{ uri }] }); p.added = 0; }
}
