"""Playlists repetidas (gemelas): la de Spotify y su copia de Rekordbox/Deezer quedan en UNA (con todas las
canciones); en Rekordbox se queda la original y se le suma lo de las copias; Organizar no vuelve a crear otra."""
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp())
config.SUPPORT_DIR = TMP
config.save = lambda c: None
import app  # noqa: E402
import cola_spotify  # noqa: E402
import carpetas_nuevas as CN  # noqa: E402
import rb_cambios  # noqa: E402
import rekordbox_sync as RS  # noqa: E402
from fuentes import carpetas as FC  # noqa: E402

rb_cambios.BASELINE = TMP / "rb_baseline.json"
CN.STATE = TMP / "carpetas.json"


class Content:
    def __init__(self, i, path):
        self.ID, self.FolderPath = i, path


class Song:
    def __init__(self, c, n):
        self.Content, self.ContentID, self.TrackNo = c, c.ID, n


class PL:
    def __init__(self, i, name, parent, attr=0, created=""):
        self.ID, self.Name, self.ParentID, self.Attribute, self.Songs = i, name, parent, attr, []
        self.created_at, self.rb_local_deleted = created, 0


class Q(list):
    def first(self):
        return self[0] if self else None


class FakeDB:
    def __init__(self, *a, **k):
        self.pls = ST["pls"]

    def get_playlist(self, ID=None, ParentID=None, Name=None):
        if ID is not None:
            return next((p for p in self.pls if str(p.ID) == str(ID)), None)
        if ParentID is None and Name is None:
            return Q(self.pls)
        return Q([p for p in self.pls if p.ParentID == ParentID and (Name is None or p.Name == Name)])

    def create_playlist_folder(self, name, parent=None):
        p = PL("F" + name, name, parent.ID if parent else "root", 1)
        self.pls.append(p)
        return p

    def create_playlist(self, name, parent=None):
        p = PL("N" + str(len(self.pls)), name, parent.ID if parent else "root")
        self.pls.append(p)
        return p

    def move_playlist(self, pl, parent=None):
        pl.ParentID = parent.ID

    def delete_playlist(self, pl):
        self.pls.remove(pl)

    def add_to_playlist(self, pl, c):
        pl.Songs.append(Song(c, len(pl.Songs) + 1))

    def remove_from_playlist(self, pl, s):
        pl.Songs.remove(s)

    def get_content(self, FolderPath=None, **k):
        return Q([x for x in C.values() if x.FolderPath == FolderPath])

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


import pyrekordbox  # noqa: E402

pyrekordbox.MasterDatabase = FakeDB
RS.backup = lambda: Path("/tmp/x.db")
RS.rekordbox_running = lambda: False
C = {k: Content(k, f"/m/{k}.mp3") for k in "abcdefgh"}


def pl(i, name, parent, songs, created=""):
    p = PL(i, name, parent, 0, created)
    for n, k in enumerate(songs, 1):
        p.Songs.append(Song(C[k], n))
    return p


def tree():
    return [PL("1", "BRAINLIBRARY", "root", 1), PL("g", "Generos", "1", 1), PL("o", "Organizar", "1", 1)]


# ---------------- twin_key
assert RS.twin_key("Acid Techno 2026 ") == RS.twin_key("acid  techno 2026")
assert RS.twin_key("Rock Español ADC") == RS.twin_key("rock espanol adc")
assert RS.twin_key("Tech House ☀️") != RS.twin_key("Tech House")

# ---------------- join_twins en Rekordbox
ST = {"pls": tree() + [
    pl("100", "Pop", "g", "abc", "2026-09-08"),     # original agregada a BrainOrder (dir:L)
    pl("101", "Pop", "o", "d", "2026-11-10"),       # copia vieja de una playlist que ya no existe
    pl("102", "Pop", "g", "ae", "2026-11-16"),      # copia que Organizar creó para la de Spotify (K)
    pl("200", "Acid Techno 2026", "g", "fg", "2026-10-09"),
    pl("201", "Acid techno 2026", "g", "fgh", "2026-10-15"),
    pl("300", "Salsa", "g", "a", "2026-09-01"),     # dos playlists DISTINTAS de BrainOrder: no se tocan
    pl("301", "salsa", "o", "b", "2026-09-02"),
    pl("400", "Jungle House", "g", "ab", "2026-09-08"),
    pl("401", "Jungle House", "g", "", "2026-11-10")]}
