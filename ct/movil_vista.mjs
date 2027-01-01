// La lógica del celular: lo que se ve = catálogo + cambios pendientes, y deshacer siempre vuelve a lo de antes.
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
const mod = async (f) => import('data:text/javascript,' + encodeURIComponent(readFileSync(new URL('../nube/web/' + f, import.meta.url), 'utf8')));
const { vista, add, drop, settle, nth, afterOf } = await mod('vista.js');
const cat = { v: 1, songs: ['a', 'b', 'c', 'd'].map((i) => [i, i.toUpperCase(), '', 0, '', 0, '', i === 'd' ? 0 : 1]), res: {},
  pls: [{ i: 'P', n: 'P', t: [0, 1, 2, 3, 0], m: 1, e: 1 }, { i: 'Q', n: 'Q', t: [1], m: 0, e: 1 }], queue: [{ i: 'x', t: 'X', a: '', s: [] }] };
const copy = JSON.stringify(cat), ver = (ops) => { const v = vista(cat, ops); return v.pls.map((p) => p.t.map((i) => v.songs[i][0]).join('')).join('|') + '|' + v.queue.length; };
let n = 0; const op = (k, t, from, to, x = {}) => ({ id: 'i' + ++n, s: 'local', k, t, from, to, ...x });
assert.equal(ver([]), 'abcda|b|1');
assert.equal(ver([op('cls', 'x', undefined, 'Q')]), 'abcda|bx|0');
assert.equal(ver([op('mv', 'c', 'P', 'Q')]), 'abda|bc|1');
assert.equal(ver([op('mv', 'b', 'P', 'Q')]), 'acda|b|1');  // ya la tenía
assert.equal(ver([op('rm', 'a', 'P', undefined, { n: 1 })]), 'abcd|b|1');  // de las repetidas, la que tocaste
assert.equal(ver([op('ord', 'c', 'P', undefined, { after: '' })]), 'cabda|b|1');
assert.equal(ver([op('ord', 'a', 'P', undefined, { after: 'c', n: 0 })]), 'bcada|b|1');
assert.equal(vista(cat, [op('mv', 'd', 'P', 'Q')]).pl.get('Q').m, 1);
assert.equal(ver([op('mv', 'zz', 'P', 'Q'), op('mv', 'a', 'no', 'Q'), op('cls', 'x', undefined, 'no')]), 'abcda|b|1');  // lo que ya no existe no rompe nada
// una sin playlist que todavía no llegó al computador: cambia de destino, no se encadena
let ops = add([], op('cls', 'x', undefined, 'Q')); ops = add(ops, op('mv', 'x', 'Q', 'P'));
assert.equal(ops.length, 1); assert.equal(ops[0].k + ops[0].to, 'clsP'); assert.equal(ver(ops), 'abcdax|b|0');
assert.equal(ver(add(ops, op('rm', 'x', 'P'))), 'abcda|b|1');
// si ya estaba en la nube, se retira de allá
ops = add([{ ...op('cls', 'x', undefined, 'Q'), s: 'nube' }], op('mv', 'x', 'Q', 'P'));
assert.deepEqual(ops.map((o) => [!!o.del, o.to]), [[true, 'Q'], [false, 'P']]); assert.equal(ver(ops), 'abcdax|b|0');
// varios «subir» seguidos son un solo cambio
ops = [1, 2, 3].reduce((l, i) => add(l, op('ord', 'c', 'P', undefined, { n: 0, after: ['', 'b', 'a', ''][i] })), []);
assert.equal(ops.length, 1); assert.equal(ver(ops), 'cabda|b|1');
// deshacer la primera mudanza también deshace la que dependía de ella
const m1 = op('mv', 'c', 'P', 'Q'), m2 = op('mv', 'c', 'Q', 'R'), other = op('rm', 'd', 'P');
assert.deepEqual(drop([m1, m2, other], m1.id).map((o) => o.id), [other.id]);
assert.equal(ver(drop([m1], m1.id)), 'abcda|b|1');
const v = vista(cat, []), P = v.pl.get('P');
assert.equal(nth(v, P, 4), 1); assert.equal(afterOf(v, P, 2, 0), ''); assert.equal(afterOf(v, P, 2, 1), 'a'); assert.equal(afterOf(v, P, 0, 3), 'c');  // «d» falta por descargar: no cuenta
// grupos y repetidas
const g = { ...cat, dups: [{ i: 'd1', t: 'X', f: [] }, { i: 'd2', t: 'Y', f: [] }] };
ops = add(add([], op('grp', 'P', 'P', 'Uno')), op('grp', 'P', 'P', 'Dos'));
assert.equal(ops.length, 1); assert.equal(vista(g, ops).pl.get('P').g, 'Dos'); assert.equal(cat.pls[0].g, undefined);
assert.equal(vista(g, [op('dup', 'd1', undefined, 'f')]).dups.map((d) => d.i).join(), 'd2'); assert.deepEqual(vista(cat, []).dups, []);
const s = settle([m1, other], { [m1.id]: [0, 'porque no'] }); assert.equal(s.left.length, 1); assert.equal(s.done[0].w, 'porque no');
assert.equal(JSON.stringify(cat), copy);  // el catálogo nunca se toca
// una biblioteca grande se recalcula al instante
const big = { songs: Array.from({ length: 17000 }, (_, i) => ['s' + i, 't', 'a', 0, '', 0, '', 1]), queue: [], res: {}, pls: Array.from({ length: 240 }, (_, k) => ({ i: 'p' + k, n: 'n', m: 0, t: Array.from({ length: 90 }, (_, j) => (k * 71 + j) % 17000) })) };
const t0 = performance.now(); for (let i = 0; i < 20; i++) vista(big, [op('mv', 's5', 'p0', 'p9')]); const ms = (performance.now() - t0) / 20;
assert.ok(ms < 60, 'lento: ' + ms); console.log('celular ok (' + ms.toFixed(1) + ' ms con 17.000 canciones)');
