"""USB para tocar: lleva tus playlists de Rekordbox a una memoria, con una sola copia de cada canción.

En la USB queda:
  Contents/<grupo>/<playlist>/canción   la música, con las mismas carpetas que tu biblioteca
  PIONEER/                              lo que leen los CDJ / XDJ (playlists, grillas, ondas, cues, carátulas)
  _Serato_/Subcrates                    crates de Serato
  Listas/<grupo>/<playlist>.m3u8        listas con rutas relativas (Traktor, VirtualDJ, VLC…)
  PIONEER/*SETTING.DAT y tu imagen      ajustes de reproductores y mezcladoras (usb_ajustes)
  BrainOrder/                           registro, respaldos y lo que tocaste en el equipo

Reglas:
  - Tu biblioteca y Rekordbox solo se LEEN.
  - En la USB solo se borra lo que BrainOrder puso ahí y cuyo original sigue en tu computador.
  - Los cues y grillas que cambiaste en el equipo no se pisan (salvo que lo pidas).
  - La lista del equipo (export.pdb) se escribe al final y de una vez: si algo se corta, la anterior sigue sirviendo.
"""
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import usb_ajustes as AJ
import usb_pioneer as P
from config import CREDIT, log
from plataforma import native, path_key
from rekordbox_sync import RekordboxError

IS_WIN, IS_MAC = sys.platform.startswith("win"), sys.platform == "darwin"
HOT = {1: 1, 2: 2, 3: 3, 5: 4, 6: 5, 7: 6, 8: 7, 9: 8}  # djmdCue.Kind -> hot cue 1-8 (A-H)
MARGIN = 50 * 1024 * 1024
DBS = ("export.pdb", "exportExt.pdb", "exportLibrary.db", "exportSyncCore.db")
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class UsbError(RekordboxError):
    pass


class Stopped(UsbError):
    pass


# ---------------------------------------------------------------- memorias conectadas
def _diskutil(what):
    r = subprocess.run(["diskutil", "info", "-plist", str(what)], capture_output=True, timeout=15)
    return plistlib.loads(r.stdout) if r.returncode == 0 else {}


def judge(fs, scheme=""):
    """-> (se puede usar, aviso) según el formato de la memoria."""
    fs = (fs or "").lower()
    if any(x in fs for x in ("apfs", "ntfs")):
        return False, "Está en un formato que los equipos no leen. Hay que formatearla en FAT32."
    if "guid" in (scheme or "").lower():
        return True, "Está con esquema GUID; muchos equipos solo leen «Master Boot Record» (MBR)."
    if "exfat" in fs:
        return True, "Está en exFAT: los equipos nuevos la leen, los más viejos no. FAT32 sirve en todos."
    if "hfs" in fs:
        return True, "Está en formato de Mac: no la lee Windows. FAT32 sirve en todos."
    return True, ""


def volumes(skip=()):
    out = []
    if IS_MAC:
        for v in sorted(Path("/Volumes").iterdir()) if Path("/Volumes").is_dir() else []:
            try:
                if v.is_symlink() or not os.path.ismount(v):
                    continue
                d = _diskutil(v)
                if not d or d.get("BusProtocol") == "Disk Image" or not d.get("WritableVolume", True) and \
                        "ntfs" not in str(d.get("FilesystemType")).lower():
                    continue
                if d.get("Internal") and not (d.get("RemovableMedia") or d.get("Ejectable")):
                    continue
                whole = _diskutil(d["ParentWholeDisk"]) if d.get("ParentWholeDisk") else {}
                out.append((str(v), d.get("VolumeName") or v.name, d.get("FilesystemType") or "", whole.get("Content") or ""))
            except Exception as e:
                log(f"USB: no pude leer {v}: {e!r}")
    elif IS_WIN:
        import ctypes
        k = ctypes.windll.kernel32
        mask = k.GetLogicalDrives()
        for i in range(26):
            root = f"{chr(65 + i)}:\\"
            if not mask >> i & 1 or k.GetDriveTypeW(root) != 2:  # 2 = extraíble
                continue
            name, fs = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
            if k.GetVolumeInformationW(root, name, 261, None, None, None, fs, 261):
                out.append((root, name.value or root[:2], fs.value, ""))
    res = []
    for root, name, fs, scheme in out:
        if any(path_key(s).startswith(path_key(root).rstrip("/\\") + os.sep) for s in skip if s):
            continue  # el disco donde vive tu música no es una USB para tocar
        try:
            du = shutil.disk_usage(root)
        except OSError:
            continue
        ok, warn = judge(fs, scheme)
        res.append({"root": root, "name": name, "fs": fs, "free": du.free, "total": du.total, "ok": ok, "warn": warn})
    return res


