"""Organiza descargas sin duplicar archivos.

- Cada descarga se MUEVE (no se copia) a la carpeta hogar de su canción.
- Las descargas de canciones que ya tienes van a <descargas>/_duplicados para que las borres tú, SOLO si la que
  ya tienes es la misma grabación (plataforma.same_recording). Con el mismo nombre pero otra duración la descarga se
  queda en su sitio y BrainOrder te pregunta cuál se queda («conflicts»). Se anota cuál es la copia que se queda (dup_of) para Rekordbox, el Historial y «Recuperar».
- Los archivos que ya están en otras carpetas de tu biblioteca no se tocan.
- Nunca se borra nada.
"""
import os
from pathlib import Path

from config import log
from plataforma import is_dup_dir, safe_file, safe_move, same_file, same_recording


def _unique(dst: Path) -> Path:
    if not dst.exists():
        return dst
    i = 2
    while True:
        cand = dst.with_name(f"{dst.stem} ({i}){dst.suffix}")
        if not cand.exists():
            return cand
        i += 1


def plan(analysis):
    """(movimientos {src: dest_dir}, duplicados {src})"""
    moves, dups = {}, set()
    for pl in analysis:
        for r in pl["tracks"]:
            if r["status"] == "inbox" and r["source"]:
                moves.setdefault(r["source"], r["dest_dir"])
            dups.update(r.get("inbox_dups") or [])
    dups -= set(moves)
    return moves, dups


def keepers(analysis):
    """{descarga repetida: la copia que se queda} (para que los programas de DJ apunten a esa)."""
    out = {}
    for pl in analysis:
        for r in pl["tracks"]:
            for d in r.get("inbox_dups") or []:
                if r.get("source"):
                    out.setdefault(d, r["source"])
    return out


def rename_ops(analysis):
    """Canciones que ya están en su carpeta con «\\» en el nombre: [(ruta, carpeta, nombre nuevo)] para relocate."""
    ops = {}
    for pl in analysis or []:
        for r in pl.get("tracks") or []:
            src = r.get("source")
            if not src or src in ops or r.get("status") not in ("ok", "elsewhere"):
                continue
            p = Path(src)
            if safe_file(p.name) != p.name and p.is_file():
                ops[src] = (src, str(p.parent), safe_file(p.name))
    return list(ops.values())


