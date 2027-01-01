// BrainOrder Móvil. Trabaja con la copia que mandó el computador: todo funciona sin internet.
import { S, vista, nth, afterOf, add, drop, settle, norm } from './vista.js';
import { Nube, keys, keyFrom, randomHex, guarda } from './nube.js';
import * as SP from './spotify.js';
import { asks, best, appleUrl, appleList } from './elegir.js';

const $ = (id) => document.getElementById(id), main = $('main');
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const ICON = { disc: '<circle cx="11" cy="11" r="8"/><circle cx="11" cy="11" r="2.4"/>', cls: '<rect x="3" y="7" width="10" height="12" rx="2.4"/><path d="M8 3.5h8.5A2.5 2.5 0 0 1 19 6v9"/>', chg: '<path d="M7 18V4M3.5 7.5L7 4l3.5 3.5M15 4v14M11.5 14.5L15 18l3.5-3.5"/>', todo: '<path d="M4 6h.01M4 11h.01M4 16h.01" stroke-width="3"/><path d="M8.5 6H18M8.5 11H18M8.5 16H18"/>', find: '<circle cx="10" cy="10" r="6"/><path d="M14.5 14.5L19 19"/>', back: '<path d="M13.5 5L7.5 11l6 6"/>', go: '<path d="M4 11h14M12 5l6 6-6 6"/>', dots: '<path d="M4.5 11h.01M11 11h.01M17.5 11h.01" stroke-width="3.4"/>', play: '<path d="M7 4.2v13.6a.8.8 0 0 0 1.2.7l10.4-6.8a.8.8 0 0 0 0-1.4L8.2 3.5A.8.8 0 0 0 7 4.2z"/>', pause: '<rect x="5" y="4" width="4.2" height="14" rx="1.2"/><rect x="12.8" y="4" width="4.2" height="14" rx="1.2"/>', wait: '<path d="M11 4a7 7 0 1 1-7 7"/>', tel: '<rect x="6" y="2.5" width="10" height="17" rx="2.5"/><path d="M10 16.5h2"/>', cloud: '<path d="M6.5 17a4 4 0 0 1-.4-8 5.3 5.3 0 0 1 10.2-.6A4.4 4.4 0 0 1 16 17z"/>', pc: '<rect x="4" y="4" width="14" height="10" rx="1.8"/><path d="M2 17.5h18"/>' };
const I = (n) => `<svg class="i" viewBox="0 0 22 22" aria-hidden="true">${ICON[n]}</svg>`;
const PP = `<svg class="i f a" viewBox="0 0 22 22" aria-hidden="true">${ICON.play}</svg><svg class="i f b" viewBox="0 0 22 22" aria-hidden="true">${ICON.pause}</svg><svg class="i w" viewBox="0 0 22 22" aria-hidden="true">${ICON.wait}</svg>`;
const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const installed = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
const plural = (n, a, b) => `${n.toLocaleString('es')} ${n === 1 ? a : b}`;

let KEY = null, CLOUD = null, CAT = null, COV = {}, OPS = [], HIST = [], META = {}, SPBACK = [];
let V = null, UI = { scr: 'cls', todo: '', pick: {}, open: null, grp: '', pos: 0, skip: [], q: '', shown: 0 }, NET = { busy: false, err: '', at: 0 };
const look = () => (V ||= vista(CAT, OPS));
const P = (id) => look().pl.get(id);

// ---------- carátulas ----------
const urls = new Map();
function cover(k) { if (urls.has(k)) return urls.get(k); const d = COV[k], u = d ? URL.createObjectURL(new Blob([Uint8Array.from(atob(d), (c) => c.charCodeAt(0))], { type: 'image/jpeg' })) : ''; urls.set(k, u); return u; }
const hue = (s) => { let h = 7; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h % 360; };
const tint = (k) => `linear-gradient(160deg,hsl(${hue(k)} 46% 46%),hsl(${(hue(k) + 48) % 360} 52% 26%))`;
const face = (k, name) => { const u = cover(k); return u ? `<img src="${u}" alt="" draggable="false">` : `<span>${esc(name || '')}</span>`; };
const cv = (k, name) => `<div class="cv" style="${cover(k) ? '' : `background:${tint(k)}`}">${face(k, name)}</div>`;
let ambK = null;
function ambient(k) {
  if (k === ambK) return; ambK = k;
  const [a, b] = $('amb').children, set = (x, y) => { a.style.backgroundColor = x; b.style.backgroundColor = y; document.documentElement.style.backgroundColor = `color-mix(in srgb, ${y} 20%, #0f1117)`; }, u = k && cover(k);
  if (!u) { set(`hsl(${hue(k)} 46% 40%)`, `hsl(${(hue(k) + 48) % 360} 52% 30%)`); return; }
  const im = new Image(); im.onload = () => { if (ambK !== k) return; const c = document.createElement('canvas'); c.width = c.height = 2; const g = c.getContext('2d'); g.drawImage(im, 0, 0, 2, 2); const d = g.getImageData(0, 0, 2, 2).data, rgb = (i) => `rgb(${d[i]},${d[i + 1]},${d[i + 2]})`; set(rgb(0), rgb(12)); }; im.src = u;
}