rb_cambios.save_baseline({"101": {"pid": "viejo", "paths": ["/m/d.mp3"]}, "102": {"pid": "K", "paths": ["/m/a.mp3", "/m/e.mp3"]},
                          "201": {"pid": "AC", "paths": []}, "300": {"pid": "S1"}, "301": {"pid": "S2"},
                          "400": {"pid": "dir:J", "paths": ["/m/a.mp3"]}, "900": {"pid": "dz:X", "paths": ["/m/a.mp3", "/m/h.mp3"]}})
cfg = {"rekordbox_folder": "BRAINLIBRARY"}
links = {"dir:L": "K", "dz:X": "SPX"}
refs = {"100": "dir:L"}
alive = {"K", "AC", "S1", "S2", "dir:J", "SPX"}
desired = {"K": ["/m/a.mp3", "/m/e.mp3"], "SPX": ["/m/a.mp3"]}
r = RS.join_twins(cfg, links, refs, alive, desired)
by = {p.ID: p for p in ST["pls"]}
assert "101" not in by and "102" not in by and "100" in by, list(by)
assert [s.ContentID for s in by["100"].Songs] == list("abced"), [s.ContentID for s in by["100"].Songs]
assert r["baseline"]["100"]["pid"] == "K" and r["baseline"]["100"]["paths"] == ["/m/a.mp3", "/m/e.mp3"]
assert "201" in by and "200" not in by and [s.ContentID for s in by["201"].Songs] == list("fgh")  # la de la foto se queda
assert "300" in by and "301" in by  # distintas: intactas
assert "400" in by and "401" not in by
assert set(r["drop"]) == {"101", "102", "200", "401"}
assert r["baseline"]["900"]["pid"] == "SPX" and r["baseline"]["900"]["paths"] == ["/m/a.mp3"]  # foto relinkeada
print("join_twins ok", r["groups"])

# ---------------- preview (solo lee)
import sqlite3  # noqa: E402

db = sqlite3.connect(":memory:", check_same_thread=False)
db.executescript("""CREATE TABLE djmdPlaylist (ID, Name, ParentID, Attribute, rb_local_deleted, Seq);
INSERT INTO djmdPlaylist VALUES ('1','BRAINLIBRARY','root',1,0,1),('g','Generos','1',1,0,1),('10','Pop','g',0,0,1),
('11','pop ','1',0,0,2),('12','Rock','g',0,0,3);""")


class NoClose:
    def __getattr__(self, k):
        return getattr(db, k)

    def close(self):
        pass


RS.connect_ro = lambda path=None: NoClose()
pv = RS.twins_preview(cfg, {}, {}, set())
assert len(pv) == 1 and pv[0]["count"] == 2, pv
print("preview ok")

# ---------------- Organizar no crea otra si ya hay una con ese nombre que no es de nadie
ST["pls"] = tree() + [pl("500", "Merengue", "g", "ab"), pl("600", "Reggae", "g", "c")]
rb_cambios.save_baseline({"600": {"pid": "OTRA", "paths": ["/m/c.mp3"]}})
an = [{"id": "SPM", "name": "Merengue", "tracks": [{"status": "ok", "source": "/m/a.mp3", "name": "a"},
                                                    {"status": "ok", "source": "/m/c.mp3", "name": "c"}]},
      {"id": "SPR", "name": "Reggae", "tracks": [{"status": "ok", "source": "/m/d.mp3", "name": "d"}]}]
st = RS.sync(an, {"rekordbox_folder": "BRAINLIBRARY", "rb_master": True, "_rb_base": rb_cambios.load_baseline(),
                  "_rb_alive": {"SPM", "SPR", "OTRA"}, "_rb_refs": {}})
names = [(p.ParentID, p.Name) for p in ST["pls"] if not p.Attribute]
assert names.count(("g", "Merengue")) == 1 and sum(1 for n in names if n[1] == "Merengue") == 1, names
mer = next(p for p in ST["pls"] if p.Name == "Merengue")
assert [s.ContentID for s in mer.Songs] == ["a", "b", "c"], [s.ContentID for s in mer.Songs]  # «b» se queda
assert sum(1 for n in names if n[1] == "Reggae") == 2  # la otra es de una playlist viva distinta: nace la suya
print("sync sin repetir ok")

# ---------------- app: encontrar y juntar gemelas
A = [v for v in vars(app).values() if isinstance(v, type) and hasattr(v, "_twin_pairs")][0]
o = A.__new__(A)
ent = {"program": "rekordbox", "ref": "100", "name": "Pop"}
LP = FC.entry_pid(ent)
o._cfg = {"rekordbox_folder": "BRAINLIBRARY", "folder_playlists": [ent], "pl_groups": {LP: "Generos"},
          "rb_tree": {LP: ["Generos"]}, "playlist_origin": {LP: "rekordbox"}, "rb_keep": [LP], "destinations": {}}
