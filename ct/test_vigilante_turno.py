"""2.60.0: el vigilante de Rekordbox TOMA el turno de archivos antes de mover tus playlists a la carpeta de
BrainOrder o mudar archivos (antes solo miraba que estuviera libre y una tarea podía escribir al mismo tiempo)."""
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
import rb_cambios  # noqa: E402


class Stop(BaseException):
    pass


calls = [0]
real_sleep = time.sleep


def fake_sleep(s):
    calls[0] += 1
    if calls[0] > 1:
        raise Stop()


o = app.Api.__new__(app.Api)
o._cfg = {"rb_adopt": [{"ref": "1"}], "rb_moves": [{"src": "a", "dest": "b"}]}
o._files = app._FilesLock()
o._window = None
o._root_check = lambda: None
seen = {}


def other_can_enter():
    r = []
    t = threading.Thread(target=lambda: r.append(o._files.acquire(blocking=False) and (o._files.release() or True)))
    t.start(); t.join()
    return r[0]


o._rb_adopt_run = lambda: seen.setdefault("adopt", (o._files.locked(), other_can_enter())) and None
o._rb_run_moves = lambda: seen.setdefault("moves", (o._files.locked(), other_can_enter())) and None
app.rekordbox_sync.rekordbox_running = lambda: False
rb_cambios.db_mtime = lambda: None
time.sleep = fake_sleep
try:
    o._watch_rekordbox()
except Stop:
    pass
finally:
    time.sleep = real_sleep
assert seen.get("adopt") == (True, False), seen
assert seen.get("moves") == (True, False), seen
assert not o._files.locked()

# con una tarea moviendo archivos, el vigilante no entra (y no se queda esperando)
calls[0] = 0
seen.clear()
hold = threading.Event()
done = threading.Event()


def task():
    o._files.acquire()
    hold.set()
    done.wait(5)
    o._files.release()


th = threading.Thread(target=task)
th.start()
hold.wait()
time.sleep = fake_sleep
try:
    o._watch_rekordbox()
except Stop:
    pass
finally:
    time.sleep = real_sleep
done.set()
th.join()
assert not seen, seen
print("ok")
