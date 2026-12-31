"""Escaneo de la música local y cruce con Spotify."""
import difflib
import heapq
import json
import threading
import os
import functools
import re
import unicodedata
from pathlib import Path

import reglas
from config import AUDIO_EXT, safe_name
from plataforma import path_key

try:
    import mutagen  # opcional: solo para archivos sin "Artista - Título" en el nombre
except Exception:  # pragma: no cover
    mutagen = None

# Palabras que no cambian la versión de una canción
NOISE = {"remaster", "remastered", "remasterizado", "remasterizada", "version", "versión", "original",
         "explicit", "clean", "mono", "stereo", "single", "album", "edition", "deluxe", "radio",
         "feat", "ft", "featuring", "with", "con", "prod", "by", "the", "and", "y", "of", "de"}
# Palabras que SÍ indican otra versión
VERSIONY = {"remix", "rmx", "mix", "edit", "live", "en", "vivo", "acoustic", "acustico", "vip",
            "bootleg", "dub", "instrumental", "acapella", "acap", "extended", "rework", "flip",
            "cover", "sped", "slowed", "club"}
UNKNOWN_ARTISTS = {"", "desconocido", "unknown", "unknown artist", "artista desconocido", "various artists", "va"}


# Deezer, Beatport, etc. escriben distinto que Spotify: apóstrofos curvos, letras sin forma ASCII…
_APOS = str.maketrans({"\u2019": "'", "\u2018": "'", "`": "'", "\u00b4": "'", "\u02bc": "'", "\u2032": "'"})
_TRANSLIT = str.maketrans({"ı": "i", "İ": "I", "ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D",
                           "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "þ": "th", "ð": "d"})
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}


def _norm_v1(s: str) -> str:
    """Normalización anterior a la 2.18.3 (para claves guardadas con ella, como «usar esta versión»)."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ").replace("$", "s")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@functools.lru_cache(maxsize=262144)  # función pura: se llama cientos de miles de veces por análisis
def norm(s: str) -> str:
    s = (s or "").translate(_APOS).translate(_TRANSLIT)
    s = re.sub(r"(\w)'(\w)", r"\1\2", s)          # Can't / Can’t -> cant · MC's -> MCs
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ").replace("$", "s")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\bpt\b", "part", s)                 # Pt. I == Part 1
    s = re.sub(r"\b(part|vol|chapter|chap)\s+(i{1,3}|iv|vi{0,3}|ix|x)\b",
               lambda m: f"{m.group(1)} {_ROMAN[m.group(2)]}", s)
    return re.sub(r"\s+", " ", s).strip()


def _strip_feat(t: str) -> str:
    return re.sub(r"\s*[\(\[]\s*(feat|ft|with|con)\b.*?[\)\]]", "", t, flags=re.I)


@functools.lru_cache(maxsize=262144)  # función pura: se llama cientos de miles de veces por análisis
def core_title(t: str) -> str:
    t = _strip_feat(t)
    t = re.sub(r"\s*[\(\[].*?[\)\]]", "", t)
    t = re.split(r"\s+[-–]\s+", t)[0]
    t = re.sub(r"\s+(feat|ft)\.?\s.*$", "", t, flags=re.I)
    return norm(t)


SAME_VERSION = re.compile(r"\b(radio\s+edit|radio\s+version|radio\s+mix|short\s+edit|single\s+(edit|version)|"
                          r"album\s+version|original\s+mix|clean\s+edit|\d+[\W_]*\s*edit)\b", re.I)


@functools.lru_cache(maxsize=262144)  # función pura: se llama cientos de miles de veces por análisis
def extras(t: str) -> frozenset:
    """Palabras de versión (remix, edit…) que tiene el título además del núcleo."""
    t = SAME_VERSION.sub(" ", _strip_feat(t))
    core = set(core_title(t).split())
    words = set(norm(t).split()) - core
    words = {w for w in words if w not in NOISE}
    return frozenset(words)


def version_diff(a: frozenset, b: frozenset) -> bool:
    """True si las palabras de versión indican grabaciones distintas (remix vs. no, Mix 1 vs Mix 2…).
    Los años (2005 Remaster) no cuentan."""
    d = a ^ b
    return bool(d & VERSIONY) or any(w.isdigit() and len(w) < 4 for w in d)


# ---------------- duración real de los archivos (con caché) ----------------
_DUR = {}
_DUR_FILE = [None]
_DUR_DIRTY = [False]


def load_durations(path):
    _DUR_FILE[0] = Path(path)
    try:
        _DUR.update(json.loads(Path(path).read_text("utf-8")))
    except Exception:
        pass


_DUR_LOCK = threading.Lock()


def save_durations():
    if _DUR_FILE[0] and _DUR_DIRTY[0]:
        with _DUR_LOCK:
            try:
                data = json.dumps(dict(_DUR))
                tmp = _DUR_FILE[0].with_name(f".{_DUR_FILE[0].name}.tmp")
                tmp.write_text(data, "utf-8")
                os.replace(tmp, _DUR_FILE[0])
                _DUR_DIRTY[0] = False
            except Exception:
                pass


def duration(path: str):
    """Duración en segundos (None si no se puede leer). Cacheada por ruta+tamaño+fecha."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = f"{st.st_size}:{int(st.st_mtime)}"
    c = _DUR.get(path)
    if c and c[0] == key:
        return c[1]
    d = None
    if mutagen:
        try:
            m = mutagen.File(path)
            if m and m.info and m.info.length:
                d = round(float(m.info.length), 1)
        except Exception:
            d = None
    _DUR[path] = [key, d]
    _DUR_DIRTY[0] = True
    return d


def file_isrc(path: str):
    """ISRC guardado en las etiquetas del archivo (Deezer, Beatport, tiendas lo traen). Cacheado como la duración."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = f"{st.st_size}:{int(st.st_mtime)}"
    ck = "isrc:" + path
    c = _DUR.get(ck)
    if c and c[0] == key:
        return c[1]
    v = None
    if mutagen:
        try:
            t = None
            if path.lower().endswith(".mp3"):
                try:  # solo las etiquetas: más rápido y funciona aunque el audio venga dañado
                    from mutagen.id3 import ID3
                    t = ID3(path)
                except Exception:
                    t = None
            if t is None:
                m = mutagen.File(path)
                t = m.tags if m is not None else None
            if t is not None:
                if hasattr(t, "getall"):  # MP3 / AIFF / WAV (ID3)
                    f = t.getall("TSRC")
                    v = str(f[0].text[0]) if f and f[0].text else None
                else:  # M4A, FLAC, OGG
                    x = t.get("isrc") or t.get("ISRC") or t.get("----:com.apple.iTunes:ISRC")
                    if x:
                        x = x[0]
                        v = x.decode("utf-8", "ignore") if isinstance(x, (bytes, bytearray)) else str(x)
        except Exception:
            v = None
    v = re.sub(r"[^A-Z0-9]", "", (v or "").upper()) or None
    if v and len(v) != 12:
        v = None
    _DUR[ck] = [key, v]
    _DUR_DIRTY[0] = True
    return v


_RULES = [dict(reglas.DEFAULTS)]


def configure(cfg):
    """Toma las reglas del usuario (tolerancias, formato preferido…)."""
    _RULES[0] = reglas.get(cfg)
    return _RULES[0]


def same_length(a, b):
    """Duraciones compatibles: misma grabación (tolerancia según Reglas; por defecto max(6 s, 3 %))."""
    if a is None or b is None:
        return True
    r = _RULES[0]
    return abs(a - b) <= max(float(r["dur_tol_s"]), float(r["dur_tol_pct"]) / 100 * max(a, b))


def same_take(a, b):
    """¿Dos duraciones son de la MISMA grabación? La misma regla que plataforma.same_recording (±REC_TOL s y,
    si no se sabe alguna, NO): lo que Unificar / Duplicados apartan, Recuperar lo reconoce como repetido. Con la
    tolerancia amplia de same_length, dos versiones distintas (radio edit y otra, 4,5 s de diferencia) se
    apartaban y Recuperar las devolvía: un bucle."""
    from plataforma import REC_TOL
    return bool(a and b and abs(a - b) <= REC_TOL)


# ---------------- carpetas con nombre equivalente ----------------
def folder_key(name: str) -> str:
    """'Stay High🌒' == 'Stay High', 'Clásica' == 'Clasica', "Gangsta's" == 'Gangstas'."""
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", n)


def _audio_count(d: Path) -> int:
    try:
        return sum(1 for f in os.scandir(d) if f.is_file() and Path(f.name).suffix.lower() in AUDIO_EXT)
    except OSError:
        return 0


def similar_folders(a: str, b: str) -> bool:
    ka, kb = folder_key(a), folder_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    if ka.startswith(kb) or kb.startswith(ka):  # «Rumba internacional» y «Rumba Internacional ADC» son otras
        return False
    return min(len(ka), len(kb)) >= 10 and difflib.SequenceMatcher(None, ka, kb).ratio() >= 0.92


def resolve_folder(dest_root: Path, playlist_name: str, _cache={}) -> Path:
    """Carpeta que corresponde a la playlist: si ya existe una con nombre equivalente
    (con/sin emoji, tildes o apóstrofes), usa la que más música tenga."""
    exact = dest_root / safe_name(playlist_name)
    try:
        subdirs = [d for d in dest_root.iterdir() if d.is_dir() and not d.name.startswith((".", "_"))]
    except OSError:
        return exact
    same = [d for d in subdirs if similar_folders(d.name, playlist_name)]
    if not same:
        return exact
    best = max(same, key=lambda d: (_audio_count(d), d == exact))
    if _audio_count(best) == 0 and exact.exists():
        return exact
    return best


def own_folders(items, parent_of):
    """Una carpeta por playlist: {id: carpeta}. items [{"id", "name", "folder"?}] en orden de prioridad;
    parent_of(item) -> carpeta donde va (la de su grupo). resolve_folder reconoce la carpeta aunque le falte el
    emoji o una tilde; si por eso dos playlists DISTINTAS («Tech House» y «Tech House ☀️») caían en la misma, se la
    queda la que se llama igual que la carpeta (o la de más prioridad) y las demás usan la suya, con su nombre."""
    fold = lambda s: unicodedata.normalize("NFC", str(s)).casefold()  # noqa: E731
    out, taken, claims = {}, set(), {}
    for p in items:
        if p.get("folder"):
            out[p["id"]] = p["folder"]
            taken.add(fold(path_key(p["folder"])))
        else:
            f = resolve_folder(parent_of(p), p["name"])
            claims.setdefault(fold(path_key(f)), []).append((p, f))
    rest = []
    for k, ps in claims.items():
        win = None
        if k not in taken:
            win = next((x for x in ps if fold(safe_name(x[0]["name"])) == fold(x[1].name)), ps[0])
            out[win[0]["id"]] = str(win[1])
            taken.add(k)
        rest += [x for x in ps if x is not win]
    for p, _ in rest:
        out[p["id"]] = str(Path(parent_of(p)) / safe_name(p["name"]))
    return out


def nopl_dir(cfg):
    """Carpeta de las canciones que no son de ninguna playlist."""
    mine = [d for d in cfg.get("noplaylist_dirs") or [] if os.path.isdir(d)]
    if mine:
        return str(mine[0])
    root = Path(cfg["dest_root"])
    try:
        for d in root.iterdir():
            if d.is_dir() and re.sub(r"[^a-z]", "", d.name.lower()) in ("sinplaylist", "sinplaylists", "noplaylist"):
                return str(d)
    except OSError:
        pass
    return str(root / "_Sin Playlist")


_AND = re.compile(r"\b(y|e|x|und|et|vs|feat|ft|featuring|with|con)\b")


@functools.lru_cache(maxsize=262144)  # función pura: se llama cientos de miles de veces por análisis
def _artist_forms(s):
    """'alexis y fido' -> {'alexis and fido', 'alexisandfido'}: 'y', '&', 'x'… cuentan igual y sin espacios."""
    a = re.sub(r"\s+", " ", _AND.sub("and", s)).strip()
    return a, a.replace(" ", "")


def artist_ok(sp_artists, file_artist_norm: str) -> bool:
    if file_artist_norm in UNKNOWN_ARTISTS:
        return False
    fa, fa_ns = _artist_forms(file_artist_norm)
    for a in sp_artists:
        an = norm(a)
        if len(an) < 2:
            continue
        if an in file_artist_norm or file_artist_norm in an:
            return True
        aa, aa_ns = _artist_forms(an)
        if aa in fa or fa in aa or (len(aa_ns) >= 4 and (aa_ns in fa_ns or fa_ns in aa_ns)):
            return True  # «Alexis y Fido» = «Alexis & Fido» · «Audio Jack» = «Audiojack»
    return False


class LocalFile:
    __slots__ = ("path", "artist", "title", "core", "extras", "artist_n", "dir")

    def __init__(self, path: Path, artist: str, title: str):
        self.path = str(path)
        self.dir = str(path.parent)
        self.artist = artist
        self.title = title
        self.core = core_title(title)
        self.extras = extras(title)
        self.artist_n = norm(artist)


@functools.lru_cache(maxsize=262144)
def _parse_stem(stem):
    """«Artista - Título» del nombre (sin leer el archivo) o None si hay que mirar las etiquetas."""
    stem = re.sub(r"\s*\(\d+\)$", "", stem)  # "Canción (2)" -> copia duplicada
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        artist, title = artist.strip(), title.strip()
        if not re.fullmatch(r"\d{1,3}", artist):
            return artist, title
    return None


def parse_file(p: Path):
    p = p if isinstance(p, Path) else Path(p)
    hit = _parse_stem(p.stem)
    if hit is not None:
        return hit
    stem = re.sub(r"\s*\(\d+\)$", "", p.stem)
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        artist, title = artist.strip(), title.strip()
        # "01 - Canción.mp3" (álbum/EP): el número es la pista, no el artista
        tag_a = ""
        if mutagen:
            try:
                f = mutagen.File(str(p), easy=True)
                if f and f.tags:
                    tag_a = (f.tags.get("artist") or [""])[0]
                    title = (f.tags.get("title") or [title])[0] or title
            except Exception:
                pass
        folder = p.parent.name
        return (tag_a or (folder.split(" - ", 1)[0].strip() if " - " in folder else "")), title
    if mutagen:
        try:
            f = mutagen.File(str(p), easy=True)
            if f and f.tags:
                a = (f.tags.get("artist") or [""])[0]
                t = (f.tags.get("title") or [""])[0]
                if t:
                    return a, t
        except Exception:
            pass
    return "", stem


def walk_audio(root, excluder=None, keep=None):
    """Rutas de audio bajo root, respetando las exclusiones del usuario.
    keep(ruta) -> True: el archivo cuenta aunque lo deje fuera la duración mínima (versiones que aceptaste)."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")
                       and not (excluder and excluder.dir_excluded(os.path.join(dirpath, d)))]
        for fn in filenames:
            if fn.startswith(".") or os.path.splitext(fn)[1].lower() not in AUDIO_EXT:
                continue
            p = os.path.join(dirpath, fn)
            if not os.path.isfile(p):
                continue  # acceso directo roto: el archivo ya no existe
            if excluder and excluder.file_excluded(p, duration):
                if not (keep and not excluder.file_excluded(p) and keep(p)):
                    continue
            yield p


