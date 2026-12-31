"""2.66.3: la misma playlist no sale dos veces. Spotify puede mandarla en dos páginas seguidas («Frenchcore» salía
repetida, y al fusionarla con su doble decía «Elige otra playlist» porque era ella misma)."""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp())
config.SUPPORT_DIR = TMP
import app  # noqa: E402
from spotify_api import Spotify  # noqa: E402

app.CACHE_SPOTIFY, app.CACHE_ANALYSIS = TMP / "sp.json", TMP / "an.json"
me = {"id": "yo"}
pl = lambda i, n, o="yo": {"id": i, "name": n, "owner": {"id": o}, "tracks": {"total": 1}, "snapshot_id": "s"}  # noqa: E731
s = Spotify.__new__(Spotify)
s.me, s.paged = (lambda: me), (lambda *a, **k: [pl("a", "Uno"), pl("f", "Frenchcore"), pl("f", "Frenchcore"), pl("b", "Frenchcore"),
                                                 pl("x", "Ajena", "otro"), pl("x", "Ajena", "otro")])
assert [p["id"] for p in s.list_mine()] == ["a", "f", "b"]  # «b» se llama igual pero es OTRA: se queda
assert [p["id"] for p in s.foreign] == ["x"]

# lo que ya quedó repetido en el disco se arregla solo al abrir
rep = [{"id": "f", "name": "Frenchcore", "tracks": [{"id": "1"}]}, {"id": "f", "name": "Frenchcore", "tracks": [{"id": "1"}]},
       {"id": "b", "name": "Otra", "tracks": []}]
app.CACHE_SPOTIFY.write_text(json.dumps({"playlists": rep}))
app.CACHE_ANALYSIS.write_text(json.dumps(rep))
o = app.Api.__new__(app.Api)
o._cfg, o._an, o._state = {}, None, app.threading.RLock()
assert [p["id"] for p in o._load_sp()["playlists"]] == ["f", "b"]
assert [p["id"] for p in o._analysis()] == ["f", "b"]
o._update_sp(lambda d: d["playlists"].append({"id": "f", "name": "Frenchcore", "tracks": []}))
got = json.loads(app.CACHE_SPOTIFY.read_text())["playlists"]
assert [p["id"] for p in got] == ["f", "b"] and got[0]["tracks"], got  # se queda la que tiene sus canciones
print("OK")
