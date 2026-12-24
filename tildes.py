"""Títulos y artistas sin tildes (2.61.0). El buscador de Rekordbox distingue «Héctor» de «Hector»: si no escribes la
tilde exacta, no encuentra la canción. Aquí se quitan las tildes y se dejan la ñ y la Ñ.

También arregla las letras guardadas en dos piezas (n + ~, a + ´), que se ven igual pero no aparecen al buscarlas, y
al quitar la tilde se juntan los artistas que estaban escritos de dos formas («Pastor López» / «Pastor Lopez»).

Se cambia lo que muestra cada programa (Rekordbox, Traktor, Serato, Engine DJ) y las etiquetas de los archivos.
El NOMBRE del archivo no se toca: ninguna ruta cambia. Cada función recibe fn(ruta, título, artista) -> {"title",
"artist"} con lo que hay que poner; así la misma sirve para quitar y para deshacer.
"""
import os
import unicodedata
from uuid import uuid4

from config import log
from plataforma import native, path_key

KEEP = "ñÑ"


def strip(s):
    """«Señor Pérez – Corazón» -> «Señor Perez – Corazon». Solo letras latinas (el ruso o el japonés no se tocan)."""
    out = []
    for ch in unicodedata.normalize("NFC", s or ""):
        if ch in KEEP:
            out.append(ch)
            continue
        if unicodedata.combining(ch):  # un acento suelto que no se pudo juntar con su letra
            if not (out and out[-1].isascii() and out[-1].isalpha()):
                out.append(ch)
            continue
        base = unicodedata.normalize("NFD", ch)
        out.append(base[0] if len(base) > 1 and base[0].isascii() and base[0].isalpha() else ch)
    return "".join(out)


def stripper(title=True, artist=True):
    def fn(path, t, a):
        out = {}
        if title and t and strip(t) != t:
            out["title"] = strip(t)
        if artist and a and strip(a) != a:
            out["artist"] = strip(a)
        return out
    return fn


def restorer(rows):
    """rows [[ruta, {antes}, {después}]] -> fn que devuelve lo de antes, solo si sigue como lo dejamos."""
    by = {}
    for p, old, new in rows or []:  # la misma ruta puede estar dos veces en la colección
        by.setdefault(path_key(p), []).append((old, new))
    one = lambda v: " / ".join(v) if isinstance(v, list) else v  # noqa: E731

    def fn(path, t, a):
        cur = {"title": t, "artist": a}
        best = {}
        for old, new in by.get(path_key(path or ""), ()):
            hit = {k: v for k, v in old.items() if cur.get(k) == one(new.get(k))}
            if len(hit) == len(old):
                return hit
            best = best or hit
        return best
    return fn


def _row(path, new, title, artist):
    cur = {"title": title, "artist": artist}
    return [str(path), {k: cur[k] for k in new}, dict(new)]


# ---------------------------------------------------------------- Rekordbox
def rekordbox_scan(con, fn):
    out = []
    for p, t, a in con.execute("SELECT c.FolderPath, c.Title, a.Name FROM djmdContent c LEFT JOIN djmdArtist a "
                               "ON a.ID = c.ArtistID WHERE c.rb_local_deleted = 0 AND c.FolderPath IS NOT NULL"):
        new = fn(native(p), t, a)
        if new:
            out.append(_row(native(p), new, t, a))
    return out