AN = [
    {"id": "K1aaaaaaaaaaaaaaaaaaaa", "name": "Pop", "source": "spotify", "tracks": [
        {"id": "3MjUtNVVq3C8Fn0MP3zhXa", "name": "Uno", "artists": ["X"], "isrc": "I1", "status": "ok", "source": "/m/a.mp3"},
        {"id": "4MjUtNVVq3C8Fn0MP3zhXa", "name": "Dos", "artists": ["Y"], "isrc": "", "status": "missing", "source": None}]},
    {"id": LP, "name": "pop", "source": "carpetas", "tracks": [
        {"id": "dir:1", "name": "Uno", "artists": ["X"], "status": "ok", "source": "/m/a.mp3"},
        {"id": "dir:2", "name": "Dos (Remix)", "artists": ["Y"], "status": "ok", "source": "/m/z.mp3"},  # misma canción
        {"id": "dir:3", "name": "Tres", "artists": ["Z"], "status": "ok", "source": "/m/c.mp3"}]},
    {"id": "dz:9", "name": "Techno", "source": "deezer", "tracks": [
        {"id": "dz:1", "name": "T1", "artists": ["A"], "status": "ok", "source": "/m/t1.mp3"}]},
    {"id": "K2aaaaaaaaaaaaaaaaaaaa", "name": "Techno", "source": "spotify", "tracks": []},
    {"id": "dir:solo", "name": "Rock", "source": "carpetas", "tracks": []},
    {"id": "K3aaaaaaaaaaaaaaaaaaaa", "name": "Rock", "source": "spotify", "tracks": []}]
o._analysis = lambda: AN
o._is_foreign = lambda pid: False
pairs = o._twin_pairs()
got = {(p["keep"], p["lose"], p["kind"], p["extra"]) for p in pairs}
assert got == {("K1aaaaaaaaaaaaaaaaaaaa", LP, "rekordbox", 1), ("K2aaaaaaaaaaaaaaaaaaaa", "dz:9", "deezer", 1)}, got  # Rock (carpeta suelta): no
JOBS, UPD = [], []
o._spotify_ready = lambda: None
o._spotify_do = lambda job: JOBS.append(job) or {"state": "ok"}
o._progress = lambda *a, **k: None
o._set_stage = lambda *a: None
o._update_sp = lambda f: UPD.append(f)
o._build_analysis = lambda light=True: "nuevo"
o._task = lambda fn, key, label, files=False: fn()
cola_spotify.load = lambda: []
RUNS = []
RS.join_twins = lambda cfg, links, refs, alive, desired, progress=None: RUNS.append((links, refs, alive, desired)) or \
    {"groups": [], "baseline": {"100": {"pid": "K1aaaaaaaaaaaaaaaaaaaa", "paths": []}}, "drop": ["102"], "backup": "b"}
app.destinos.DESTINATIONS["rekordbox"].available = lambda cfg: True
RS.remove_dupes = lambda cfg, progress=None: {"playlists": [], "removed": 0, "backup": "b"}
out = o.twins_join()
res = out["result"]
assert len(res["pairs"]) == 2 and not res["errors"], res
assert [j["paths"] for j in JOBS] == [["/m/c.mp3"], ["/m/t1.mp3"]], JOBS
assert o._cfg["folder_playlists"] == [] and LP not in o._cfg["pl_groups"]
assert o._cfg["pl_groups"]["K1aaaaaaaaaaaaaaaaaaaa"] == "Generos" and o._cfg["rb_tree"]["K1aaaaaaaaaaaaaaaaaaaa"] == ["Generos"]
assert o._cfg["rb_keep"] == [] and LP not in o._cfg["playlist_origin"]
assert "dz:9" in o._cfg["deleted_playlists"]
links, refs, alive, desired = RUNS[0]
assert links == {LP: "K1aaaaaaaaaaaaaaaaaaaa", "dz:9": "K2aaaaaaaaaaaaaaaaaaaa"} and refs == {"100": "K1aaaaaaaaaaaaaaaaaaaa"}
assert LP not in alive and "K1aaaaaaaaaaaaaaaaaaaa" in alive and desired["K1aaaaaaaaaaaaaaaaaaaa"] == ["/m/a.mp3"]
assert rb_cambios.load_baseline()["100"]["pid"] == "K1aaaaaaaaaaaaaaaaaaaa"
assert ("rekordbox:100" in CN.load()["dj_done"])
shutil.rmtree(TMP)
print("OK")
