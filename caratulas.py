"""Carátulas de tus playlists para el cajón de vinilos de Inicio: un collage con las de sus canciones.

Las carátulas salen de tus propios archivos (la imagen que traen dentro); no se busca nada en internet y los
archivos solo se leen. El collage lo dibuja la ventana (no hace falta ninguna librería de imágenes) y aquí se
guarda, para no repetir el trabajo: se rehace solo si cambian las canciones de esa playlist.
"""
import base64
import hashlib
import json
import os
import re
import threading

import config

VERSION = 1  # subir si cambia la forma de armar el collage, para rehacerlos
MAX_BYTES = 2_000_000
_LOCK = threading.RLock()
_IDX = {"data": None}
_NAME = re.compile(r"[0-9a-f]{40}(-s)?\.jpg")


def _dir():
    return config.SUPPORT_DIR / "caratulas"


def _load():
    if _IDX["data"] is None:
        try:
            d = json.loads((_dir() / "indice.json").read_text("utf-8"))
        except (OSError, ValueError):
            d = {}
        _IDX["data"] = d if isinstance(d, dict) else {}
    return _IDX["data"]


def embedded(path):
    """La imagen que trae dentro el archivo (MP3, AIFF, WAV, FLAC, OGG, M4A) o None."""
    try:
        import mutagen
        from mutagen.id3 import ID3
        if str(path).lower().endswith(".mp3"):
            pics = ID3(path).getall("APIC")
            return bytes(pics[0].data) if pics else None
        f = mutagen.File(path)
        if f is None:
            return None
        if getattr(f, "pictures", None):
            return bytes(f.pictures[0].data)
        t = f.tags
        if t is None:
            return None
        if hasattr(t, "getall"):
            pics = t.getall("APIC")
            return bytes(pics[0].data) if pics else None
        if t.get("covr"):
            return bytes(t["covr"][0])
        if t.get("metadata_block_picture"):
            from mutagen.flac import Picture
            return bytes(Picture(base64.b64decode(t["metadata_block_picture"][0])).data)
    except Exception:
        pass
    return None


def kind(data):
    """Tipo de imagen por su contenido (None si no es una imagen que la ventana sepa mostrar)."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def signature(tracks):
    """Cambia si cambian las canciones que tienes de la playlist (no si solo se mudan de carpeta)."""
    names = sorted({os.path.basename(r["source"]) for r in tracks or [] if r.get("source")})
    return hashlib.sha1(f"{VERSION}\n".encode() + "\n".join(names).encode("utf-8", "replace")).hexdigest()


def spread(paths, slots=24):
    """Las canciones salteadas (una de cada tanto) para que el collage represente toda la playlist, no solo el principio."""
    paths = list(dict.fromkeys(paths))
    step = max(1, len(paths) // slots)
    return [p for i in range(step) for p in paths[i::step]]


def candidates(tracks, want=20, tries=45):
    """Archivos con carátula, sin repetir la misma imagen. La ventana escoge las 9 que de verdad se ven distintas."""
    rows = sorted((r for r in tracks or [] if r.get("source")), key=lambda r: r.get("pos", 0))
    out, seen = [], set()
    for p in spread([r["source"] for r in rows])[:tries]:
        d = embedded(p)
        if not d or not kind(d):
            continue
        h = hashlib.sha1(d).digest()
        if h not in seen:
            seen.add(h)
            out.append(p)
            if len(out) >= want:
                break
    return out


def small(name):
    """La miniatura (para la lista de la izquierda) de un collage."""
    return name[:-4] + "-s.jpg" if name else ""


def _drop(name):
    for f in (name, small(name)):
        if f and _NAME.fullmatch(f):
            (_dir() / f).unlink(missing_ok=True)


def _write(name, data):
    tmp = _dir() / f".{name}.tmp"
    tmp.write_bytes(data)
    os.replace(tmp, _dir() / name)


def current(pid, sig):
    """Nombre del collage guardado; '' si ya se sabe que no hay carátulas; None si hay que armarlo."""
    with _LOCK:
        e = _load().get(pid)
        if not e or e.get("s") != sig:
            return None
        f = e.get("f") or ""
        return f if not f or all((_dir() / x).is_file() for x in (f, small(f))) else None


def save(pid, sig, data, mini=b""):
    """Guarda el collage (JPEG; b'' = la playlist no tiene carátulas) y borra el anterior de esa playlist. -> nombre"""
    if data and any(kind(x) != "image/jpeg" or len(x) > MAX_BYTES for x in (data, mini)):
        raise ValueError("collage no válido")
    with _LOCK:
        idx, d = _load(), _dir()
        d.mkdir(parents=True, exist_ok=True)
        name = hashlib.sha1(f"{pid}\n{sig}".encode()).hexdigest() + ".jpg" if data else ""
        if data:
            _write(name, data)
            _write(small(name), mini)
        old = (idx.get(pid) or {}).get("f")
        idx[pid] = {"s": sig, "f": name}
        config.write_atomic(d / "indice.json", json.dumps(idx, ensure_ascii=False))
        if old and old != name:
            _drop(old)
        return name


def prune(alive):
    """Olvida los collages de playlists que ya no existen."""
    with _LOCK:
        idx = _load()
        gone = [p for p in idx if p not in alive]
        for p in gone:
            _drop(idx.pop(p).get("f") or "")
        if gone:
            config.write_atomic(_dir() / "indice.json", json.dumps(idx, ensure_ascii=False))
        return len(gone)


def file(name):
    """Ruta de un collage guardado (solo nombres de los que hace save)."""
    p = _dir() / str(name)
    return p if _NAME.fullmatch(str(name)) and p.is_file() else None
