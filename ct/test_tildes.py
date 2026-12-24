"""2.61.0: títulos y artistas sin tildes (la ñ se queda) en Rekordbox, Traktor, Serato, Engine DJ y los archivos."""
import os
import sqlite3
import sys
import tempfile
import unicodedata
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp()).resolve()
config.SUPPORT_DIR = TMP / "sup"
config.SUPPORT_DIR.mkdir()
config.save = lambda c: None
import app  # noqa: E402
import etiquetas  # noqa: E402
import tildes as T  # noqa: E402
from destinos import engine as EN, serato as SE, traktor as TK  # noqa: E402

nfd = lambda s: unicodedata.normalize("NFD", s)  # noqa: E731
for a, b in (("Señor Pérez - Corazón", "Señor Perez - Corazon"), ("ÑEJO Ñoño", "ÑEJO Ñoño"), ("Pingüinos Ünder", "Pinguinos Under"),
             (nfd("Mi Niña está"), "Mi Niña esta"), ("Forró à la Française", "Forro a la Francaise"), ("Радиотранс й", "Радиотранс й"),
             ("ガ 가", "ガ 가"), ("Møme & Łona", "Møme & Łona"), ("", ""), (None, "")):
    assert T.strip(a) == b, (a, T.strip(a))
assert T.strip(T.strip("Átomo")) == "Atomo"
fn = T.restorer([["/a.mp3", {"title": "Sí"}, {"title": "Si"}], ["/a.mp3", {"title": "Nó", "artist": "Á"}, {"title": "No", "artist": "A"}]])
assert fn("/a.mp3", "No", "A") == {"title": "Nó", "artist": "Á"} and fn("/a.mp3", "Si", "X") == {"title": "Sí"} and fn("/a.mp3", "Otro", "X") == {}
print("texto ok")

M = TMP / "M"
M.mkdir()
p1, p2, p3 = (str(M / n) for n in ("Héctor Lavoe - Ausencia.flac", "b.mp3", "c.mp3"))
# un FLAC mínimo de verdad con dos artistas y un MP3 con ID3
Path(p1).write_bytes(b"fLaC\x80\x00\x00\x22" + bytes.fromhex("10001000000000000000" + "0ac442f000000000") + b"\0" * 16)
from mutagen.flac import FLAC  # noqa: E402
from mutagen.id3 import ID3, TIT2, TPE1, GEOB  # noqa: E402
f = FLAC(p1)
f["artist"], f["title"] = ["Héctor Lavoe", "Willie Colón"], ["Ausencia"]
f.save()
for p in (p2, p3):
    Path(p).write_bytes((b"\xff\xfb\x90\x00" + b"\0" * 413) * 20)
t = ID3()
t.add(TIT2(encoding=3, text=["Mañana Será"]))
t.add(TPE1(encoding=3, text=["José"]))
t.add(GEOB(encoding=0, mime="x", filename="", desc="Key", data=b"mik"))
t.save(p2, v2_version=3)

# programas de DJ
nml = TMP / "c.nml"
v, d, fn_ = TK._split(p2, "Macintosh HD")
nml.write_text(f'<?xml version="1.0" encoding="UTF-8"?><NML VERSION="19"><COLLECTION ENTRIES="1"><ENTRY TITLE="Mañana Será" ARTIST="José">'
               f'<LOCATION DIR="{d}" FILE="{fn_}" VOLUME="{v}"></LOCATION></ENTRY></COLLECTION></NML>', "utf-8")
TK.nml_path, TK.running = lambda c: str(nml), lambda: False
sd = TMP / "_Serato_"
sd.mkdir()
track = SE.dump([("pfil", SE._txt(p2.lstrip("/"))), ("tsng", SE._txt("Mañana Será")), ("tart", SE._txt("José")), ("tkey", SE._txt("8A"))])
(sd / "database V2").write_bytes(SE.dump([("vrsn", SE._txt("2.0")), ("otrk", track)]))
SE.running = lambda: False
import mik_dj  # noqa: E402
mik_dj._serato_dbs = lambda c: [("/", sd)]
db = TMP / "m.db"
c = sqlite3.connect(db)
c.execute("CREATE TABLE Track (id INTEGER PRIMARY KEY, path TEXT, title TEXT, artist TEXT)")
c.execute("INSERT INTO Track VALUES (1, 'M/b.mp3', 'Mañana Será', 'José')")
c.commit()
c.close()
EN.db_path, EN.library_dir, EN.running, EN._open, EN.backup = lambda c: db, lambda c: TMP, lambda: False, lambda c: None, lambda c: None

state = lambda: (TK.Collection(nml).coll.find("ENTRY").get("TITLE"), TK.Collection(nml).coll.find("ENTRY").get("ARTIST"),  # noqa: E731
                 dict(SE.parse(dict(SE.parse((sd / "database V2").read_bytes()))["otrk"]))["tsng"].decode("utf-16-be"),
                 sqlite3.connect(db).execute("SELECT title, artist FROM Track").fetchone(),
                 FLAC(p1)["artist"], str(ID3(p2)["TIT2"]), str(ID3(p2)["TPE1"]))
before = state()

o = app.Api.__new__(app.Api)
o._cfg = {"dest_root": str(M), "inbox": str(TMP / "nada"), "library_roots": []}
o._progress = lambda *a, **k: None
o._tildes_programs = lambda: ["traktor", "serato", "engine"]
o._analysis = lambda: []
o._task = lambda fn, key, label, files=False: {"ok": True, **fn()}
app.historial.DIR = TMP / "h"
s = o.tildes_scan()
assert s["songs"] == 2 and s["files"] == 2 and [p["count"] for p in s["programs"]] == [1, 1, 1], s
assert state() == before  # mirar no cambia nada
r = o.tildes_apply(True)
assert not r["errors"] and r["songs"] == 2, r
assert state() == ("Mañana Sera", "Jose", "Mañana Sera", ("Mañana Sera", "Jose"), ["Hector Lavoe", "Willie Colon"], "Mañana Sera", "Jose"), state()
assert ID3(p2).getall("GEOB")[0].data == b"mik" and ID3(p2).version[:2] == (2, 3) and os.path.exists(p1)  # MIK y el nombre, intactos
assert o._cfg["no_tildes"]["on"] and o.tildes_scan()["songs"] == 0
op = app.historial.get(r["op_id"])
# aunque el archivo se haya mudado después, deshacer lo encuentra
os.rename(p2, p3)
app.historial.record("relocate", "x", [(p2, p3)])
con = sqlite3.connect(db)
con.execute("UPDATE Track SET path = 'M/c.mp3'")
con.commit()
con.close()
TKpath = nml.read_text("utf-8").replace("b.mp3", "c.mp3")
nml.write_text(TKpath, "utf-8")
(sd / "database V2").write_bytes((sd / "database V2").read_bytes().replace("b.mp3".encode("utf-16-be"), "c.mp3".encode("utf-16-be")))
p2 = p3
u = o._undo_names(op)
assert not u["warnings"] and state() == before, (u, state(), before)
assert not o._cfg["no_tildes"]["on"] and app.historial.get(r["op_id"])["undone"]
print("programas, archivos y deshacer ok")

# con Rekordbox abierto no se toca nada
o._tildes_programs = lambda: ["rekordbox", "traktor"]
app.rekordbox_sync.rekordbox_running = lambda: True
try:
    o.tildes_apply()
    raise SystemExit("debía avisar")
except app.rekordbox_sync.RekordboxError:
    pass
assert state() == before
print("OK")
