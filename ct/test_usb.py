"""USB para tocar de punta a punta con una colección falsa: copiar, repetir sin cambios, mover, quitar, no pisar."""
import json
import os
import shutil
import sqlite3
import struct
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import usb  # noqa: E402
import usb_pioneer as P  # noqa: E402
from destinos import serato  # noqa: E402

tmp = Path(tempfile.mkdtemp())
music, share, stick = tmp / "BRAIN LIBRARY", tmp / "share", tmp / "STICK"
for d in (music, share, stick):
    d.mkdir()
db = sqlite3.connect(":memory:")
db.executescript("""
CREATE TABLE djmdPlaylist (ID, ParentID, Name, Attribute, Seq, rb_local_deleted DEFAULT 0);
CREATE TABLE djmdSongPlaylist (PlaylistID, ContentID, TrackNo, rb_local_deleted DEFAULT 0);
CREATE TABLE djmdArtist (ID, Name); CREATE TABLE djmdAlbum (ID, Name); CREATE TABLE djmdGenre (ID, Name);
CREATE TABLE djmdLabel (ID, Name); CREATE TABLE djmdKey (ID, ScaleName);
CREATE TABLE djmdCue (ContentID, Kind, InMsec, OutMsec, Comment, ColorTableIndex, rb_local_deleted DEFAULT 0);
CREATE TABLE djmdContent (ID, FolderPath, Title, ArtistID, AlbumID, GenreID, LabelID, KeyID, BPM, Length, BitRate,
 BitDepth, SampleRate, Commnt, Rating, ReleaseYear, ColorID, DJPlayCount, StockDate, ReleaseDate, AnalysisDataPath,
 ImagePath, rb_local_deleted DEFAULT 0);
INSERT INTO djmdArtist VALUES ('1', 'Héctor Niño'), ('2', 'DJ B');
INSERT INTO djmdAlbum VALUES ('1', 'Disco'); INSERT INTO djmdGenre VALUES ('1', 'Salsa'); INSERT INTO djmdKey VALUES ('1', '8A');
INSERT INTO djmdPlaylist VALUES ('T','root','BRAIN',1,1,0), ('G','T','Crossover',1,1,0), ('A','G','Salsa / 90%',0,1,0),
 ('B','T','House',0,2,0), ('X','root','Fuera',0,2,0), ('S','T','Lista viva',4,3,0);
""")
beats = struct.pack(">III", 0, 0x80000, 2) + struct.pack(">HHIHHI", 1, 12800, 10, 2, 12800, 479)
pqtz = b"PQTZ" + struct.pack(">II", 24, 40) + beats
pssi = b"PSSI" + struct.pack(">IIIHH", 32, 56, 24, 1, 2) + bytes(36)


def song(i, rel, artist="1"):
    p = music / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(os.urandom(5000 + i))
    a = share / f"PIONEER/USBANLZ/{i}"
    a.mkdir(parents=True)
    (a / "ANLZ0000.DAT").write_bytes(P._file([P._ppth("/x"), P._tag(b"PVBR", bytes(4), bytes(1604)), pqtz, P._pcob([], True)]))
    (a / "ANLZ0000.EXT").write_bytes(P._file([P._ppth("/x"), pssi]))
    w = share / f"PIONEER/Artwork/{i}"
    w.mkdir(parents=True)
    (w / "art_s.jpg").write_bytes(b"s")
    (w / "art_m.jpg").write_bytes(b"mm")
    db.execute("INSERT INTO djmdContent VALUES (?,?,?,?,'1','1',NULL,'1',12800,200,320,16,44100,'x',5,1999,3,1,'2026-01-02',"
               "NULL,?,?,0)", (str(i), str(p), f"Canción {i} ñ", artist, f"/PIONEER/USBANLZ/{i}/ANLZ0000.DAT",
                               f"/PIONEER/Artwork/{i}/art.jpg"))
    db.execute("INSERT INTO djmdCue VALUES (?,1,1000,-1,'Drop',NULL,0), (?,5,2000,4000,'',NULL,0), (?,0,500,-1,'',NULL,0)",
               (str(i),) * 3)


def put(pid, ids):
    db.execute("DELETE FROM djmdSongPlaylist WHERE PlaylistID=?", (pid,))
    db.executemany("INSERT INTO djmdSongPlaylist VALUES (?,?,?,0)", [(pid, str(c), n) for n, c in enumerate(ids, 1)])