def _inside_any(path, roots):
    p = path_key(os.path.realpath(path))
    for r in roots:
        r = path_key(os.path.realpath(str(r)))
        if p == r or p.startswith(r.rstrip(os.sep) + os.sep):
            return True
    return False


def scan(roots, progress=None, excluder=None, keep=None):
    files = []
    seen = set()
    roots = list(roots)
    for ri, root in enumerate(roots):
        root = Path(root)
        if not root.exists():
            continue
        if progress:
            progress(f"Revisando tus carpetas: {root.name}…", 0.35 * ri / max(1, len(roots)))
        if excluder and excluder.dir_excluded(str(root)):
            continue
        for key in walk_audio(root, excluder, keep):
            if key in seen:
                continue
            seen.add(key)
            if os.path.islink(key) and _inside_any(os.path.realpath(key), roots):
                continue  # acceso directo a un archivo que ya se cuenta: no es otra copia de la canción
            p = Path(key)
            a, t = parse_file(p)
            files.append(LocalFile(p, a, t))
    return files


# Parecidos aproximados ya calculados (se conservan entre análisis de la misma sesión):
# {"known": núcleos de la biblioteca cuando se calculó, "memo": {núcleo buscado: {núcleo: similitud}}}
_FUZZY = {"known": set(), "memo": {}}
_FUZZY_LOCK = threading.Lock()
FUZZY_CUTOFF = 0.9


