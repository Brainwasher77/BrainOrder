"""BrainOrder Móvil: lo que va y viene entre este computador y tu celular.

El computador sube un catálogo cifrado (nombres de playlists y canciones, BPM, key, energía…; nunca la música ni las
rutas de tus archivos). El celular trabaja solo con esa copia, aunque no haya internet, y deja sus cambios en un buzón
cifrado. Aquí se recogen y se hacen con las mismas funciones de siempre (Historial, Deshacer, Spotify, programas de DJ).
Este archivo no conoce la ventana ni mueve nada: arma el catálogo, habla con la nube y traduce los cambios.
"""
import collections
import hashlib
import json
import os
import re
import ssl
import threading
import urllib.error
import urllib.request
from pathlib import Path

import cifrado
import config
import plataforma

URL = "https://brainorder.aurora773.workers.dev"  # la app del celular y su buzón (cfg «movil_url» la cambia)
CHUNK = 1_300_000  # la nube guarda los paquetes en trozos
FORMAT = 1
BIG = 20           # quitar más de tantas canciones de una vez se confirma en el computador
OPS = ("cls", "mv", "rm", "ord", "grp", "dup")
FEATURES = 2       # lo que entiende este computador: 2 = también grupos, repetidas y lo que el celular ya hizo en Spotify
_LOCK = threading.RLock()


class MovilError(Exception):
    pass


# ---------------------------------------------------------------- lo que se recuerda de la vinculación
def _file():
    return config.SUPPORT_DIR / "movil.json"


def load():
    with _LOCK:
        try:
            d = json.loads(_file().read_text("utf-8"))
        except (OSError, ValueError):
            d = {}
        return d if isinstance(d, dict) else {}


def save(d):
    with _LOCK:
        config.write_atomic(_file(), json.dumps(d, ensure_ascii=False))
        try:
            os.chmod(_file(), 0o600)  # trae la llave: solo tu usuario la lee
        except OSError:
            pass


def update(**kw):
    with _LOCK:
        d = load()
        d.update(kw)
        save(d)
        return d


def base_url(cfg):
    u = str(cfg.get("movil_url") or URL).strip().rstrip("/")
    return u if re.fullmatch(r"https://[a-z0-9.-]+(:\d+)?|http://(127\.0\.0\.1|localhost):\d+", u) else ""


def link_url(cfg, state):
    return f"{base_url(cfg)}/#k={state['key']}" if state.get("key") and base_url(cfg) else ""


def qr_svg(text):
    """El código QR como dibujo (un solo trazo), con su borde blanco."""
    import qrcodegen
    q = qrcodegen.QrCode.encode_text(text, qrcodegen.QrCode.Ecc.MEDIUM)
    n, b = q.get_size(), 3
    d = "".join(f"M{x + b} {y + b}h1v1h-1z" for y in range(n) for x in range(n) if q.get_module(x, y))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n + 2 * b} {n + 2 * b}" shape-rendering="crispEdges" '
            f'role="img" aria-label="Código QR para vincular el celular"><rect width="100%" height="100%" fill="#fff"/>'
            f'<path d="{d}" fill="#000"/></svg>')