// ---------- preescucha (30 segundos de Deezer o Apple Music, con internet) ----------
// En iPhone solo suena lo que arranca dentro del mismo toque: nada de esperar antes de play(). Las próximas canciones se
// traen antes de que las toques; si todavía no llegó, suena directo desde la nube mientras baja.
const au = new Audio(); au.preload = 'auto';
let LIS = { id: null, st: '', n: 0 }, warmT = 0;
// Apple Music no le contesta a la nube, pero sí al celular: si Deezer no la tiene, se le pregunta desde aquí
async function fromApple(a, t) {
  for (const q of asks(a, t)) {
    const r = await fetch(appleUrl(q), { signal: AbortSignal.timeout(8000) }); if (!r.ok) throw new Error('Apple ' + r.status);
    const c = best(appleList(await r.json()), a, t); if (!c) continue;
    const m = await fetch(c.url, { signal: AbortSignal.timeout(20000) }); if (!m.ok) throw new Error('Apple ' + m.status);
    return new Blob([await m.arrayBuffer()], { type: 'audio/mp4' });
  }
  return null;
}
const SND = new Map(), skey = (a, t) => (a || '') + '\n' + t;
function warm(a, t) {
  const k = skey(a, t), old = SND.get(k); if (old && old.st !== 'err') { SND.delete(k); SND.set(k, old); return old.p; }
  const x = { st: 'load', url: '', code: 0 }; SND.set(k, x);
  x.p = (async () => {
    try { const r = await fetch(CLOUD.sound(a, t), { signal: AbortSignal.timeout(20000) }); if (r.status === 503) { x.code = 503; const b = await fromApple(a, t); if (b) { x.url = URL.createObjectURL(b); x.st = 'ok'; } else x.st = 'no'; } else if (!r.ok) { x.code = r.status; x.st = r.status === 404 ? 'no' : 'err'; await r.body?.cancel(); } else { x.url = URL.createObjectURL(await r.blob()); x.st = 'ok'; } } catch (e) { x.st = 'err'; }
    return x;
  })();
  for (const [q, y] of SND) { if (SND.size <= 12) break; if (y.st === 'load' || y.url && au.src === y.url) continue; if (y.url) URL.revokeObjectURL(y.url); SND.delete(q); }
  return x.p;
}
const warmSoon = (list) => { clearTimeout(warmT); if (CLOUD && !document.hidden && !navigator.connection?.saveData) warmT = setTimeout(async () => { for (const [a, t] of list) await warm(a, t); }, 250); };
const lisPos = () => SK?.id === LIS.id && SK ? SK.p : LIS.want ?? (LIS.st === 'on' || LIS.st === 'off' ? Math.min(1, au.currentTime / (au.duration || 30)) : 0);
function lisDraw(el, p) {
  const sec = Math.floor(p * (au.duration || 30)); el.style.setProperty('--p', p.toFixed(4));
  const n = el.querySelector('.sec-n'), k = el.querySelector('[role=slider]'), t = '0:' + String(sec).padStart(2, '0');
  if (n && n.textContent !== t) { n.textContent = t; k.setAttribute('aria-valuenow', sec); k.setAttribute('aria-valuetext', `${sec} segundos`); }
}
function lisMark() {
  for (const el of main.querySelectorAll('[data-sid]')) {
    const me = el.dataset.sid === LIS.id && LIS.st; if (me) el.dataset.st = LIS.st; else delete el.dataset.st;
    (el.matches('button') ? el : el.querySelector('button')).setAttribute('aria-pressed', me && LIS.st === 'on' ? 'true' : 'false');
    if (!SK || SK.box !== el) lisDraw(el, me ? lisPos() : 0);
  }
  cancelAnimationFrame(lisRaf); if (LIS.st === 'on') lisRaf = requestAnimationFrame(lisRun);
}
let lisRaf = 0, SK = null;
function lisRun() { if (LIS.st !== 'on') return; const el = main.querySelector('[data-st=on]'); if (el && !SK) lisDraw(el, lisPos()); lisRaf = requestAnimationFrame(lisRun); }
/** Ir a una parte (0 a 1). Si no estaba sonando, arranca desde ahí; siempre dentro del mismo toque. */
function lisGo(box, p) {
  p = Math.max(0, Math.min(.97, p));
  if (LIS.id !== box.dataset.sid) { const b = box.matches('[data-a]') ? box : box.querySelector('[data-a]'); A[b.dataset.a]({ ...b.dataset, sid: box.dataset.sid }); if (LIS.id !== box.dataset.sid) return; }
  if (LIS.st === 'load') { LIS.want = p; return lisMark(); }
  au.currentTime = p * (au.duration || 30);
  if (LIS.st === 'off') { LIS.st = 'on'; au.play().catch(() => lisStop()); }
  lisMark();
}
function lisStop() { if (!LIS.id) return; LIS = { id: null, st: '', n: LIS.n + 1 }; au.pause(); lisMark(); }
function listen(id, artist, title, auto) {
  const tell = (m) => { if (!auto) say(m); };  // la que sigue sola no tapa el «Deshacer»
  if (LIS.id === id && LIS.st === 'on') { au.pause(); LIS.st = 'off'; return lisMark(); }
  if (LIS.id === id && LIS.st === 'off') { LIS.st = 'on'; lisMark(); return au.play().catch(() => lisStop()); }
  if (LIS.id === id) return lisStop();
  const x = SND.get(skey(artist, title)), n = LIS.n + 1, mine = () => LIS.n === n, on = () => { if (!mine()) return; if (LIS.want != null) { au.currentTime = LIS.want * (au.duration || 30); LIS.want = null; } LIS.st = 'on'; lisMark(); };
  if (x?.st === 'no') { lisStop(); return tell('Deezer y Apple Music no tienen un fragmento de esta.'); }
  LIS = { id, st: 'load', n }; lisMark();
  au.src = x?.st === 'ok' ? x.url : CLOUD.sound(artist, title);
  au.play().then(on, async () => {  // no arrancó directo: se baja completa y se intenta de nuevo
    if (!mine()) return;
    const y = await warm(artist, title); if (!mine()) return;
    if (y.st !== 'ok') { lisStop(); return tell(y.st === 'no' ? 'Deezer y Apple Music no tienen un fragmento de esta.' : y.code ? 'Deezer y Apple Music no contestan. Prueba en un momento.' : 'Para escuchar hace falta internet.'); }
    au.src = y.url; au.play().then(on, () => { if (mine()) { lisStop(); tell('Ya quedó lista: toca ▶ otra vez.'); } });
  });
}
au.onended = () => { if (LIS.st === 'on') lisStop(); };

// ---------- cambios ----------
let saving = 0;
function commit(ops) { OPS = ops; V = null; guarda.set('ops', OPS).catch(() => say('El celular no pudo guardar ese cambio: ¿queda espacio?')); clearTimeout(saving); saving = setTimeout(sync, 1200); }
const canDo = () => (CAT?.f || 1) >= 2;  // lo que entiende el computador: con una versión vieja no se ofrecen grupos ni repetidas
function change(o, msg) { const id = randomHex(12); if (canDo() && CAT.sp && SP.on(CAT.sp)) { const p = SP.part(look(), o); if (p) o = { ...o, sp: p }; } commit(add(OPS, { id, s: 'local', at: Date.now(), ...o })); const made = OPS.find((x) => x.id === id || (x.t === o.t && !x.del && x.k === o.k)); paint(); say(msg, made ? () => undo(made.id) : null); }
function undo(id) { const o = OPS.find((x) => x.id === id); commit(drop(OPS, id)); hush(); if (o && o.k === 'cls') UI.skip = UI.skip.filter((x) => x !== o.t); paint(); }
let sayT = 0;
function say(msg, back) { const t = $('toast'); t.innerHTML = `<span>${esc(msg)}</span>${back ? '<button type="button">Deshacer</button>' : ''}`; if (back) t.querySelector('button').onclick = back; t.classList.add('on'); clearTimeout(sayT); sayT = setTimeout(hush, 4500); }
const hush = () => $('toast').classList.remove('on');