def _similar_all(core, candidates, cutoff=FUZZY_CUTOFF):
    """{núcleo: similitud} de los candidatos con similitud >= cutoff (mismo cálculo que difflib)."""
    L = len(core)
    lo, hi = int(L * 0.818), int(L * 1.2223) + 1  # con largos más distintos nunca llega a 0.9
    s = difflib.SequenceMatcher()
    s.set_seq2(core)
    out = {}
    for x in candidates:
        if not lo <= len(x) <= hi:
            continue
        s.set_seq1(x)
        if s.real_quick_ratio() >= cutoff and s.quick_ratio() >= cutoff:
            r = s.ratio()
            if r >= cutoff:
                out[x] = r
    return out


class Index:
    def __init__(self, files):
        self.by_core = {}
        for f in files:
            self.by_core.setdefault(f.core, []).append(f)
        self.cores = list(self.by_core)
        self.by_len = {}
        for c in self.cores:
            self.by_len.setdefault(len(c), []).append(c)
        # poner al día los parecidos ya calculados: solo se comparan los núcleos nuevos
        with _FUZZY_LOCK:
            now = set(self.cores)
            added, removed = now - _FUZZY["known"], _FUZZY["known"] - now
            memo = _FUZZY["memo"]
            if len(added) > 2000 or len(memo) * max(1, len(added)) > 3_000_000:
                memo.clear()  # cambió casi todo: se recalcula a medida que se necesite
            else:
                for q, m in memo.items():
                    for x in removed:
                        m.pop(x, None)
                    if added:
                        m.update(_similar_all(q, added))
            _FUZZY["known"] = now

    def _close(self, core, n=3):
        """Igual que difflib.get_close_matches(core, cores, n=3, cutoff=0.9), mucho más rápido:
        solo mira núcleos de largo compatible y recuerda lo calculado entre un análisis y otro."""
        with _FUZZY_LOCK:
            m = _FUZZY["memo"].get(core)
        if m is None:
            L = len(core)
            cands = (x for ln in range(int(L * 0.818), int(L * 1.2223) + 2) for x in self.by_len.get(ln, ()))
            m = _similar_all(core, cands)
            with _FUZZY_LOCK:
                _FUZZY["memo"][core] = m
        return [x for _, x in heapq.nlargest(n, ((r, x) for x, r in m.items()))]

    def find(self, track):
        """Todas las copias locales que corresponden al track de Spotify."""
        core = core_title(track["name"])
        ex = extras(track["name"])
        cands = list(self.by_core.get(core, []))
        if not cands and len(core) >= 4:
            for c in self._close(core):
                cands += self.by_core[c]
        out = []
        self.last_extras = ex
        tdur = (track.get("duration_ms") or 0) / 1000 or None
        for f in cands:
            if not artist_ok(track["artists"], f.artist_n):
                # nombre sin artista: aceptar solo si el título completo coincide exacto
                if not (f.artist_n in UNKNOWN_ARTISTS and norm(f.title) == norm(track["name"])):
                    continue
            fx = f.extras
            if (ex <= fx or fx <= ex) and not version_diff(ex, fx):
                # si cambian palabras como "radio edit"/"original mix", confirmar con la duración
                if tdur and (ex != fx or len(cands) > 1) and not same_length(tdur, duration(f.path)):
                    continue
                out.append(f)
        return out