# ---------------------------------------------------------------- la nube
class Cloud:
    """El buzón. Todo lo que sale de aquí va cifrado; la nube no tiene la llave."""

    def __init__(self, base, key):
        k = cifrado.derive(cifrado.unb64(key))
        self.base, self.box, self.token, self.enc = base, k["box"], k["token"], k["enc"]

    def _call(self, method, path="", data=None, timeout=40):
        req = urllib.request.Request(f"{self.base}/api/{self.box}{path}", method=method,
                                     data=data.encode("ascii") if isinstance(data, str) else data,
                                     headers={"Authorization": f"Bearer {self.token}", "User-Agent": "BrainOrder",
                                              "Content-Type": "text/plain"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            try:
                why = json.loads(e.read().decode("utf-8")).get("error")
            except Exception:
                why = None
            err = MovilError({"lleno": "La nube de BrainOrder Móvil está llena.",
                              "entrada": "La nube no reconoce este computador: vuelve a vincular el celular."}
                             .get(why, f"La nube respondió con un error ({e.code}). Se vuelve a intentar sola."))
            err.code = e.code
            raise err
        except (urllib.error.URLError, OSError, ssl.SSLError, ValueError) as e:
            config.log(f"BrainOrder Móvil sin conexión: {e!r}")
            err = MovilError("Sin conexión con la nube. Se vuelve a intentar sola.")
            err.code = 0
            raise err

    def _json(self, *a, **k):
        return json.loads(self._call(*a, **k))

    def create(self):
        return self._json("PUT")

    def status(self):
        return self._json("GET")

    def destroy(self):
        return self._json("DELETE")

    def put(self, name, raw):
        """Sube un paquete. La versión sale del contenido: si no cambió, la versión es la misma."""
        v = hashlib.sha256(raw).hexdigest()[:16]
        text = cifrado.seal(self.enc, raw, f"{name}:{v}", compress=True)
        parts = [text[i:i + CHUNK] for i in range(0, len(text), CHUNK)]
        for i, p in enumerate(parts):
            self._call("PUT", f"/paquete/{name}?v={v}&i={i}", p, timeout=120)
        self._call("POST", f"/paquete/{name}?v={v}&n={len(parts)}", b"")
        return v

    def changes(self):
        """Los cambios que mandó el celular, en orden. Los que no abren (otra llave, dañados) se saltan."""
        out, bad, since = [], [], 0
        while True:
            r = self._json("GET", f"/cambios?desde={since}")
            for c in r["cambios"]:
                since = c["seq"]
                try:
                    op = json.loads(cifrado.unseal(self.enc, c["datos"], "cambio:" + c["id"]))
                    out.append({**op, "id": c["id"]} if clean_op(op) else None)
                except ValueError:
                    out.append(None)
                if out[-1] is None:
                    out.pop()
                    bad.append(c["id"])
            if not r.get("mas"):
                break
        return out, bad

    def _ids(self, what, ids):
        got = []
        for i in range(0, len(ids), 200):
            got += self._json("POST", f"/cambios/{what}", json.dumps(ids[i:i + 200]).encode()).get("tomados") or []
        return got

    def take(self, ids):
        return set(self._ids("tomar", ids))

    def release(self, ids):
        self._ids("soltar", ids)

    def done(self, ids):
        self._ids("listo", ids)


def clean_op(op):
    """Un cambio bien formado. (Viene cifrado con tu llave, pero igual se revisa todo lo que entra.)"""
    if not isinstance(op, dict) or op.get("k") not in OPS:
        return False
    txt = lambda k, need=True: isinstance(op.get(k), str) and len(op[k]) <= 200 and (bool(op[k]) or not need)
    need = {"cls": ("t", "to"), "mv": ("t", "from", "to"), "rm": ("t", "from"), "ord": ("t", "from"), "grp": ("from",), "dup": ("t", "to")}[op["k"]]
    return all(txt(k) for k in need) and (op["k"] != "ord" or txt("after", False)) and \
        (op["k"] != "grp" or (txt("to", False) and len(op["to"]) <= 60 and op["to"].isprintable())) and \
        isinstance(op.get("n", 0), int) and 0 <= op.get("n", 0) < 1000


# ---------------------------------------------------------------- catálogo
def song_id(path):
    """Nombre de un archivo sin decir dónde está."""
    return "f" + hashlib.sha1(plataforma.path_key(path).encode("utf-8", "replace")).hexdigest()[:19]


def _artist(r):
    return ", ".join(r.get("artists") or [])


def _profile(rows):
    """Cómo es una playlist: artistas, géneros, BPM y energía de lo que ya tiene."""
    import biblioteca
    arts, gens = collections.Counter(), collections.Counter()
    bpm, en = [], []
    for x in rows:
        a = biblioteca.norm((x["artists"] or [""])[0])
        if a:
            arts[a] += 1
        if x["genre"]:
            gens[x["genre"].strip().lower()] += 1
        if x["bpm"]:
            bpm.append(x["bpm"])
        if x["energy"]:
            en.append(x["energy"])
    bpm.sort()
    n = len(bpm)
    return {"n": len(rows), "arts": arts, "gens": gens, "genn": sum(gens.values()),
            "bpm": (bpm[n // 10], bpm[min(n - 1, n * 9 // 10)]) if n >= 4 else None,
            "en": sum(en) / len(en) if len(en) >= 4 else None}


def suggest(song, profiles, top=3):
    """Hasta tres playlists para una canción suelta, con el porqué. profiles: {pid: _profile}"""
    import biblioteca
    a, g, b, e = biblioteca.norm(song.get("artist") or ""), (song.get("genre") or "").strip().lower(), song.get("bpm"), song.get("energy")
    out = []
    for pid, p in profiles.items():
        if not p["n"]:
            continue
        pts, why, more = 0.0, [], []
        k = p["arts"].get(a, 0) if a else 0
        if k:
            pts += 2 + min(2.0, k / 3) + k / p["n"]
            why.append("Mismo artista")
        share = p["gens"].get(g, 0) / p["genn"] if g and p["genn"] else 0
        if share >= 0.1:
            pts += 4 * share
            why.append("Mismo género")
        if pts < 0.4:  # el BPM o la energía solos no bastan: le quedarían a cualquier playlist
            continue
        if b and p["bpm"]:
            lo, hi = p["bpm"]
            if any(lo - 1 <= x <= hi + 1 for x in (b, b * 2, b / 2)):
                pts += 1
                more.append(f"{round(lo)}–{round(hi)} BPM" if round(lo) != round(hi) else f"{round(lo)} BPM")
        if e and p["en"] and abs(e - p["en"]) <= 1:
            pts += 0.5
            more.append("energía parecida")
        why = (why[:1] + more[:1]) if more else [why[0]] + [w[0].lower() + w[1:] for w in why[1:2]]
        out.append((-pts, pid, " · ".join(why)))
    return [[pid, w] for _, pid, w in sorted(out)[:top]]


def catalog(analysis, groups, loose, editable, facts, results, can_order=lambda a: True, mine=lambda a: False,
            dups=None, news=(), client_id=""):
    """El catálogo para el celular (un diccionario listo para JSON, sin rutas de archivos).
    loose: canciones sin playlist [{path, artist, title}]. editable(pl) -> ¿se le pueden agregar y quitar canciones?
    mine(pl) -> ¿es tuya y de Spotify? dups: lo de dups_scan(). news: ids de playlists nuevas. client_id: de tu app de Spotify.
    can_order(pl) -> ¿se le puede cambiar el orden desde aquí? facts(ruta) -> {bpm, key, energy, genre}. results: lo que pasó con los cambios que mandó el celular."""
    songs, index, pls, profiles = [], {}, [], {}
    none = {"bpm": None, "key": None, "energy": None, "genre": None}
    for a in analysis or []:
        if a.get("pending") or a.get("ignored"):
            continue
        rows, prof, miss = [], [], 0
        for r in a.get("tracks") or []:
            src = r.get("source")
            f = (facts(src) if src else None) or none
            miss += not src
            prof.append({"artists": r.get("artists"), **f})
            i = index.get(r.get("id"))
            if i is None:
                i = index[r.get("id")] = len(songs)
                songs.append([str(r.get("id") or ""), r.get("name") or "", _artist(r), _num(f["bpm"]), f["key"] or "",
                              _num(f["energy"]), f["genre"] or "", 1 if src else 0])
            elif src and not songs[i][7]:
                songs[i][3:] = [_num(f["bpm"]), f["key"] or "", _num(f["energy"]), f["genre"] or "", 1]
            rows.append(i)
        edit = bool(editable(a))
        pls.append({"i": a["id"], "n": a["name"], "g": groups.get(a["id"]) or "", "e": int(edit), "m": miss, "t": rows,
                    "o": int(edit and a["id"] != "liked" and bool(can_order(a))),
                    "s": int(bool(mine(a)))})
        if edit and a["id"] != "liked" and not a.get("list_only"):
            profiles[a["id"]] = _profile(prof)
    queue = []
    for s in loose or []:
        f = facts(s["path"]) or none
        queue.append({"i": song_id(s["path"]), "t": s.get("title") or Path(s["path"]).stem, "a": s.get("artist") or "",
                      "b": _num(f["bpm"]), "k": f["key"] or "", "e": _num(f["energy"]), "g": f["genre"] or "",
                      "s": suggest({**f, "artist": s.get("artist")}, profiles)})
    here = {p["i"] for p in pls}
    return {"v": FORMAT, "f": FEATURES, "dups": [dup_view(g) for g in (dups or [])[:150]],
            "news": [i for i in news if i in here], "sp": client_id or "", "pls": pls, "songs": songs, "queue": queue, "res": results or {}}


def _num(x):
    try:
        x = round(float(x), 1)
    except (TypeError, ValueError):
        return 0
    return int(x) if x == int(x) else x


def pack(cat):
    return json.dumps(cat, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


# ---------------------------------------------------------------- repetidas
def _dups_file():
    return config.SUPPORT_DIR / "movil_repetidas.json"


def dups_load():
    """La última revisión de repetidas: {"t": cuándo, "scan": lo de duplicados.scan con un nombre fijo por grupo}"""
    try:
        d = json.loads(_dups_file().read_text("utf-8"))
        return d if isinstance(d.get("scan"), dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def dups_save(scan, now):
    groups = []
    for g in scan.get("groups") or []:
        key = "d" + hashlib.sha1("\n".join(sorted(plataforma.path_key(f["path"]) for f in g["files"])).encode("utf-8", "replace")).hexdigest()[:19]
        groups.append({**g, "id": key})
    config.write_atomic(_dups_file(), json.dumps({"t": now, "scan": {**scan, "groups": groups}}, ensure_ascii=False))


def dup_alive(g):
    """¿Siguen ahí los mismos archivos? (si moviste, cambiaste o apartaste alguno, ese grupo ya no vale)"""
    try:
        return len(g["files"]) > 1 and all(os.path.getsize(f["path"]) == f["size"] for f in g["files"])
    except OSError:
        return False


def dup_view(g):
    """Un grupo de repetidas para el celular: qué es cada archivo, sin decir dónde está."""
    out = []
    for f in g["files"]:
        q = [(f.get("ext") or "").upper(), f"{f['bitrate']} kbps" if f.get("bitrate") else "", f"{f['size'] / 1e6:.1f} MB".replace(".", ",")]
        used = [str(x) for x in f.get("used_by") or []]
        info = ([f"{f['rb_cues']} cues"] if f.get("rb_cues") else []) + (["Mixed In Key"] if f.get("mik") else []) + \
            ([", ".join(used[:2]) + (f" y {len(used) - 2} más" if len(used) > 2 else "")] if used else ["En ninguna playlist"])
        out.append([song_id(f["path"]), " · ".join(x for x in q if x), " · ".join(info)])
    return {"i": g["id"], "t": g["song"], "k": 1 if g["kind"] == "identicos" else 0, "w": g.get("why") or "",
            "d": song_id(g["keep"]), "f": out}


# ---------------------------------------------------------------- de cambios del celular a órdenes de BrainOrder
def batches(ops):
    """Junta los cambios parecidos para hacerlos de una vez, sin alterar el resultado: las sueltas primero; cada «mover»
    o «quitar» se une a uno igual anterior solo si ninguno de por medio toca la misma canción; el orden va al final de
    cada tramo. -> [(tipo, clave, [ops])]"""
    out = []
    cls = [o for o in ops if o["k"] == "cls"]
    if cls:
        out.append(("cls", None, cls))
    extra = [(k, None, [o for o in ops if o["k"] == k]) for k in ("grp", "dup")]  # no se cruzan con los demás
    for o in ops:
        if o["k"] in ("cls", "grp", "dup"):
            continue
        key = (o["from"], o.get("to")) if o["k"] in ("mv", "rm") else o["from"]
        for b in reversed(out):
            if b[0] == o["k"] and b[1] == key and o["k"] != "ord" and not any(x["t"] == o["t"] for x in b[2]):
                b[2].append(o)
                break
            if b[0] == "ord" and b[1] == o["from"] and o["k"] == "ord":
                b[2].append(o)
                break
            if b[0] == "cls" or b[0] == "ord" or o["k"] == "ord" or any(x["t"] == o["t"] for x in b[2]):
                out.append((o["k"], key, [o]))
                break
        else:
            out.append((o["k"], key, [o]))
    return out + [b for b in extra if b[2]]


def find_row(pl, tid, n=0):
    """La fila n-ésima de esa canción en la playlist (como se ve en la lista)."""
    rows = [r for r in (pl or {}).get("tracks") or [] if r.get("id") == tid]
    return rows[min(n, len(rows) - 1)] if rows else None


def reorder(paths, moves):
    """paths: orden actual. moves: [(ruta, ruta de la que queda justo antes, o None si va de primera)]"""
    out = list(paths)
    for what, after in moves:
        if what not in out or what == after or (after is not None and after not in out):
            continue
        out.remove(what)
        out.insert(out.index(after) + 1 if after is not None else 0, what)
    return out


# ---------------------------------------------------------------- carátulas para el celular (las dibuja la ventana)
def covers_dir():
    return config.SUPPORT_DIR / "movil"


def cover_file(key, sig):
    return covers_dir() / (hashlib.sha1(f"{key}\n{sig}".encode("utf-8", "replace")).hexdigest() + ".jpg")


def covers_pack(items):
    """{clave: JPEG en base64} con las que ya están dibujadas. items: [(clave, firma)]"""
    import base64
    out = {}
    for k, sig in items:
        try:
            out[k] = base64.b64encode(cover_file(k, sig).read_bytes()).decode("ascii")
        except OSError:
            pass
    return out


def covers_parts(items):
    """Las carátulas repartidas en 16 paquetes fijos. items: [(clave, firma)] -> {nombre del paquete: {clave: JPEG}}"""
    by = {f"caratulas-{x}": [] for x in "0123456789abcdef"}
    for k, sig in items:
        by["caratulas-" + hashlib.sha1(k.encode("utf-8", "replace")).hexdigest()[0]].append((k, sig))
    return {name: covers_pack(part) for name, part in by.items()}


def covers_prune(items):
    keep = {cover_file(k, s).name for k, s in items}
    try:
        for f in covers_dir().glob("*.jpg"):
            if f.name not in keep:
                f.unlink(missing_ok=True)
    except OSError:
        pass