// ---------- nube ----------
let again = false;
async function sync() {
  if (!CLOUD) return;
  if (NET.busy) { again = true; return; }
  NET.busy = true; let changed = false;
  const mark = (id, f) => { OPS = OPS.flatMap((x) => (x.id === id ? f(x) : [x])); changed = true; };
  try {
    for (const o of OPS.slice()) {
      const now = OPS.find((x) => x.id === o.id); if (!now) continue;
      if (now.s === 'local' && now.sp && !now.sp.tried) {  // primero Spotify; si falla, lo hace el computador
        now.sp.tried = 1;
        try { await SP.apply(now.t, now.sp); } catch (e) { if (!e.code) console.warn('Spotify', e.message); }
        now.sp.did = now.sp.added || now.sp.gone ? 1 : 0; await guarda.set('ops', OPS);
        if (!OPS.some((x) => x.id === now.id)) { if (now.sp.did) SPBACK.push({ t: now.t, p: now.sp }); continue; }
      }
      if (now.del && now.s === 'nube') {
        try { await CLOUD.withdraw(o.id); if (now.sp?.did) SPBACK.push({ t: now.t, p: now.sp }); mark(o.id, () => []); }
        catch (e) { if (e.code === 409) { mark(o.id, (x) => [{ ...x, del: false, late: true }]); V = null; say('El computador ya estaba haciendo ese cambio.'); } else if (e.code !== 404) throw e; }
      } else if (now.s === 'local') {
        await CLOUD.send(now);
        const cur = OPS.find((x) => x.id === o.id);
        if (!cur) OPS.push({ ...now, s: 'nube', del: true });  // lo deshiciste mientras salía: se retira en la próxima
        else if (cur.after !== now.after) { mark(o.id, (x) => [{ ...x, id: randomHex(12) }]); OPS.push({ ...now, s: 'nube', del: true }); again = true; }
        else mark(o.id, (x) => [{ ...x, s: 'nube' }]);
      }
    }
    for (const x of SPBACK.slice()) { try { await SP.revert(x.t, x.p); SPBACK = SPBACK.filter((y) => y !== x); } catch (e) { if (e.code && e.code !== 429) { SPBACK = SPBACK.filter((y) => y !== x); say('No se pudo deshacer en Spotify: revisa esa canción allá.'); } } await guarda.set('spback', SPBACK); }
    const st = await CLOUD.status(), c = st.paquetes.catalogo;
    if (c && c[0] !== META.cat) { const cat = await CLOUD.get('catalogo', c); if (cat.v !== 1) throw Object.assign(new Error('version'), { code: -1 }); CAT = cat; META.cat = c[0]; META.at = Date.now(); V = null; await guarda.set('cat', CAT); changed = true; }
    if (CAT) { const { left, done } = settle(OPS, CAT.res); if (done.length) { OPS = left; HIST = done.reverse().concat(HIST).slice(0, 150); V = null; await guarda.set('hist', HIST); changed = true; const bad = done.filter((x) => !x.r).length; say(bad ? `${plural(bad, 'cambio no se pudo', 'cambios no se pudieron')} hacer: mira en Cambios.` : `${plural(done.length, 'cambio hecho', 'cambios hechos')} en el computador.`); } }
    const had = META.covs || {};
    for (const [name, ver] of Object.entries(st.paquetes)) {  // las carátulas llegan por partes: se ven a medida que llegan
      if (!name.startsWith('caratulas') || had[name]?.v === ver[0]) continue;
      const got = await CLOUD.get(name, ver);
      for (const x of had[name]?.k || []) delete COV[x];
      Object.assign(COV, got); had[name] = { v: ver[0], k: Object.keys(got) }; META.covs = had;
      for (const u of urls.values()) if (u) URL.revokeObjectURL(u); urls.clear(); ambK = null; changed = true;
      await guarda.set('cov', COV); await guarda.set('meta', META);
    }
    NET.err = ''; NET.at = Date.now();
  } catch (e) {
    const was = NET.err; NET.err = e.code === 404 || e.code === 401 ? 'off' : e.code === 0 ? 'net' : e.code === -1 ? 'old' : 'fail';
    if (was !== NET.err) changed = true; if (e.code === undefined) console.error(e);
  }
  NET.busy = false; await guarda.set('ops', OPS).catch(() => {}); await guarda.set('meta', META).catch(() => {});
  if (changed || UI.scr === 'cam' || !CAT) { if (!drag && !$('sheet').firstChild) paint(true); }
  if (again) { again = false; sync(); }
}

// ---------- pantallas ----------
const NAV = [['vin', 'disc', 'Playlists'], ['cls', 'cls', 'Clasificar'], ['todo', 'todo', 'Pendientes'], ['cam', 'chg', 'Cambios']];
function paint(keep) {
  const top = keep ? main.querySelector('.scroll')?.scrollTop : 0;
  cancelAnimationFrame(raf);
  $('nav').hidden = !KEY || !CAT;
  if (!KEY) return viewLink();
  if (!CAT) return viewWait();
  const n = OPS.filter((o) => !o.del).length;
  $('nav').innerHTML = NAV.map(([k, i, t]) => `<button type="button" data-a="go" data-v="${k}" ${UI.scr === k ? 'aria-current="page"' : ''}>${I(i)}${t}${k === 'cam' && n ? `<b>${n > 99 ? '99+' : n}</b>` : ''}</button>`).join('');
  ({ cls: viewCls, todo: viewTodo, vin: UI.open && P(UI.open) ? viewPl : viewVin, cam: viewCam })[UI.scr]();
  const s = main.querySelector('.scroll'); if (s && top) s.scrollTop = top;
  if (LIS.id) { if ([...main.querySelectorAll('[data-sid]')].some((e) => e.dataset.sid === LIS.id)) lisMark(); else lisStop(); }  // redibujar no corta lo que suena
}
function viewLink(msg) {
  ambient('BrainOrder'); main.innerHTML = `<div class="empty" style="padding-bottom:40px"><h2>Vincula tu computador</h2><p>En BrainOrder, abre Configuración → Celular y apunta la cámara de este celular al código.</p>
    <form id="lf"><input class="field" id="lk" aria-label="Código de vinculación" placeholder="O pega aquí el código" autocomplete="off" autocapitalize="off" spellcheck="false"><button class="go" style="margin-top:14px">Vincular</button></form>${msg ? `<p class="miss" role="alert" style="margin-top:14px;color:var(--miss)">${esc(msg)}</p>` : ''}</div>`;
  $('lf').onsubmit = (e) => { e.preventDefault(); const k = keyFrom($('lk').value); if (k) link(k); else viewLink('Ese código no es de BrainOrder. Cópialo completo.'); };
}
function viewWait() {
  ambient('BrainOrder');
  const t = { off: ['Este celular ya no está vinculado', 'Muestra otra vez el código en BrainOrder → Configuración → Celular.'], net: ['Sin internet', 'La primera vez hace falta internet para recibir tu música.'], old: ['Hay que actualizar', 'Actualiza BrainOrder en el computador y vuelve a abrir esta app.'], fail: ['La nube no respondió', 'Se vuelve a intentar sola en un momento.'] }[NET.err] || ['Recibiendo tu música', 'Deja BrainOrder abierta en el computador: la primera vez puede tardar unos minutos.'];
  main.innerHTML = `<div class="empty"><h2>${t[0]}</h2><p>${t[1]}</p>${NET.err ? `<button class="go" data-a="${NET.err === 'off' ? 'forget' : 'sync'}">${NET.err === 'off' ? 'Vincular de nuevo' : 'Intentar ya'}</button>` : ''}</div>`;
}

