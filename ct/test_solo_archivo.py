"""2.66.3: las canciones que solo tienes como archivo (Spotify no las encontró) no se pierden al volver a leer la playlist,
y Organizar no quita muchas canciones de Rekordbox sin preguntar. Caso real: «Reguetonces» bajó de 1168 a 572."""
import copy
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp()).resolve()
config.SUPPORT_DIR = TMP / "sup"
config.SUPPORT_DIR.mkdir()
config.save = lambda c: None
import app  # noqa: E402
import cola_spotify  # noqa: E402
import rekordbox_sync as RS  # noqa: E402
from fuentes import carpetas as FC  # noqa: E402

cola_spotify.pending_tracks = lambda pid: []
SP = lambda c: c * 22  # noqa: E731
sp = lambda c, n, *a: {"id": SP(c), "name": n, "artists": list(a)}  # noqa: E731
lo = lambda i, n, a: {"id": FC.PREFIX + i, "name": n, "artists": [a]}  # noqa: E731
old = [sp("a", "Uno", "Zion", "Lennox"), lo("1", "Solo Archivo", "Grupo"), lo("2", "Dos", "Zion, Lennox"), lo("3", "Tres", "Ozuna")]
o = app.Api.__new__(app.Api)
o._cfg, o._an, o._state = {}, None, app.threading.RLock()
cache = {"playlists": [{"id": "reg", "name": "Reguetonces", "tracks": old}]}
o._load_sp = lambda: cache
# Spotify trae 1 vieja y 2 nuevas; «Dos» y «Tres» ya entraron allá: su fila local sobra. La que Spotify no tiene, se queda
new = [sp("a", "Uno", "Zion", "Lennox"), sp("b", "Dos", "Zion", "Lennox"), sp("c", "Tres", "Ozuna", "Otro")]
got = o._with_pending("reg", new)
assert [t["id"] for t in got] == [SP("a"), SP("b"), SP("c"), FC.PREFIX + "1"], got
assert [t["id"] for t in o._with_pending("reg", got)] == [t["id"] for t in got]  # otra lectura: igual, sin repetir
assert o._with_pending("reg", None) is None and o._with_pending("otra", new) == new
print("releer ok")

# misma canción escrita distinto pero con el mismo archivo: una sola fila (Pop mostraba 444 dos veces)
res = [{"id": SP("p"), "tracks": [{"id": SP("a"), "source": "/m/x.mp3", "pos": 0}, {"id": FC.PREFIX + "9", "source": "/m/x.mp3", "pos": 1},
                                  {"id": FC.PREFIX + "8", "source": "/m/y.mp3", "pos": 2}]},
       {"id": "dir:c", "tracks": [{"id": FC.PREFIX + "9", "source": "/m/x.mp3", "pos": 0}, {"id": FC.PREFIX + "7", "source": "/m/x.mp3", "pos": 1}]}]
app.Api._drop_local_twins(res)
assert [(r["id"], r["pos"]) for r in res[0]["tracks"]] == [(SP("a"), 0), (FC.PREFIX + "8", 1)] and len(res[1]["tracks"]) == 2
print("una sola fila ok")


# ------------------------------------------------ Rekordbox
class Song:
    def __init__(s, p, n):
        s.Content, s.TrackNo = type("C", (), {"FolderPath": p, "ID": p})(), n


class DB:
    def __init__(s, pls):
        s.pls = pls

    def get_playlist(s, ID=None):
        return s.pls.get(ID)


L = TMP / "L"
L.mkdir()
files = []
for i in range(30):
    f = L / f"Grupo - Tema {i}.mp3"
    f.write_bytes(b"x%d" % i)
    files.append(str(f))
row = lambda f: {"status": "ok", "source": f, "name": Path(f).stem, "artists": []}  # noqa: E731
db = DB({"R": type("P", (), {"Songs": [Song(f, i) for i, f in enumerate(files)]})(),
         "S": type("P", (), {"Songs": [Song(f, i) for i, f in enumerate(files[:3])]})()})
inside = {"R": {"name": "Reguetonces", "folder": []}, "S": {"name": "Pop", "folder": []}}
base = {"R": {"pid": "reg", "paths": files}, "S": {"pid": "pop", "paths": files[:3]}}
an = [{"id": "reg", "name": "Reguetonces", "tracks": [row(f) for f in files[:5]]}, {"id": "pop", "name": "Pop", "tracks": [row(f) for f in files[:2]]}]
ids = {"reg": "R", "pop": "S"}
h = RS._mass_removal(db, an, inside, ids, base, set())
assert {k: len(v["paths"]) for k, v in h.items()} == {"reg": 25, "pop": 1}, h  # la única de Pop también espera
assert RS._mass_removal(db, an, inside, ids, base, {"reg"}) == {}  # ya dijiste que sí: queda 1, que es normal
few = copy.deepcopy(an)
few[0]["tracks"] = [row(f) for f in files[:15]]
assert RS._mass_removal(db, few, inside, ids, base, set()) == {}  # 16 en total: se quitan como siempre
print("no quita muchas ok")

# «Conservarlas»: vuelven a la playlist en BrainOrder, una vez cada una, y otra lectura de Spotify ya no las pierde
o._rb_held = list(h.values())
o._progress = lambda *a, **k: None
o._task = lambda fn, key, label, files=False: {"ok": True, **fn()}
cache["playlists"] = [{"id": "reg", "name": "Reguetonces", "tracks": list(new)}, {"id": "pop", "name": "Pop", "tracks": []}]
o._update_sp = lambda f: f(cache)
o._build_analysis = lambda light=True: []
r = o.rb_held_resolve(True)
assert r["count"] == 26 and r["kept"] and len(cache["playlists"][0]["tracks"]) == 28 and len(cache["playlists"][1]["tracks"]) == 1
assert len(o._with_pending("reg", list(new))) == 28
o._rb_held = list(h.values())
r = o.rb_held_resolve(False)
assert o._cfg["rb_allow_remove"] == ["reg", "pop"] and not r["kept"]
print("OK")
