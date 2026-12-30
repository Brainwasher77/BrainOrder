"""«Axwell /\\ Ingrosso»: en Mac el nombre del archivo puede traer «\\» y pyrekordbox la vuelve «/», así que buscaba
un archivo que no existe y cancelaba TODO lo de Rekordbox. Organizar limpia el nombre y una canción mala no frena."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

if os.name == "nt":
    print("OK (en Windows no puede haber «\\» en un nombre)")
    sys.exit(0)

TMP = Path(tempfile.mkdtemp())
config.SUPPORT_DIR = TMP
config.save = lambda c: None
import organizador as O  # noqa: E402
import orden  # noqa: E402
import plataforma  # noqa: E402
import rb_cambios  # noqa: E402
import rekordbox_sync as RS  # noqa: E402

rb_cambios.BASELINE = TMP / "rb_baseline.json"
BAD = "Axwell _\\ Ingrosso - Dreamer.mp3"
GOOD = "Axwell __ Ingrosso - Dreamer.mp3"
assert plataforma.safe_file(BAD) == GOOD and plataforma.safe_file("Ñu - Sí.mp3") == "Ñu - Sí.mp3"
assert "\\" not in plataforma.safe_name("A \\ B")

inbox, dest = TMP / "in", TMP / "lib" / "Electronica-Dance"
inbox.mkdir()
dest.mkdir(parents=True)


def row(p, name, **k):
    return {"status": "ok", "source": str(p), "name": name, "artists": ["Axwell"], **k}


# ---- lo que ya está en su carpeta se renombra
(dest / BAD).write_bytes(b"a")
(dest / "Otra.mp3").write_bytes(b"b")
an = [{"id": "P", "name": "Electronica-Dance", "tracks": [row(dest / BAD, "Dreamer"), row(dest / "Otra.mp3", "Otra")]}]
assert O.rename_ops(an + an) == [(str(dest / BAD), str(dest), GOOD)]
assert BAD in orden.m3u_text(an[0], str(dest), "x").splitlines()  # la lista apunta al archivo real

# ---- y las descargas entran ya con el nombre limpio
(inbox / "X \\ Y - Z.mp3").write_bytes(b"c")
r = O.move_unmatched([], [(str(inbox / "X \\ Y - Z.mp3"), str(dest))], {"inbox": str(inbox)})
assert r["moved"] == 1 and (dest / "X _ Y - Z.mp3").is_file(), r


# ---- Rekordbox: una que no se puede agregar no frena a las demás, y no queda en la foto
class C:
    def __init__(self, p):
        self.ID, self.FolderPath = p, p


class Song:
    def __init__(self, c):
        self.ID, self.Content, self.ContentID, self.TrackNo = c.ID, c, c.ID, 1


class PL:
    def __init__(self, i, name, parent, attr=0):
        self.ID, self.Name, self.ParentID, self.Attribute, self.Songs, self.rb_local_deleted = i, name, parent, attr, [], 0


class Q(list):
    def first(self):
        return self[0] if self else None


class FakeDB:
    committed = 0

    def __init__(self, *a, **k):
        self.cs = []

    def get_playlist(self, ID=None, ParentID=None, Name=None):
        if ID is not None:
            return next((p for p in ST if str(p.ID) == str(ID)), None)
        return Q([p for p in ST if ParentID is None or (p.ParentID == ParentID and Name in (None, p.Name))])

    def get_content(self, FolderPath=None, **k):
        return Q([c for c in self.cs if c.FolderPath == FolderPath])

    def query(self, *a):
        return self

    def filter(self, *a):
        return []

    def get_artist(self, **k):
        return Q([C("art")])

    def add_content(self, path, **k):  # como pyrekordbox 0.5
        p = Path(str(path).replace("\\", "/"))
        p.stat()
        self.cs.append(C(str(p)))
        return self.cs[-1]

    def add_to_playlist(self, pl, c):
        pl.Songs.append(Song(c))

    def commit(self):
        FakeDB.committed += 1

    def rollback(self):
        pass

    close = rollback


import pyrekordbox  # noqa: E402

pyrekordbox.MasterDatabase = FakeDB
RS.backup = lambda: Path("/tmp/x.db")
RS.rekordbox_running = lambda: False
for master in (True, False):
    e = PL("10", "Electronica-Dance", "1")
    ST = [PL("1", "BL", "root", 1), e]
    st = RS.sync(an, {"rekordbox_folder": "BL", "rb_master": master, "_rb_base": {"10": {"pid": "P", "paths": []}}})
    assert [s.ContentID for s in e.Songs] == [str(dest / "Otra.mp3")], e.Songs
    assert st["rejected"] == [str(dest / BAD)] and st["tracks_added"] == 1
    assert st["baseline"]["10"]["paths"] == [str(dest / "Otra.mp3")], st["baseline"]
    # con el nombre limpio (lo que hace Organizar) entra
    e.Songs = []
    (dest / GOOD).write_bytes(b"a")
    ok = [{**an[0], "tracks": [row(dest / GOOD, "Dreamer"), an[0]["tracks"][1]]}]
    st = RS.sync(ok, {"rekordbox_folder": "BL", "rb_master": master, "_rb_base": {"10": {"pid": "P", "paths": []}}})
    assert len(e.Songs) == 2 and not st.get("rejected"), st
assert FakeDB.committed == 4
print("OK")

# ---- app: el renombrado llega a Traktor y a Serato, y queda en Historial
import app  # noqa: E402
import historial  # noqa: E402
from destinos import serato as SE, traktor as TK  # noqa: E402

(dest / GOOD).unlink()
nml = TMP / "collection.nml"
nml.write_text('<?xml version="1.0" encoding="UTF-8" standalone="no" ?><NML VERSION="19"><COLLECTION ENTRIES="0"></COLLECTION>'
               '<PLAYLISTS><NODE TYPE="FOLDER" NAME="$ROOT"><SUBNODES COUNT="0"></SUBNODES></NODE></PLAYLISTS></NML>', "utf-8")
sd = TMP / "_Serato_"
(sd / "Subcrates").mkdir(parents=True)
TK.running = SE.running = lambda: False
TK.nml_path = lambda cfg: str(nml)
SE._serato_dir_for = lambda root, cfg: sd
cfg = {"rekordbox_folder": "BL", "dest_root": str(TMP / "lib"),
       "destinations": {"serato": {"enabled": True, "dir": str(sd)}, "traktor": {"enabled": True}}}
TK.sync(an, cfg)
SE.sync(an, cfg)
crates = lambda: b"".join(f.read_bytes() for f in (sd / "Subcrates").glob("*.crate"))  # noqa: E731
assert BAD in nml.read_text("utf-8") and BAD.encode("utf-16-be") in crates()
A = [v for v in vars(app).values() if isinstance(v, type) and hasattr(v, "_relocate_ops")][0]
o = A.__new__(A)
o._cfg, o._progress, o._files = cfg, lambda *a, **k: None, app._FilesLock()
app.destinos.enabled_keys = lambda c: ["traktor", "serato"]
app.unificar.rb_paths = lambda p=None: set()
historial.record = lambda *a, **k: "op"
res = o._relocate_ops(O.rename_ops(an), "x")
assert res["changes"] == {str(dest / BAD): str(dest / GOOD)} and (dest / GOOD).is_file() and not (dest / BAD).exists()
assert BAD not in nml.read_text("utf-8") and GOOD in nml.read_text("utf-8")
assert BAD.encode("utf-16-be") not in crates() and GOOD.encode("utf-16-be") in crates()
print("programas de DJ ok")
