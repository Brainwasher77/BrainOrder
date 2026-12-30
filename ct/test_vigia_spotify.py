"""2.65.0: aviso de playlists nuevas en Spotify. Las que ya tenías no avisan, una vacía espera a tener canciones,
las que crea o elimina BrainOrder no cuentan, otra cuenta no avisa de todo, y con Spotify en pausa no se pierde ninguna."""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

config.SUPPORT_DIR = Path(tempfile.mkdtemp())
config.save = lambda c: None
import app  # noqa: E402
import vigia_spotify as V  # noqa: E402


def M(i, total=3, **k):
    return {"id": i, "name": "PL " + i, "snapshot": "s" + i, "total": total, **k}


ids = lambda xs: [x["id"] for x in xs]  # noqa: E731

# --- la primera vez: lo que BrainOrder ya tenía en su lista es lo conocido (lo creado con la app cerrada sí avisa)
assert ids(V.find([M("c"), M("a"), M("b")], ["a", "b"])) == ["c"]
assert ids(V.find([M("c"), M("a"), M("b")], ["a", "b"])) == ["c"], "sin avisar todavía: sigue siendo nueva"
V.add([M("c")])
assert V.find([M("c"), M("a"), M("b")], ["a", "b"]) == []
assert ids(V.load()["news"]) == ["c"]
# --- vacía: espera, aunque entre a la lista de BrainOrder al recargar; avisa cuando tiene canciones
assert V.find([M("v", 0), M("a")], ["a", "b", "c"]) == []
assert V.find([M("v", 0), M("a")], ["a", "b", "c", "v"]) == []
assert ids(V.find([M("v", 5), M("a")], ["a", "b", "c", "v"])) == ["v"]
V.add([M("v")])
# --- creada por BrainOrder (ya está en su lista) o eliminada desde BrainOrder: no avisa
assert V.find([M("bo"), M("del"), M("a")], ["a", "bo"], ["del"]) == []
assert V.find([M("bo"), M("a")], ["a"]) == [], "quedó como conocida"
# --- otra cuenta de Spotify: ninguna coincide, no se avisa de todas; la siguiente nueva sí
assert V.find([M("x1"), M("x2")], []) == []
assert ids(V.find([M("x3"), M("x1"), M("x2")], [])) == ["x3"]
V.seen("c")
assert ids(V.load()["news"]) == ["v"]
V.seen()
assert V.load()["news"] == [] and "c" in V.load()["known"]
# --- estado dañado: empieza de cero, sin caerse
V._file().write_text("{mal", "utf-8")
assert V.find([M("a")], ["a"]) == []
# --- instalación nueva sin lista todavía
V._file().unlink()
assert V.find([M("a"), M("b")], []) == []
# --- opciones con valores raros
assert V.options({"spotify_watch": {"every": 1, "on": 0}}) == {"on": False, "every": 30, "system": True}

# --- de punta a punta con la Api: lee solo la nueva, la guarda, avisa a la ventana y al sistema
V._file().unlink(missing_ok=True)
A = [v for v in vars(app).values() if isinstance(v, type) and hasattr(v, "spotify_check_new")][0]
o = A.__new__(A)
o._cfg = {"setup_done": True}
o._running, o._reg, o._state = {}, app.threading.Lock(), app.threading.RLock()
CACHE = {"playlists": [{"id": "liked", "liked": True}, M("a", tracks=[]), M("b", tracks=[])]}
o._load_sp = lambda: CACHE
o._update_sp = lambda f: f(CACHE)
o._progress = lambda *a, **k: None
o._set_stage = lambda *a, **k: None
o._register_foreign = lambda sp: {}
o._spotify_on = lambda: True
o._task = lambda fn, key, label, files=False: {"ok": True, **fn()}
FOCUS = []


def build(focus=None, light=False, quiet=False):
    FOCUS.append(focus)
    return [{"id": p["id"], "name": p.get("name"), "pending": p.get("tracks") is None, "tracks": p.get("tracks") or []}
            for p in CACHE["playlists"]]


o._build_analysis = build


class Win:
    js, focus = [], False

    def evaluate_js(self, code):
        if "hasFocus" in code:
            return self.focus
        self.js.append(code)


class SP:
    metas, read, fail = [M("n", 2), M("a"), M("b")], [], None

    def list_mine(self):
        return self.metas

    def playlist_tracks(self, pid, progress=None, total=None):
        if self.fail:
            raise self.fail
        self.read.append(pid)
        return [{"id": "1", "status": "missing"}, {"id": "2", "status": "ok"}]


o._window, sp = Win(), SP()
o._sp = lambda: sp
SYS = []
V.notify = lambda t, x: SYS.append((t, x)) or True

r = o.spotify_check_new(auto=True)
time.sleep(0.05)
assert r["ok"] and r["items"] == [{"id": "n", "name": "PL n", "total": 2, "missing": 1, "inbox": 0}], r
assert sp.read == ["n"] and FOCUS == [{"n"}], "solo se lee la nueva"
assert CACHE["playlists"][0]["id"] == "n" and CACHE["playlists"][0]["analyzed_snapshot"] == "sn"
assert len(Win.js) == 1 and "onSpotifyNew" in Win.js[0]
assert SYS == [("Playlist nueva: PL n", "1 canción por descargar.")], SYS
assert o.spotify_check_new(auto=True)["items"] == [] and sp.read == ["n"] and len(Win.js) == 1, "una sola vez"
# en pausa a mitad: no se pierde, avisa en la próxima
sp.metas = [M("p")] + sp.metas
sp.fail = app.SpotifyPaused("pausa")
try:
    o.spotify_check_new(auto=True)
    raise SystemExit("debía avisar la pausa")
except app.SpotifyPaused:
    pass
sp.fail, Win.focus = None, True
assert [x["id"] for x in o.spotify_check_new(auto=True)["items"]] == ["p"]
time.sleep(0.05)
assert len(SYS) == 1, "con la ventana al frente no se repite en el sistema"
# mientras otra tarea corre (puede estar creando una playlist) no se decide nada
sp.metas = [M("imp")] + sp.metas
o._running = {"import": 1}
assert o.spotify_check_new(auto=True)["busy"] and "imp" not in V.load()["known"]
o._running = {}
CACHE["playlists"].insert(0, M("imp", tracks=[]))
assert o.spotify_check_new(auto=True)["items"] == []
# apagarlo y cambiar cada cuánto
assert o.spotify_watch_set({"on": False, "every": 60, "x": 1})["watch"]["every"] == 60
assert o._cfg["spotify_watch"] == {"on": False, "every": 60, "system": True}
print("ok")