def eject(root):
    if IS_MAC:
        r = subprocess.run(["diskutil", "eject", str(root)], capture_output=True, text=True, timeout=90)
        if r.returncode:
            raise UsbError("No pude expulsarla: algún programa la está usando. Ciérralo y vuelve a intentar.")
    elif IS_WIN:
        d = str(root)[:2]
        if not re.fullmatch(r"[A-Za-z]:", d):
            raise UsbError("No reconozco esa memoria.")
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"(New-Object -comObject Shell.Application).Namespace(17).ParseName('{d}').InvokeVerb('Eject'); "
                        "Start-Sleep 3"], timeout=60, creationflags=0x08000000)
        if os.path.exists(root):
            raise UsbError("Windows no la soltó todavía: ciérrala desde «Quitar hardware de forma segura».")


# ---------------------------------------------------------------- lo que hay en Rekordbox
def read_library(con, folder, skip=()):
    """Árbol, orden y datos de lo que cuelga de tu carpeta de Rekordbox. Solo lee."""
    rows = [(str(i), str(p), n or "", int(a or 0), s or 0) for i, p, n, a, s in con.execute(
        "SELECT ID, ParentID, Name, Attribute, Seq FROM djmdPlaylist WHERE COALESCE(rb_local_deleted, 0) = 0")]
    kids = defaultdict(list)
    for r in rows:
        kids[r[1]].append(r)
    top = next((r for r in kids["root"] if r[2] == folder and r[3] == 1), None)
    if top is None:
        raise UsbError(f"No encontré la carpeta «{folder}» en Rekordbox. Corre Organizar primero.")
    nodes = []

    def walk(pid, trail):
        for r in sorted(kids[pid], key=lambda x: x[4]):
            if r[3] not in (0, 1) or r[2] in skip:
                continue  # inteligentes: Rekordbox las calcula, no tienen canciones fijas
            nodes.append({"id": r[0], "parent": "" if pid == top[0] else pid, "name": r[2], "folder": r[3] == 1,
                          "trail": trail})
            if r[3] == 1:
                walk(r[0], trail + [r[2]])
    walk(top[0], [])
    lists = {n["id"] for n in nodes if not n["folder"]}
    ent = defaultdict(list)
    for pid, cid, no in con.execute(
            "SELECT PlaylistID, ContentID, TrackNo FROM djmdSongPlaylist WHERE COALESCE(rb_local_deleted, 0) = 0"):
        if str(pid) in lists:
            ent[str(pid)].append((no or 0, str(cid)))
    want = {c for v in ent.values() for _, c in v}

    def names(t, col="Name"):
        return {str(i): n for i, n in con.execute(f"SELECT ID, {col} FROM {t}")}
    art, alb, gen, lab, key = (names("djmdArtist"), names("djmdAlbum"), names("djmdGenre"), names("djmdLabel"),
                               names("djmdKey", "ScaleName"))
    cues = defaultdict(list)
    for cid, kind, a, b, com, col in con.execute(
            "SELECT ContentID, Kind, InMsec, OutMsec, Comment, ColorTableIndex FROM djmdCue "
            "WHERE COALESCE(rb_local_deleted, 0) = 0"):
        hot = HOT.get(int(kind or 0), 0)
        if str(cid) in want and a is not None and a >= 0 and (hot or not kind):
            cues[str(cid)].append({"hot": hot, "ms": int(a), "end": int(b) if b is not None and b > a else None,
                                   "comment": (com or "")[:100], "color": min(62, max(0, int(col or 0)))})
    tracks, by_path, same = {}, {}, {}
    for r in con.execute("""SELECT ID, FolderPath, Title, ArtistID, AlbumID, GenreID, LabelID, KeyID, BPM, Length,
            BitRate, BitDepth, SampleRate, Commnt, Rating, ReleaseYear, ColorID, DJPlayCount, StockDate, ReleaseDate,
            AnalysisDataPath, ImagePath FROM djmdContent WHERE COALESCE(rb_local_deleted, 0) = 0"""):
        cid, path = str(r[0]), r[1]
        if cid not in want or not path:
            continue
        k = path_key(native(path))
        if k in by_path:  # la misma canción dos veces en la colección: un solo archivo
            same[cid] = by_path[k]
            continue
        by_path[k] = cid
        tracks[cid] = {"path": path, "title": r[2] or os.path.splitext(os.path.basename(path))[0],
                       "artist": art.get(str(r[3])) or "", "album": alb.get(str(r[4])) or "",
                       "genre": gen.get(str(r[5])) or "", "label": lab.get(str(r[6])) or "",
                       "key": key.get(str(r[7])) or "", "bpm": r[8], "length": r[9], "bitrate": r[10],
                       "depth": r[11], "rate": r[12], "comment": r[13] or "", "rating": r[14], "year": r[15],
                       "color": r[16], "plays": r[17], "added": str(r[18] or "")[:10], "released": str(r[19] or "")[:10],
                       "anlz": r[20] or "", "image": r[21] or "", "cues": cues.get(cid, [])}
    entries = {}
    for pid, v in ent.items():
        ids = (same.get(c, c) for _, c in sorted(v, key=lambda x: x[0]))
        entries[pid] = list(dict.fromkeys(c for c in ids if c in tracks))
    return {"nodes": nodes, "entries": entries, "tracks": tracks}