// clasificar
const queue = () => { const all = look().queue, good = (x) => x.s.some(([p]) => P(p)), q = all.filter(good).concat(all.filter((x) => !good(x))),  // primero las que traen sugerencia
  s = UI.skip.filter((i) => q.some((x) => x.i === i)); return q.filter((x) => !s.includes(x.i)).concat(s.map((i) => q.find((x) => x.i === i))); };
function viewCls() {
  const q = queue(), s = q[0];
  ambient(s ? s.i : 'BrainOrder');
  if (!s) { main.innerHTML = `<div class="hd"><h1>Clasificar</h1></div><div class="empty"><h2>Todo clasificado</h2><p>Cuando descargues música nueva, aparece aquí.</p></div>`; return; }
  const sg = s.s.filter(([p]) => P(p)), f = [s.b && `${s.b} BPM`, s.k, s.e && `Energía ${s.e}`, s.g].filter(Boolean);
  const w = (x) => `<b class="el">${esc(P(x[0]).n)}</b><small class="el">${esc(x[1])}</small>`;
  main.innerHTML = `<div class="hd"><h1>Clasificar</h1><span class="mute num">${q.length === 1 ? 'Falta 1' : `Faltan ${q.length.toLocaleString('es')}`}</span></div>
  <div class="cls"><div class="deck" id="deck">${q[1] ? `<div class="under" style="background:${tint(q[1].i)}"></div>` : ''}<div class="card" id="card" style="background:${tint(s.i)}">${cover(s.i) ? face(s.i) : ''}<div class="flag y el">${esc(sg[0] ? P(sg[0][0]).n : 'Elegir')}</div><div class="flag n">Saltar</div></div></div>
  <div class="ttl"><h2 class="el">${esc(s.t)}</h2><div class="mute el">${esc(s.a || 'Sin artista')}</div>${f.length ? `<div class="facts num">${f.map((x) => `<span>${esc(x)}</span>`).join('')}</div>` : ''}</div>
  <div class="play" data-sid="${esc(s.i)}"><button type="button" class="round" data-a="play" aria-label="Escuchar 30 segundos">${PP}</button><div class="seek" role="slider" tabindex="0" aria-label="Parte de la canción" aria-valuemin="0" aria-valuemax="30" aria-valuenow="0"><span class="bar"><i></i></span></div><span class="num sec-n">0:00</span></div>
  <div class="sug">${sg[0] ? `<button class="go" data-a="cls" data-p="${esc(sg[0][0])}"><span style="min-width:0">${w(sg[0])}</span>${I('go')}</button>` : `<button class="go" data-a="pick"><span><b>Elegir playlist…</b><small>No hay una que se le parezca</small></span>${I('go')}</button>`}
  ${sg[1] ? `<div class="two">${sg.slice(1, 3).map((x) => `<button class="soft" data-a="cls" data-p="${esc(x[0])}">${w(x)}</button>`).join('')}</div>` : ''}
  <div class="two">${sg[0] ? '<button class="pl" data-a="pick">Otra playlist…</button>' : '<span></span>'}<button class="pl mute" data-a="skip">Saltar</button></div></div></div>`;
  warmSoon(q.slice(0, 3).map((x) => [x.a, x.t]));
  swipe($('deck'), $('card'), () => (sg[0] ? classify(sg[0][0]) : (pick('¿En cuál va?', classify), true)), skip);
}
let flying = false;
function follow(then) { const was = LIS.st === 'on' || LIS.st === 'load'; then(); const q = was && UI.scr === 'cls' && queue()[0]; if (q && LIS.id !== q.i) listen(q.i, q.a, q.t, true); }  // si venías escuchando, suena la siguiente
function fly(dir, then) { const c = $('card'); if (!c || flying) return; if (calm()) { follow(then); return; } flying = true; c.style.transition = 'transform .24s var(--ease),opacity .24s'; c.style.transform = `translateX(${dir * 120}vw) rotate(${dir * 18}deg)`; c.style.opacity = 0; setTimeout(() => { flying = false; follow(then); }, 220); }
function classify(pid) { const s = queue()[0]; if (!s || !P(pid)) return; const name = P(pid).n; fly(1, () => change({ k: 'cls', t: s.i, to: pid, name: s.t }, `En ${name}`)); return false; }
function skip() { const s = queue()[0]; if (s) fly(-1, () => { UI.skip = UI.skip.filter((x) => x !== s.i).concat(s.i); paint(); }); }
let drag = null;
function swipe(el, card, yes, no) {
  const [y, n] = card.querySelectorAll('.flag'), put = (d) => { card.style.transform = d ? `translateX(${d}px) rotate(${d / 22}deg)` : ''; y.style.opacity = Math.max(0, Math.min(1, (d - 14) / 60)); n.style.opacity = Math.max(0, Math.min(1, (-d - 14) / 60)); };
  el.onpointerdown = (e) => { if (flying) return; drag = { x: e.clientX, d: 0 }; el.setPointerCapture(e.pointerId); card.style.transition = 'none'; };
  el.onpointermove = (e) => { if (drag) put(drag.d = e.clientX - drag.x); };
  el.onpointerup = el.onpointercancel = (e) => { if (!drag) return; const d = e.type === 'pointerup' ? drag.d : 0; drag = null; if (d < -90) return no(); if (d > 90 && !yes()) return; card.style.transition = 'transform .24s var(--ease)'; put(0); };
}

