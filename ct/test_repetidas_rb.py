"""Canciones repetidas dentro de una playlist de Rekordbox (como «Champeta» con 17): se quita la fila de más,
nunca el archivo; y Organizar no vuelve a meter dos veces la misma pista. También el 404 de una playlist
borrada en Spotify desvincula la carpeta en vez de dar error."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp())
config.SUPPORT_DIR = TMP
config.save = lambda c: None
import rekordbox_sync as RS  # noqa: E402
import rb_cambios  # noqa: E402
import spotify_api  # noqa: E402

rb_cambios.BASELINE = TMP / "rb_baseline.json"

# ---- plan
E = [(1, "a", "Mr Black", "El Serrucho", 200), (2, "b", "Bazurto", "Eso Va", 180), (3, "a", "Mr Black", "El Serrucho", 200),
     (4, "c", "MR BLACK", "El serrucho", 201), (5, "d", "Mr Black", "El Serrucho (Remix)", 260),
     (6, "e", "Bazurto", "Eso Va", 240), (7, "b", "Bazurto", "Eso Va", 180)]
plan = RS.dupe_plan(E)
assert [(p[0], p[1], p[2]) for p in plan] == [(3, "same", 1), (4, "copy", 1), (7, "same", 2)], plan
print("plan ok")


class Artist:
    def __init__(self, n):
        self.Name = n


class Content:
    def __init__(self, i, title, artist, length):
        self.ID, self.Title, self.Artist, self.Length, self.FolderPath = i, title, Artist(artist), length, f"/m/{i}.mp3"


class Song:
    n = 0

    def __init__(self, c, no):
        Song.n += 1
        self.ID, self.Content, self.ContentID, self.TrackNo = f"s{Song.n}", c, c.ID, no


class PL:
    def __init__(self, i, name, parent, attr=0):
        self.ID, self.Name, self.ParentID, self.Attribute, self.Songs = i, name, parent, attr, []
        self.rb_local_deleted = 0


class Q(list):
    def first(self):
        return self[0] if self else None


C = {"a": Content("a", "El Serrucho", "Mr Black", 200), "b": Content("b", "Eso Va", "Bazurto", 180),
     "c": Content("c", "El serrucho", "MR BLACK", 201), "x": Content("x", "Otra", "Y", 100)}


class FakeDB:
    def __init__(self, *a, **k):
        self.pls = ST

    def get_playlist(self, ID=None, ParentID=None, Name=None):
        if ID is not None:
            return next((p for p in self.pls if str(p.ID) == str(ID)), None)
        if ParentID is None and Name is None:
            return Q(self.pls)
        return Q([p for p in self.pls if p.ParentID == ParentID and (Name is None or p.Name == Name)])

    def remove_from_playlist(self, pl, s):
        pl.Songs.remove(s)

    def add_to_playlist(self, pl, c):
        pl.Songs.append(Song(c, len(pl.Songs) + 1))

    def get_content(self, FolderPath=None, **k):
        return Q([c for c in C.values() if c.FolderPath == FolderPath])

    def create_playlist_folder(self, name, parent=None):
        p = PL("F" + name, name, parent.ID if parent else "root", 1)
        self.pls.append(p)
        return p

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
champ = PL("10", "Champeta", "1")
for n, k in enumerate("abacb", 1):
    champ.Songs.append(Song(C[k], n))
fuera = PL("20", "Fuera", "root")
for n, k in enumerate("aa", 1):
    fuera.Songs.append(Song(C[k], n))
ST = [PL("1", "BRAINLIBRARY", "root", 1), champ, fuera]
r = RS.remove_dupes({"rekordbox_folder": "BRAINLIBRARY"})
assert [s.ContentID for s in champ.Songs] == ["a", "b"], [s.ContentID for s in champ.Songs]
assert len(fuera.Songs) == 2  # fuera de la carpeta de BrainOrder no se toca
assert r["removed"] == 3
print("remove_dupes ok")

# ---- sync (Rekordbox manda) no agrega una pista que ya está aunque la ruta venga escrita distinto
champ.Songs = [Song(C["a"], 1)]
real = RS.content_by_path
RS.content_by_path = lambda db, p: C["a"] if "A.MP3" in p.upper() else real(db, p)
rb_cambios.save_baseline({"10": {"pid": "SP", "paths": []}})
an = [{"id": "SP", "name": "Champeta", "tracks": [{"status": "ok", "source": "/m//a.mp3", "name": "x", "artists": []},
                                                   {"status": "ok", "source": "/M/A.mp3", "name": "x", "artists": []},
                                                   {"status": "ok", "source": "/m/x.mp3", "name": "x", "artists": []}]}]
RS.sync(an, {"rekordbox_folder": "BRAINLIBRARY", "rb_master": True, "_rb_base": rb_cambios.load_baseline()})
assert [s.ContentID for s in champ.Songs] == ["a", "x"], [s.ContentID for s in champ.Songs]
print("sync sin repetir pista ok")

# ---- 404 de una playlist → SpotifyGone con su id
assert spotify_api._gone_id("https://api.spotify.com/v1/playlists/0k98hT9B2UHoLOV28cDgJK/items?x=1") == "0k98hT9B2UHoLOV28cDgJK"
assert issubclass(spotify_api.SpotifyGone, spotify_api.SpotifyError)

import app  # noqa: E402
import cola_spotify  # noqa: E402

A = [v for v in vars(app).values() if isinstance(v, type) and hasattr(v, "_forget_gone")][0]
o = A.__new__(A)
o._cfg = {"spotify_links": {"/c": {"path": "/c", "pid": "0k98hT9B2UHoLOV28cDgJK", "name": "Cumbia"},
                            "/d": {"path": "/d", "pid": "VIVAaaaaaaaaaaaaaaaaaa", "name": "Viva"}},
          "pl_groups": {"0k98hT9B2UHoLOV28cDgJK": "Generos"}, "pl_dirs": {"0k98hT9B2UHoLOV28cDgJK": "/c"},
          "rules": {"playlist_order": ["0k98hT9B2UHoLOV28cDgJK", "x"]}}
o._analysis = lambda: [{"id": "VIVAaaaaaaaaaaaaaaaaaa"}]
o._load_sp = lambda: {"playlists": [{"id": "VIVAaaaaaaaaaaaaaaaaaa"}]}
cola_spotify.load = lambda: [{"id": 1, "pid": "0k98hT9B2UHoLOV28cDgJK", "kind": "add"}, {"id": 2, "pid": "VIVAaaaaaaaaaaaaaaaaaa", "kind": "add"}]
REM = []
cola_spotify.remove = lambda i: REM.append(i)
assert o._dead_links() == ["0k98hT9B2UHoLOV28cDgJK"]
assert o._forget_gone("0k98hT9B2UHoLOV28cDgJK") == ["Cumbia"]
assert list(o._cfg["spotify_links"]) == ["/d"] and not o._cfg["pl_groups"] and not o._cfg["pl_dirs"]
assert o._cfg["rules"]["playlist_order"] == ["x"] and REM == [1]
print("OK")
