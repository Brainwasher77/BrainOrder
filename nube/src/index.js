// Buzón de BrainOrder Móvil. Guarda texto cifrado y nada más: el catálogo que sube el computador y los cambios que
// manda el celular. La llave viaja en el código QR y nunca llega aquí, así que este servicio no puede leer tu música.
import { fragment, sound } from './fragmento.js';

const ID = /^[0-9a-f]{32}$/, TOKEN = /^[0-9a-f]{64}$/, NAME = /^(catalogo|caratulas(-[0-9a-f])?)$/, VERSION = /^[0-9a-f]{16}$/, OP = /^[0-9a-f]{24}$/;
const B64 = /^[A-Za-z0-9_-]+$/;
const MAX_CHUNK = 1_400_000, MAX_CHUNKS = 12, MAX_OP = 4_000, MAX_OPS = 2_000, MAX_LIST = 200, DAY = 86_400_000, UNUSED = 120 * DAY;

const json = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { 'content-type': 'application/json', 'cache-control': 'no-store', 'x-content-type-options': 'nosniff' } });
const fail = (status, error) => json({ error }, status);
const hash = async (t) => [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(t)))]
  .map((b) => b.toString(16).padStart(2, '0')).join('');

function same(a, b) {  // comparación sin atajos
  let d = a.length ^ b.length;
  for (let i = 0; i < a.length && i < b.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

async function text(req, max) {
  if (+(req.headers.get('content-length') || 0) > max) return null;
  const t = await req.text();
  return t.length <= max && B64.test(t) ? t : null;
}

async function api(req, env, path) {
  const db = env.DB, [box, what, a, b] = path, m = req.method, now = Date.now();
  if (what === 'sonido' && m === 'GET' && ID.test(box || '')) {  // el reproductor no puede mandar la llave de entrada: trae un pase que solo sirve para escuchar
    const q = new URL(req.url).searchParams, t = (q.get('t') || '').slice(0, 200), row = await db.prepare('SELECT token FROM buzones WHERE id = ?').bind(box).first();
    if (!row || !t || !same(q.get('e') || '', await hash('escuchar:' + row.token))) return fail(401, 'entrada');
    return await sound((q.get('a') || '').slice(0, 200), t, /^bytes=\d*-\d*$/.test(req.headers.get('range') || '') ? req.headers.get('range') : '') || fail(404, 'sin fragmento');
  }
  const token = (req.headers.get('authorization') || '').replace(/^Bearer /, '');
  if (!ID.test(box || '') || !TOKEN.test(token)) return fail(401, 'entrada');
  const th = await hash(token), row = await db.prepare('SELECT token, visto FROM buzones WHERE id = ?').bind(box).first();
  if (!row) {
    if (m !== 'PUT' || what) return fail(404, 'sin buzon');
    const n = await db.prepare('SELECT COUNT(*) AS n, SUM(creado > ?) AS hoy FROM buzones').bind(now - DAY).first();
    if (n.n >= +env.MAX_BUZONES || (n.hoy || 0) >= +env.NUEVOS_POR_DIA) return fail(507, 'lleno');
    await db.prepare('INSERT OR IGNORE INTO buzones (id, token, creado, visto) VALUES (?, ?, ?, ?)').bind(box, th, now, now).run();
    return json({ ok: true, nuevo: true });
  }
  if (!same(row.token, th)) return fail(401, 'entrada');
  if (now - row.visto > DAY) await db.prepare('UPDATE buzones SET visto = ? WHERE id = ?').bind(now, box).run();

  if (!what) {
    if (m === 'PUT') return json({ ok: true });
    if (m === 'GET') {  // qué hay: versiones de los paquetes y cuántos cambios esperan
      const [p, c] = await db.batch([
        db.prepare('SELECT nombre, version, trozos FROM paquetes WHERE buzon = ?').bind(box),
        db.prepare('SELECT COUNT(*) AS n, COALESCE(MAX(seq), 0) AS seq FROM cambios WHERE buzon = ?').bind(box)]);
      return json({ paquetes: Object.fromEntries(p.results.map((x) => [x.nombre, [x.version, x.trozos]])), cambios: c.results[0].n, seq: c.results[0].seq });
    }
    if (m === 'DELETE') {
      await db.batch(['cambios', 'trozos', 'paquetes'].map((t) => db.prepare(`DELETE FROM ${t} WHERE buzon = ?`).bind(box))
        .concat(db.prepare('DELETE FROM buzones WHERE id = ?').bind(box)));
      return json({ ok: true });
    }
  }

  if (what === 'paquete' && NAME.test(a || '')) {
    const url = new URL(req.url), v = url.searchParams.get('v') || '', i = +(url.searchParams.get('i') ?? NaN), n = +(url.searchParams.get('n') ?? NaN);
    if (!VERSION.test(v)) return fail(400, 'version');
    if (m === 'PUT' && Number.isInteger(i) && i >= 0 && i < MAX_CHUNKS) {
      const t = await text(req, MAX_CHUNK);
      if (!t) return fail(413, 'tamano');
      if (i === 0) await db.prepare('DELETE FROM trozos WHERE buzon = ?1 AND nombre = ?2 AND version NOT IN (SELECT version FROM paquetes WHERE buzon = ?1 AND nombre = ?2)').bind(box, a).run();  // subidas que quedaron a medias
      await db.prepare('INSERT OR REPLACE INTO trozos (buzon, nombre, version, i, datos) VALUES (?, ?, ?, ?, ?)').bind(box, a, v, i, t).run();
      return json({ ok: true });
    }
    if (m === 'POST' && Number.isInteger(n) && n > 0 && n <= MAX_CHUNKS) {  // ya subió todo: esta versión reemplaza a la anterior
      const c = await db.prepare('SELECT COUNT(*) AS n FROM trozos WHERE buzon = ? AND nombre = ? AND version = ? AND i < ?').bind(box, a, v, n).first();
      if (c.n !== n) return fail(409, 'incompleto');
      await db.batch([
        db.prepare('INSERT OR REPLACE INTO paquetes (buzon, nombre, version, trozos) VALUES (?, ?, ?, ?)').bind(box, a, v, n),
        db.prepare('DELETE FROM trozos WHERE buzon = ? AND nombre = ? AND version <> ?').bind(box, a, v),
        db.prepare('UPDATE buzones SET visto = ? WHERE id = ?').bind(now, box)]);
      return json({ ok: true });
    }
    if (m === 'GET' && Number.isInteger(i)) {
      const r = await db.prepare('SELECT datos FROM trozos WHERE buzon = ? AND nombre = ? AND version = ? AND i = ?').bind(box, a, v, i).first();
      return r ? new Response(r.datos, { headers: { 'content-type': 'text/plain', 'cache-control': 'no-store', 'x-content-type-options': 'nosniff' } }) : fail(404, 'version');
    }
  }

  if (what === 'escuchar' && m === 'GET') {  // no se guarda qué buscas
    const q = new URL(req.url).searchParams, t = (q.get('t') || '').slice(0, 200), c = t && await fragment((q.get('a') || '').slice(0, 200), t);
    return c ? json(c) : fail(404, 'sin fragmento');
  }

  if (what === 'cambios') {
    if (m === 'GET' && !a) {
      const from = +(new URL(req.url).searchParams.get('desde') || 0) || 0;
      const r = await db.prepare('SELECT id, seq, tomado, datos FROM cambios WHERE buzon = ? AND seq > ? ORDER BY seq LIMIT ?').bind(box, from, MAX_LIST).all();
      return json({ cambios: r.results, mas: r.results.length === MAX_LIST });
    }
    if (m === 'PUT' && OP.test(a || '') && !b) {  // repetir el mismo no lo duplica (por si se cortó la respuesta)
      const t = await text(req, MAX_OP);
      if (!t) return fail(413, 'tamano');
      const c = await db.prepare('SELECT COUNT(*) AS n FROM cambios WHERE buzon = ?').bind(box).first();
      if (c.n >= MAX_OPS) return fail(507, 'lleno');
      await db.prepare('INSERT OR IGNORE INTO cambios (buzon, id, seq, datos) SELECT ?1, ?2, COALESCE(MAX(seq), 0) + 1, ?3 FROM cambios WHERE buzon = ?1').bind(box, a, t).run();
      return json({ ok: true });
    }
    if (m === 'DELETE' && OP.test(a || '')) {  // deshacer desde el celular: solo si el computador no lo tomó todavía
      const r = await db.prepare('DELETE FROM cambios WHERE buzon = ? AND id = ? AND tomado = 0').bind(box, a).run();
      if (r.meta.changes) return json({ ok: true });
      const x = await db.prepare('SELECT 1 FROM cambios WHERE buzon = ? AND id = ?').bind(box, a).first();
      return x ? fail(409, 'tomado') : fail(404, 'no esta');
    }
    if (m === 'POST' && (a === 'tomar' || a === 'listo' || a === 'soltar')) {
      const ids = await req.json().catch(() => null);
      if (!Array.isArray(ids) || ids.length > MAX_LIST || !ids.every((x) => typeof x === 'string' && OP.test(x))) return fail(400, 'ids');
      const list = JSON.stringify(ids), cond = 'buzon = ?1 AND id IN (SELECT value FROM json_each(?2))';
      if (a === 'listo') { await db.prepare(`DELETE FROM cambios WHERE ${cond}`).bind(box, list).run(); return json({ ok: true }); }
      await db.prepare(`UPDATE cambios SET tomado = ${a === 'tomar' ? 1 : 0} WHERE ${cond}`).bind(box, list).run();
      const r = await db.prepare(`SELECT id FROM cambios WHERE ${cond} AND tomado = 1`).bind(box, list).all();
      return json({ tomados: r.results.map((x) => x.id) });
    }
  }
  return fail(404, 'ruta');
}

/** Una vez al día: fuera los buzones sin uso en 120 días (el computador lo crea de nuevo si vuelve). */
async function clean(db, now) {
  const old = JSON.stringify((await db.prepare('SELECT id FROM buzones WHERE visto < ? LIMIT 50').bind(now - UNUSED).all()).results.map((x) => x.id));
  await db.batch(['cambios', 'trozos', 'paquetes'].map((t) => db.prepare(`DELETE FROM ${t} WHERE buzon IN (SELECT value FROM json_each(?))`).bind(old))
    .concat(db.prepare('DELETE FROM buzones WHERE id IN (SELECT value FROM json_each(?))').bind(old)));
}

export default {
  async scheduled(ev, env) { await clean(env.DB, Date.now()); },
  async fetch(req, env) {
    const path = new URL(req.url).pathname.split('/').filter(Boolean);
    if (path[0] !== 'api') return env.ASSETS.fetch(req);
    try {
      return await api(req, env, path.slice(1));
    } catch (e) {
      console.error(e);
      return fail(503, 'error');
    }
  },
};
