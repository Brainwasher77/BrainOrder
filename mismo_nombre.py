"""Dos archivos con el MISMO nombre y distinta duración: puede ser la misma canción o dos versiones.

Regla única (2.61.0) para Organizar, Acomodar carpetas y Juntar: si es la misma grabación, la que llega va a
_duplicados; si dura distinto (o no se puede leer la duración) NO se mueve, no se crea «Canción (2)» y se te
pregunta. Antes cada función hacía algo distinto: Organizar creaba «(2)» y las otras dos la apartaban.

Lo pendiente vive en cfg["name_conflicts"]: [{"src": la que espera, "other": la que ya está en la carpeta}].
"""
import os
from pathlib import Path

import biblioteca
from plataforma import path_key, same_file


def alive(cfg):
    """Pendientes que siguen siendo un choque (los dos archivos existen y se llaman igual)."""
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
    p, secs = Path(src), biblioteca.duration(src)
    tag = f"{int(secs // 60)}m{int(secs % 60):02d}s" if secs else "otra version"
    name, n = f"{p.stem} ({tag}){p.suffix}", 1
    while os.path.lexists(os.path.join(folder, name)):
        n += 1
        name = f"{p.stem} ({tag} {n}){p.suffix}"
    return name