N = 700  # varias páginas de la base
for i in range(1, N + 1):
    song(i, f"Crossover/Salsa/{i} año?.mp3" if i % 2 else f"House/{i}.aiff", "1" if i % 2 else "2")
put("A", [5, 3, 1])
put("B", list(range(N, 0, -1)))
put("X", [2])


def go(sel=None, **k):
    lib = usb.read_library(db, "BRAIN")
    pl = usb.plan(lib, str(stick), str(music), share, sel)
    return pl, (usb.run(lib, pl, str(stick), share, "BRAIN", "PRUEBA", **k) if pl["changes"] or k else None)


def pdb():
    return P.read_pdb((stick / "PIONEER/rekordbox/export.pdb").read_bytes())


def order(name):
    d = pdb()
    n = next(x for x in d["nodes"] if x["name"] == name)
    return [int(d["tracks"][t]["title"].split()[1]) for t in d["entries"].get(n["id"], [])]


before = {p: p.stat().st_mtime_ns for p in music.rglob("*")}
pl, r = go()
assert r["copied"] == N and not r["bad"] and r["lists"] == 2, r
assert order("Salsa / 90%") == [5, 3, 1] and order("House") == list(range(N, 0, -1))
assert [n["name"] for n in pdb()["nodes"]] == ["Crossover", "Salsa / 90%", "House"]
assert sum(1 for p in (stick / "Contents").rglob("*") if p.is_file()) == N, "una sola copia de cada canción"
assert (stick / "Contents/Crossover/Salsa/5 año_.mp3").exists()
m3u = stick / "Listas/Crossover/Salsa _ 90%.m3u8"
songs = [x for x in m3u.read_text("utf-8").splitlines() if not x.startswith("#")]
assert len(songs) == 3 and all((m3u.parent / x).resolve().is_file() for x in songs)
crates = {f.stem: serato.crate_tracks(f.read_bytes()) for f in (stick / "_Serato_/Subcrates").glob("*.crate")}
assert len(crates["BRAIN%%House"]) == N and all((stick / x).is_file() for x in crates["BRAIN%%House"])
t5 = next(t for t in pdb()["tracks"].values() if t["title"] == "Canción 5 ñ")
dat, ext = (P.tags((stick / t5["anlz"].strip("/")).with_suffix(s).read_bytes()) for s in (".DAT", ".EXT"))
assert [c for c, _ in dat] == [b"PPTH", b"PVBR", b"PQTZ", b"PCOB", b"PCOB"] and dict(dat)[b"PQTZ"] == pqtz
assert dat[0][1][16:].decode("utf-16-be") == t5["path"] + "\0"
hot = dat[3][1]
assert struct.unpack_from(">H", hot, 18)[0] == 2 and struct.unpack_from(">I", hot, 24 + 12)[0] == 1
assert struct.unpack_from(">I", hot, 24 + 56 + 12)[0] == 4, "Kind 5 es el hot cue D"
co2 = next(t for c, t in ext if c == b"PCO2")
assert struct.unpack_from(">I", co2, 28)[0] == 88 + 10 and co2[20 + 98:20 + 102] == b"PCP2", "largo de cada cue"
assert dict(ext)[b"PSSI"] != pssi and P._pssi(pssi) == dict(ext)[b"PSSI"], "frases enmascaradas"
assert {p: p.stat().st_mtime_ns for p in music.rglob("*")} == before, "tu música no se toca"

# el análisis va en la carpeta que calcula el equipo (rutas y carpetas de USB reales, una hecha por un XDJ-XZ)
for a, b in (("/Contents/Loopmasters/UnknownAlbum/Demo Track 1.mp3", "P016/0000875E"),
             ("/Contents/Norbak/UnknownAlbum/N\xf8rbak - Crawdads Singing (Need a Shorter Ve.aif", "P037/00003B6F"),
             ("/Contents/Blured/UnknownAlbum/Blured - Feel This 1.mp3", "P037/00003B6F")):
    assert P.anlz_dir(a) == "PIONEER/USBANLZ/" + b, (a, P.anlz_dir(a))
stems = [t["anlz"] for t in pdb()["tracks"].values()]
assert len(set(stems)) == N and all(P.anlz_dir(t["path"]) in t["anlz"] for t in pdb()["tracks"].values())