// vinilos
let raf = 0;
const groups = () => ['', ...[...new Set(look().pls.map((p) => p.g).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'es'))];
const shelf = () => look().pls.filter((p) => !UI.grp || p.g === UI.grp).sort((a, b) => a.n.localeCompare(b.n, 'es', { sensitivity: 'base', numeric: true }));
function viewVin() {
  const gs = groups(); if (!gs.includes(UI.grp)) UI.grp = '';
  const list = shelf(); UI.pos = Math.max(0, Math.min(list.length - 1, UI.pos));
  main.innerHTML = `<div class="hd"><h1>Playlists</h1><button class="round" data-a="find" aria-label="Buscar una playlist">${I('find')}</button></div>
  ${gs.length > 1 ? `<div class="tabs">${gs.map((g) => `<button data-a="grp" data-g="${esc(g)}" aria-pressed="${g === UI.grp}">${esc(g || 'Todas')}</button>`).join('')}</div>` : ''}
  <div class="stage" id="stage"></div><div class="fr"><h2 class="el" id="fn"></h2><div class="mute num" id="fc"></div><button class="go" data-a="open">Abrir</button>
  <input type="range" id="fr" aria-label="Pasar playlists rápido" min="0" max="${Math.max(0, list.length - 1)}" value="${Math.round(UI.pos)}"></div>`;
  main.querySelector('.tabs [aria-pressed=true]')?.scrollIntoView({ inline: 'center', block: 'nearest' });
  const st = $('stage'), pool = new Map(); let front = -1;
  const draw = () => {
    const f = Math.round(UI.pos), size = st.querySelector('.disc')?.offsetWidth || 220;
    for (const [i, el] of pool) if (Math.abs(i - UI.pos) > 4) { el.remove(); pool.delete(i); }
    for (let i = Math.max(0, f - 3); i <= Math.min(list.length - 1, f + 3); i++) {
      let el = pool.get(i); const p = list[i];
      if (!el) { el = document.createElement('div'); el.className = 'disc'; const c = cv(p.i, p.n); el.innerHTML = `<div class="vin"></div>${c}<div class="dim"></div><div class="ref">${cv(p.i, '')}</div>`; st.append(el); pool.set(i, el); }
      const d = i - UI.pos, a = Math.abs(d), m = Math.min(a, 1), s = d < 0 ? -1 : 1;
      el.style.zIndex = 100 - Math.round(a * 10); el.style.visibility = a > 3.4 ? 'hidden' : '';
      el.style.transform = `perspective(760px) translateX(${s * (m * size * .63 + Math.max(0, a - 1) * size * .2)}px) scale(${1 - m * .2}) rotateY(${-s * m * 56}deg)`;
      el.firstChild.style.transform = `translateY(${-(1 - m) * 34}%)`; el.children[2].style.opacity = m * .34;
    }
    if (f !== front && list[f]) { front = f; const p = list[f]; $('fn').textContent = p.n; $('fc').innerHTML = `${plural(p.t.length, 'canción', 'canciones')}${p.m ? ` · <span class="miss">${p.m === 1 ? 'falta' : 'faltan'} ${p.m.toLocaleString('es')}</span>` : ''}`; $('fr').value = f; ambient(p.i); }
  };
  const spring = (to, v = 0) => {
    cancelAnimationFrame(raf); to = Math.max(0, Math.min(list.length - 1, to)); if (calm()) { UI.pos = to; draw(); return; }
    let last = performance.now();
    const step = (now) => { const dt = Math.min(.032, (now - last) / 1000); last = now; v += (-120 * (UI.pos - to) - 21 * v) * dt; UI.pos += v * dt; if (Math.abs(UI.pos - to) < .002 && Math.abs(v) < .02) { UI.pos = to; draw(); return; } draw(); raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
  };
  viewVin.spring = spring; draw(); draw();
  $('fr').oninput = (e) => spring(+e.target.value);
  st.onpointerdown = (e) => { cancelAnimationFrame(raf); st.setPointerCapture(e.pointerId); drag = { x: e.clientX, p: UI.pos, lx: e.clientX, lt: performance.now(), v: 0, moved: false }; };
  st.onpointermove = (e) => { const d = drag; if (!d) return; const m = e.clientX - d.x, w = (st.querySelector('.disc')?.offsetWidth || 220) * .6; if (Math.abs(m) > 6) d.moved = true; if (!d.moved) return; const now = performance.now(), dt = Math.max(1, now - d.lt) / 1000; d.v = d.v * .6 - (e.clientX - d.lx) / w / dt * .4; d.lx = e.clientX; d.lt = now; UI.pos = Math.max(-.35, Math.min(list.length - .65, d.p - m / w)); draw(); };
  st.onpointerup = st.onpointercancel = (e) => {
    const d = drag; if (!d) return; drag = null;
    if (d.moved) { const v = performance.now() - d.lt > 90 ? 0 : Math.max(-26, Math.min(26, d.v)); return spring(Math.round(UI.pos + v * .2), v); }
    const f = Math.round(UI.pos); if (e.type !== 'pointerup') return spring(f);
    const r = st.getBoundingClientRect(), x = e.clientX - r.left - r.width / 2, h = (st.querySelector('.disc')?.offsetWidth || 220) / 2;
    if (Math.abs(x) < h) openPl(list[f]?.i); else spring(f + Math.sign(x));
  };
}
function openPl(id) { if (!id) return; UI.open = id; UI.q = ''; UI.pos = Math.round(UI.pos); paint(); }

// una playlist
function viewPl() {
  const p = P(UI.open); ambient(p.i);
  main.innerHTML = `<button class="back" data-a="close">${I('back')}Playlists</button><div class="plh"><div class="box"><div class="vin"></div>${cv(p.i, p.n)}</div><div style="min-width:0"><h1>${esc(p.n)}</h1><div class="mute num" style="margin-top:6px;font-size:14px">${p.g ? esc(p.g) + ' · ' : ''}${plural(p.t.length, 'canción', 'canciones')}</div>${p.e ? '' : '<div class="mute" style="font-size:13px;margin-top:2px">Solo para ver: no es tuya</div>'}${canDo() ? `<button type="button" class="chip" data-a="group" data-p="${esc(p.i)}">${p.g ? 'Cambiar de grupo' : 'Poner en un grupo'}</button>` : ''}</div></div>
  <div class="scroll" id="ls">${p.t.length > 12 ? `<input class="field" id="pq" type="search" aria-label="Buscar en esta playlist" placeholder="Buscar canción o artista" value="${esc(UI.q)}" style="margin-bottom:6px">` : ''}<div id="rows"></div></div>`;
  const box = $('rows'), v = look(); let list = [], n = 0;
  const more = (k) => { const a = []; for (; n < list.length && a.length < k; n++) { const i = list[n], s = v.songs[p.t[i]]; a.push(`<div class="row ${s[S.has] ? '' : 'no'}"><button type="button" class="tx" data-a="play" data-i="${i}" data-sid="${esc(i + ':' + s[0])}" aria-label="Escuchar ${esc(s[S.t])}"><span class="mini">${PP}</span><span class="in"><b class="el">${esc(s[S.t])}</b><small class="el">${esc(s[S.a])}${s[S.has] ? '' : ' · falta descargarla'}</small><span class="seek"><span class="bar"><i></i></span></span></span></button><div class="nu num">${s[S.b] || ''}<br>${esc(s[S.k])}</div>${p.e ? `<button class="dots" data-a="song" data-i="${i}" aria-label="Opciones de ${esc(s[S.t])}">${I('dots')}</button>` : ''}</div>`); } box.insertAdjacentHTML('beforeend', a.join('')); };
  const fill = (k = 60) => { const q = norm(UI.q); list = []; p.t.forEach((x, i) => { if (!q || norm(v.songs[x][S.t] + ' ' + v.songs[x][S.a]).includes(q)) list.push(i); }); n = 0; box.innerHTML = list.length ? '' : `<p class="mute" style="padding:24px 0;text-align:center">${q ? 'Ninguna canción coincide.' : 'No tiene canciones.'}</p>`; more(k); };
  fill(Math.max(60, UI.shown)); UI.shown = 0;
  $('ls').onscroll = (e) => { const t = e.target; if (t.scrollHeight - t.scrollTop - t.clientHeight < 900) more(80); UI.n = n; };
  if ($('pq')) $('pq').oninput = (e) => { UI.q = e.target.value; fill(); };
}
function songMenu(i) {
  const v = look(), p = P(UI.open), s = v.songs[p.t[i]], o = { t: s[0], from: p.i, n: nth(v, p, i), name: s[S.t] };
  const keep = (f) => () => { UI.shown = UI.n || 0; const y = $('ls')?.scrollTop; f(); if ($('ls')) $('ls').scrollTop = y; };
  const to = (k) => keep(() => change({ k: 'ord', ...o, after: afterOf(v, p, i, k) }, `Nuevo puesto en ${p.n}`)), can = p.o && s[S.has] && !UI.q;
  sheet(s[S.t], [['Mover a otra playlist…', () => pick('Mover a', (d) => keep(() => change({ k: 'mv', ...o, to: d }, `Pasó a ${P(d).n}`))(), p.i)],
    can && i > 0 && ['Subir un puesto', to(i - 1)], can && i < p.t.length - 1 && ['Bajar un puesto', to(i + 1)], can && i > 1 && ['Poner de primera', to(0)],
    ['Quitar de esta playlist', keep(() => change({ k: 'rm', ...o }, `Salió de ${p.n}`)), 'bad']].filter(Boolean));
}

// grupos
function groupMenu(pid) {
  const p = P(pid), set = (g) => change({ k: 'grp', t: pid, from: pid, to: g, name: p.n }, g ? `${p.n} pasó a ${g}` : `${p.n} quedó sin grupo`);
  sheet(`Grupo de ${p.n}`, [...groups().filter((g) => g && g !== p.g).map((g) => [g, () => set(g), '', 0, plural(look().pls.filter((x) => x.g === g).length, 'playlist', 'playlists')]), ...(p.g ? [['Sin grupo', () => set('')]] : [])], 'Buscar o escribir un grupo nuevo',
    (q) => { const g = q.replace(/\s+/g, ' ').trim().slice(0, 60); return g && !groups().some((x) => norm(x) === norm(g)) ? [`Crear «${g}»`, () => set(g)] : null; });
}

// pendientes: repetidas, por descargar y playlists nuevas
const lacking = () => { const v = look(), m = new Map(); for (const p of v.pls) for (const x of p.t) if (!v.songs[x][S.has]) { if (!m.has(x)) m.set(x, []); if (!m.get(x).includes(p.n)) m.get(x).push(p.n); } return [...m].map(([x, n]) => ({ x, n, s: v.songs[x] })); };
const dupsLeft = () => look().dups.filter((d) => !(META.nodup || []).includes(d.i));
function viewTodo() {
  ambient('BrainOrder'); const ds = dupsLeft(), miss = lacking(), news = look().news.map(P).filter(Boolean);
  const tabs = [['dup', 'Repetidas', ds.length], ['miss', 'Por descargar', miss.length], ['news', 'Nuevas', news.length]]; if (!tabs.some((t) => t[0] === UI.todo)) UI.todo = (tabs.find((t) => t[2]) || tabs[0])[0];
  const none = (t, d) => `<div style="text-align:center;padding:70px 20px"><h2 style="font-size:22px;letter-spacing:-.02em">${t}</h2><p class="mute" style="margin-top:8px">${d}</p></div>`;
  main.innerHTML = `<div class="hd"><h1>Pendientes</h1></div><div class="tabs">${tabs.map(([k, t, n]) => `<button data-a="todo" data-v="${k}" aria-pressed="${k === UI.todo}">${t}${n ? ` <span class="num">${n.toLocaleString('es')}</span>` : ''}</button>`).join('')}</div><div class="scroll" id="ls" style="padding-top:10px"><div id="rows"></div></div>`;
  const box = $('rows'); let n = 0;
  if (UI.todo === 'dup') {
    if (!canDo()) { box.innerHTML = none('Actualiza BrainOrder', 'Con la última versión en el computador, aquí decides cuál copia se queda.'); return; }
    const card = (d) => `<section class="dup"><h2 class="el">${esc(d.t)}</h2><p class="mute">${d.k ? 'El mismo archivo, copiado' : 'La misma canción en archivos distintos'}</p>${d.f.map(([i, q, u]) => `<button type="button" class="ver" data-a="ver" data-d="${d.i}" data-f="${i}" aria-pressed="${(UI.pick[d.i] || d.d) === i}"><i></i><span><b>${esc(q)}</b><small>${esc(u)}</small>${i === d.d ? `<small class="best">Sugerida: ${esc(d.w)}</small>` : ''}</span></button>`).join('')}<div class="two"><button class="pl mute" data-a="nodup" data-d="${d.i}">Dejar todas</button><button class="soft mid" data-a="dup" data-d="${d.i}">Conservar esta</button></div></section>`;
    const more = () => { box.insertAdjacentHTML('beforeend', ds.slice(n, n + 15).map(card).join('')); n += 15; };
    if (ds.length) { box.innerHTML = '<p class="mute" style="font-size:14px;margin:0 0 12px">Las otras copias van a la carpeta _duplicados. Nunca se borran y puedes deshacerlo en el Historial.</p>'; more(); $('ls').onscroll = (e) => { const t = e.target; if (n < ds.length && t.scrollHeight - t.scrollTop - t.clientHeight < 900) more(); }; } else box.innerHTML = none('No hay repetidas', 'BrainOrder las busca una vez al día en el computador.');
  } else if (UI.todo === 'miss') {
    const more = () => { box.insertAdjacentHTML('beforeend', miss.slice(n, n + 60).map(({ x, s, n: pn }) => `<div class="row"><button type="button" class="tx" data-a="playx" data-x="${x}" data-sid="m${x}" aria-label="Escuchar ${esc(s[S.t])}"><span class="mini">${PP}</span><span class="in"><b class="el">${esc(s[S.t])}</b><small class="el">${esc(s[S.a])} · ${esc(pn[0])}${pn.length > 1 ? ` y ${pn.length - 1} más` : ''}</small><span class="seek"><span class="bar"><i></i></span></span></span></button><button class="dots" data-a="get" data-x="${x}" aria-label="Conseguir ${esc(s[S.t])}">${I('dots')}</button></div>`).join('')); n += 60; };
    if (miss.length) { more(); $('ls').onscroll = (e) => { const t = e.target; if (n < miss.length && t.scrollHeight - t.scrollTop - t.clientHeight < 900) more(); }; } else box.innerHTML = none('No falta nada', 'Tienes todas las canciones de tus playlists.');
  } else box.innerHTML = news.length ? news.map((p) => `<button type="button" class="row" data-a="see" data-p="${esc(p.i)}"><span class="mcv">${cv(p.i, '')}</span><span class="tx" style="display:block"><b class="el">${esc(p.n)}</b><small>${plural(p.t.length, 'canción', 'canciones')}${p.m ? ` · <span class="miss">${p.m === 1 ? 'falta' : 'faltan'} ${p.m.toLocaleString('es')}</span>` : ''}</small></span>${I('go')}</button>`).join('') : none('Ninguna playlist nueva', 'Cuando crees una en Spotify y BrainOrder la lea, aparece aquí.');
}
function getMenu(x) {
  const s = look().songs[x], q = encodeURIComponent(`${s[S.a].split(',')[0]} ${s[S.t]}`), go = (u) => () => { open(u, '_blank', 'noopener'); };
  sheet(s[S.t], [['Buscar en Deezer', go(`https://www.deezer.com/search/${q}`)], ...(/^[A-Za-z0-9]{22}$/.test(s[0]) ? [['Abrir en Spotify', go(`https://open.spotify.com/track/${s[0]}`)]] : []), ['Copiar nombre', () => navigator.clipboard.writeText(`${s[S.a]} - ${s[S.t]}`).then(() => say('Copiado.'), () => say('No se pudo copiar.'))]]);
}

// cambios
function viewCam() {
  ambient('BrainOrder');
  const ops = OPS.filter((o) => !o.del), local = ops.filter((o) => o.s === 'local').length, n = ops.length, name = (id) => P(id)?.n || 'una playlist';
  const say = (o) => ({ cls: `Agregar a ${name(o.to)}`, mv: `${name(o.from)} → ${name(o.to)}`, rm: `Quitar de ${name(o.from)}`, ord: `Nuevo puesto en ${name(o.from)}`, grp: o.to ? `Pasa al grupo ${o.to}` : 'Queda sin grupo', dup: 'Conservar una copia' })[o.k];
  const [t, d] = NET.err === 'off' ? ['Este celular ya no está vinculado', 'Muestra el código otra vez en BrainOrder → Configuración → Celular y vuelve a vincularlo.']
    : !n ? ['No hay cambios por aplicar', 'Lo que organices aquí aparece en esta lista.']
      : local ? [`${plural(local, 'cambio guardado', 'cambios guardados')} en el celular`, 'Se envían solos cuando haya internet.']
        : [`${plural(n, 'cambio listo', 'cambios listos')} en la nube`, 'Se aplican cuando abras BrainOrder en el computador, con Rekordbox cerrado.'];
  main.innerHTML = `<div class="hd"><h1>Cambios</h1></div><div class="scroll"><div class="panel"><div class="way"><div class="on"><span>${I('tel')}</span>Celular</div><i class="${n && !local ? 'on' : ''}"></i><div class="${n && !local ? 'on' : ''}"><span>${I('cloud')}</span>Nube</div><i></i><div><span>${I('pc')}</span>Computador</div></div><h2>${t}</h2><p>${d}</p></div>
  ${ops.slice().reverse().map((o) => `<div class="row chg"><div class="tx"><b>${esc(o.name)}</b><small ${o.k === 'rm' ? 'class="miss"' : ''}>${esc(say(o))}${o.sp?.did ? ' · ya en Spotify' : ''}</small></div>${o.late ? '<small>Haciéndose…</small>' : `<button class="undo" data-a="undo" data-id="${o.id}" aria-label="Deshacer: ${esc(o.name)}">Deshacer</button>`}</div>`).join('')}
  ${HIST.length ? `<h2 class="sec">Ya resueltos</h2>${HIST.slice(0, 60).map((o) => `<div class="row chg"><div class="tx"><b>${esc(o.name)}</b><small>${esc(say(o))}</small>${o.w || !o.r ? `<small style="color:var(--${o.r ? 'org' : 'miss'})">${o.r ? '' : 'No se pudo. '}${esc(o.w)}</small>` : ''}</div>${o.r ? '<small>Hecho</small>' : `<button class="undo" data-a="retry" data-id="${o.id}" aria-label="Reintentar: ${esc(o.name)}">Reintentar</button>`}</div>`).join('')}` : ''}
  ${canDo() && CAT.sp ? `<h2 class="sec">Spotify</h2><div class="row chg"><div class="tx"><b>${SP.on(CAT.sp) ? 'Conectado en este celular' : 'Cambiar Spotify al instante'}</b><small>${SP.on(CAT.sp) ? 'Mover y quitar canciones se ve allá de una vez.' : 'Opcional. Sin esto, Spotify cambia cuando abras el computador.'}</small></div><button class="undo" data-a="spot">${SP.on(CAT.sp) ? 'Desconectar' : 'Conectar'}</button></div>` : ''}
  ${META.at ? `<p class="mute" style="margin-top:26px;text-align:center;font-size:13px">Música recibida ${esc(new Date(META.at).toLocaleString('es', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }))}</p>` : ''}<button class="quiet" style="margin-top:6px" data-a="forget">Desvincular este celular</button></div>`;
}

