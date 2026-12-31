"""2.66.2: una descarga que se parece a una que ya tienes, pero dura distinto, no cuenta como «por organizar»: espera
tu decisión una sola vez. Antes Organizar prometía moverla, no la movía y volvía a salir siempre."""
import os
import shutil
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
import biblioteca  # noqa: E402
import organizador  # noqa: E402

app.unificar.rb_paths = lambda progress=None: set()
app.destinos.DESTINATIONS["rekordbox"].available = lambda cfg: False
app.historial.record = lambda *a, **k: "op"
secs = {b"mungo pop": 211.4, b"mungo nueva": 219.3, b"reykon": 246.6, b"mortal": 254.1, b"igual a": 200.0, b"igual b": 200.4,
        b"nueva": 190.0}
biblioteca.duration = lambda p: secs.get(Path(p).read_bytes()) if os.path.isfile(p) else None
L, D = TMP / "L", TMP / "D"
MUNGO, MORTAL = D / "Mungo Jerry - In The Summertime.mp3", D / "LOS MORTAL COMBAT - Tu Cuerpo Me Llama.mp3"
sp = lambda i, name, arts, s: {"id": i * 22, "name": name, "artists": arts, "album": "", "url": "", "isrc": "", "duration_ms": int(s * 1000)}  # noqa: E731
PLS = [{"id": "pop", "name": "Pop", "tracks": [sp("a", "In the Summertime", ["Mungo Jerry"], 211.9),
                                               {**sp("b", "In The Summertime", ["Mungo Jerry"], 219.3), "id": "dir:1"}]},
       {"id": "cl", "name": "Clasicos", "tracks": [sp("c", "In the Summertime", ["Mungo Jerry"], 219.6)]},
       {"id": "reg", "name": "Reguetonces", "tracks": [sp("d", "Tu Cuerpo Me Llama", ["Reykon", "LOS MORTAL COMBAT"], 246.5)]},
       {"id": "ot", "name": "Otras", "tracks": [sp("e", "Repetida", ["Grupo"], 200), sp("f", "Nueva", ["Grupo"], 190)]}]


def setup():
    shutil.rmtree(L, ignore_errors=True)
    shutil.rmtree(D, ignore_errors=True)
    for p, data in ((L / "Pop" / "Mungo Jerry - In the Summertime.mp3", b"mungo pop"), (MUNGO, b"mungo nueva"),
                    (L / "Reguetonces" / "Reykon - Tu Cuerpo Me Llama.mp3", b"reykon"), (MORTAL, b"mortal"),
                    (L / "Otras" / "Grupo - Repetida.mp3", b"igual a"), (D / "Grupo - Repetida.mp3", b"igual b"),
                    (D / "Grupo - Nueva.mp3", b"nueva")):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    if not (L / "Pop" / MUNGO.name).exists():  # disco que distingue mayúsculas (Linux): en Mac es el mismo nombre
        (L / "Pop" / "Mungo Jerry - In the Summertime.mp3").rename(L / "Pop" / MUNGO.name)
    o = app.Api.__new__(app.Api)
    o._cfg = {"dest_root": str(L), "inbox": str(D), "library_roots": [], "rules": {"playlist_order": ["pop", "cl", "reg", "ot"]}}
    o._files = app._FilesLock()
    o._progress, o._state = lambda *a, **k: None, app.threading.RLock()
    o._dj_fix, o._dj_precheck = (lambda *a, **k: ({}, [])), (lambda *a: None)
    o._downloads_in_dj = lambda files: []
    o._task = lambda fn, key, label, files=False: {"ok": True, **fn()}

    def build(light=True):
        o._last = biblioteca.analyze(PLS, o._cfg)
        o._mark_waiting(o._last)
        return o._last
    o._build_analysis, o._analysis = build, lambda: o._last
    build()
    return o


def files():
    return {str(Path(d, f).relative_to(TMP)): Path(d, f).read_bytes() for r in (L, D) for d, _, fs in os.walk(r) for f in fs}


o = setup()
moves, dups = organizador.plan(o._last)
assert set(moves) == {str(D / "Grupo - Nueva.mp3")} and dups == {str(D / "Grupo - Repetida.mp3")}, (moves, dups)
st = o.inbox_status()
assert (st["count"], st["ready"], st["dups"], st["loose"], st["similar"]) == (4, 1, 1, [], []), st
assert {(w["file"], w["other"]) for w in st["waiting"]} == {(MUNGO.name, MUNGO.name), (MORTAL.name, "Reykon - Tu Cuerpo Me Llama.mp3")}
r = organizador.organize(o._last, o._cfg)
assert (r["moved"], r["duplicates"], r["conflicts"], r["errors"]) == (1, 1, [], []), r
before = files()
for _ in range(3):  # las que esperan no se mueven ni se vuelven a prometer
    o._build_analysis()
    assert organizador.plan(o._last) == ({}, set())
    organizador.organize(o._last, o._cfg)
    assert files() == before and len(o.name_conflicts()["items"]) == 2
print("en espera ok")

# un análisis guardado por una versión anterior (sin marcas): Organizar pregunta, no promete de nuevo
o = setup()
r = organizador.organize(biblioteca.analyze(PLS, o._cfg), o._cfg)
assert {Path(s).name for s, _ in r["conflicts"]} == {MUNGO.name, MORTAL.name} and MUNGO.exists() and MORTAL.exists(), r
print("análisis viejo ok")

for do in ("both", "other", "src"):
    o = setup()
    organizador.organize(o._last, o._cfg)
    o._build_analysis()
    r = o.name_resolve([{"src": str(MUNGO), "do": do}, {"src": str(MORTAL), "do": do}])
    assert r["result"][do] == 2 and not r["result"]["errors"], r["result"]
    assert o.name_conflicts()["items"] == [] and organizador.plan(o._last) == ({}, set())
    st = o.inbox_status()
    assert st["count"] == 0 and st["waiting"] == [], st
    assert len(files()) == 7, files()  # nada se borra
    got = {p["id"]: [(t["status"], Path(t["source"]).read_bytes() if t["source"] else None) for t in p["tracks"]] for p in o._last}
    print(do, got["pop"], got["cl"], got["reg"], sorted(x for x in files() if "ombat" in x.lower() or "ungo" in x))
    if do == "both":
        assert got["cl"][0][0] != "missing" and got["reg"][0] == ("ok", b"reykon")
        assert (L / "Reguetonces" / MORTAL.name).exists()  # se llama distinto: conserva su nombre
print("OK")