# USB hecha con la 2.63.0: se acomodan los análisis sin volver a copiar la música y no queda nada viejo
reg = stick / "BrainOrder/usb.json"
d = json.loads(reg.read_text())
for c, f in d["files"].items():
    for e in (".DAT", ".EXT"):
        w = stick / (usb._stem(c, {}) + e)
        w.parent.mkdir(parents=True, exist_ok=True)
        os.replace(stick / (f["a"] + e), w)
    del f["a"]
reg.write_text(json.dumps(d))
own = stick / P.anlz_dir("/" + d["files"]["7"]["p"])  # el equipo analizó esta y ahí le pusieron un cue
(own / "ANLZ0000.DAT").write_bytes(P._file([P._ppth("/" + d["files"]["7"]["p"]), P._pcob([{"hot": 1, "ms": 9}], True)]))
pl, r = go()
assert r["copied"] == 0 and len(pl["anlz"]) == N and pl["edited"] == ["7"] and not r["bad"], (r, pl["edited"])
assert len(list((stick / "PIONEER/USBANLZ").rglob("*.DAT"))) == N
assert P.has_cues((own / "ANLZ0000.DAT").read_bytes())
assert go()[1] is None
pl, r = go(use_rb=True)

# dos canciones que caen en la misma carpeta
real, P.anlz_dir = P.anlz_dir, lambda p: "PIONEER/USBANLZ/P001/00000001" if "/House/" in p else real(p)
pl, r = go()
assert not r["bad"] and len({t["anlz"] for t in pdb()["tracks"].values()}) == N and go()[1] is None
P.anlz_dir = real
pl, r = go()
assert not r["bad"] and go()[1] is None and len(list((stick / "PIONEER/USBANLZ").rglob("*.DAT"))) == N

# otra vez sin cambios: nada que hacer
pl, r = go()
assert r is None and not (pl["copy"] or pl["anlz"] or pl["gone"]), pl["anlz"][:3]

# cambia el orden, una se muda de carpeta y otra sale (y una nueva toma el lugar de la que se mudó)
put("A", [1, 5])
put("B", [i for i in range(N, 0, -1) if i != 10])
ids = {t["title"]: i for i, t in pdb()["tracks"].items()}
shutil.move(music / "House/2.aiff", music / "Crossover/2.aiff")
db.execute("UPDATE djmdContent SET FolderPath=? WHERE ID='2'", (str(music / "Crossover/2.aiff"),))
shutil.move(music / "House/4.aiff", music / "House/2.aiff")
db.execute("UPDATE djmdContent SET FolderPath=? WHERE ID='4'", (str(music / "House/2.aiff"),))
pl, r = go()
assert order("Salsa / 90%") == [1, 5] and 10 not in order("House") and not r["bad"], r
assert not (stick / "Contents/House/10.aiff").exists() and (music / "House/10.aiff").exists()
assert (stick / "Contents/Crossover/2.aiff").read_bytes() == (music / "Crossover/2.aiff").read_bytes()
assert (stick / "Contents/House/2.aiff").read_bytes() == (music / "House/2.aiff").read_bytes()
assert not (stick / "Contents/House/4.aiff").exists()
assert all(ids[t["title"]] == i for i, t in pdb()["tracks"].items()), "cada pista conserva su número"
assert go()[1] is None

# cues cambiados en el equipo: no se pisan, salvo que lo pidas
f = stick / t5["anlz"].strip("/")
f.write_bytes(P._file([t if c != b"PCOB" else P._pcob([], True) for c, t in P.tags(f.read_bytes())]))
mine = P.marks(f.read_bytes())
db.execute("UPDATE djmdCue SET InMsec=1500 WHERE ContentID='5' AND Kind=1")
pl, r = go()
assert pl["edited"] == ["5"] and r["kept_cues"] == 1 and P.marks(f.read_bytes()) == mine
assert go()[1] is None
db.execute("UPDATE djmdCue SET InMsec=1600 WHERE ContentID='5' AND Kind=1")
pl, r = go(use_rb=True)
assert P.marks(f.read_bytes()) != mine

# el original ya no está en el computador: la copia de la USB no se borra
(music / "House/20.aiff").unlink()
pl, r = go()
assert pl["only_usb"] == ["20"] and "20" in pl["missing"] and (stick / "Contents/House/20.aiff").exists()

# solo una playlist: el resto sale de la USB, los originales siguen
pl, r = go({"A"})
assert r["tracks"] == 2 and len(pdb()["tracks"]) == 2 and (music / "House/6.aiff").exists()
assert not list((stick / "_Serato_/Subcrates").glob("*House*")) and not (stick / "Listas/House.m3u8").exists()

