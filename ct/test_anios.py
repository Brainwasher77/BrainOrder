"""2.61.0: el año de los archivos pasa a Rekordbox solo donde está vacío; Organizar no pisa el que ya tienes."""
import os
import sqlite3
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import anios  # noqa: E402
import rb_coleccion  # noqa: E402,F401

con = sqlite3.connect(":memory:")
con.execute("CREATE TABLE djmdContent (ID TEXT, FolderPath TEXT, ReleaseYear INT, rb_local_deleted INT)")
con.executemany("INSERT INTO djmdContent VALUES (?,?,?,0)", [("1", "/a.mp3", None), ("2", "/b.mp3", 1975), ("3", "/c.mp3", 0),
                                                              ("4", "/sin.mp3", None), ("5", "/raro.mp3", None), ("6", "/no.mp3", None)])
Y = {"/a.mp3": 1999, "/b.mp3": 2019, "/c.mp3": 2004, "/sin.mp3": None, "/raro.mp3": 1850}
anios.detalles.info = lambda p: {"year": Y[p]}
anios.detalles.save = lambda: None
r = anios.scan(con, exists=lambda p: p in Y)
assert r == {"rows": [["1", 1999, "/a.mp3"], ["3", 2004, "/c.mp3"]], "empty": 5, "total": 6}, r
C = [NS(ID="1", ReleaseYear=None), NS(ID="2", ReleaseYear=1975), NS(ID="3", ReleaseYear=0)]
db = NS(query=lambda m: NS(filter=lambda *a: C))
done = anios.apply(db, r["rows"] + [["2", 2019, "/b.mp3"]])
assert [c.ReleaseYear for c in C] == [1999, 1975, 2004] and len(done) == 2
C[2].ReleaseYear = 1980  # lo corregiste a mano: deshacer no lo toca
anios.apply(db, done, undo=True)
assert [c.ReleaseYear for c in C] == [None, 1975, 1980]
print("OK")
