"""2.60.0: «Agregar todas» (tarea con el turno de archivos) suma a una playlist que ya existe y muda sus canciones
nuevas: antes se esperaba a sí misma 10 min por playlist y fallaba con «Hay otra tarea moviendo archivos».
También: el turno sigue siendo de una sola tarea (otro hilo no entra) y el vigilante lo toma de verdad."""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp())
config.SUPPORT_DIR = TMP
config.save = lambda c: None
import app  # noqa: E402
import carpetas_nuevas as CN  # noqa: E402
import dj_playlists as DJ  # noqa: E402
import organizador  # noqa: E402

# --- el turno: la misma tarea puede volver a pedirlo; otra no
L = app._FilesLock()
assert not L.locked()
assert L.acquire(blocking=False) and L.acquire(timeout=1) and L.locked()
got = []
t = threading.Thread(target=lambda: got.append(L.acquire(blocking=False)))
t.start(); t.join()
assert got == [False], "otro hilo no puede tomar el turno"
L.release(); assert L.locked()
L.release(); assert not L.locked()
t = threading.Thread(target=lambda: got.append(L.acquire(blocking=False)) or L.release())
t.start(); t.join()
assert got[-1] is True

# --- «Agregar todas» con una que ya existe y trae una canción nueva
CN.dj_mark = lambda *a, **k: None
NEW = TMP / "desc" / "nueva.mp3"
NEW.parent.mkdir(parents=True)
NEW.write_bytes(b"x")
LISTS = {"10": {"name": "Salsa vieja", "paths": [str(NEW)], "folder": ""}}
DJ.read = lambda cfg, program: LISTS
o = app.Api.__new__(app.Api)
o._cfg = {"pl_groups": {}, "dest_root": str(TMP / "lib")}
o._progress = lambda *a, **k: None
o._set_stage = lambda *a: None
o._state = threading.RLock()
o._files = app._FilesLock()
o._reg = threading.Lock()
o._running, o._queued, o._cancel, o._task_seq, o._window = {}, set(), set(), 0, None
o._tl = threading.local()
o._an = [{"id": "sp1", "name": "Salsa vieja", "source": "spotify", "tracks": []}]
o._analysis = lambda: o._an
o._build_analysis = lambda light=True: o._an
o._dj_novelty = lambda name, paths, lib=None: {"existing": {"id": "sp1", "name": "Salsa vieja", "source": "spotify"},
                                              "new": [str(NEW)]}
o._nov_summary = lambda nov: {}
o._nov_files = lambda nov: list(nov["new"])
o._spotify_do = lambda *a, **k: {}
o._dj_group = lambda *a: None
o._rb_adopt_after_import = lambda *a: None
o._dj_precheck = lambda: None
o._dj_fix = lambda *a, **k: ({}, [])
MOVED = []
organizador.relocate = lambda ops, cfg, p: MOVED.extend(ops) or {"moved": len(ops), "skipped": [], "changes": {}}
app.rekordbox_sync.rekordbox_running = lambda: True
t0 = time.time()
r = o.dj_import_all("rekordbox", ["10"], {"keep_folder": False, "spotify": False})
assert time.time() - t0 < 5, "se quedó esperando el turno que ya tenía"
assert r["ok"] and not r["result"]["errors"] and r["result"]["done"], r
assert MOVED and MOVED[0][0] == str(NEW), MOVED
assert not o._files.locked()
print("ok")