def _rank(f: LocalFile):
    q = reglas.quality(f.path, _RULES[0])
    try:
        size = -os.path.getsize(f.path)
    except OSError:
        size = 0
    return (q, size)


def _is_mik(path):
    import armonia
    try:
        return bool(armonia.info(path).get("mik"))
    except Exception:
        return False


def _harm(src):
    """Key / energía / BPM del archivo (Mixed In Key u otro programa)."""
    if src is None:
        return {}
    import armonia
    h = armonia.info(src.path)
    return {"key": h.get("key"), "energy": h.get("energy"), "bpm": h.get("bpm"), "mik": h.get("mik")}


_LAST_IDX = [None]


def maybe_have(row):
    """¿Hay en tu música (último análisis) algo con el mismo título base y artista? Barato, sin leer audio."""
    idx = _LAST_IDX[0]
    if idx is None:
        return False
    return any(artist_ok(row.get("artists") or [], f.artist_n)
               for f in idx.by_core.get(core_title(row.get("name", "")), []))


def analyze(playlists, cfg, progress=None, alt=None):
    """Cruza playlists de Spotify con los archivos locales, sin duplicar archivos.

    Cada ARCHIVO tiene UN solo hogar: la carpeta de la playlist con más prioridad entre todas las que lo usan
    (por defecto Me gusta va de última), venga de Spotify, de Rekordbox o de una carpeta. Hasta la 2.60.1 el hogar se
    decidía por canción (ISRC o id) y el mismo archivo tenía dos: cada Organizar lo mudaba al otro.
    Las «Solo lista» van de últimas y las listas de trabajo (Grillas por revisar) nunca son hogar. Estados por fila:
      ok         -> el archivo está en su carpeta hogar
      elsewhere  -> ya lo tienes en otra carpeta; se usa ahí, no se copia
      inbox      -> está en descargas; Organizar lo MUEVE a su carpeta hogar
      missing    -> falta por descargar
    inbox_dups: descargas que repiten una canción que ya tienes (van a _duplicados).
    alt: {id: canción} lo que baja el link de Deezer de cada canción (deezer.targets()). Si la canción no
         aparece por su nombre pero sí tienes lo que baja ese link (otra versión, otra duración), se usa ese
         archivo: así no se te vuelve a dar un link para bajar algo que ya está (y que iría a _duplicados).
    """
    rules = configure(cfg)
    dest_root = Path(cfg["dest_root"])
    inbox = Path(cfg["inbox"])
    roots = [dest_root, inbox] + [Path(r) for r in cfg.get("library_roots", [])]
    skip = {str(inbox / cfg.get("inbox_done", "_organizadas")), str(inbox / "_duplicados"),
            str(dest_root / "_duplicados"), str(dest_root / "_Informes")}
    manual = cfg.get("version_links") or {}
    mkeys = {k for v in manual.values() for k in v}
    keep = (lambda p: norm(Path(p).stem) in mkeys) if mkeys else None
    files = [f for f in scan(roots, progress, reglas.Excluder(rules), keep)
             if not any(f.path.startswith(s + os.sep) for s in skip)]
    # archivos que aceptaste a mano y siguen en su sitio: cuentan aunque estén fuera de tus carpetas
    have = {f.path for f in files}
    for pths in (cfg.get("version_files") or {}).values():
        for p in pths:
            if p not in have and os.path.isfile(p) and not any(p.startswith(s + os.sep) for s in skip):
                a, t = parse_file(Path(p))
                files.append(LocalFile(Path(p), a, t))
                have.add(p)
    if progress:
        progress(f"{len(files)} archivos locales. Cruzando con Spotify…", 0.35)
    total_tracks = sum(len(p["tracks"]) for p in playlists) or 1
    done_tracks = 0
    idx = Index(files)
    _LAST_IDX[0] = idx
    alt = alt or {}
    # versiones que aceptaste a mano («usar esta versión»): {id de la canción: [nombre de archivo normalizado]}
    by_stem = {}
    if manual:
        for f in files:
            st = Path(f.path).stem
            for k in {norm(st), _norm_v1(st)}:  # claves guardadas con la normalización de antes
                by_stem.setdefault(k, []).append(f)
    # ISRC: el código de la grabación es el mismo en Spotify y en Deezer aunque el nombre del archivo
    # venga escrito distinto. Las descargas siempre se leen; el resto de tu música, solo si hace falta.
    isrc_idx, isrc_rest = {}, [None]
    inbox_pre = str(inbox) + os.sep
    for f in files:
        if f.path.startswith(inbox_pre):
            c = file_isrc(f.path)
            if c:
                isrc_idx.setdefault(c, []).append(f)

    def by_isrc(code, claimed):
        code = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
        if not code:
            return []
        if code not in isrc_idx and isrc_rest[0] is None:
            # una canción sin archivo por nombre: se leen (una vez, con caché) los ISRC del resto
            rest = {}
            if progress:
                progress("Revisando códigos ISRC de tu música…", 0.4)
            for g in files:
                if not g.path.startswith(inbox_pre) and g.path not in claimed:
                    c2 = file_isrc(g.path)
                    if c2:
                        rest.setdefault(c2, []).append(g)
            isrc_rest[0] = rest
        return list(isrc_idx.get(code, [])) + list((isrc_rest[0] or {}).get(code, []))
    claimed = set()
    inbox_s = str(inbox) + os.sep
    dest_s = str(dest_root) + os.sep

    # carpeta hogar de cada canción: la primera playlist según la prioridad que eligió el usuario
    # (por defecto: orden de Spotify y Me gusta al final)
    ordered = reglas.ordered_playlists(playlists, rules)
    # las playlists de una carpeta tuya (importadas) usan esa carpeta; las demás, la de tu carpeta de playlists
    folders = own_folders(ordered, lambda p: dest_root)
    lists = {pl["id"] for pl in playlists if reglas.list_only(rules, pl)}
    homes_pl = [pl for pl in ordered if pl["id"] not in lists]  # las que sí pueden ser hogar
    nopl = nopl_dir(cfg)
    # la misma canción puede venir de varias fuentes (Spotify, Deezer, archivos): se une por ISRC
    hk = lambda t: ("isrc:" + t["isrc"].upper()) if t.get("isrc") else t["id"]
    home, home_name = {}, {}
    for pl in homes_pl:
        folder = folders[pl["id"]]
        for t in pl["tracks"]:
            if hk(t) not in home:
                home[hk(t)], home_name[hk(t)] = folder, pl["name"]

    out = []
    for pl in playlists:
        folder_s = folders[pl["id"]]
        rows = []
        for pos, t in enumerate(pl["tracks"]):
            done_tracks += 1
            if progress and done_tracks % 20 == 0:
                progress(f"Cruzando canciones: {done_tracks}/{total_tracks}", 0.35 + 0.65 * done_tracks / total_tracks)
            matches = idx.find(t)
            for k in manual.get(t["id"]) or []:
                matches += [f for f in by_stem.get(k, []) if f not in matches]
            if t.get("isrc"):
                if matches:  # ya tiene archivo por nombre: solo se suman descargas con su mismo ISRC
                    isrc_hits = isrc_idx.get(re.sub(r"[^A-Z0-9]", "", t["isrc"].upper()), [])
                else:
                    isrc_hits = by_isrc(t["isrc"], claimed)
                matches += [f for f in isrc_hits if f not in matches]
            via = None
            a = alt.get(t["id"])
            if not matches and a and norm(a["for"]) == norm(f"{(t.get('artists') or [''])[0]} - {t['name']}"):
                matches = idx.find(a)  # lo que baja su link de Deezer: si ya lo tienes, es esta canción
                if matches:
                    via = f"{a['artists'][0]} - {a['name']}"
            claimed.update(f.path for f in matches)
            ex = extras(t["name"])
            # entre varias copias de la misma canción: la analizada con Mixed In Key primero (MIK no
            # vuelve a escribir en otra copia de algo que ya tiene en su colección)
            # empate total: la de duración más parecida; si no, por nombre (no según el orden en que el disco las entregue)
            tdur = (t.get("duration_ms") or 0) / 1000
            near = lambda f, tdur=tdur: (abs((duration(f.path) or tdur) - tdur) if tdur else 0, f.path)
            rank = lambda f, ex=ex, near=near: (f.extras != ex, not _is_mik(f.path), not f.path.startswith(dest_s)) + _rank(f) + near(f)
            hdir = home.get(hk(t))  # None: solo está en listas (ver abajo)
            in_inbox = [m for m in matches if m.path.startswith(inbox_s)]
            owned = [m for m in matches if m not in in_inbox]
            in_home = [m for m in owned if m.dir == hdir]
            dups = []
            if in_home:
                status, src = "ok", sorted(in_home, key=rank)[0]
                dups = in_inbox
            elif owned:
                # de varias copias, la que ya vive en la carpeta de esta playlist: si no, cada vuelta elegía otra
                # y Organizar las iba turnando de carpeta
                mine = lambda f, rank=rank: (rank(f)[0], f.dir != folder_s) + rank(f)
                status, src = "elsewhere", sorted(owned, key=mine)[0]
                dups = in_inbox
            elif in_inbox:
                ordered_in = sorted(in_inbox, key=rank)
                status, src = "inbox", ordered_in[0]
                dups = ordered_in[1:]
            else:
                status, src = "missing", None
            rows.append({
                "pos": pos,
                "id": t["id"],
                "name": t["name"],
                "artists": t["artists"],
                "album": t.get("album", ""),
                "url": t.get("url", ""),
                "isrc": t.get("isrc", ""),
                "duration_ms": t.get("duration_ms") or 0,
                "status": status,
                "source": src.path if src else None,
                "dest_dir": hdir,
                "home_name": home_name.get(hk(t), ""),
                "inbox_dups": [d.path for d in dups],
                **({"via_deezer": via} if via else {}),
                **({"added_at": t["added_at"]} if t.get("added_at") else {}),
                **({"year": t["year"]} if t.get("year") else {}),
                **_harm(src),
            })
        out.append({"id": pl["id"], "name": pl["name"], "folder": folder_s, "tracks": rows,
                    "liked": pl.get("liked", False), **({"list_only": True} if pl["id"] in lists else {})})
    _one_home(out, [pl["id"] for pl in homes_pl], folders, lists, nopl)
    if progress and done_tracks:
        progress(f"Cruzando canciones: {done_tracks}/{done_tracks} ✓", 1.0)
    save_durations()
    import armonia
    armonia.save()
    return out