// ---------- hojas ----------
let acts = [], back = null;
function sheet(title, items, search, extra) {
  back ||= document.activeElement; acts = items;
  const el = $('sheet'); el.hidden = false; el.innerHTML = `<button class="bg" data-a="shut" aria-label="Cerrar"></button><div class="pan" role="dialog" aria-modal="true" aria-label="${esc(title)}"><h2 class="el">${esc(title)}</h2>${search ? `<input class="field" id="sq" type="search" aria-label="Buscar" placeholder="${esc(typeof search === 'string' ? search : 'Buscar playlist')}">` : ''}<div class="ls" id="sl"></div></div>`;
  const list = (raw = '') => { const q = norm(raw), x = extra && extra(raw); acts = x ? [...items, x] : items; $('sl').innerHTML = acts.map(([t, , c, , sub], i) => (q && !(x && i === items.length) && !norm(t + ' ' + (sub || '')).includes(q) ? '' : `<button class="it ${c || ''}" data-a="act" data-i="${i}"><span class="el">${esc(t)}</span>${sub ? `<small>${esc(sub)}</small>` : ''}</button>`)).join('') || '<p class="mute" style="padding:14px">No hay ninguna con ese nombre.</p>'; };
  list(); if (search) $('sq').oninput = (e) => list(e.target.value); else $('sl').querySelector('button')?.focus({ preventScroll: true });
}
function shut() { const el = $('sheet'); el.hidden = true; el.innerHTML = ''; if (back?.isConnected) back.focus({ preventScroll: true }); back = null; }
function pick(title, go, not, all) { const l = look().pls.filter((p) => (all || (p.e && p.i !== 'liked')) && p.i !== not).sort((a, b) => a.n.localeCompare(b.n, 'es', { sensitivity: 'base', numeric: true })); sheet(title, l.map((p) => [p.n, () => go(p.i), '', 0, p.g]), true); }
addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('sheet').hidden) shut(); });