def rekordbox_apply(db, fn, progress=None):
    """Sin commit. Si todas las canciones de un artista cambian igual se renombra el artista; si ya existe uno con ese
    nombre, sus canciones pasan a ese (queda uno solo) y el que quedó sin nada se quita."""
    from rb_coleccion import M
    artists = {str(a.ID): a for a in db.query(M.DjmdArtist).filter(M.DjmdArtist.rb_local_deleted == 0)}
    by_name = {}
    for a in artists.values():
        by_name.setdefault(a.Name, a)
    rows, want, total = [], {}, {}
    contents = [c for c in db.query(M.DjmdContent).filter(M.DjmdContent.rb_local_deleted == 0) if c.FolderPath]
    for c in contents:
        a = artists.get(str(c.ArtistID))
        if a is not None:
            total[str(a.ID)] = total.get(str(a.ID), 0) + 1
        name = a.Name if a is not None else None
        new = fn(native(c.FolderPath), c.Title, name)
        if not new:
            continue
        rows.append(_row(native(c.FolderPath), new, c.Title, name))
        if "title" in new:
            c.Title = new["title"]
        if "artist" in new and a is not None:
            want.setdefault(str(a.ID), []).append((c, new["artist"]))
    emptied = []
    for n, (aid, cs) in enumerate(want.items(), 1):
        if progress and n % 50 == 0:
            progress(f"Artistas en Rekordbox: {n}/{len(want)}", n / len(want))
        a, names = artists[aid], {x for _, x in cs}
        if len(names) == 1 and len(cs) == total[aid] and next(iter(names)) not in by_name:
            by_name.pop(a.Name, None)
            a.Name = next(iter(names))
            by_name[a.Name] = a
            continue
        for c, name in cs:
            to = by_name.get(name)
            if to is None:
                # el ID como texto, igual que los demás: db.add_artist lo deja como número y con miles de cambios a la
                # vez la librería no puede ordenar números con textos (fallaba al deshacer)
                to = M.DjmdArtist.create(ID=str(db.generate_unused_id(M.DjmdArtist)), Name=name, UUID=str(uuid4()))
                db.add(to)
                db.session.flush()
                by_name[name] = to
            c.ArtistID = to.ID
        if len(cs) == total[aid]:
            emptied.append(a)
    db.session.flush()
    for a in emptied:
        used = db.query(M.DjmdContent).filter((M.DjmdContent.ArtistID == a.ID) | (M.DjmdContent.RemixerID == a.ID) |
                                              (M.DjmdContent.OrgArtistID == a.ID) | (M.DjmdContent.ComposerID == a.ID)).first()
        if used is None and db.query(M.DjmdAlbum).filter(M.DjmdAlbum.AlbumArtistID == a.ID).first() is None:
            db.delete(a)
    return rows


