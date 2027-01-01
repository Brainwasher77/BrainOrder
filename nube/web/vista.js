// Lo que ves = el catálogo que mandó el computador + tus cambios que todavía no se han hecho. Son funciones puras: el
// catálogo nunca se toca, así que deshacer es quitar el cambio y volver a calcular.
// canción: [id, título, artista, bpm, key, energía, género, tienes el archivo]
export const S = { id: 0, t: 1, a: 2, b: 3, k: 4, e: 5, g: 6, has: 7 };

export function vista(cat, ops) {
  let dups = cat.dups || [];
  const songs = cat.songs.slice(), pls = new Map(cat.pls.map((p) => [p.i, { ...p }]));
  let queue = cat.queue.map((q) => { songs.push([q.i, q.t, q.a, q.b, q.k, q.e, q.g, 1]); return { ...q, x: songs.length - 1 }; });
  const at = (p, id, n = 0) => { let last = -1; for (let i = 0; i < p.t.length; i++) if (songs[p.t[i]][0] === id) { last = i; if (!n--) break; } return last; };
  for (const o of ops) {
    if (o.del) continue;
    const A = pls.get(o.from), B = pls.get(o.to);
    if (o.k === 'dup') { dups = dups.filter((d) => d.i !== o.t); continue; }
    if (o.k === 'grp') { if (A) A.g = o.to || ''; continue; }
    if (o.k === 'cls') {
      const q = queue.find((x) => x.i === o.t);
      if (!q || !B) continue;
      queue = queue.filter((x) => x !== q);
      B.t = B.t.concat(q.x);
    } else if (A) {
      const i = at(A, o.t, o.n);
      if (i < 0) continue;
      const x = A.t[i], rest = A.t.slice(0, i).concat(A.t.slice(i + 1));
      if (o.k === 'ord') {
        const j = o.after ? rest.findIndex((y) => songs[y][0] === o.after) : -1;
        if (o.after && j < 0) continue;
        rest.splice(j + 1, 0, x);
        A.t = rest;
        continue;
      }
      A.t = rest;
      if (!songs[x][7]) A.m = Math.max(0, A.m - 1);
      if (o.k === 'mv' && B && at(B, o.t) < 0) { B.t = B.t.concat(x); if (!songs[x][7]) B.m++; }
    }
  }
  return { songs, queue, dups, news: cat.news || [], pls: cat.pls.map((p) => pls.get(p.i)), pl: pls };
}

/** Cuántas veces sale antes esa misma canción en la playlist (para las repetidas). */
export const nth = (v, p, i) => p.t.slice(0, i).filter((y) => v.songs[y][0] === v.songs[p.t[i]][0]).length;

/** Detrás de cuál queda una canción si pasa al puesto `to` (0 = de primera). Solo cuentan las que tienes. */
export function afterOf(v, p, i, to) {
  const rest = p.t.slice(0, i).concat(p.t.slice(i + 1));
  for (let j = Math.min(to, rest.length) - 1; j >= 0; j--) if (v.songs[rest[j]][7]) return v.songs[rest[j]][0];
  return '';
}

/** Agrega un cambio a la lista, sin dejar pasos que se anulan entre sí. -> lista nueva */
export function add(ops, o) {
  const wait = (x) => x.k === 'cls' && !x.del && x.t === o.t && x.to === o.from;
  const c = ops.find(wait);
  if (c && (o.k === 'mv' || o.k === 'rm')) {  // todavía no había entrado allá: cambia a dónde va (o vuelve a quedar sin playlist)
    const left = drop(ops, c.id);
    return o.k === 'mv' ? left.concat({ ...o, k: 'cls', from: undefined, n: undefined }) : left;
  }
  if (o.k === 'grp') for (const x of ops.filter((y) => y.k === 'grp' && y.from === o.from && y.s === 'local')) ops = drop(ops, x.id);
  const last = ops[ops.length - 1];
  if (o.k === 'ord' && last && last.k === 'ord' && last.s === 'local' && last.t === o.t && last.from === o.from && last.n === o.n)
    return ops.slice(0, -1).concat({ ...last, after: o.after });
  return ops.concat(o);
}

/** Deshacer: lo que no ha salido del celular se borra; lo que ya está en la nube se marca para retirarlo de allá. Si
 *  otro cambio dependía de este (la moviste dos veces), también se deshace. */
export function drop(ops, id) {
  const gone = new Set([id]);
  let o = ops.find((x) => x.id === id);
  for (const x of ops) if (o && !gone.has(x.id) && !x.del && x.t === o.t && o.to && x.from === o.to && ops.indexOf(x) > ops.indexOf(o)) { gone.add(x.id); o = x; }
  return ops.flatMap((x) => (!gone.has(x.id) ? [x] : x.s === 'local' ? [] : [{ ...x, del: true }]));
}

/** Separa los cambios que el computador ya resolvió. res: {id: [1 hecho | 0 no se pudo, por qué]} */
export function settle(ops, res) {
  const left = [], done = [];
  for (const o of ops) (res && res[o.id] ? done : left).push(res && res[o.id] ? { ...o, r: res[o.id][0], w: res[o.id][1] } : o);
  return { left, done };
}

export const norm = (s) => String(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