// ---------- toques ----------
const A = {
  go: (d) => { UI.scr = d.v; UI.open = null; hush(); paint(); if (d.v === 'cam') sync(); },
  cls: (d) => classify(d.p), pick: () => pick('¿En cuál va?', classify), skip,
  grp: (d) => { UI.grp = d.g; UI.pos = 0; paint(); }, open: () => openPl(shelf()[Math.round(UI.pos)]?.i), close: () => { UI.open = null; paint(); },
  find: () => pick('Ir a una playlist', (id) => { UI.grp = ''; UI.pos = shelf().findIndex((p) => p.i === id); paint(); }, null, true),
  song: (d) => songMenu(+d.i), group: (d) => groupMenu(d.p), todo: (d) => { UI.todo = d.v; paint(); }, get: (d) => getMenu(+d.x),
  see: (d) => { UI.scr = 'vin'; UI.grp = ''; UI.pos = Math.max(0, shelf().findIndex((p) => p.i === d.p)); openPl(d.p); },
  ver: (d) => { UI.pick[d.d] = d.f; for (const b of main.querySelectorAll(`.ver[data-d="${d.d}"]`)) b.setAttribute('aria-pressed', b.dataset.f === d.f); },
  dup: (d) => { const g = look().dups.find((x) => x.i === d.d), y = $('ls').scrollTop; if (!g) return; change({ k: 'dup', t: g.i, to: UI.pick[g.i] || g.d, name: g.t }, 'Queda una sola copia'); $('ls').scrollTop = y; },
  nodup: (d) => { const y = $('ls').scrollTop; META.nodup = (META.nodup || []).concat(d.d).slice(-500); guarda.set('meta', META); paint(); $('ls').scrollTop = y; say('Se quedan todas.', () => { META.nodup = META.nodup.filter((x) => x !== d.d); guarda.set('meta', META); hush(); paint(); }); },
  playx: (d) => { const s = look().songs[+d.x]; listen(d.sid, s[S.a], s[S.t]); },
  retry: (d) => { const o = HIST.find((x) => x.id === d.id); if (!o) return; HIST = HIST.filter((x) => x !== o); guarda.set('hist', HIST); const { k, t, to, from, n, after, name } = o; change({ k, t, to, from, n, after, name }, 'Se intenta de nuevo'); },
  spot: () => (SP.on(CAT.sp) ? SP.off().then(() => { paint(true); say('Spotify quedó desconectado de este celular.'); }) : SP.connect(CAT.sp)),
  play: (d) => { if (UI.scr === 'cls') { const q = queue()[0]; return q && listen(q.i, q.a, q.t); } const s = look().songs[P(UI.open).t[+d.i]]; listen(d.sid, s[S.a], s[S.t]); }, undo: (d) => undo(d.id), sync, shut,
  act: (d) => { const f = acts[+d.i][1]; shut(); f(); },
  forget: () => { const n = OPS.filter((o) => !o.del && o.s === 'local').length; sheet('¿Desvincular este celular?', [[n ? `Desvincular y perder ${plural(n, 'cambio sin enviar', 'cambios sin enviar')}` : 'Desvincular', forget, 'bad'], ['Cancelar', () => {}]]); },
};
// arrastrar la barra: suena desde donde la sueltas
let noClick = 0;
document.addEventListener('pointerdown', (e) => {
  const k = e.target.closest('.seek'); if (!k || e.button) return;
  const box = k.closest('[data-sid]'), bar = k.querySelector('.bar'), at = (x) => { const q = bar.getBoundingClientRect(); return Math.max(0, Math.min(1, (x - q.left) / q.width)); };
  SK = { id: box.dataset.sid, box, k, at, p: at(e.clientX) }; k.classList.add('drag'); try { k.setPointerCapture(e.pointerId); } catch (x) { /* el dedo ya se levantó */ } lisDraw(box, SK.p);
});
document.addEventListener('pointermove', (e) => { if (SK) { SK.p = SK.at(e.clientX); lisDraw(SK.box, SK.p); } });
const seekEnd = (e) => { if (!SK) return; const { box, k, p } = SK; SK = null; k.classList.remove('drag'); noClick = e.timeStamp; if (e.type === 'pointerup' && box.isConnected) lisGo(box, p); else lisMark(); };
document.addEventListener('pointerup', seekEnd); document.addEventListener('pointercancel', seekEnd);
document.addEventListener('keydown', (e) => { const k = e.target.closest?.('[role=slider]'), d = { ArrowRight: 5, ArrowUp: 5, ArrowLeft: -5, ArrowDown: -5 }[e.key]; if (k && d) { e.preventDefault(); const b = k.closest('[data-sid]'); lisGo(b, (b.dataset.sid === LIS.id ? lisPos() : 0) + d / (au.duration || 30)); } });
// en las listas, la búsqueda empieza apenas apoyas el dedo (2 bytes: la canción baja al tocar)
const songOf = (d) => look().songs[d.a === 'playx' ? +d.x : P(UI.open)?.t[+d.i]];
document.addEventListener('pointerdown', (e) => { const b = e.target.closest('.row [data-a=play],.row [data-a=playx]'), s = b && songOf(b.dataset); if (s && CLOUD && !SND.has(skey(s[S.a], s[S.t]))) fetch(CLOUD.sound(s[S.a], s[S.t]), { headers: { range: 'bytes=0-1' } }).catch(() => {}); }, { passive: true });
document.addEventListener('click', (e) => { if (e.target.closest('.seek') || e.timeStamp - noClick < 60) return; const b = e.target.closest('[data-a]'); if (b) A[b.dataset.a](b.dataset); });
async function forget() { await guarda.clear(); KEY = CLOUD = CAT = null; OPS = []; HIST = []; META = {}; COV = {}; SPBACK = []; await SP.load(); V = null; history.replaceState(null, '', '/'); paint(); }
async function link(k) {
  if (KEY && KEY !== k) await guarda.clear().then(() => { CAT = null; OPS = []; HIST = []; META = {}; COV = {}; V = null; });
  KEY = k; await guarda.set('key', k); CLOUD = new Nube(await keys(k)); navigator.storage?.persist?.();
  paint(); await sync();
  if (CAT && !installed && !META.tip) { META.tip = 1; guarda.set('meta', META); sheet('Ponla como app', [[ios ? 'Toca Compartir y luego «Agregar a inicio»' : 'En el menú del navegador, «Agregar a la pantalla principal»', () => {}], ['Listo', () => {}]]); }
}

