"""El año de las canciones en Rekordbox (2.61.0). En muchas librerías la columna «Año» está vacía aunque el archivo sí
lo trae en sus etiquetas. Aquí se copia del archivo a Rekordbox, SOLO donde está vacío: un año que ya tengas no se
cambia. Los archivos no se tocan. Es el año de la edición que bajaste (un recopilado puede traer uno más nuevo)."""
import os
from datetime import datetime

import detalles
from plataforma import native


def _good(y):
    return bool(y) and 1900 <= int(y) <= datetime.now().year + 1


def scan(con, progress=None, exists=os.path.isfile):
    """-> {"rows": [[id, año, ruta]], "empty": sin año en Rekordbox, "total": canciones}"""
    all_ = con.execute("SELECT ID, FolderPath, ReleaseYear FROM djmdContent WHERE rb_local_deleted = 0 "
                       "AND FolderPath IS NOT NULL").fetchall()
    todo, rows = [(i, native(p)) for i, p, y in all_ if not y], []
    for n, (i, p) in enumerate(todo, 1):
        if progress and n % 200 == 0:
            progress(f"Leyendo el año de tus archivos: {n}/{len(todo)}", n / len(todo))
        if exists(p):
            y = detalles.info(p).get("year")
            if _good(y):
                rows.append([str(i), int(y), p])
    detalles.save()
    return {"rows": rows, "empty": len(todo), "total": len(all_)}


def apply(db, rows, undo=False):
    """Sin commit. undo: vuelve a dejar vacío el año que pusimos (si no lo cambiaste después). -> filas hechas"""
    from rb_coleccion import M
    want, done = {str(i): (y, p) for i, y, p in rows}, []
    for c in db.query(M.DjmdContent).filter(M.DjmdContent.rb_local_deleted == 0):
        y, p = want.get(str(c.ID), (None, None))
        if not y:
            continue
        if undo and c.ReleaseYear == y:
            c.ReleaseYear = None
        elif not undo and not c.ReleaseYear:
            c.ReleaseYear = y
        else:
            continue
        done.append([str(c.ID), y, p])
    return done


def run(rows=None, undo=False, progress=None, backup=True):
    """Abre Rekordbox (cerrado y con respaldo) y escribe. rows=None: busca las que faltan."""
    import rekordbox_sync as RS
    if RS.rekordbox_running():
        raise RS.RekordboxError("Rekordbox está abierto. Ciérralo y vuelve a intentarlo.")
    if rows is None:
        con = RS.connect_ro()
        try:
            rows = scan(con, progress)["rows"]
        finally:
            con.close()
    if not rows:
        return []
    try:
        from pyrekordbox import MasterDatabase as DB
    except ImportError:  # pragma: no cover
        from pyrekordbox import Rekordbox6Database as DB
    if backup:
        RS.backup()
    db = DB(path=RS.RB_DIR / "master.db")
    try:
        done = apply(db, rows, undo)
        db.commit()
        return done
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        raise RS.RekordboxError(f"No pude escribir el año en Rekordbox (no se guardó nada): {e}")
    finally:
        try:
            db.close()
        except Exception:
            pass