def _rekordbox(cfg, fn, apply, progress, backup):
    import rekordbox_sync as RS
    if not (RS.RB_DIR / "master.db").exists():
        raise RS.RekordboxError("No encontré la librería de Rekordbox.")
    con = RS.connect_ro()
    try:
        rows = rekordbox_scan(con, fn)
    finally:
        con.close()
    if not apply or not rows:
        return rows
    if RS.rekordbox_running():
        raise RS.RekordboxError("Rekordbox está abierto. Ciérralo y vuelve a intentarlo.")
    try:
        from pyrekordbox import MasterDatabase as DB
    except ImportError:  # pragma: no cover
        from pyrekordbox import Rekordbox6Database as DB
    if backup:
        RS.backup()
    db = DB(path=RS.RB_DIR / "master.db")
    try:
        rows = rekordbox_apply(db, fn, progress)
        db.commit()
        return rows
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        raise RS.RekordboxError(f"No pude cambiar los nombres en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass


# ---------------------------------------------------------------- Traktor, Serato, Engine DJ
def _traktor(cfg, fn, apply, progress, backup):
    from destinos import traktor as T
    path = T._open(cfg) if apply else T.nml_path(cfg)
    if not path or not os.path.exists(path):
        raise T.TraktorError("No encontré collection.nml de Traktor.")
    col, rows = T.Collection(path), []
    for e in col.coll.findall("ENTRY"):
        loc = e.find("LOCATION")
        if loc is None:
            continue
        p = T._join(loc.get("VOLUME", ""), loc.get("DIR", ""), loc.get("FILE", ""), col.root_volume)
        t, a = e.get("TITLE"), e.get("ARTIST")
        new = fn(p, t, a) if p else {}
        if new:
            rows.append(_row(p, new, t, a))
            for k, v in new.items():
                e.set(k.upper(), v)
    if apply and rows:
        if backup:
            T.backup(path)
        col.save()
    return rows


def serato_db(data, root, fn):
    """-> (filas, «database V2» nueva)"""
    from destinos import serato as S
    rows, out = [], []
    txt = lambda b: b.decode("utf-16-be", "replace").strip("\x00")  # noqa: E731
    for tag, d in S.parse(data):
        if tag == "otrk":
            fields = S.parse(d)
            get = dict(fields)
            rel = txt(get.get("pfil", b""))
            t, a = txt(get.get("tsng", b"")), txt(get.get("tart", b""))
            p = os.path.join(root, rel) if rel else None
            new = fn(p, t, a) if p else {}
            if new:
                rows.append(_row(p, new, t, a))
                put = {"tsng": new.get("title"), "tart": new.get("artist")}
                d = S.dump([(k, S._txt(put[k]) if put.get(k) is not None else v) for k, v in fields])
        out.append((tag, d))
    return rows, S.dump(out)


def _serato(cfg, fn, apply, progress, backup):
    import mik_dj
    from destinos import serato as S
    if apply and S.running():
        raise S.SeratoError("Serato está abierto. Ciérralo y vuelve a intentarlo.")
    rows = []
    for root, sdir in mik_dj._serato_dbs(cfg):
        f = sdir / "database V2"
        ch, new = serato_db(f.read_bytes(), root, fn)
        rows += ch
        if apply and ch:
            S._write(f, new, S._Backup(sdir))
    return rows


def _engine(cfg, fn, apply, progress, backup):
    import sqlite3
    from destinos import engine as E
    if apply:
        E._open(cfg)
    lib, uri = str(E.library_dir(cfg)), f"file:{E.db_path(cfg)}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(Track)")}
        if not {"path", "title", "artist"} <= cols:
            return []
        found = []
        for i, rel, t, a in con.execute("SELECT id, path, title, artist FROM Track WHERE path IS NOT NULL"):
            p = os.path.normpath(os.path.join(lib, rel))
            new = fn(p, t, a)
            if new:
                found.append((i, new, _row(p, new, t, a)))
    finally:
        con.close()
    if apply and found:
        if backup:
            E.backup(cfg)
        con = sqlite3.connect(E.db_path(cfg), timeout=10)
        try:
            with con:
                for i, new, _ in found:
                    con.execute(f"UPDATE Track SET {', '.join(k + ' = ?' for k in new)} WHERE id = ?", (*new.values(), i))
        finally:
            con.close()
    return [r for _, _, r in found]


PROGRAMS = {"rekordbox": _rekordbox, "traktor": _traktor, "serato": _serato, "engine": _engine}


def program(cfg, key, fn, apply=False, progress=None, backup=True):
    return PROGRAMS[key](cfg, fn, apply, progress, backup)


# ---------------------------------------------------------------- etiquetas de los archivos
def files(paths, fn, apply=False, progress=None):
    """-> (filas, errores)"""
    import etiquetas
    rows, errors, paths = [], [], list(paths)
    for n, p in enumerate(paths, 1):
        if progress and n % 200 == 0:
            progress(f"{'Escribiendo' if apply else 'Leyendo'} las etiquetas: {n}/{len(paths)}", n / len(paths))
        cur = etiquetas.read(p)
        new = fn(p, cur.get("title"), cur.get("artist"))
        if not new:
            continue
        row = _row(p, new, cur.get("title"), cur.get("artist"))
        for k in new:  # un campo con varios valores (dos artistas) los conserva separados
            vals = etiquetas.several(p, k) if " / " in (cur.get(k) or "") and not isinstance(new[k], list) else None
            if vals:
                row[1][k], row[2][k] = vals, [strip(v) for v in vals]
        if apply:
            try:
                etiquetas.write(p, row[2])
            except Exception as e:
                errors.append(f"{os.path.basename(p)}: {e}")
                log(f"tildes {p}: {e!r}")
                continue
        rows.append(row)
    etiquetas.save()
    return rows, errors