def _chosen(lib, sel):
    """Nodos que van. sel = ids de playlists o de carpetas (una carpeta trae todo lo suyo, también lo que le
    agregues después); None = todo. Las carpetas que quedarían vacías no van."""
    by = {n["id"]: n for n in lib["nodes"]}
    keep = set()
    for n in lib["nodes"]:
        if n["folder"]:
            continue
        line, x = [], n
        while x:
            line.append(x["id"])
            x = by.get(x["parent"])
        if sel is None or any(i in sel for i in line):
            keep.update(line)
    return [n for n in lib["nodes"] if n["id"] in keep]


# ---------------------------------------------------------------- nombres en la USB
def _clean(name, limit=110):
    """Nombre válido en FAT32/exFAT, sin perder la extensión."""
    s = _BAD.sub("_", unicodedata.normalize("NFC", name or "")).strip().rstrip(". ")
    if len(s) > limit:
        stem, ext = os.path.splitext(s)
        ext = ext if len(ext) <= 6 else ""
        s = (stem if ext else s)[:limit - len(ext)].rstrip(". ") + ext
    return s or "_"


def _dest(path, root, taken):
    src = unicodedata.normalize("NFC", native(path))
    base = unicodedata.normalize("NFC", str(root or "")).rstrip("/\\")
    if base and path_key(src).startswith(path_key(base) + os.sep):
        parts = src[len(base) + 1:].replace("\\", "/").split("/")
    else:
        parts = ["Otras", os.path.basename(src)]
    if len(parts) > 6:
        parts = parts[:5] + parts[-1:]
    parts = [_clean(x, 60) for x in parts[:-1]] + [_clean(parts[-1])]
    rel, n = "/".join(["Contents"] + parts), 2
    stem, ext = os.path.splitext(rel)
    while rel.casefold() in taken:  # FAT no distingue mayúsculas
        rel, n = f"{stem} ({n}){ext}", n + 1
    taken.add(rel.casefold())
    return rel


# ---------------------------------------------------------------- registro en la USB
def _j(root, rel):
    return os.path.join(str(root), *rel.strip("/").split("/"))


def load(root):
    try:
        d = json.loads(Path(_j(root, "BrainOrder/usb.json")).read_text("utf-8"))
        files = d.get("files")
        if not isinstance(files, dict):
            return None
        for f in files.values():  # solo rutas dentro de Contents: el registro viene de una memoria que pudo tocar otro
            if not f["p"].startswith("Contents/") or ".." in f["p"].split("/") or "\\" in f["p"]:
                return None
        for a in [f.get("a") for f in files.values() if f.get("a")] + d.get("old", []):
            if not re.fullmatch(r"PIONEER/USBANLZ/P[0-9A-F]{3}/[0-9A-F]{8}/ANLZ\d{4}", a):
                return None
        return d
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _save(root, man):
    _write(_j(root, "BrainOrder/usb.json"), json.dumps(man, ensure_ascii=False).encode("utf-8"))


def _old_pdb(root):
    """-> (datos o None, está dañado)"""
    try:
        raw = Path(_j(root, "PIONEER/rekordbox/export.pdb")).read_bytes()
    except OSError:
        return None, False
    try:
        return P.read_pdb(raw), False
    except P.PdbError:
        return None, True


def _paths(nodes):
    """Playlists como «carpeta/playlist» para comparar lo que hay con lo que puso BrainOrder."""
    by = {n["id"]: n for n in nodes}
    out = []
    for n in nodes:
        if n["folder"]:
            continue
        t, p, hops = [n["name"]], by.get(n["parent"]), 0
        while p and hops < 20:
            t.insert(0, p["name"])
            p, hops = by.get(p["parent"]), hops + 1
        out.append("/".join(t))
    return out


# ---------------------------------------------------------------- qué hay que hacer
def _anlz_src(share, t):
    if not t["anlz"]:
        return {}
    base = os.path.splitext(os.path.join(str(share), *t["anlz"].replace("\\", "/").strip("/").split("/")))[0]
    out = {}
    for e in ("DAT", "EXT", "2EX"):
        try:
            st = os.stat(f"{base}.{e}")
            out[e] = (f"{base}.{e}", st.st_size, int(st.st_mtime))
        except OSError:
            pass
    return out