def organize(analysis, cfg, progress=None):
    moves, dups = plan(analysis)
    inbox = Path(cfg["inbox"])
    dup_dir = inbox / "_duplicados"
    moved, to_dups, errors = 0, 0, []
    journal = []  # (origen, destino) para poder deshacer
    dup_of = {}   # descarga apartada (ruta original) -> la copia que se queda (para Rekordbox y el Historial)
    kept = []     # se parecían pero NO son la misma grabación: no se apartan
    conflicts = []  # (descarga, la que ya está): mismo nombre y otra duración, tú decides
    total = len(moves) + len(dups)
    n = 0

    def to_duplicates(src_p: Path, keeper):
        rel = src_p.relative_to(inbox) if inbox in src_p.parents else Path(src_p.name)
        target = _unique(dup_dir / rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        safe_move(str(src_p), str(target))
        journal.append((str(src_p), str(target)))
        dup_of[str(src_p)] = str(keeper)

    for src, dest_dir in moves.items():
        n += 1
        src_p = Path(src)
        if progress:
            progress(f"Organizando {n}/{total}: {src_p.name}")
        try:
            if not src_p.exists():
                continue
            dd = Path(dest_dir)
            dd.mkdir(parents=True, exist_ok=True)
            dst = dd / safe_file(src_p.name)
            if dst.exists() and same_file(src_p, dst):
                continue  # es el mismo archivo (otro camino): ya está en su lugar
            if dst.exists() and same_recording(src_p, dst):
                # ya está esa misma grabación en la carpeta (y se queda ahí): la descarga se aparta
                to_duplicates(src_p, dst)
                to_dups += 1
            elif dst.exists():
                # mismo nombre pero OTRA grabación (otra duración): no se aparta ni se crea «(2)», se pregunta
                conflicts.append((str(src_p), str(dst)))
            else:
                safe_move(str(src_p), str(dst))
                journal.append((str(src_p), str(dst)))
                moved += 1
        except Exception as e:
            errors.append(f"{src_p.name}: {e}")
            log(f"Error moviendo {src} -> {dest_dir}: {e}")

    keep = keepers(analysis)
    for src in dups:
        n += 1
        src_p = Path(src)
        if progress:
            progress(f"Organizando {n}/{total}: {src_p.name} (ya la tenías)")
        try:
            k = keep.get(src)
            # solo se aparta si la copia que ya tenías sigue ahí, no es este mismo archivo y es la MISMA grabación
            if src_p.exists() and k and os.path.exists(k) and not is_dup_dir(k) and not same_file(src_p, k):
                if same_recording(src_p, k):
                    to_duplicates(src_p, k)
                    to_dups += 1
                else:
                    kept.append({"file": src_p.name, "as": None, "why": f"se parece a «{Path(k).name}» pero dura distinto"})
        except Exception as e:
            errors.append(f"{src_p.name}: {e}")
            log(f"Error moviendo duplicado {src}: {e}")

    log(f"Organizar: {moved} movidos, {to_dups} a _duplicados, {len(kept)} parecidas que se quedan, {len(errors)} errores")
    return {"moved": moved, "duplicates": to_dups, "errors": errors, "journal": journal, "dup_of": dup_of,
            "kept_similar": kept, "conflicts": conflicts}


def relocate(ops, cfg, progress=None):
    """Mueve archivos que ya tienes a otra carpeta (Reorganizar por playlist).

    ops: [(ruta_actual, carpeta_destino)]. Si algún archivo está en Rekordbox, se corrige su
    ruta allí (Rekordbox debe estar cerrado; antes se respalda). Si algo falla, se deshace todo.
    """
    import rekordbox_sync
    import unificar

    rb = unificar.rb_paths(progress) or set()
    need_rb = any(op[0] in rb for op in ops)
    if need_rb and rekordbox_sync.rekordbox_running():
        raise rekordbox_sync.RekordboxError(
            "Rekordbox está abierto. Ciérralo y vuelve a aplicar: hay canciones de tu librería y hay que corregir sus rutas.")
    backup = rekordbox_sync.backup().name if need_rb else None

    moved, changes, skipped = [], {}, []
    try:
        for n, op in enumerate(ops, 1):
            src, dest_dir = op[0], op[1]
            s = Path(src)
            if progress:
                progress(f"Moviendo {n}/{len(ops)}: {s.name}", n / max(1, len(ops)))
            d = Path(dest_dir) / (op[2] if len(op) > 2 and op[2] else s.name)
            if not s.exists():
                skipped.append({"file": s.name, "why": "ya no existe"})
                continue
            if d.exists() and same_file(s, d):
                continue  # ya está ahí (mismo archivo)
            if d.exists():
                skipped.append({"file": s.name, "why": f"ya hay un archivo con ese nombre en {Path(dest_dir).name}"})
                continue
            d.parent.mkdir(parents=True, exist_ok=True)
            safe_move(str(s), str(d))
            moved.append((str(s), str(d)))
            changes[str(s)] = str(d)
        rb_stats = None
        if need_rb and any(src in rb for src in changes):
            if progress:
                progress("Corrigiendo rutas en Rekordbox…")
            rb_stats = unificar._rb_apply({k: v for k, v in changes.items() if k in rb}, {}, {}, progress)
    except Exception as e:
        log(f"Reorganizar falló, deshaciendo: {e!r}")
        for src, dst in reversed(moved):
            try:
                Path(src).parent.mkdir(parents=True, exist_ok=True)
                safe_move(dst, src)
            except Exception as e2:
                log(f"No pude deshacer {dst} -> {src}: {e2}")
        raise rekordbox_sync.RekordboxError(f"No se pudo reorganizar; se deshicieron los cambios. Detalle: {e}")
    log(f"Reorganizar: {len(moved)} movidos, {len(skipped)} saltados, rekordbox={rb_stats}")
    return {"moved": len(moved), "skipped": skipped, "rekordbox": rb_stats, "backup": backup, "changes": changes}


def move_unmatched(groups, files, cfg, progress=None):
    """Descargas que no coinciden con ninguna playlist analizada.

    groups: [(carpeta_en_descargas, carpeta_destino)] -> se mueven todos sus audios al destino
            y se borra la subcarpeta si queda vacía.
    files:  [(archivo, carpeta_destino)] elegidos a mano.
    Si en el destino ya está esa misma grabación, la descarga va a <descargas>/_duplicados; si tiene el mismo
    nombre pero dura distinto, se queda donde está y se pregunta.
    """
    import biblioteca
    import reglas
    inbox = Path(cfg["inbox"])
    dup_dir = inbox / "_duplicados"
    ex = reglas.Excluder(reglas.get(cfg))  # lo excluido en Reglas no se mueve
    ops = []
    for folder, dest in groups:
        for p in sorted(biblioteca.walk_audio(folder, ex)):
            ops.append((Path(p), Path(dest)))
    ops += [(Path(f), Path(d)) for f, d in files]
    moved, to_dups, errors = 0, 0, []
    journal, dup_of, conflicts = [], {}, []
    for n, (src, dest) in enumerate(ops, 1):
        if progress:
            progress(f"Moviendo {n}/{len(ops)}: {src.name}", n / max(1, len(ops)))
        try:
            if not src.exists():
                continue
            dest.mkdir(parents=True, exist_ok=True)
            target = dest / safe_file(src.name)
            if target.exists() and same_file(src, target):
                continue  # es el mismo archivo (otro camino): ya está en su lugar
            if target.exists() and same_recording(src, target):
                rel = src.relative_to(inbox) if inbox in src.parents else Path(src.name)
                t = _unique(dup_dir / rel)
                t.parent.mkdir(parents=True, exist_ok=True)
                safe_move(str(src), str(t))
                journal.append((str(src), str(t)))
                dup_of[str(src)] = str(target)
                to_dups += 1
            elif target.exists():  # mismo nombre, otra grabación: tú decides
                conflicts.append((str(src), str(target)))
            else:
                safe_move(str(src), str(target))
                journal.append((str(src), str(target)))
                moved += 1
        except Exception as e:
            errors.append(f"{src.name}: {e}")
            log(f"Error moviendo {src} -> {dest}: {e}")
    # borrar subcarpetas que quedaron vacías (solo con .DS_Store)
    for folder, _ in groups:
        root = Path(folder)
        for d in sorted((x for x in root.rglob("*") if x.is_dir()), key=lambda x: -len(x.parts)) + [root]:
            try:
                left = [e.name for e in os.scandir(d)]
                if all(x in (".DS_Store", "Thumbs.db") for x in left):
                    for x in left:
                        (d / x).unlink()
                    d.rmdir()
            except OSError:
                pass
    log(f"Organizar sin playlist: {moved} movidos, {to_dups} a _duplicados, {len(errors)} errores")
    return {"moved": moved, "duplicates": to_dups, "errors": errors, "journal": journal, "dup_of": dup_of,
            "conflicts": conflicts}
