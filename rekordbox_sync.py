"""Replica las playlists de Spotify dentro de Rekordbox (carpeta 'Spotify' por defecto).

- Escribe directamente en master.db con pyrekordbox.
- Exige que Rekordbox esté cerrado.
- Hace copia de seguridad de master.db antes de cualquier cambio.
- Cada playlist queda con las canciones en el mismo orden que en Spotify
  (las que ya tienes, estén donde estén; un solo archivo aunque esté en varias playlists).
"""
import os
import shutil
from datetime import datetime
from pathlib import Path

from config import log

import plataforma
from plataforma import rb_path

RB_DIR = plataforma.rekordbox_dir()


class RekordboxError(Exception):
    pass


def rekordbox_running():
    """¿Rekordbox abierto? Usa la lista de procesos compartida (se consulta como mucho cada 2,5 s)."""
    def is_rb(line):
        return line.replace("\\", "/").rsplit("/", 1)[-1].lower() in ("rekordbox", "rekordbox.exe")
    hit = plataforma.any_process(is_rb)
    if hit is not None:
        return hit
    try:
        from pyrekordbox.utils import get_rekordbox_pid
        return bool(get_rekordbox_pid())
    except Exception:
        return False


def db_key():
    """Clave con la que Rekordbox cifra master.db (la misma que usa pyrekordbox)."""
    from pyrekordbox.utils import deobfuscate
    try:
        from pyrekordbox.masterdb.database import BLOB
    except ImportError:  # pyrekordbox 0.4
        from pyrekordbox.db6.database import BLOB
    return deobfuscate(BLOB)


def connect_ro(path=None):
    """Conexión de SOLO LECTURA a master.db, sin copiarlo (antes se copiaban ~200 MB en cada revisión).
    Rekordbox usa WAL: leer mientras está abierto es seguro y no lo bloquea."""
    from sqlcipher3 import dbapi2 as sq
    p = Path(path) if path else RB_DIR / "master.db"
    con = sq.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=5, check_same_thread=False)
    try:
        con.execute(f"PRAGMA key='{db_key()}'")
        con.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except Exception:
        con.close()
        raise
    return con


def backup():
    """Respaldo de master.db en UN archivo consistente. Si hay cambios aún en el diario (-wal) se usa la
    copia en línea de SQLite (incluye todo); si no, una copia normal del archivo (más rápida)."""
    src = RB_DIR / "master.db"
    if not src.exists():
        raise RekordboxError(f"No encontré la librería de Rekordbox en {src}")
    wal = src.with_name("master.db-wal")
    # si la librería no cambió desde el último respaldo, ese mismo sirve (antes cada «Quitar» copiaba toda la
    # librería otra vez y en pocos minutos los respaldos nuevos e idénticos sacaban a los viejos)
    try:
        changed = max(src.stat().st_mtime, wal.stat().st_mtime if wal.exists() else 0)
        olds = [b for b in RB_DIR.glob("master.backup.brainorder-*.db") if b.stat().st_size > 0]
        last = max(olds, key=_backup_stamp, default=None)
        if last is not None and _backup_stamp(last).timestamp() >= changed + 1:
            return last
    except OSError:
        pass
    dst = RB_DIR / f"master.backup.brainorder-{datetime.now():%Y%m%d-%H%M%S}.db"
    try:
        need = src.stat().st_size + (wal.stat().st_size if wal.exists() else 0)
        if shutil.disk_usage(RB_DIR).free < need * 1.2 + 50 * 1024 * 1024:
            raise RekordboxError("No hay espacio en el disco para respaldar la librería de Rekordbox "
                                 f"(necesito unos {need // (1024 * 1024)} MB libres). Libera espacio y vuelve a intentar.")
    except OSError:
        pass
    done = False
    if wal.exists() and wal.stat().st_size > 0:
        tmp = dst.with_name("." + dst.name + ".tmp")
        try:
            from sqlcipher3 import dbapi2 as sq
            s = connect_ro(src)
            d = sq.connect(str(tmp))
            try:
                d.execute(f"PRAGMA key='{db_key()}'")
                s.backup(d)
            finally:
                d.close()
                s.close()
            os.replace(tmp, dst)
            done = True
        except Exception as e:
            log(f"Respaldo en línea de Rekordbox falló ({e!r}); uso copia de archivos")
            try:
                os.unlink(tmp)
            except OSError:
                pass
    if not done:
        shutil.copy2(src, dst)
        if wal.exists() and wal.stat().st_size > 0:  # que el respaldo no pierda lo que estaba en el diario
            shutil.copy2(wal, dst.with_name(dst.name + "-wal"))
    # se conservan los 5 más recientes y, además, el PRIMERO de cada uno de los últimos 7 días: varias
    # operaciones seguidas ya no se llevan el respaldo de antes de empezar
    olds = sorted(RB_DIR.glob("master.backup.brainorder-*.db"), key=_backup_stamp)
    keep = set(olds[-5:])
    first_of_day = {}
    for b in olds:
        st = _backup_stamp(b)
        if (datetime.now() - st).days < 7:
            first_of_day.setdefault(st.date(), b)
    keep |= set(first_of_day.values())
    for old in [b for b in olds if b not in keep]:
        for f in (old, old.with_name(old.name + "-wal")):
            try:
                f.unlink()
            except OSError:
                pass
    return dst


def _backup_stamp(p):
    """Fecha del respaldo según su nombre (la fecha del archivo es la de master.db: copy2 la conserva)."""
    try:
        return datetime.strptime(p.name.split("-", 1)[1][:15], "%Y%m%d-%H%M%S")
    except (IndexError, ValueError):
        return datetime.fromtimestamp(0)


def recent_backup(minutes=60):
    """¿Hay un respaldo de BrainOrder hecho hace menos de X minutos? (el automático no repite 200 MB cada 5 min)"""
    newest = max((_backup_stamp(p) for p in RB_DIR.glob("master.backup.brainorder-*.db")), default=None)
    return bool(newest) and (datetime.now() - newest).total_seconds() < minutes * 60


def content_by_path(db, path):
    """La pista de la colección con esa ruta, aunque Rekordbox la haya guardado con barras de más
    («//Users/...»). Sin esto BrainOrder no la encontraba: al mover el archivo no corregía la ruta (y la
    canción quedaba perdida) y al sincronizar la agregaba otra vez."""
    want = rb_path(path)
    c = db.get_content(FolderPath=want).first()
    if c is not None or not want.startswith("/"):
        return c
    c = db.get_content(FolderPath="/" + want).first()
    if c is not None:
        return c
    try:  # último recurso: cualquier variante con barras repetidas
        from pyrekordbox.masterdb import models as M
    except ImportError:  # pyrekordbox 0.4
        from pyrekordbox.db6 import tables as M
    name = want.rsplit("/", 1)[-1]
    import os as _os
    same = (lambda a, b: a.lower() == b.lower()) if _os.name == "nt" else (lambda a, b: a == b)
    for x in db.query(M.DjmdContent).filter(M.DjmdContent.FileNameL == name):
        if x.FolderPath and same(rb_path(x.FolderPath), want):
            return x
    if _os.name == "nt":  # Windows: el nombre del archivo pudo cambiar solo de mayúsculas
        for x in db.query(M.DjmdContent).filter(M.DjmdContent.FileNameL.ilike(name)):
            if x.FolderPath and same(rb_path(x.FolderPath), want):
                return x
    return None


