"""2.60.1: el aviso «Canciones nuevas en «Tropipop»» ya no se repite.
- Una canción que ya está en la playlist de Spotify no cuenta como nueva aunque su archivo pase por la carpeta
  (su archivo vive en la carpeta de otra playlist con más prioridad).
- Lo que ya respondiste (Agregar o «solo en la carpeta») no se vuelve a preguntar aunque el archivo salga y vuelva.
- Al quitar una canción de una playlist de carpeta en Rekordbox, el archivo va a la carpeta de la playlist con
  más prioridad (la misma que elige Organizar), no a la primera que aparezca."""
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp())
config.SUPPORT_DIR = TMP
config.save = lambda c: None
import app  # noqa: E402

lib = TMP / "BRAIN LIBRARY"
trop = lib / "Generos Crossover" / "Tropipop"
adc = lib / "ADC" / "Electronica ADC"
for d in (trop, adc):
    d.mkdir(parents=True)
for f in ("Bacilos - Caraluna.mp3",):
    (trop / f).write_bytes(b"x" * 10)
animals_home = adc / "Martin Garrix - Animals.mp3"
animals_home.write_bytes(b"y" * 10)

o = app.Api.__new__(app.Api)
key = app.plataforma.path_key(trop)
o._cfg = {"dest_root": str(lib), "spotify_links": {key: {
    "path": str(trop), "pid": "sp_trop", "name": "Tropipop",
    "files": [app.plataforma.path_key(trop / "Bacilos - Caraluna.mp3")]}}}
AN = [{"id": "sp_trop", "name": "Tropipop", "folder": str(trop), "tracks": [
          {"source": str(trop / "Bacilos - Caraluna.mp3")}, {"source": str(animals_home)}]},
      {"id": "sp_adc", "name": "Electronica ADC", "folder": str(adc), "tracks": [{"source": str(animals_home)}]}]
o._analysis = lambda: AN
o._dead_links = lambda: []
o._window = None
o._fold_told = set()
o._state = threading.RLock()
o._files = app._FilesLock()
o._reg = threading.Lock()
o._running, o._queued, o._cancel, o._task_seq = {}, set(), set(), 0
o._tl = threading.local()
o._progress = lambda *a, **k: None
o._set_stage = lambda *a: None
o._build_analysis = lambda light=True: AN
asked = []


class Win:
    def evaluate_js(self, js):
        asked.append(js)


o._window = Win()


def check_twice():
    asked.clear()
    o._check_linked_folders()
    o._check_linked_folders()  # el aviso sale en la segunda vuelta que ve lo mismo
    return asked


# 1. Animals pasa por Tropipop (ya está en la playlist de Spotify): NO se pregunta
shutil.copy(animals_home, trop / animals_home.name)
assert not check_twice(), asked
(trop / animals_home.name).unlink()

# 2. una canción de verdad nueva sí se pregunta; respondes «solo en la carpeta»
new = trop / "Fonseca - Te Mando Flores.mp3"
new.write_bytes(b"z" * 10)
assert check_twice() and "Te Mando Flores" in asked[0], asked
r = o.link_add(str(trop), False)
assert r["ok"], r

# 3. la canción sale de la carpeta (Organizar la muda) y vuelve: no se pregunta otra vez
moved = adc / new.name
new.rename(moved)
o._fold_told.clear()
assert not check_twice(), asked
moved.rename(new)
assert not check_twice(), asked

# 4. al sacarla de una playlist de carpeta en Rekordbox: a la carpeta de la playlist con más prioridad
f = str(lib / "Organizar" / "x.mp3")
AN2 = [{"id": "dir:a", "folder": str(lib / "Organizar"), "tracks": [{"source": f}]},
       {"id": "sp_trop", "folder": str(trop), "tracks": [{"source": f}]},
       {"id": "sp_adc", "folder": str(adc), "tracks": [{"source": f}]}]
o._cfg["rules"] = {"playlist_order": ["sp_adc", "sp_trop"]}
import reglas  # noqa: E402
reglas.get = lambda cfg: cfg.get("rules") or {}
assert o._rb_home_for(f, "dir:a", AN2) == str(adc)
o._cfg["rules"] = {"playlist_order": ["sp_trop", "sp_adc"]}
assert o._rb_home_for(f, "dir:a", AN2) == str(trop)
print("ok")
