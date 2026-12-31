"""Dos archivos con el MISMO nombre y distinta duración: puede ser la misma canción o dos versiones.

Regla única (2.61.0) para Organizar, Acomodar carpetas y Juntar: si es la misma grabación, la que llega va a
_duplicados; si dura distinto (o no se puede leer la duración) NO se mueve, no se crea «Canción (2)» y se te
pregunta. Desde 2.66.2 también las descargas que se cruzan con una que ya tienes aunque el archivo se llame distinto. Antes cada función hacía algo distinto: Organizar creaba «(2)» y las otras dos la apartaban.

Lo pendiente vive en cfg["name_conflicts"]: [{"src": la que espera, "other": la que ya está en la carpeta}].
"""
import os
from pathlib import Path

import biblioteca
from plataforma import is_dup_dir, path_key, safe_file, same_file, same_recording


def alive(cfg):
    """Pendientes que siguen siendo un choque (los dos archivos existen y no son el mismo)."""
    out, seen = [], set()
    for c in cfg.get("name_conflicts") or []:
        s, o = c.get("src"), c.get("other")
        k = (path_key(s or ""), path_key(o or ""))
        if s and o and k not in seen and os.path.isfile(s) and os.path.isfile(o) and not same_file(s, o):
            seen.add(k)
            out.append({"src": s, "other": o})
    return out


def merged(cfg, pairs):
    """La lista con los choques nuevos sumados. Uno por archivo que espera (manda el más reciente)."""
    new = {path_key(s): {"src": str(s), "other": str(o)} for s, o in pairs or []}
    return [c for c in alive(cfg) if path_key(c["src"]) not in new] + list(new.values())


def info(path):
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    return {"path": path, "folder": Path(path).parent.name, "seconds": biblioteca.duration(path), "size": size,
            "ext": Path(path).suffix.lstrip(".").lower()}


def both_name(src, folder):
    """Nombre para guardar las dos: «Artista - Título (3m45s).mp3» (la duración la distingue; nada de «(2)»)."""
    p = Path(src)
    if not os.path.lexists(os.path.join(folder, p.name)):
        return p.name  # se llama distinto: cabe tal cual
    secs = biblioteca.duration(src)
    tag = f"{int(secs // 60)}m{int(secs % 60):02d}s" if secs else "otra version"
    name, n = f"{p.stem} ({tag}){p.suffix}", 1
    while os.path.lexists(os.path.join(folder, name)):
        n += 1
        name = f"{p.stem} ({tag} {n}){p.suffix}"
    return name


def mark(analysis, inbox):
    """Aparta de «por organizar» las descargas que Organizar no va a tocar porque duran distinto de la que ya tienes.
    Antes se prometía moverlas o apartarlas, no se movían y volvían a salir en cada vuelta. A la fila en descargas le
    pone "ask" (la que ya está en su carpeta); la repetida pasa de "inbox_dups" a "inbox_ask".
    -> [(descarga, la que ya tienes)]"""
    pre, pairs, memo = os.path.join(str(inbox), ""), {}, {}

    def clash(a, b):
        k = (a, b)
        if k not in memo:
            memo[k] = os.path.isfile(a) and os.path.isfile(b) and not same_file(a, b) and not same_recording(a, b)
        return memo[k]
    rows = [r for pl in analysis or [] for r in pl.get("tracks") or []]
    moving, apart = set(), set()
    for r in rows:
        src = r.get("source")
        if r.get("status") != "inbox" or not src or not r.get("dest_dir"):
            continue
        dst = os.path.join(str(r["dest_dir"]), safe_file(Path(src).name))
        if clash(src, dst):
            r["ask"] = dst
            pairs[src] = dst
        else:
            moving.add(src)
    for r in rows:  # una descarga que repite a dos canciones: si con alguna es la misma grabación, se aparta por esa
        keep = r.get("source")
        for d in r.get("inbox_dups") or []:
            if keep and not keep.startswith(pre) and not is_dup_dir(keep) and not clash(d, keep):
                apart.add(d)
    for r in rows:
        keep = r.get("source")
        if not keep or keep.startswith(pre) or is_dup_dir(keep):
            continue
        ask = [d for d in r.get("inbox_dups") or [] if clash(d, keep)]
        if ask:
            r["inbox_dups"] = [d for d in r["inbox_dups"] if d not in ask]
            wait = [d for d in ask if d not in moving and d not in apart]
            if wait:
                r["inbox_ask"] = wait
            for d in wait:
                pairs.setdefault(d, keep)
    return list(pairs.items())