def _find_child(db, parent_id, name, attribute):
    for p in db.get_playlist(ParentID=parent_id, Name=name):
        if (p.Attribute or 0) == attribute:
            return p
    return None


def _our_tree(db, cfg, create=True):
    """La carpeta de BrainOrder (aunque le hayas cambiado el nombre en Rekordbox) y TODAS las playlists que
    tiene adentro, también las que metiste en subcarpetas. -> (carpeta, {id: {"name", "folder"}}, creada?)"""
    import rb_arbol
    import rb_cambios
    rows = rb_arbol.db_rows(db)
    name = cfg.get("rekordbox_folder") or "BrainOrder"
    rid, _n, _ren = rb_arbol.locate(rows, [name], list(rb_cambios.load_baseline()))
    root = db.get_playlist(ID=rid) if rid else None
    if root is None:
        if not create:
            return None, {}, False
        return db.create_playlist_folder(name), {}, True
    return root, rb_arbol.playlists(rows, rid), False


def _folder_chain(db, root, trail, create=True):
    """La subcarpeta trail (["Techno", "Hard"]) dentro de la carpeta de BrainOrder; se crea si falta.
    -> la carpeta (root si trail está vacío) o None si no existe y create=False."""
    cur = root
    for name in trail or []:
        nxt = _find_child(db, cur.ID, name, 1)
        if nxt is None:
            # «techno» y «Techno» son la misma carpeta
            nxt = next((p for p in db.get_playlist(ParentID=cur.ID)
                        if (p.Attribute or 0) == 1 and str(p.Name).casefold() == str(name).casefold()), None)
        if nxt is None:
            if not create:
                return None
            nxt = db.create_playlist_folder(name, parent=cur)
        cur = nxt
    return cur


def _place(db, root, pl, trail):
    """Mueve la playlist a su subcarpeta (grupo). -> id de la carpeta de donde salió, o None si ya estaba."""
    to = _folder_chain(db, root, trail)
    if str(pl.ParentID) == str(to.ID):
        return None
    old = str(pl.ParentID)
    db.move_playlist(pl, parent=to)
    return old


def _drop_empty(db, root, folder_ids):
    """Quita las subcarpetas que quedaron vacías al sacar sus playlists (solo dentro de la carpeta de
    BrainOrder; nunca la carpeta principal). -> cuántas se quitaron."""
    n, seen = 0, set()
    for fid in folder_ids or []:
        cur = db.get_playlist(ID=str(fid)) if fid else None
        while cur is not None and str(cur.ID) != str(root.ID) and (cur.Attribute or 0) == 1 \
                and str(cur.ID) not in seen:
            seen.add(str(cur.ID))
            if any(True for _ in db.get_playlist(ParentID=cur.ID)):
                break
            parent = cur.ParentID
            db.delete_playlist(cur)
            n += 1
            cur = db.get_playlist(ID=str(parent)) if parent and str(parent) != "root" else None
    return n