# pararla a la mitad y seguir después
n = [0]


def stop():
    n[0] += 1
    return n[0] > 60


try:
    go(stop=stop)
    raise AssertionError("tenía que parar")
except usb.Stopped:
    pass
assert len(pdb()["tracks"]) == 2 and not usb.check(str(stick)), "la lista vieja sigue sirviendo"
pl, r = go()
assert 0 < r["copied"] < N - 2 and not r["bad"], r["copied"]

# una USB con playlists de otro (Rekordbox): pregunta antes y deja respaldo
shutil.rmtree(stick)
e = {"tracks": [{"id": 1, "title": "Ajena", "path": "/Contents/a.mp3"}], "entries": [(1, [1])],
     "nodes": [{"id": 1, "parent": 0, "order": 0, "folder": False, "name": "Del otro DJ"}]}
(stick / "PIONEER/rekordbox").mkdir(parents=True)
(stick / "Contents").mkdir()
(stick / "Contents/a.mp3").write_bytes(b"x")
(stick / "PIONEER/rekordbox/export.pdb").write_bytes(P.write_pdb(e))
(stick / "PIONEER/rekordbox/exportLibrary.db").write_bytes(b"viejo")
try:
    go()
    raise AssertionError("tenía que preguntar")
except usb.UsbError as ex:
    assert "no puso BrainOrder" in str(ex)
pl, r = go(replace=True)
assert pl["alien"] == ["Del otro DJ"] and (stick / "Contents/a.mp3").exists()
bk = next((stick / "BrainOrder/respaldos").iterdir())
assert (bk / "exportLibrary.db").exists() and not (stick / "PIONEER/rekordbox/exportLibrary.db").exists()

# ajustes del equipo y tu imagen como carátula: cuentan como cambio, y repetir no cambia nada
b = bytearray(b"\x60\0\0\0" + b"PIONEER".ljust(32, b"\0") + b"rekordbox".ljust(32, b"\0") + b"0.001".ljust(32, b"\0") +
              (40).to_bytes(4, "little") + bytes(40))
aj = {"files": {"MYSETTING.DAT": bytes(b) + usb.AJ.crc(b[104:]).to_bytes(2, "little") + b"\0\0"}, "bad": [],
      "image": b"\xff\xd8\xffx", "own": False}
mine = usb.AJ.logo(aj, "todas", lambda a, b, px: b.write_bytes(b"L%d" % px))
for logo in (None, mine):
    ex = {"src": aj, "logo": "todas" + usb.AJ.logo_key(aj) if logo else ""}
    lib = usb.read_library(db, "BRAIN")
    pl = usb.plan(lib, str(stick), str(music), share, extra=ex)
    assert pl["changes"] and not pl["copy"]
    r = usb.run(lib, pl, str(stick), share, "BRAIN", settings=aj, logo=logo)
    assert not r["bad"] and r["sets"] == (0 if logo else 1)
    assert not usb.plan(lib, str(stick), str(music), share, extra=ex)["changes"]
assert (stick / "PIONEER/MYSETTING.DAT").read_bytes() == aj["files"]["MYSETTING.DAT"]
assert len({t["artwork"] for t in pdb()["tracks"].values()}) == 1 if "artwork" in next(iter(pdb()["tracks"].values())) else True

# no cabe / registro tramposo
lib = usb.read_library(db, "BRAIN")
pl = usb.plan(lib, str(stick), str(music), share)
try:
    usb.run(lib, {**pl, "add": 10, "free": 5}, str(stick), share, "BRAIN")
    raise AssertionError
except usb.UsbError as ex:
    assert "No cabe" in str(ex)
reg = stick / "BrainOrder/usb.json"
d = json.loads(reg.read_text())
d["files"]["1"]["p"] = "Contents/../../fuera.mp3"
reg.write_text(json.dumps(d))
assert usb.load(str(stick)) is None
assert usb.judge("ntfs")[0] is False and usb.judge("msdos", "FDisk_partition_scheme") == (True, "")
assert P.dstr("é") == b"\x90\x06\x00\x00\xe9\x00" and P.dstr("") == b"\x03"
if len(sys.argv) > 1:
    shutil.copytree(stick, sys.argv[1], dirs_exist_ok=True)
shutil.rmtree(tmp)
print("ok usb")
