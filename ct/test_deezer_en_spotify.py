"""2.66.5: playlist de Spotify donde se juntó una de Deezer («Industrial Techno - Brainwasherdj»: 15 en Spotify y 84 de
Deezer que nunca entraron). La misma grabación sale una vez, las de Deezer no se pierden al releer, se pueden quitar y
se pueden pasar a Spotify; las que Spotify no tiene se quedan como «solo archivo»."""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
TMP = Path(tempfile.mkdtemp()).resolve()
config.SUPPORT_DIR = TMP
config.save = lambda c: None
config.log = lambda m: None
import app, cola_spotify as Q
from fuentes import carpetas as FC
Q.FILE = TMP / "cola.json"
A = app.Api
SP = lambda c: c * 22


def f(n):
    p = TMP / n
    p.write_bytes(n.encode())
    return str(p)


def rows():
    r = lambda i, n, a, ms, isrc="", src=None, pos=0: {"id": i, "name": n, "artists": [a], "duration_ms": ms, "isrc": isrc,
                                                      "source": src, "status": "ok" if src else "missing", "pos": pos}
    v, o, u = f("ROBPM - Vision.mp3"), f("Klaudia Gawlas - Obsession.mp3"), f("Airod - Universe.mp3")
    return [r(SP("a"), "Obsession", "Klaudia Gawlas", 394960, "DEY1", o, 0), r(SP("b"), "Vision", "ROBPM", 294545, "ITB354", v, 3),
            r("dz:1", "Obsession (Original Mix)", "Klaudia Gawlas", 394000, "DEY1", o, 4),
            r("dz:2", "Vision", "ROBPM", 354000, "ITB352", v, 5),
            r("dz:3", "Grizzlor", "T78", 440000, "ITB841", f("T78 - Grizzlor.mp3"), 6),
            r("dz:4", "Rara", "Nadie", 200000, "XX1", f("Nadie - Rara.mp3"), 7),
            r("dz:6", "Universe", "Airod", 477000, "TCA1", u, 9),
            r(SP("c"), "Craving - Part 2", "Klaudia Gawlas", 383230, "DEY8", None, 1), r(SP("d"), "Universe", "AIROD", 476598, "TCA1", None, 2),
            r("dz:5", "Craving (Part 2)", "Klaudia Gawlas", 383000, "DEY8", None, 8)]


# 1) la misma grabación, una vez; dos versiones de distinta duración siguen las dos; el orden no cambia
a = {"id": SP("p"), "tracks": rows()}
A._drop_local_twins([a])
got = sorted(a["tracks"], key=lambda r: r["pos"])
assert [r["id"] for r in got] == [SP("a"), SP("c"), SP("d"), SP("b"), "dz:2", "dz:3", "dz:4"], got
assert [r["pos"] for r in got] == list(range(7))
assert got[2]["source"].endswith("Universe.mp3") and got[2]["status"] == "ok" and got[2]["id"] == SP("d")  # hereda el archivo
b = {"id": "dz:9", "tracks": rows()}
A._drop_local_twins([b])
assert len(b["tracks"]) == 10  # una playlist de Deezer no se toca

# 2) releer de Spotify no pierde las de Deezer (y no devuelve las que ya están)
o = A.__new__(A)
o._cfg, o._an, o._state = {}, None, app.threading.RLock()
cache = {"playlists": [{"id": SP("p"), "name": "IT", "tracks": rows()}]}
o._load_sp = lambda: cache
o._update_sp = lambda put: put(cache)
new = [r for r in rows() if A._SP_ID.fullmatch(r["id"])]
for t in new:
    t["source"] = None  # lo que llega de Spotify no trae archivo
ids = [t["id"] for t in o._with_pending(SP("p"), list(new))]
assert ids == [t["id"] for t in new] + ["dz:2", "dz:3", "dz:4"], ids

# 3) quitar una fila de Deezer: sale de BrainOrder y no se le pide nada a Spotify
pl = {"id": SP("p"), "name": "IT", "tracks": a["tracks"], "folder": None}
calls = []
o._analysis = lambda: [pl]
o._pl_ctx = lambda pid, an=None: (pl, "spotify", None, None)
o._pl_can_remove = lambda *x: True
o._is_foreign = lambda pid: False
o._rb_ref = o._rb_ready = o._set_stage = o._progress = lambda *x, **k: None
o._task = lambda fn, k, l, files=False: {"ok": True, **fn()}
o._build_analysis = lambda light=True: [pl]
o._relocate_ops = lambda ops, label, extra=None: {"moved": 0, "changes": {}}
o._cfg = {"dest_root": str(TMP)}


class Sp:
    def remove_items(self, *x):
        calls.append(x)

    def add_items(self, pid, uris):
        calls.append(uris)
        return "s2"

    def search_track(self, **k):
        raise AssertionError("no hacía falta buscar por nombre")


o._sp = o._spotify_ready = lambda: Sp()
pos = next(r["pos"] for r in a["tracks"] if r["id"] == "dz:2")
x = o.playlist_tracks_move(SP("p"), [pos], None)["result"]
assert not calls and not x.get("no_uri") and "dz:2" not in {t["id"] for t in cache["playlists"][0]["tracks"]}, (calls, x)

# 4) pasarlas a Spotify: entra la que existe; la que Spotify no tiene se queda como solo archivo
a["tracks"] = [r for r in a["tracks"] if r["id"] != "dz:2"]
pl["tracks"] = a["tracks"]
o._sp_have = lambda *x, **k: {"spotify:track:" + r["id"] for r in new}
o._spotify_uri_for = lambda p, *x: {"uri": "spotify:track:" + SP("g"), "name": "Grizzlor", "artists": ["T78"]} if "Grizzlor" in p else None
r = o.playlist_push_spotify(SP("p"))["result"]
assert r["state"] == "ok" and r["added"] == 1 and r["unresolved"] == 1 and calls == [["spotify:track:" + SP("g")]], (r, calls)
ids = [t["id"] for t in cache["playlists"][0]["tracks"]]
assert SP("g") in ids and "dz:3" not in ids and "dz:4" not in ids and FC.track_id("Nadie - Rara.mp3") in ids, ids

# 5) con Spotify en pausa queda en la cola con lo necesario para no perder ninguna
Q.add({"kind": "merge_add", "pid": "p", "name": "x", "paths": ["a"], "local_ids": ["dz:1"], "local_lab": {"dz:1": "a"}})
Q.add({"kind": "merge_add", "pid": "p", "name": "x", "paths": ["b"], "local_ids": ["dz:2"], "local_lab": {"dz:2": "b"}})
j = Q.load()
assert len(j) == 1 and j[0]["local_ids"] == ["dz:1", "dz:2"] and j[0]["local_lab"] == {"dz:1": "a", "dz:2": "b"}, j
print("OK")