def place(cfg, jobs, progress=None):
    """Grupos como carpetas: lleva cada playlist a la subcarpeta de su grupo dentro de la carpeta de BrainOrder
    (creándola si falta) y quita las subcarpetas que queden vacías. jobs: [{"ref": id en Rekordbox, "trail":
    [subcarpetas]}] (trail vacío = suelta en la carpeta principal). Rekordbox cerrado y respaldo antes.
    -> {"moved", "folders_removed", "missing", "done": [refs], "backup"}"""
    try:
        from pyrekordbox import MasterDatabase as Rekordbox6Database
    except ImportError:
        from pyrekordbox import Rekordbox6Database
    if rekordbox_running():
        raise RekordboxError("Rekordbox está abierto. Ciérralo para pasar tus grupos a carpetas.")
    bk = backup()
    db = Rekordbox6Database(path=RB_DIR / "master.db")
    out = {"moved": 0, "folders_removed": 0, "missing": 0, "done": [], "backup": bk.name}
    try:
        root, inside, _m = _our_tree(db, cfg)
        left = []
        for i, j in enumerate(jobs, 1):
            pl = db.get_playlist(ID=str(j["ref"])) if j.get("ref") else None
            if pl is None or str(pl.ID) not in inside:
                out["missing"] += 1  # no está en la carpeta de BrainOrder: nada que mover (si nace, nace en su carpeta)
                out["done"].append(str(j.get("ref")))
                continue
            if progress:
                progress(f"Rekordbox {i}/{len(jobs)}: «{pl.Name}» → {' / '.join(j.get('trail') or []) or 'carpeta principal'}")
            old = _place(db, root, pl, j.get("trail") or [])
            if old is not None:
                left.append(old)
                out["moved"] += 1
            out["done"].append(str(j["ref"]))
        out["folders_removed"] = _drop_empty(db, root, left)
        db.commit()
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        log(f"Error pasando grupos a carpetas en Rekordbox: {e!r}")
        raise RekordboxError(f"No pude mover las playlists a sus carpetas en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
    log(f"Rekordbox: grupos como carpetas: {out['moved']} movida(s), {out['folders_removed']} carpeta(s) vacía(s) "
        f"quitada(s) (respaldo {bk.name})")
    return out


def _pick(inside, name, prefer=None, loose_only=True):
    """La playlist de BrainOrder dentro del árbol: la de la foto (prefer = su id, esté donde esté, también si la
    metiste en una subcarpeta) o, si no, una SUELTA con ese nombre. Nunca se casa por nombre con una playlist
    de tus subcarpetas: puede ser otra distinta que se llama igual (MGNO/Pop latino no es tu «Pop latino»)."""
    if prefer and str(prefer) in inside:
        return str(prefer)
    hits = [rid for rid, v in inside.items() if v["name"] == name and (not loose_only or not v["folder"])]
    return sorted(hits)[0] if hits else None


def _orphan_twin(inside, pl, base, pid_of, alive, taken, refs=None):
    """Antes de crear una playlist nueva: ¿ya hay una con ese nombre (en cualquier subcarpeta tuya) que no es
    de ninguna otra playlist viva de BrainOrder? Esa se usa (así no nace otra repetida, como pasaba con
    «Pop» o «Merengue» cuando la foto no la tenía). -> id o None"""
    key = twin_key(pl["name"])
    refs = refs or {}
    hits = []
    for rid, v in inside.items():
        if rid in taken or twin_key(v["name"]) != key:
            continue
        owner = refs.get(rid) or pid_of.get(rid) or (base.get(rid) or {}).get("pid")
        if owner and owner != pl["id"] and owner in alive:
            continue
        hits.append(rid)
    return sorted(hits)[0] if len(hits) == 1 else None


def _twins(db, root, inside, pid_of):
    """Playlists repetidas por el error de antes (la movías a una subcarpeta y Organizar volvía a crear una
    suelta): SOLO cuando las dos son la MISMA playlist de BrainOrder (mismo id en la foto). Se queda la de tu
    subcarpeta, se le suma lo que solo tenía la suelta y la suelta se quita. -> [ids quitados]"""
    out = []
    by_pid = {}
    for rid, v in inside.items():
        if pid_of.get(rid):
            by_pid.setdefault(pid_of[rid], []).append(rid)
    for _pid, ids in by_pid.items():
        loose = [r for r in ids if not inside[r]["folder"]]
        nested = [r for r in ids if inside[r]["folder"]]
        if not loose or not nested:
            continue
        keep = nested[0]
        kp = db.get_playlist(ID=keep)
        have = {str(s.ContentID) for s in kp.Songs}
        for r in loose:
            p = db.get_playlist(ID=r)
            if p is None:
                continue
            for s in sorted(p.Songs, key=lambda s: s.TrackNo or 0):
                if s.Content is not None and str(s.ContentID) not in have:
                    db.add_to_playlist(kp, s.Content)
                    have.add(str(s.ContentID))
            db.delete_playlist(p)
            out.append(r)
            inside.pop(r, None)
    return out


def _k(p):
    """Clave para comparar rutas (Rekordbox guarda «/» y a veces barras de más; Windows no distingue mayúsculas)."""
    k = rb_path(p or "")
    while "//" in k:
        k = k.replace("//", "/")
    return k.casefold() if os.name == "nt" else k


def merge_plan(current, desired, previous=None):
    """Rekordbox manda. current: rutas que hay ahora en la playlist de Rekordbox (en su orden); desired: las
    que BrainOrder quiere; previous: las que dejó BrainOrder la última vez (la foto; None si no hay).
      - lo que agregaste en Rekordbox se queda, aunque la plataforma no lo tenga;
      - lo que quitaste en Rekordbox NO vuelve a entrar;
      - lo que la plataforma quitó (estaba la última vez y ya no) sale;
      - lo nuevo de la plataforma entra al final;
      - el orden de Rekordbox no se toca.
    -> {"remove": [claves], "add": [claves en el orden de desired], "final": [rutas en el orden final]}"""
    cur_k = [_k(p) for p in current if p]
    des = {}
    for p in desired:
        des.setdefault(_k(p), p)
    prev = {_k(p) for p in previous} if previous is not None else set(cur_k)
    cur_set = set(cur_k)
    remove = {k for k in cur_k if k not in des and k in prev}
    add = [k for k in des if k not in cur_set and k not in prev]
    final = [p for p in current if p and _k(p) not in remove] + [des[k] for k in add]
    return {"remove": sorted(remove), "add": add, "final": final}


HOLD_REMOVE = 20  # quitar más canciones que esto de tus playlists de Rekordbox en un solo Organizar se pregunta antes


def _mass_removal(db, analysis, inside, base_ids, base_all, allowed):
    """Canciones que este Organizar quitaría de Rekordbox porque ya no están en la playlist de BrainOrder. Si entre todas
    pasan de HOLD_REMOVE casi siempre es una lectura incompleta y no algo que quisiste: no se quita ninguna y se pregunta.
    allowed: playlists donde ya dijiste que sí. -> {pid: {"pid", "name", "paths"}}"""
    out = {}
    for pl in analysis:
        rid = _pick(inside, pl["name"], base_ids.get(pl["id"]))
        playlist = db.get_playlist(ID=rid) if rid and pl["id"] not in allowed else None
        if playlist is None:
            continue
        cur = [rb_path(s.Content.FolderPath) for s in sorted(playlist.Songs, key=lambda s: s.TrackNo or 0) if s.Content]
        des = [r["source"] for r in pl["tracks"] if r["status"] in ("ok", "elsewhere") and r["source"]]
        gone = set(merge_plan(cur, des, (base_all.get(str(rid)) or {}).get("paths"))["remove"])
        paths = list(dict.fromkeys(p for p in cur if _k(p) in gone and os.path.isfile(plataforma.native(p))))
        if paths:
            out[pl["id"]] = {"pid": pl["id"], "name": pl["name"], "paths": [plataforma.native(p) for p in paths]}
    return out if sum(len(x["paths"]) for x in out.values()) > HOLD_REMOVE else {}


def _content_for(db, r, artist_id, stats):
    content = content_by_path(db, r["source"])
    if content is None:
        try:
            content = db.add_content(r["source"], Title=r["name"],
                                     ArtistID=artist_id(r["artists"][0] if r["artists"] else ""))
            stats["tracks_added"] += 1
        except (ValueError, OSError) as e:
            # una canción que no se puede agregar no frena a las demás (antes se cancelaba todo)
            log(f"Rekordbox no aceptó {r['source']}: {e}")
            if r["source"] not in stats.setdefault("rejected", []):
                stats["rejected"].append(r["source"])
            return None
    return content


def sync(analysis, cfg, progress=None):
    try:
        try:
            from pyrekordbox import MasterDatabase as Rekordbox6Database
        except ImportError:
            from pyrekordbox import Rekordbox6Database
    except Exception as e:
        raise RekordboxError(f"Falta pyrekordbox ({e}). Vuelve a correr el instalador.")
    if rekordbox_running():
        raise RekordboxError("Rekordbox está abierto. Ciérralo y vuelve a darle a Organizar.")

    bk = backup()
    if progress:
        progress(f"Respaldo creado: {bk.name}")
    path = RB_DIR / "master.db"
    try:
        db = Rekordbox6Database(path=path)
    except Exception as e:
        raise RekordboxError(f"No pude abrir la librería de Rekordbox: {e}")

    stats = {"playlists_created": 0, "playlists_updated": 0, "tracks_added": 0, "backup": bk.name}
    try:
        root, inside, made = _our_tree(db, cfg)
        if made:
            stats["playlists_created"] += 1
        base_ids, pid_of = {}, {}
        for rid, b in (cfg.get("_rb_base") or {}).items():
            if b.get("pid"):
                pid_of[str(rid)] = b["pid"]
                # la de una subcarpeta tuya manda sobre una suelta repetida
                if b["pid"] not in base_ids or (str(rid) in inside and inside[str(rid)]["folder"]):
                    base_ids[b["pid"]] = str(rid)
        gone = _twins(db, root, inside, pid_of)
        if gone:
            stats["twins_removed"] = len(gone)
            stats["twins_ids"] = gone

        artist_cache = {}

        def artist_id(name):
            if not name:
                return None
            if name not in artist_cache:
                a = db.get_artist(Name=name).first()
                if a is None:
                    a = db.add_artist(name)
                artist_cache[name] = a.ID
            return artist_cache[name]

        master = bool(cfg.get("rb_master", True))
        base_all = cfg.get("_rb_base") or {}
        analysis = [p for p in analysis if not p.get("pending")]  # sin analizar: no se tocan
        # playlists que manda Rekordbox (elegiste mantener tus cambios) o con cambios tuyos sin decidir
        skip = set(cfg.get("rb_keep") or []) | set(cfg.get("_rb_pending") or [])
        stats["skipped"] = [p["name"] for p in analysis if p["id"] in skip]
        analysis = [p for p in analysis if p["id"] not in skip]
        baseline = {}
        place_at = cfg.get("_rb_place") or {}  # {pid: [subcarpetas]} con grupos como carpetas
        left_dirs = []
        alive = set(cfg.get("_rb_alive") or ())
        rb_refs = {str(k): v for k, v in (cfg.get("_rb_refs") or {}).items()}
        taken = set()
        hold = _mass_removal(db, analysis, inside, base_ids, base_all, set(cfg.get("rb_allow_remove") or [])) if master else {}
        if hold:
            stats["held_remove"] = list(hold.values())
        for i, pl in enumerate(analysis, 1):
            if progress:
                progress(f"Rekordbox {i}/{len(analysis)}: {pl['name']}")
            desired, seen = [], set()
            for r in pl["tracks"]:
                if r["status"] in ("ok", "elsewhere") and r["source"] and r["source"] not in seen:
                    seen.add(r["source"])
                    desired.append(r)
            # dentro de la carpeta, donde la hayas puesto (también en una subcarpeta tuya): no se crea otra
            hit = _pick(inside, pl["name"], base_ids.get(pl["id"]))
            orphan = False
            if not hit and alive:
                hit = _orphan_twin(inside, pl, base_all, pid_of, alive, taken, rb_refs)
                orphan = bool(hit)
            if hit:
                taken.add(str(hit))
            playlist = db.get_playlist(ID=hit) if hit else None
            created = playlist is None
            trail = place_at.get(pl["id"])
            if created:
                # grupos como carpetas: la nueva nace dentro de la carpeta de su grupo
                parent = _folder_chain(db, root, trail) if trail else root
                playlist = db.create_playlist(pl["name"], parent=parent)
                inside[str(playlist.ID)] = {"name": pl["name"], "folder": list(trail or [])}
                stats["playlists_created"] += 1
            elif pl["id"] in place_at and \
                    [x.casefold() for x in inside.get(str(playlist.ID), {}).get("folder") or []] != \
                    [x.casefold() for x in trail or []]:
                old = _place(db, root, playlist, trail or [])
                if old is not None:
                    left_dirs.append(old)
                    stats["placed"] = stats.get("placed", 0) + 1
            songs = sorted(playlist.Songs, key=lambda s: s.TrackNo or 0)
            current = [rb_path(s.Content.FolderPath) if s.Content else None for s in songs]
            if master and not created:
                # Rekordbox manda: se conserva su orden y lo que hiciste ahí; solo entra lo nuevo de la
                # plataforma (al final) y sale lo que la plataforma quitó desde la última vez
                prev = (base_all.get(str(playlist.ID)) or {}).get("paths")
                if orphan:  # ya estaba en Rekordbox sin ser de BrainOrder: lo que tiene se queda
                    prev = []
                plan = merge_plan(current, [r["source"] for r in desired], prev)
                if pl["id"] in hold:  # son muchas: se quedan hasta que decidas (siguen en la foto para volver a preguntar)
                    plan["remove"] = []
                    new = set(plan["add"])
                    plan["final"] = [p for p in current if p] + [r["source"] for r in desired if _k(r["source"]) in new]
                baseline[str(playlist.ID)] = {"pid": pl["id"], "name": pl["name"],
                                              "paths": [plataforma.native(x) for x in plan["final"]]}
                if not plan["remove"] and not plan["add"]:
                    continue
                gone = set(plan["remove"])
                have = set()
                for song in songs:
                    if song.Content and _k(song.Content.FolderPath) in gone:
                        db.remove_from_playlist(playlist, song)
                    elif song.Content is not None:
                        have.add(str(song.Content.ID))
                by_key = {_k(r["source"]): r for r in desired}
                for key in plan["add"]:
                    r = by_key[key]
                    content = _content_for(db, r, artist_id, stats)
                    # nunca dos veces la misma pista (dos rutas que Rekordbox resuelve al mismo archivo, o dos
                    # canciones de la plataforma que caen en el mismo archivo): así nació «Champeta» con 17 repetidas
                    if content is not None and str(content.ID) not in have:
                        db.add_to_playlist(playlist, content)
                        have.add(str(content.ID))
                stats["playlists_updated"] += 1
                stats["kept_order"] = stats.get("kept_order", 0) + 1
                continue
            baseline[str(playlist.ID)] = {"pid": pl["id"], "name": pl["name"], "paths": [r["source"] for r in desired]}
            if current == [rb_path(r["source"]) for r in desired]:
                continue
            for song in list(playlist.Songs):
                db.remove_from_playlist(playlist, song)
            have = set()
            for r in desired:
                content = _content_for(db, r, artist_id, stats)
                if content is not None and str(content.ID) not in have:
                    db.add_to_playlist(playlist, content)
                    have.add(str(content.ID))
            stats["playlists_updated"] += 1
        if left_dirs:
            stats["folders_removed"] = _drop_empty(db, root, left_dirs)
        db.commit()
        # la que no entró no queda en la foto: si no, parecería que la quitaste tú en Rekordbox
        bad = {_k(p) for p in stats.get("rejected") or []}
        if bad:
            for b in baseline.values():
                b["paths"] = [p for p in b["paths"] if _k(p) not in bad]
        stats["baseline"] = baseline
    except RekordboxError:
        db.rollback()
        raise
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        log(f"Error en Rekordbox: {e!r}")
        raise RekordboxError(f"Error escribiendo en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
    log(f"Rekordbox: {stats}")
    return stats


def edit_playlists(cfg, renames=None, deletes=None):
    """Renombra / elimina playlists dentro de la carpeta de BrainOrder en Rekordbox (con respaldo).
    renames: {nombre_viejo: nombre_nuevo}; deletes: [nombre]. -> {"renamed", "deleted", "backup"}"""
    renames, deletes = dict(renames or {}), list(deletes or [])
    if not renames and not deletes:
        return None
    try:
        from pyrekordbox import MasterDatabase as Rekordbox6Database
    except ImportError:
        from pyrekordbox import Rekordbox6Database
    if rekordbox_running():
        raise RekordboxError("Rekordbox está abierto. Ciérralo y vuelve a intentarlo.")
    db = Rekordbox6Database(path=RB_DIR / "master.db")
    try:
        root, inside, _m = _our_tree(db, cfg, create=False)
        todo = root is not None and (any(_pick(inside, o, loose_only=False) for o in renames) or any(_pick(inside, n) for n in deletes))
        if not todo:
            return {"renamed": 0, "deleted": 0, "backup": None}
    except Exception:
        db.close()
        raise
    db.close()
    bk = backup()
    db = Rekordbox6Database(path=RB_DIR / "master.db")
    out = {"renamed": 0, "deleted": 0, "backup": bk.name}
    try:
        root, inside, _m = _our_tree(db, cfg, create=False)
        for old, new in renames.items():
            hit = _pick(inside, old)
            p = db.get_playlist(ID=hit) if hit else None
            if p is None:
                continue
            if _pick(inside, new) is not None:
                db.delete_playlist(p)  # ya hay una con el nombre nuevo (fusionar): queda esa
                inside.pop(hit, None)
                out["deleted"] += 1
            else:
                db.rename_playlist(p, new)  # se queda en la subcarpeta donde la tengas
                inside[hit]["name"] = new
                out["renamed"] += 1
        for name in deletes:
            hit = _pick(inside, name)
            p = db.get_playlist(ID=hit) if hit else None
            if p is not None:
                db.delete_playlist(p)
                inside.pop(hit, None)
                out["deleted"] += 1
        db.commit()
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        log(f"Error editando playlists en Rekordbox: {e!r}")
        raise RekordboxError(f"No pude cambiar las playlists en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
    return out


def root_children(cfg, name):
    con = connect_ro()
    try:
        alive = "COALESCE(rb_local_deleted, 0) = 0"
        row = con.execute(f"SELECT ID FROM djmdPlaylist WHERE ParentID = 'root' AND Name = ? AND Attribute = 1 AND {alive}",
                          (name,)).fetchone()
        if row is None:
            return None
        return [r[0] for r in con.execute(f"SELECT Name FROM djmdPlaylist WHERE ParentID = ? AND {alive}", (row[0],))]
    finally:
        con.close()


def rename_root(cfg, old, new):
    """Renombra la carpeta de BrainOrder (las playlists conservan su id). Si ya existía una carpeta con el
    nombre nuevo (por ejemplo la creó un Organizar), se reemplaza por la vieja, que es la que tiene tu historia."""
    try:
        from pyrekordbox import MasterDatabase as Rekordbox6Database
    except ImportError:
        from pyrekordbox import Rekordbox6Database
    if rekordbox_running():
        raise RekordboxError("Rekordbox está abierto.")
    if root_children(cfg, old) is None:
        return {"renamed": False}
    bk = backup()
    db = Rekordbox6Database(path=RB_DIR / "master.db")
    out = {"renamed": False, "replaced": 0, "backup": bk.name, "deleted_ids": []}
    try:
        src = _find_child(db, "root", old, 1)
        dup = _find_child(db, "root", new, 1)
        if dup is not None:
            for p in list(db.get_playlist(ParentID=dup.ID)):
                out["deleted_ids"].append(str(p.ID))
                db.delete_playlist(p)
                out["replaced"] += 1
            db.delete_playlist(dup)
        db.rename_playlist(src, new)
        db.commit()
        out["renamed"] = True
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        raise RekordboxError(f"No pude renombrar la carpeta en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
    return out


def root_folders(cfg):
    """{nombre de carpeta en la raíz: [nombres de lo que tiene adentro]}"""
    con = connect_ro()
    try:
        alive = "COALESCE(rb_local_deleted, 0) = 0"
        out = {}
        for fid, name in con.execute(f"SELECT ID, Name FROM djmdPlaylist WHERE ParentID = 'root' AND Attribute = 1 AND {alive}"):
            out.setdefault(name, []).extend(r[0] for r in con.execute(f"SELECT Name FROM djmdPlaylist WHERE ParentID = ? AND {alive}", (fid,)))
        return out
    finally:
        con.close()


def adopt(cfg, jobs, progress=None):
    """Lleva a la carpeta de BrainOrder las playlists de Rekordbox que agregaste a BrainOrder, para no
    tenerlas dos veces. jobs: [{"ref": id en Rekordbox, "name": nombre en BrainOrder, "pid", "mode"}]
      mode "move":   se mueve a la carpeta (y toma el nombre de BrainOrder). Si ahí ya hay una con ese
                     nombre, se le suman las canciones que no tenga y la original se quita.
      mode "delete": ya la sumaste a otra playlist: la original se quita (las canciones siguen en tu
                     colección, con sus cues; solo se quita la playlist).
    Rekordbox cerrado y respaldo antes. -> {"moved", "deleted", "merged", "missing", "baseline", "backup"}"""
    try:
        from pyrekordbox import MasterDatabase as Rekordbox6Database
    except ImportError:
        from pyrekordbox import Rekordbox6Database
    if rekordbox_running():
        raise RekordboxError("Rekordbox está abierto. Ciérralo para mover tus playlists a la carpeta de BrainOrder.")
    bk = backup()
    db = Rekordbox6Database(path=RB_DIR / "master.db")
    out = {"moved": 0, "deleted": 0, "merged": 0, "missing": 0, "baseline": {}, "backup": bk.name, "done": []}
    try:
        root, inside, _m = _our_tree(db, cfg)
        for j in jobs:
            try:
                pl = db.get_playlist(ID=str(j["ref"]))
            except Exception:
                pl = None
            if pl is None:
                out["missing"] += 1
                out["done"].append(j)  # ya no existe: no hay nada que mover
                continue
            if j.get("mode") == "delete":
                db.delete_playlist(pl)
                out["deleted"] += 1
                out["done"].append(j)
                continue
            name = j.get("name") or pl.Name
            target = pl
            hit = _pick(inside, name)
            clash = db.get_playlist(ID=hit) if hit else None
            if clash is not None and str(clash.ID) != str(pl.ID):
                have = {str(s.ContentID) for s in clash.Songs}
                for s in sorted(pl.Songs, key=lambda s: s.TrackNo or 0):
                    if s.Content is not None and str(s.ContentID) not in have:
                        db.add_to_playlist(clash, s.Content)
                        have.add(str(s.ContentID))
                db.delete_playlist(pl)
                target = clash
                out["merged"] += 1
            else:
                if str(pl.ID) not in inside and str(pl.ParentID) != str(root.ID):  # si ya está en tu árbol, ahí se queda
                    if hasattr(db, "move_playlist"):
                        db.move_playlist(pl, parent=root)
                    else:  # pragma: no cover (pyrekordbox viejo)
                        pl.ParentID = root.ID
                if pl.Name != name:
                    db.rename_playlist(pl, name)
                inside.setdefault(str(pl.ID), {"name": name, "folder": []})["name"] = name
                out["moved"] += 1
            songs = sorted(target.Songs, key=lambda s: s.TrackNo or 0)
            out["baseline"][str(target.ID)] = {
                "pid": j.get("pid"), "name": name,
                "paths": [plataforma.native(s.Content.FolderPath) for s in songs if s.Content and s.Content.FolderPath]}
            out["done"].append(j)
        db.commit()
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        log(f"Error moviendo playlists a la carpeta de BrainOrder: {e!r}")
        raise RekordboxError(f"No pude mover las playlists en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
    log(f"Rekordbox: playlists llevadas a «{cfg.get('rekordbox_folder')}»: {out['moved']} movidas, "
        f"{out['merged']} juntadas, {out['deleted']} quitadas (respaldo {bk.name})")
    return out


def twin_key(name):
    """Nombre para saber si dos playlists son la misma: sin mayúsculas, tildes ni espacios de más
    («Acid Techno 2026» = «Acid techno 2026»). Los emojis cuentan («Tech House ☀️» es otra)."""
    import unicodedata
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.casefold().split())


def _twin_groups(rows, root_id):
    """Playlists repetidas dentro de la carpeta de BrainOrder: {clave: [ids]} (solo las de 2 o más)."""
    import rb_arbol
    groups = {}
    for rid, v in rb_arbol.playlists(rows, root_id).items():
        groups.setdefault(twin_key(v["name"]), []).append(str(rid))
    return {k: v for k, v in groups.items() if len(v) > 1}


def _owner(rid, base, links, refs, alive):
    """La playlist de BrainOrder (viva) a la que pertenece esa playlist de Rekordbox, o None."""
    pid = refs.get(str(rid)) or (base.get(str(rid)) or {}).get("pid")
    pid = links.get(pid, pid)
    return pid if pid in alive else None


def twins_preview(cfg, links=None, refs=None, alive=None):
    """Solo lee: las repetidas que se juntarían. -> [{"name", "count", "folders"}]"""
    import rb_arbol
    import rb_cambios
    con = connect_ro()
    try:
        rows = rb_arbol.sql_rows(con)
    finally:
        con.close()
    rid, _n, _r = rb_arbol.locate(rows, [cfg.get("rekordbox_folder") or "BrainOrder"], list(rb_cambios.load_baseline()))
    if not rid:
        return []
    inside = rb_arbol.playlists(rows, rid)
    base = rb_cambios.load_baseline()
    out = []
    for ids in _twin_groups(rows, rid).values():
        owners = {_owner(i, base, links or {}, refs or {}, alive or set()) for i in ids} - {None}
        if len(owners) > 1:
            continue  # dos playlists distintas de BrainOrder que se llaman igual: no se tocan
        out.append({"name": inside[ids[0]]["name"], "count": len(ids),
                    "folders": [" / ".join(inside[i]["folder"]) or "(raíz)" for i in ids]})
    return out


def _song_name_key(artist, title):
    import re as _re
    import unicodedata as _u

    def n(s):
        s = _u.normalize("NFKD", str(s or ""))
        s = "".join(ch for ch in s if not _u.combining(ch)).casefold()
        return _re.sub(r"[^0-9a-z]+", "", s)
    return (n(artist), n(title))


def dupe_plan(entries, tol=2):
    """Repetidas DENTRO de una playlist. entries: [(id de la fila, ContentID, artista, título, duración s)] en su
    orden. Se queda la primera; sale toda fila que repite la MISMA pista, o la misma canción en otro archivo
    (mismo artista y título, duración ±tol s: la misma grabación; un remix o una versión de otra duración
    no cuenta). -> [(id de la fila, motivo «same»|«copy», id de la fila que se queda)]"""
    first_cid, first_name, out = {}, {}, []
    for sid, cid, artist, title, length in entries:
        cid = str(cid)
        if cid in first_cid:
            out.append((sid, "same", first_cid[cid]))
            continue
        first_cid[cid] = sid
        key = _song_name_key(artist, title)
        if not key[1]:
            continue
        hit = next((s for s, ln in first_name.get(key, []) if abs((ln or 0) - (length or 0)) <= tol), None)
        if hit is not None:
            out.append((sid, "copy", hit))
            continue
        first_name.setdefault(key, []).append((sid, length or 0))
    return out


_DUPE_SQL = ("SELECT s.ID, s.PlaylistID, s.ContentID, COALESCE(a.Name, ''), COALESCE(c.Title, ''), "
             "COALESCE(c.Length, 0), c.FolderPath FROM djmdSongPlaylist s "
             "JOIN djmdContent c ON c.ID = s.ContentID LEFT JOIN djmdArtist a ON a.ID = c.ArtistID "
             "WHERE COALESCE(s.rb_local_deleted, 0) = 0 ORDER BY s.PlaylistID, s.TrackNo")


def dupes_preview(cfg):
    """Solo lee: canciones repetidas dentro de tus playlists de la carpeta de BrainOrder.
    -> [{"name", "folder", "same", "copy", "examples"}]"""
    import rb_arbol
    import rb_cambios
    con = connect_ro()
    try:
        rows = rb_arbol.sql_rows(con)
        rid, _n, _r = rb_arbol.locate(rows, [cfg.get("rekordbox_folder") or "BrainOrder"], list(rb_cambios.load_baseline()))
        if not rid:
            return []
        inside = rb_arbol.playlists(rows, rid)
        per = {}
        for sid, pid, cid, artist, title, length, _fp in con.execute(_DUPE_SQL):
            if str(pid) in inside:
                per.setdefault(str(pid), []).append((sid, cid, artist, title, length))
    finally:
        con.close()
    out = []
    for pid, entries in per.items():
        plan = dupe_plan(entries)
        if plan:
            names = {e[0]: f"{e[2]} - {e[3]}".strip(" -") for e in entries}
            out.append({"name": inside[pid]["name"], "folder": " / ".join(inside[pid]["folder"]),
                        "same": sum(1 for p in plan if p[1] == "same"), "copy": sum(1 for p in plan if p[1] == "copy"),
                        "examples": list(dict.fromkeys(names[p[0]] for p in plan))[:4]})
    return sorted(out, key=lambda x: -(x["same"] + x["copy"]))


def remove_dupes(cfg, progress=None):
    """Quita las repetidas dentro de cada playlist de tu carpeta de BrainOrder (ver dupe_plan): se queda la
    primera y su lugar. Solo sale la FILA de la playlist: la pista sigue en la colección y el archivo no se toca.
    Rekordbox cerrado y respaldo antes. -> {"playlists": [{name, removed}], "removed", "backup"}"""
    import rb_arbol
    if rekordbox_running():
        raise RekordboxError("Rekordbox está abierto. Ciérralo para quitar las repetidas.")
    try:
        from pyrekordbox import MasterDatabase as Rekordbox6Database
    except ImportError:
        from pyrekordbox import Rekordbox6Database
    bk = backup()
    db = Rekordbox6Database(path=RB_DIR / "master.db")
    out = {"playlists": [], "removed": 0, "backup": bk.name}
    try:
        root, inside, _m = _our_tree(db, cfg, create=False)
        if root is None:
            return out
        ids = list(rb_arbol.playlists(rb_arbol.db_rows(db), root.ID))
        for n, pid in enumerate(ids, 1):
            p = db.get_playlist(ID=pid)
            if p is None:
                continue
            songs = sorted(p.Songs, key=lambda s: s.TrackNo or 0)
            entries = []
            for s in songs:
                c = s.Content
                artist = getattr(getattr(c, "Artist", None), "Name", "") if c is not None else ""
                entries.append((s.ID, s.ContentID, artist or "", getattr(c, "Title", "") or "",
                                getattr(c, "Length", 0) or 0))
            plan = dupe_plan(entries)
            if not plan:
                continue
            if progress:
                progress(f"Quitando repetidas en Rekordbox {n}/{len(ids)}: {p.Name}")
            drop = {sid for sid, _why, _keep in plan}
            for s in songs:
                if s.ID in drop:
                    db.remove_from_playlist(p, s)
            out["playlists"].append({"name": p.Name, "removed": len(drop)})
            out["removed"] += len(drop)
        db.commit()
    except RekordboxError:
        db.rollback()
        raise
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        log(f"Error quitando repetidas en Rekordbox: {e!r}")
        raise RekordboxError(f"No pude quitar las repetidas en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
    log(f"Rekordbox: repetidas dentro de playlists quitadas: {out['playlists']} (respaldo {bk.name})")
    return out


def join_twins(cfg, links=None, refs=None, alive=None, desired=None, progress=None):
    """Junta las playlists repetidas (mismo nombre) dentro de la carpeta de BrainOrder en Rekordbox.
    links: {pid que desaparece: pid que se queda} (gemelas de BrainOrder que se juntaron).
    refs:  {id en Rekordbox: pid} (playlists originales de Rekordbox agregadas a BrainOrder).
    alive: pids que existen en BrainOrder. desired: {pid: [rutas que su plataforma ya tiene]} (para la foto).
    Se queda UNA por nombre: la original agregada a BrainOrder, si no la que está en la foto de una
    playlist viva, si no la más vieja. Recibe las canciones que solo tenían las otras (al final, sin
    repetir) y las otras se quitan. Si dos son de playlists DISTINTAS de BrainOrder, no se tocan.
    También pasa a la que se queda la foto de las playlists que desaparecen (links).
    Rekordbox cerrado y respaldo antes. -> {"groups": [{name, kept, removed, added}], "baseline", "drop", "backup"}"""
    import rb_arbol
    import rb_cambios
    links, refs, alive = dict(links or {}), {str(k): v for k, v in (refs or {}).items()}, set(alive or ())
    try:
        from pyrekordbox import MasterDatabase as Rekordbox6Database
    except ImportError:
        from pyrekordbox import Rekordbox6Database
    if rekordbox_running():
        raise RekordboxError("Rekordbox está abierto. Ciérralo para juntar las playlists repetidas.")
    base = rb_cambios.load_baseline()
    bk = backup()
    db = Rekordbox6Database(path=RB_DIR / "master.db")
    out = {"groups": [], "baseline": {}, "drop": [], "backup": bk.name}
    try:
        root, inside, _m = _our_tree(db, cfg, create=False)
        if root is None:
            return out
        rows = rb_arbol.db_rows(db)
        groups = _twin_groups(rows, root.ID)
        for n, ids in enumerate(groups.values(), 1):
            pls = [p for p in (db.get_playlist(ID=i) for i in ids) if p is not None]
            if len(pls) < 2:
                continue
            owner = {str(p.ID): _owner(p.ID, base, links, refs, alive) for p in pls}
            if len(set(owner.values()) - {None}) > 1:
                continue

            def rank(p):
                rid = str(p.ID)
                return (0 if rid in refs and owner[rid] else 1 if owner[rid] else 2,
                        str(getattr(p, "created_at", "") or ""), rid)
            pls.sort(key=rank)
            keep, rest = pls[0], pls[1:]
            if progress:
                progress(f"Juntando repetidas en Rekordbox {n}/{len(groups)}: {keep.Name}")
            have = {str(s.ContentID) for s in keep.Songs}
            added = 0
            for p in rest:
                for s in sorted(p.Songs, key=lambda s: s.TrackNo or 0):
                    if s.Content is not None and str(s.ContentID) not in have:
                        db.add_to_playlist(keep, s.Content)
                        have.add(str(s.ContentID))
                        added += 1
                db.delete_playlist(p)
                out["drop"].append(str(p.ID))
            pid = next((v for v in owner.values() if v), None)
            if pid:
                # la foto = lo que la plataforma ya tiene; lo demás cuenta como agregado por ti en Rekordbox (se
                # queda aunque la plataforma aún no lo tenga)
                have_k = {_k(x) for x in (desired or {}).get(pid) or []}
                songs = sorted(keep.Songs, key=lambda s: s.TrackNo or 0)
                out["baseline"][str(keep.ID)] = {
                    "pid": pid, "name": keep.Name,
                    "paths": [plataforma.native(s.Content.FolderPath) for s in songs
                              if s.Content and s.Content.FolderPath and _k(s.Content.FolderPath) in have_k]}
            out["groups"].append({"name": keep.Name, "kept": " / ".join(inside.get(str(keep.ID), {}).get("folder") or []),
                                  "removed": len(rest), "added": added})
        # la foto de una playlist que desaparece (se juntó en otra) pasa a la que se queda
        for rid, b in base.items():
            if rid in out["drop"] or rid in out["baseline"]:
                continue
            if (b or {}).get("pid") in links:
                to = links[b["pid"]]
                have_k = {_k(x) for x in (desired or {}).get(to) or []}
                out["baseline"][rid] = {**b, "pid": to, "paths": [x for x in b.get("paths") or [] if _k(x) in have_k]}
        db.commit()
    except RekordboxError:
        db.rollback()
        raise
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        log(f"Error juntando repetidas en Rekordbox: {e!r}")
        raise RekordboxError(f"No pude juntar las repetidas en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
    log(f"Rekordbox: repetidas juntadas: {out['groups']} (respaldo {bk.name})")
    return out


def lift_folders(cfg, folder_ids, drop_ids):
    """Desarmar playlists que se tragaron una carpeta: la carpeta (con sus subcarpetas y playlists, tal cual)
    pasa dentro de la carpeta de BrainOrder y la playlist global se quita (sus canciones siguen en la
    colección). Rekordbox cerrado y respaldo antes. -> {"moved", "deleted", "backup"}"""
    try:
        from pyrekordbox import MasterDatabase as Rekordbox6Database
    except ImportError:
        from pyrekordbox import Rekordbox6Database
    if rekordbox_running():
        raise RekordboxError("Rekordbox está abierto. Ciérralo para desarmar la playlist.")
    bk = backup()
    db = Rekordbox6Database(path=RB_DIR / "master.db")
    out = {"moved": 0, "deleted": 0, "backup": bk.name}
    try:
        root, _inside, _m = _our_tree(db, cfg)
        for pid in drop_ids or []:
            p = db.get_playlist(ID=str(pid))
            if p is not None and (p.Attribute or 0) == 0:
                db.delete_playlist(p)
                out["deleted"] += 1
        for fid in folder_ids or []:
            f = db.get_playlist(ID=str(fid))
            if f is None or str(f.ParentID) == str(root.ID):
                continue
            if _find_child(db, root.ID, f.Name, 1) is not None:
                raise RekordboxError(f"Ya hay una carpeta «{f.Name}» dentro de «{root.Name}».")
            db.move_playlist(f, parent=root)
            out["moved"] += 1
        db.commit()
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        log(f"Error desarmando en Rekordbox: {e!r}")
        raise RekordboxError(f"No pude hacerlo en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
    log(f"Rekordbox: carpetas pasadas a la de BrainOrder {out}")
    return out


# ------------------------------------------------------------------ recuperar playlists de un respaldo
def list_backups():
    """Respaldos de la librería que hay al lado de master.db (los de BrainOrder y los de Rekordbox), más nuevo
    primero. -> [{"name", "path", "time"}]"""
    out = []
    for p in RB_DIR.glob("master.backup*.db"):
        try:
            out.append({"name": p.name, "path": str(p), "time": p.stat().st_mtime})
        except OSError:
            pass
    return sorted(out, key=lambda x: x["name"], reverse=True)


def _open(path):
    try:
        from pyrekordbox import MasterDatabase as Rekordbox6Database
    except ImportError:
        from pyrekordbox import Rekordbox6Database
    return Rekordbox6Database(path=path)


def playlists_of(path):
    """{id: {"name", "trail": "Carpeta/Sub/Playlist", "ids": [ContentID en orden]}} de una librería."""
    db = _open(path)
    try:
        import rb_arbol
        rows = rb_arbol.db_rows(db)
        by = {str(r[0]): r for r in rows}
        out = {}
        for r in rows:
            if int(r[3] or 0) != 0:
                continue
            trail, cur, n = [r[1]], str(r[2]), 0
            while cur in by and n < 50:
                trail.append(by[cur][1])
                cur, n = str(by[cur][2]), n + 1
            out[str(r[0])] = {"name": r[1], "trail": "/".join(reversed(trail)), "ids": []}
        from sqlalchemy import text
        q = text("SELECT PlaylistID, ContentID FROM djmdSongPlaylist WHERE COALESCE(rb_local_deleted, 0) = 0 "
                 "ORDER BY PlaylistID, COALESCE(TrackNo, 0)")
        for pid, cid in db.session.execute(q):
            if str(pid) in out:
                out[str(pid)]["ids"].append(str(cid))
        return out
    finally:
        try:
            db.close()
        except Exception:
            pass


def restore_playlists(backup_path, ids):
    """Deja esas playlists con las canciones y el orden que tenían en el respaldo (las canciones que ya no
    estén en tu colección se saltan). Rekordbox cerrado y respaldo de ahora antes. -> {"restored", "missing"}"""
    if rekordbox_running():
        raise RekordboxError("Rekordbox está abierto. Ciérralo para recuperar las playlists.")
    old = playlists_of(backup_path)
    bk = backup()
    db = _open(RB_DIR / "master.db")
    out = {"restored": 0, "missing": 0, "backup": bk.name}
    try:
        for pid in ids:
            want = old.get(str(pid))
            p = db.get_playlist(ID=str(pid))
            if want is None or p is None:
                continue
            for s in list(p.Songs):
                db.remove_from_playlist(p, s)
            for cid in want["ids"]:
                try:
                    c = db.get_content(ID=cid)
                except Exception:
                    c = None
                if c is None:
                    out["missing"] += 1
                    continue
                db.add_to_playlist(p, c)
            out["restored"] += 1
        db.commit()
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        log(f"Error recuperando playlists: {e!r}")
        raise RekordboxError(f"No pude recuperarlas (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
    log(f"Rekordbox: playlists recuperadas de {Path(backup_path).name}: {out}")
    return out


def edit_by_ref(cfg, ops, progress=None):
    """Cambios hechos en BrainOrder sobre playlists que viven en Rekordbox (las que agregaste desde Rekordbox, estén
    donde estén): así lo que cambias en BrainOrder también cambia allá. Rekordbox cerrado y respaldo antes.
    ops: [{"ref": id de la playlist en Rekordbox, "add": [{"source", "name", "artists"}], "remove": [rutas],
           "rename": nombre nuevo, "delete": True}]
    Agregar: al final y sin repetir (si ya la tiene, no se agrega otra vez). Quitar: todas las veces que esté ese
    archivo. «remove_one»: [rutas] repetidas en la playlist → se quita una sola copia (la última). -> {"added", "removed", "renamed", "deleted", "missing", "backup", "paths": {ref: [rutas]}}"""
    ops = [o for o in ops or [] if o.get("ref") and (o.get("add") or o.get("remove") or o.get("remove_one")
                                                     or o.get("rename") or o.get("delete") or o.get("order"))]
    if not ops:
        return None
    try:
        from pyrekordbox import MasterDatabase as Rekordbox6Database
    except ImportError:
        from pyrekordbox import Rekordbox6Database
    if rekordbox_running():
        raise RekordboxError("Rekordbox está abierto. Ciérralo para que el cambio quede también en Rekordbox.")
    bk = backup()
    db = Rekordbox6Database(path=RB_DIR / "master.db")
    out = {"added": 0, "removed": 0, "renamed": 0, "deleted": 0, "missing": 0, "backup": bk.name, "paths": {},
           "tracks_added": 0}
    artist_cache = {}

    def artist_id(name):
        if not name:
            return None
        if name not in artist_cache:
            a = db.get_artist(Name=name).first()
            if a is None:
                a = db.add_artist(name)
            artist_cache[name] = a.ID
        return artist_cache[name]
    try:
        for o in ops:
            try:
                pl = db.get_playlist(ID=str(o["ref"]))
            except Exception:
                pl = None
            if pl is None:
                out["missing"] += 1
                continue
            if o.get("delete"):
                db.delete_playlist(pl)
                out["deleted"] += 1
                continue
            gone = {_k(p) for p in o.get("remove") or [] if p}
            if gone:
                for s in list(pl.Songs):
                    if s.Content is not None and _k(s.Content.FolderPath) in gone:
                        db.remove_from_playlist(pl, s)
                        out["removed"] += 1
            # «remove_one»: la canción estaba repetida; se quita la última copia y solo si hay más de una
            for k in {_k(p) for p in o.get("remove_one") or [] if p} - gone:
                same = sorted((s for s in pl.Songs if s.Content is not None and _k(s.Content.FolderPath) == k),
                              key=lambda s: s.TrackNo or 0)
                if len(same) > 1:
                    db.remove_from_playlist(pl, same[-1])
                    out["removed"] += 1
            have = {_k(s.Content.FolderPath) for s in pl.Songs if s.Content is not None and s.Content.FolderPath}
            for r in o.get("add") or []:
                if not r.get("source") or _k(r["source"]) in have:
                    continue
                content = _content_for(db, {"source": r["source"], "name": r.get("name") or "",
                                            "artists": r.get("artists") or []}, artist_id, out)
                if content is not None:
                    db.add_to_playlist(pl, content)
                    have.add(_k(r["source"]))
                    out["added"] += 1
            if o.get("order"):  # mismo contenido, otro orden (lo que no se nombre queda al final, como estaba)
                want = {_k(p): i for i, p in reversed(list(enumerate(o["order"])))}
                rows = sorted((s for s in pl.Songs), key=lambda s: s.TrackNo or 0)
                rows.sort(key=lambda s: want.get(_k(s.Content.FolderPath) if s.Content is not None else "", len(want)))
                for i, s in enumerate(rows, 1):
                    if s.TrackNo != i:
                        s.TrackNo = i
            if o.get("rename") and pl.Name != o["rename"]:
                db.rename_playlist(pl, o["rename"])
                out["renamed"] += 1
            songs = sorted(pl.Songs, key=lambda s: s.TrackNo or 0)
            out["paths"][str(o["ref"])] = [plataforma.native(s.Content.FolderPath) for s in songs
                                          if s.Content is not None and s.Content.FolderPath]
        db.commit()
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        log(f"Error cambiando playlists en Rekordbox: {e!r}")
        raise RekordboxError(f"No pude hacer el cambio en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
    log(f"Rekordbox: cambios desde BrainOrder {{added {out['added']}, removed {out['removed']}, renamed "
        f"{out['renamed']}, deleted {out['deleted']}, missing {out['missing']}}} (respaldo {bk.name})")
    return out
