"""2.66.4 («El Tiburón» en Merengue ADC): playlist que se lee de Rekordbox con dos versiones de la misma canción que
en BrainOrder se ven con el mismo archivo. Allá son dos archivos distintos: se pedía quitar una copia de más del
archivo que se ve (hay una sola), no salía nada y el aviso de repetida volvía siempre."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pathlib import Path
import app, config, plataforma
import dj_playlists as DJ
config.save = lambda c: None
config.log = lambda m: None
from fuentes import carpetas as FC
root = Path(tempfile.mkdtemp())
adc, mer = root / "Merengue ADC", root / "Merengue"
adc.mkdir(); mer.mkdir()
m4a = adc / "Proyecto Uno - El Tiburon (esta suena mas duro).m4a"; m4a.write_bytes(b"1" * 900)
aif = mer / "Proyecto Uno - El Tiburón.aif"; aif.write_bytes(b"2" * 900)
otra = mer / "Proyecto Uno - Esta Pegao.mp3"; otra.write_bytes(b"3" * 900)
E = {"name": "Merengue ADC", "program": "rekordbox", "ref": "77"}
PID = FC.entry_pid(E)
RB = {"paths": []}
DJ.read = lambda cfg, prog: {"77": {"name": "Merengue ADC", "paths": list(RB["paths"])}}
A = [v for v in vars(app).values() if isinstance(v, type) and hasattr(v, 'playlist_tracks_move')][0]
nk = plataforma.path_key


def armar(works=True):
    RB["paths"] = [str(m4a), str(aif), str(otra)]
    rows = [{"pos": n, "id": FC.track_id(p), "name": Path(p).stem, "source": s}
            for n, (p, s) in enumerate([(str(m4a), str(m4a)), (str(aif), str(m4a)), (str(otra), str(otra))])]
    pl = {"id": PID, "name": "Merengue ADC", "tracks": rows, "folder": str(adc)}
    o = A.__new__(A); o._cfg = {"dest_root": str(root), "folder_playlists": [E]}
    o._analysis = lambda: [pl]
    o._pl_ctx = lambda pid, an=None: (pl, "carpetas", E, None)
    o._pl_can_remove = lambda *a: True
    o._rb_ref = lambda *a: ("rekordbox", "77")
    o._rb_ready = o._set_stage = lambda *a: None
    o._task = lambda fn, k, l, files=False: fn()
    o._build_analysis = lambda light=True: [pl]
    o._relocate_ops = lambda ops, label, extra=None: {"moved": 0, "changes": {}}
    o._update_sp = lambda put: None
    o.ops = []

    def write(ops):  # como edit_by_ref: «remove» quita todas; «remove_one», una y solo si hay más de una
        o.ops += ops
        if works:
            gone = {nk(p) for p in ops[0]["remove"]}
            RB["paths"] = [p for p in RB["paths"] if nk(p) not in gone]
        return {"removed": 1}
    o._rb_write = write
    return o


# marque la fila que marque, sale la otra versión y se queda la que se usa
for pos in (1, 0):
    o = armar()
    x = o.playlist_tracks_move(PID, [pos], None)["result"]
    assert RB["paths"] == [str(m4a), str(otra)], (pos, RB)
    assert x.get("alt_out") == ["Proyecto Uno - El Tiburón"] and not x.get("still_rep") and not x.get("still"), x
    assert m4a.exists() and aif.exists() and otra.exists()  # ningún archivo se borra
# si el programa no la quitó, se dice
x = armar(works=False).playlist_tracks_move(PID, [1], None)["result"]
assert x.get("still_rep") == 1, x
# quitar una canción normal no toca las repetidas
o = armar()
o.playlist_tracks_move(PID, [2], None)
assert RB["paths"] == [str(m4a), str(aif)] and o.ops[0]["remove_one"] == [], (RB, o.ops)
# tres versiones con el mismo archivo: salen solo las marcadas y siempre queda una
P = [str(m4a), str(aif), str(mer / "Proyecto Uno - El Tiburon Remix.mp3")]
al = [{"id": FC.track_id(p), "source": str(m4a)} for p in P]
assert A._dj_shared_paths(P, [al[2]], al) == [P[2]]
assert A._dj_shared_paths(P, al[:1], al) == [P[1]]
assert A._dj_shared_paths(P, al, al) == [P[1], P[2]]
# el archivo que se ve no está en la playlist del programa: igual queda una
assert A._dj_shared_paths(P[1:], [al[1]], al) == [P[1]]
assert A._dj_shared_paths(P[1:2], [al[1]], al) == []
print("OK")