def _one_home(out, order, folders, lists, nopl):
    """Un archivo, un hogar. Mira qué archivo usa cada fila y le pone a TODAS las filas de ese archivo la misma
    carpeta: la de la playlist con más prioridad que lo usa. Si solo está en listas, se queda donde está (salvo que
    esté en la carpeta de una lista: esas no son carpetas de música y va a la de «sin playlist»)."""
    by_id = {a["id"]: a for a in out}
    home = {}
    for pid in order:
        a = by_id.get(pid)
        for r in a["tracks"] if a else ():
            if r["source"]:
                home.setdefault(r["source"], (folders[pid], a["name"]))
    list_dirs = {path_key(folders[i]) for i in lists} - {path_key(f) for i, f in folders.items() if i not in lists}
    for a in out:
        for r in a["tracks"]:
            src = r["source"]
            if not src:
                if r["dest_dir"] is None:
                    r["dest_dir"], r["home_name"] = nopl, "Sin playlist"
                continue
            here = os.path.dirname(src)
            if src in home:
                r["dest_dir"], r["home_name"] = home[src]
            elif r["status"] == "inbox" or path_key(here) in list_dirs:
                r["dest_dir"], r["home_name"] = nopl, "Sin playlist"
            else:
                r["dest_dir"], r["home_name"] = here, os.path.basename(here)
            if r["status"] != "inbox":
                r["status"] = "ok" if path_key(here) == path_key(r["dest_dir"]) else "elsewhere"
