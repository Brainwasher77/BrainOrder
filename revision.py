"""Revisión de tu configuración: ajustes que hacen que BrainOrder no se comporte como esperas, con su arreglo.

Solo propone: nada cambia hasta que marcas y aplicas (Reglas → Revisión). Nunca mueve archivos.
"""
import reglas
from plataforma import path_key

LOSSLESS = ("wav", "aiff", "flac")
BIG, SHARED = 400, 0.6  # playlist grande cuya música está casi toda en otras playlists (sin contar las listas)


def tips(cfg, analysis):
    """-> [{"id", "title", "why", "names": [...], "on": marcado por defecto}]"""
    rules, out = reglas.get(cfg), []
    pls = [p for p in analysis or [] if not p.get("pending")]
    ids = {p["id"]: p for p in analysis or []}
    order = rules["format_order"]
    if order and order.index("mp3") < min(order.index(f) for f in LOSSLESS if f in order):
        out.append({"id": "formats", "title": "Preferir WAV, AIFF y FLAC antes que MP3", "names": [], "on": True,
                    "why": "Hoy, entre dos copias iguales, el formato favorece al MP3."})
    # listas grandes que son la carpeta de canciones que también están en playlists más específicas
    count = {}
    modes = rules.get("playlist_mode") or {}
    real = [p for p in pls if not p.get("list_only") and modes.get(p["id"]) != "lista"]
    for p in real:
        for s in {r["source"] for r in p.get("tracks") or [] if r.get("source")}:
            count[s] = count.get(s, 0) + 1
    big = []
    for p in real:
        src = {r["source"] for r in p.get("tracks") or [] if r.get("source")}
        mine = {r["source"] for r in p.get("tracks") or [] if r.get("source") and r.get("dest_dir") == p.get("folder")}
        shared = sum(1 for s in mine if count[s] > 1)
        if len(src) >= BIG and mine and shared >= SHARED * len(mine) and not p.get("liked"):
            big.append((shared, p))
    big.sort(key=lambda x: -x[0])
    if big:
        out.append({"id": "big_lists", "title": "Usar estas playlists grandes como «Solo lista»", "on": False,
                    "names": [f"{p['name']} ({n} canciones irían a la carpeta de otra playlist)" for n, p in big],
                    "pids": [p["id"] for _, p in big],
                    "why": "Hoy guardan canciones que también están en playlists más específicas. Lo que solo está en ellas "
                           "se queda en su carpeta."})
    keep = [x for x in cfg.get("rb_keep") or [] if x in ids]
    if keep:
        out.append({"id": "keep", "title": "Volver a actualizar en Rekordbox las playlists en «dejar así»", "on": False,
                    "names": [ids[x]["name"] for x in keep], "pids": keep,
                    "why": "Lo nuevo de Spotify o Deezer no les llega en Rekordbox. Lo que tienen allá se conserva."})
    return out + _stale(cfg, analysis, ids)


def _stale(cfg, analysis, ids):
    if not analysis:
        return []
    out = []
    dead = [x for x in (cfg.get("rules") or {}).get("playlist_order") or [] if x not in ids]
    dead_k = [x for x in cfg.get("rb_keep") or [] if x not in ids]
    if dead or dead_k:
        out.append({"id": "dead", "title": "Limpiar ajustes de playlists que ya no existen", "names": [], "on": True,
                    "why": f"{len(dead)} puesto(s) en la prioridad y {len(dead_k)} en «dejar así»."})
    a = ((cfg.get("sources") or {}).get("archivos") or {})
    if a.get("enabled") and a.get("folder") and cfg.get("dest_root") and \
            path_key(a["folder"]) == path_key(cfg["dest_root"]) and \
            not any(p.get("source") == "archivos" for p in analysis):
        out.append({"id": "files_source", "title": "Apagar la fuente «Archivos exportados»", "names": [], "on": True,
                    "why": "Apunta a tu carpeta de música entera y no aporta ninguna playlist; un .csv suelto ahí "
                           "entraría como playlist."})
    return out


def apply(cfg, analysis, chosen):
    """chosen: {id: [pids] o True}. Cambia cfg. -> ids aplicados"""
    have = {t["id"]: t for t in tips(cfg, analysis)}
    ids = {p["id"] for p in analysis or []}
    rules = {**(cfg.get("rules") or {})}
    done = []
    for k, v in (chosen or {}).items():
        t = have.get(k)
        if not t or not v:
            continue
        pids = [x for x in t.get("pids") or [] if v is True or x in v]
        if k == "formats":
            cur = reglas.get(cfg)["format_order"]
            rules["format_order"] = [f for f in ("aiff", "wav", "flac") if f in cur] + \
                [f for f in cur if f not in LOSSLESS]
        elif k == "big_lists":
            rules["playlist_mode"] = {**(rules.get("playlist_mode") or {}), **{x: "lista" for x in pids}}
        elif k == "keep":
            cfg["rb_keep"] = [x for x in cfg.get("rb_keep") or [] if x not in pids]
        elif k == "dead":
            rules["playlist_order"] = [x for x in rules.get("playlist_order") or [] if x in ids]
            cfg["rb_keep"] = [x for x in cfg.get("rb_keep") or [] if x in ids]
        elif k == "files_source":
            src = {**(cfg.get("sources") or {})}
            src["archivos"] = {**src["archivos"], "enabled": False}
            cfg["sources"] = src
        done.append(k)
    cfg["rules"] = rules
    return done