def _stem(cid, f):
    """Dónde quedó el análisis de una canción (sin extensión). Sin «a»: USB hecha con la 2.63.0, que usaba una
    carpeta que los equipos no encontraban."""
    if f.get("a"):
        return f["a"]
    h = hashlib.md5(cid.encode()).hexdigest()
    return f"PIONEER/USBANLZ/P{h[:3].upper()}/{h[3:11].upper()}/ANLZ0000"


def _marks(root, stem):
    h = hashlib.md5()
    for e in ("DAT", "EXT"):
        try:
            h.update(P.marks(Path(_j(root, f"{stem}.{e}")).read_bytes()))
        except OSError:
            return None
    return h.hexdigest()


def _own_cues(root, stem, path):
    try:
        raw = Path(_j(root, stem + ".DAT")).read_bytes()
    except OSError:
        return False
    return P.has_cues(raw) and dict(P.tags(raw)).get(b"PPTH") == P._ppth(path)


def plan(lib, root, music_root, share, sel=None, progress=None, extra=None):
    """Compara lo elegido con lo que hay en la USB. No escribe nada.
    extra: {"src": ajustes de Rekordbox o None, "logo": huella de tu imagen como carátula o ""}"""
    man = load(root)
    old = (man or {}).get("files", {})
    nodes = _chosen(lib, None if sel is None else set(sel))
    need = list(dict.fromkeys(c for n in nodes if not n["folder"] for c in lib["entries"].get(n["id"], [])))
    stems = {_stem(c, f): c for c, f in old.items()}  # dos rutas pueden caer en la misma carpeta: ANLZ0000, ANLZ0001…
    taken, items, missing, anlz, edited, add, plain = set(), {}, [], [], [], 0, 0
    for i, cid in enumerate(sorted(need, key=lambda c: (c not in old, c))):  # las que ya están conservan su nombre
        if progress and i % 500 == 0:
            progress(f"Comparando con la USB {i}/{len(need)}…", i / max(1, len(need)))
        t = lib["tracks"][cid]
        try:
            st = os.stat(native(t["path"]))
        except OSError:
            missing.append(cid)
            continue
        rel, o = _dest(t["path"], music_root, taken), old.get(cid)
        it = {"p": rel, "s": st.st_size, "m": int(st.st_mtime), "src": t["path"]}
        same = bool(o) and o.get("s") == it["s"] and abs(o.get("m", 0) - it["m"]) <= 2
        have = same and _size(_j(root, o["p"])) == it["s"]
        if not have:  # quizá quedó copiada en una pasada que se cortó
            fst = _stat(_j(root, rel))
            have = bool(fst) and fst.st_size == it["s"] and abs(fst.st_mtime - it["m"]) <= 2
            it["do"] = "" if have else "copy"
        else:
            it["do"] = "" if o["p"] == rel else "move"
        d, k = P.anlz_dir("/" + rel), 0
        if o and os.path.dirname(_stem(cid, o)) == d:
            it["a"] = _stem(cid, o)
        else:
            while stems.get(f"{d}/ANLZ{k:04d}", cid) != cid:
                k += 1
            it["a"] = f"{d}/ANLZ{k:04d}"
            stems[it["a"]] = cid
        src = _anlz_src(share, t)
        plain += "DAT" not in src
        it["sig"] = hashlib.md5(repr((sorted((e, x[1], x[2]) for e, x in src.items()), t["cues"], rel)).encode()).hexdigest()
        if not o or o.get("sig") != it["sig"] or o.get("a") != it["a"] or \
                not os.path.exists(_j(root, it["a"] + ".DAT")):
            anlz.append(cid)
            now = _marks(root, _stem(cid, o)) if o and o.get("mk") else None
            if now and now != o["mk"]:
                edited.append(cid)
            elif it["a"] != (o or {}).get("a") and _own_cues(root, it["a"], "/" + rel):
                edited.append(cid)  # el equipo no tenía análisis, hizo el suyo y ahí le pusiste cues
                it["dev"] = it["a"]
            if not o:
                add += sum((x[1] // 32768 + 1) * 32768 for x in src.values())
        if it["do"] == "copy":
            add += (it["s"] // 32768 + 1) * 32768
        items[cid] = it
    # si una canción nueva va a ocupar el lugar de otra que se muda, la otra se copia de nuevo (así no se pisan)
    dest = {it["p"].casefold(): c for c, it in items.items() if it["do"]}
    for c, it in items.items():
        if it["do"] == "move" and dest.get(old[c]["p"].casefold(), c) != c:
            it["do"] = "copy"
            add += (it["s"] // 32768 + 1) * 32768
    gone = [c for c in old if c not in items]
    sure = {c for c in gone if os.path.exists(native(old[c].get("src") or "")) or
            (c in lib["tracks"] and os.path.exists(native(lib["tracks"][c]["path"])))}
    pdb, broken = _old_pdb(root)
    ours = set((man or {}).get("lists", []))
    alien = [p for p in _paths(pdb["nodes"]) if p not in ours] if pdb else []
    shape = _shape(lib, nodes, items)
    extra = extra or {}
    if extra.get("logo"):
        shape = hashlib.md5((shape + extra["logo"]).encode()).hexdigest()
    sets = AJ.plan(root, extra["src"]) if extra.get("src") else {"write": [], "kept": []}
    free = shutil.disk_usage(root).free
    big = [c for c in items if items[c]["do"] == "copy" and items[c]["s"] >= 4 * 2 ** 30]
    out = {"items": items, "nodes": nodes, "missing": missing, "anlz": anlz, "edited": edited, "gone": sorted(sure),
           "only_usb": [c for c in gone if c not in sure], "alien": alien, "broken": broken, "add": add, "free": free,
           "copy": [c for c in items if items[c]["do"] == "copy"], "move": [c for c in items if items[c]["do"] == "move"],
           "plain": plain, "big": big, "shape": shape, "known": bool(man), "when": (man or {}).get("when"),
           "lists": sum(not n["folder"] for n in nodes), "sets": sets}
    out["changes"] = bool(sets["write"] or out["copy"] or out["move"] or anlz or out["gone"] or pdb is None or
                          (man or {}).get("shape") != shape)
    return out


def _shape(lib, nodes, items):
    """Huella de playlists, orden y datos: si cambia hay que reescribir las listas."""
    h = hashlib.md5()
    for n in nodes:
        h.update(repr((n["trail"], n["name"], n["folder"], [c for c in lib["entries"].get(n["id"], []) if c in items])).encode())
    for c in sorted(items):
        t = lib["tracks"][c]
        h.update(repr((c, items[c]["p"], [t[k] for k in sorted(t) if k not in ("cues", "path", "anlz", "plays")])).encode())
    return h.hexdigest()


def _stat(p):
    try:
        return os.stat(p)
    except OSError:
        return None


def _size(p):
    s = _stat(p)
    return s.st_size if s else -1


# ---------------------------------------------------------------- hacerlo
def _copy(src, dst, mtime, stop, tick):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    try:
        with open(src, "rb") as a, open(tmp, "wb") as b:
            while True:
                if stop():
                    raise Stopped("Paraste la copia. Lo que ya pasó queda en la USB; la próxima vez sigue desde ahí.")
                buf = a.read(4 * 1024 * 1024)
                if not buf:
                    break
                b.write(buf)
                tick(len(buf))
            b.flush()
            os.fsync(b.fileno())
        if os.path.getsize(tmp) != os.path.getsize(src):
            raise UsbError(f"La copia de «{os.path.basename(src)}» quedó incompleta. Revisa la USB.")
        os.utime(tmp, (mtime, mtime))
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _rm(root, rel, top):
    """Quita un archivo que puso BrainOrder y las carpetas que queden vacías (nunca más arriba de top)."""
    p = _j(root, rel)
    for x in (p, os.path.join(os.path.dirname(p), "._" + os.path.basename(p))):  # «._» = compañero oculto del Mac
        try:
            os.unlink(x)
        except OSError:
            if x == p and os.path.exists(p):
                raise
    d = os.path.dirname(p)
    while len(d) > len(_j(root, top)):
        try:
            os.rmdir(d)
        except OSError:
            break
        d = os.path.dirname(d)


def _backup(root):
    src = [f for f in DBS if os.path.exists(_j(root, f"PIONEER/rekordbox/{f}"))]
    if not src:
        return
    bdir = Path(_j(root, "BrainOrder/respaldos"))
    dst = bdir / f"{datetime.now():%Y%m%d-%H%M%S}"
    dst.mkdir(parents=True, exist_ok=True)
    for f in src:
        shutil.copyfile(_j(root, f"PIONEER/rekordbox/{f}"), dst / f)
    # el primero (lo que había antes de BrainOrder) y los 3 últimos
    for o in sorted(x for x in bdir.iterdir() if x.is_dir() and re.fullmatch(r"\d{8}-\d{6}", x.name))[1:-3]:
        shutil.rmtree(o, ignore_errors=True)


def _history(root, pdb):
    n = 0
    for name, ids in (pdb or {}).get("history", []):
        paths = [pdb["tracks"][i]["path"].strip("/") for i in ids if i in pdb["tracks"]]
        if not paths:
            continue
        tag = hashlib.md5("\n".join([name] + paths).encode()).hexdigest()[:6]
        f = _j(root, f"BrainOrder/Historial/{_clean(name)} {tag}.m3u8")
        if not os.path.exists(f):
            _write(f, ("#EXTM3U\n" + "\n".join("../../" + p for p in paths) + "\n").encode("utf-8"))
            n += 1
    return n


def _ids(values, start=1):
    return {v: i for i, v in enumerate(dict.fromkeys(v for v in values if v), start)}


def _export(lib, pl, man, arts):
    """Datos para export.pdb. Los números de pista se conservan entre pasadas."""
    items, T = pl["items"], lib["tracks"]
    cut = lambda s: str(s or "").replace("\0", "")[:200]  # noqa: E731
    ar, ge = _ids(cut(T[c]["artist"]) for c in items), _ids(cut(T[c]["genre"]) for c in items)
    la, ke = _ids(cut(T[c]["label"]) for c in items), _ids(cut(T[c]["key"]) for c in items)
    al = _ids((cut(T[c]["album"]), ar.get(cut(T[c]["artist"]), 0)) if T[c]["album"] else None for c in items)
    today, tracks = f"{datetime.now():%Y-%m-%d}", []
    for c, it in sorted(items.items(), key=lambda x: man["files"][x[0]]["id"]):
        t = T[c]
        artist = ar.get(cut(t["artist"]), 0)
        tracks.append({"id": man["files"][c]["id"], "title": cut(t["title"]), "artist": artist,
                       "album": al.get((cut(t["album"]), artist), 0), "genre": ge.get(cut(t["genre"]), 0),
                       "label": la.get(cut(t["label"]), 0), "key": ke.get(cut(t["key"]), 0), "artwork": arts.get(c, 0),
                       "color": t["color"], "rating": t["rating"], "bpm": t["bpm"], "length": t["length"],
                       "bitrate": t["bitrate"], "rate": t["rate"], "depth": t["depth"], "size": it["s"],
                       "type": P.FILE_TYPES.get(it["p"].rsplit(".", 1)[-1].lower(), 0), "year": t["year"],
                       "plays": t["plays"], "comment": cut(t["comment"]), "added": t["added"], "released": t["released"],
                       "path": "/" + it["p"], "file": it["p"].rsplit("/", 1)[-1],
                       "anlz": f"/{it['a']}.DAT", "analyzed": today})
    num, order, nodes = {n["id"]: i for i, n in enumerate(pl["nodes"], 1)}, defaultdict(int), []
    for n in pl["nodes"]:
        nodes.append({"id": num[n["id"]], "parent": num.get(n["parent"], 0), "order": order[n["parent"]],
                      "folder": n["folder"], "name": cut(n["name"])})
        order[n["parent"]] += 1
    entries = [(num[n["id"]], [man["files"][c]["id"] for c in lib["entries"].get(n["id"], []) if c in items])
               for n in pl["nodes"] if not n["folder"]]
    flip = lambda d: [(i, v) for v, i in d.items()]  # noqa: E731
    return {"date": today, "tracks": tracks, "artists": flip(ar), "albums": [(i, v[0], v[1]) for v, i in al.items()],
            "genres": flip(ge), "labels": flip(la), "keys": flip(ke), "nodes": nodes, "entries": entries,
            "artwork": [(i, f"/{_art(i)}.jpg") for i in sorted(set(arts.values()))]}


def _art(i):
    return f"PIONEER/Artwork/{(i - 1) // 200 + 1:05d}/a{i}"


def _artwork(root, share, lib, items, man, logo=None):
    """Carátulas de Rekordbox (80 y 240 px). -> {canción: número}
    logo: tu imagen, para las canciones sin carátula o para todas (solo en la USB)."""
    ids, out = man.setdefault("arts", {}), {}
    nxt = max(ids.values(), default=0) + 1
    mine = 0
    if logo:
        mine = ids.get(logo["key"]) or nxt
        nxt = max(nxt, mine + 1)
        ids[logo["key"]] = mine
        _write(_j(root, _art(mine) + "_m.jpg"), logo["mid"])
        _write(_j(root, _art(mine) + ".jpg"), logo["small"])
    for c in items:
        img = lib["tracks"][c]["image"]
        if mine:
            out[c] = mine
        if not img or (logo and logo["mode"] == "todas"):
            continue
        stem = os.path.splitext(os.path.join(str(share), *img.replace("\\", "/").strip("/").split("/")))[0]
        i = ids.get(img)
        if i is None or not os.path.exists(_j(root, _art(i) + ".jpg")):
            try:
                small, mid = Path(stem + "_s.jpg").read_bytes(), Path(stem + "_m.jpg").read_bytes()
            except OSError:
                continue
            if i is None:
                i = ids[img] = nxt
                nxt += 1
            _write(_j(root, _art(i) + "_m.jpg"), mid)
            _write(_j(root, _art(i) + ".jpg"), small)
        out[c] = i
    return out


def _lists(root, lib, pl, man, parent):
    """Listas .m3u8 (rutas relativas) y crates de Serato. Quita las que ya no van, solo si las puso BrainOrder."""
    from destinos import serato
    made = {}
    crate = serato._crate_name
    made[f"_Serato_/Subcrates/{crate(parent)}.crate"] = serato.build_crate([])
    for n in pl["nodes"]:
        trail = n["trail"] + [n["name"]]
        name = "%%".join(crate(x) for x in [parent] + trail)
        if n["folder"]:
            made[f"_Serato_/Subcrates/{name}.crate"] = serato.build_crate([])
            continue
        ids = [c for c in lib["entries"].get(n["id"], []) if c in pl["items"]]
        made[f"_Serato_/Subcrates/{name}.crate"] = serato.build_crate([pl["items"][c]["p"] for c in ids])
        up, lines = "../" * len(trail), ["#EXTM3U", f"#PLAYLIST:{n['name']}", f"# {CREDIT}"]
        for c in ids:
            t = lib["tracks"][c]
            label = f"{t['artist']} - {t['title']}" if t["artist"] else t["title"]
            lines += [f"#EXTINF:{int(t['length'] or -1)},{label}".replace("\n", " "), up + pl["items"][c]["p"]]
        rel = "Listas/" + "/".join(_clean(x, 60) for x in trail) + ".m3u8"
        k = 2
        while rel in made:
            rel, k = f"{rel[:-5]} ({k}).m3u8", k + 1
        made[rel] = ("\n".join(lines) + "\n").encode("utf-8")
    for rel, data in made.items():
        p = _j(root, rel)
        if _size(p) != len(data) or Path(p).read_bytes() != data:
            _write(p, data)
    for rel in man.get("made", []):
        if rel not in made and re.match(r"(Listas|_Serato_/Subcrates)/", rel) and ".." not in rel.split("/"):
            _rm(root, rel, rel.split("/")[0])
    man["made"] = sorted(made)


def run(lib, pl, root, share, parent, name="", replace=False, use_rb=False, progress=None, stop=lambda: False,
        settings=None, use_set=False, logo=None):
    """Aplica el plan. replace: reemplazar playlists que no puso BrainOrder. use_rb: pisar cues hechos en el equipo.
    settings: ajustes de Rekordbox (usb_ajustes.source); use_set: pisar los que guardó un equipo; logo: usb_ajustes.logo."""
    say = progress or (lambda *a: None)
    if (pl["alien"] or pl["broken"]) and not replace:
        raise UsbError("La USB tiene playlists que no puso BrainOrder. Confirma si las reemplazo.")
    if pl["big"]:
        raise UsbError("Hay canciones de más de 4 GB: FAT32 no las acepta.")
    if not pl["items"]:
        raise UsbError("No hay canciones para pasar: elige al menos una playlist con música.")
    if pl["add"] + MARGIN > pl["free"]:
        raise UsbError(f"No cabe: necesito {(pl['add'] + MARGIN) / 1e9:.1f} GB y quedan {pl['free'] / 1e9:.1f} GB. "
                       "Quita algunas playlists o usa una memoria más grande.")
    man = load(root) or {"v": 1, "id": str(uuid.uuid4()), "files": {}, "lists": []}
    files, items, T = man["files"], pl["items"], lib["tracks"]
    nxt = max((f["id"] for f in files.values()), default=0) + 1
    total, done, t0 = sum(items[c]["s"] for c in pl["copy"]) or 1, [0], time.time()

    def tick(n):
        done[0] += n
        el = time.time() - t0
        left = f" · faltan unos {int(el / done[0] * (total - done[0]) / 60) + 1} min" if el > 20 else ""
        say(f"Copiando música {done[0] / 1e9:.1f} de {total / 1e9:.1f} GB{left}", 0.8 * done[0] / total)
    redo, stale = set(pl["anlz"]), []

    def note(c, **k):
        nonlocal nxt
        it, f = items[c], files.get(c)
        if f is None:
            f = files[c] = {"id": nxt}
            nxt += 1
        elif f.get("p") != it["p"]:
            stale.append(f["p"])
        f.update({"p": it["p"], "s": it["s"], "m": it["m"], "src": it["src"], **k})
    # 1) la música nueva (las que cambian de carpeta se dejan para el final: la lista vieja sigue sirviendo)
    for i, c in enumerate(pl["copy"], 1):
        _copy(native(T[c]["path"]), _j(root, items[c]["p"]), items[c]["m"], stop, tick)
        note(c)
        if i % 50 == 0:
            _save(root, man)
    for c in items:
        if items[c]["do"] == "" and (c not in files or files[c].get("src") != items[c]["src"]):
            note(c)
    _save(root, man)
    # 2) grillas, ondas y cues
    keep = set() if use_rb else set(pl["edited"])
    todo = [c for c in items if c in redo]
    for i, c in enumerate(todo):
        if i % 100 == 0:
            say(f"Grillas y cues {i}/{len(todo)}…", 0.8 + 0.12 * i / len(todo))
            if stop():
                _save(root, man)
                raise Stopped("Paraste la copia. Lo que ya pasó queda en la USB; la próxima vez sigue desde ahí.")
        new, path, was = items[c]["a"], "/" + items[c]["p"], _stem(c, files[c])
        if was != new and files[c].get("sig"):
            man.setdefault("old", []).append(was)  # se quita al final, cuando la lista nueva ya está escrita
        if c in keep:  # cambiaste sus cues o su grilla en el equipo: solo se actualiza la ruta
            if items[c].get("dev"):
                files[c].update(a=new, sig=items[c]["sig"], mk="equipo")
                continue
            for e in ("DAT", "EXT", "2EX"):
                p = Path(_j(root, f"{was}.{e}"))
                if p.exists():
                    _write(_j(root, f"{new}.{e}"), P.repath(p.read_bytes(), path))
            files[c].update(a=new, sig=items[c]["sig"])
            continue
        raw = {}
        for e, x in _anlz_src(share, T[c]).items():
            try:
                raw[e] = Path(x[0]).read_bytes()
            except OSError:
                pass
        out = P.build_anlz(path, T[c]["cues"], raw.get("DAT"), raw.get("EXT"), raw.get("2EX"))
        for e, data in out.items():
            _write(_j(root, f"{new}.{e}"), data)
        files[c].update(a=new, sig=items[c]["sig"], mk=hashlib.md5(P.marks(out["DAT"]) + P.marks(out["EXT"])).hexdigest())
    say("Carátulas…", 0.93)
    arts = _artwork(root, share, lib, items, man, logo)
    # 3) lo que cambió de carpeta y, enseguida, la lista del equipo
    say("Escribiendo las playlists…", 0.95)
    old, _ = _old_pdb(root)
    hist = _history(root, old)
    _backup(root)
    for c in pl["move"]:
        dst = _j(root, items[c]["p"])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.replace(_j(root, files[c]["p"]), dst)
        note(c)
    data = P.write_pdb(_export(lib, pl, man, arts))
    _write(_j(root, "PIONEER/rekordbox/export.pdb"), data)
    for f in DBS[1:]:  # describen lo de antes; ya quedaron en el respaldo y Rekordbox las vuelve a crear
        try:
            os.unlink(_j(root, f"PIONEER/rekordbox/{f}"))
        except FileNotFoundError:
            pass
    man["lists"] = _paths(pl["nodes"])
    _save(root, man)
    _lists(root, lib, pl, man, parent)
    sets = AJ.apply(root, settings, _write, force=use_set) if settings else 0
    # 4) lo que ya no va
    live = {f["p"].casefold() for c, f in files.items() if c not in pl["gone"]}
    for c in pl["gone"]:
        f = files.pop(c)
        if f["p"].casefold() not in live:
            _rm(root, f["p"], "Contents")
        man.setdefault("old", []).append(_stem(c, f))
    for rel in stale:
        if rel.casefold() not in live:
            _rm(root, rel, "Contents")
    used = {_stem(c, f) for c, f in files.items()}
    for a in set(man.pop("old", [])) - used:
        for e in ("DAT", "EXT", "2EX"):
            _rm(root, f"{a}.{e}", "PIONEER/USBANLZ")
    # 5) comprobar
    say("Comprobando la USB…", 0.98)
    bad = check(root)
    man.update(when=f"{datetime.now():%Y-%m-%d %H:%M}", shape=pl["shape"], name=name)
    if bad:
        man["shape"] = ""
    _save(root, man)
    log(f"USB {name}: {len(items)} canciones, {len(pl['copy'])} copiadas, {len(pl['gone'])} quitadas, {len(bad)} con problema")
    return {"tracks": len(items), "lists": pl["lists"], "copied": len(pl["copy"]), "moved": len(pl["move"]),
            "removed": len(pl["gone"]), "kept_cues": len(keep), "history": hist, "sets": sets, "bad": bad[:50], "id": man["id"]}


def check(root):
    """Lee la USB como lo haría un equipo: cada canción de la lista tiene su archivo y su análisis."""
    pdb, broken = _old_pdb(root)
    if pdb is None:
        return ["La lista de la USB no se puede leer" if broken else "Falta la lista de la USB"]
    bad = [t["title"] for t in pdb["tracks"].values()
           if _size(_j(root, t["path"])) <= 0 or _size(_j(root, t["anlz"])) <= 0 or
           os.path.dirname(t["anlz"]).strip("/") != P.anlz_dir(t["path"])]
    bad += [f"playlist {k}" for k, v in pdb["entries"].items() if any(i not in pdb["tracks"] for i in v)]
    return bad