(async () => {
  let key = null;
  try { [key, CAT, COV, OPS, HIST, META, SPBACK] = await Promise.all(['key', 'cat', 'cov', 'ops', 'hist', 'meta', 'spback'].map(guarda.get)); await SP.load(); } catch (e) { console.error(e); }
  COV ||= {}; OPS ||= []; HIST ||= []; META ||= {}; CAT ||= null; SPBACK ||= [];
  const sp = await SP.returned().catch(() => null);
  const fresh = keyFrom(location.hash);
  if (fresh && !(ios && !installed)) history.replaceState(null, '', '/');  // en iPhone el código se queda hasta instalarla (ver inicio.js)
  KEY = key || null;
  if (fresh && fresh !== key) await link(fresh); else if (key) { CLOUD = new Nube(await keys(key)); paint(); sync(); } else paint();
  if (sp) { UI.scr = 'cam'; if (CAT) paint(); say({ ok: 'Spotify quedó conectado en este celular.', no: 'Spotify no dio el permiso.', otra: 'Spotify volvió en otro navegador. Conéctalo desde la app instalada.' }[sp]); }
  const tick = () => { if (!document.hidden) sync(); };
  addEventListener('online', tick); document.addEventListener('visibilitychange', () => { if (document.hidden) lisStop(); tick(); }); setInterval(tick, 45000);
  addEventListener('hashchange', () => { const k = keyFrom(location.hash); if (k && k !== KEY) link(k); });
  addEventListener('resize', () => { if (UI.scr === 'vin' && !UI.open && CAT) paint(); });
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch((e) => console.error(e));
})();
