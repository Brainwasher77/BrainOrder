"""2.66.6: canciones que mandas a Mixed In Key y él no marca (no escribe nada en el archivo). Se quedaban para siempre en
«Sin Mixed In Key»; ahora, pasado un rato, se ponen aparte. Si el archivo cambia, vuelve a contar."""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app, config, plataforma
config.save = lambda c: None
T = Path(tempfile.mkdtemp())
a, b = str(T / "a.mp3"), str(T / "b.mp3")
for p in (a, b):
    Path(p).write_bytes(b"x")
o = app.Api.__new__(app.Api)
o._cfg = {}
o._mik_app = lambda: "/Applications/Mixed In Key 11.app"
o._mik_watch_start = lambda paths: setattr(o, "_mik_watch", {p: 1 for p in paths})
plataforma.open_with_mik = lambda paths, app=None: len(paths)
assert o.mik_send([a, b])["sent"] == 2
i = o.mik_info()
assert i["stuck"] == [] and i["watching"] == 2, i          # recién mandadas: se esperan
for v in o._cfg["mik_sent"].values():
    v["t"] -= 5000
i = o.mik_info()
assert sorted(i["stuck"]) == [a, b] and i["watching"] == 0  # el archivo sigue igual: aparte
Path(b).write_bytes(b"xyz")                                 # Mixed In Key (o tú) cambió el archivo
assert o._mik_stuck() == [a]
o.mik_send([a, b])                                          # otra vez: la que no marca sigue aparte, la otra se espera
assert o._mik_stuck() == [a] and time.time() - o._cfg["mik_sent"][b]["t"] < 5
os.remove(a)
assert o._mik_stuck() == []
print("OK")
