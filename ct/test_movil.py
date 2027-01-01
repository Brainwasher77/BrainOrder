"""BrainOrder Móvil: catálogo sin rutas, sugerencias, cambios del celular hechos con la Api real (carpetas), lo que
espera, lo que choca y el orden en Rekordbox. La nube es un buzón de mentira en memoria."""
import json
import os
import subprocess
import shutil
import sys
import tempfile
import types
from pathlib import Path

RAIZ = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, str(RAIZ))
TMP = Path(tempfile.mkdtemp())
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP)
os.environ["APPDATA"] = str(TMP)
import config  # noqa: E402

config.SUPPORT_DIR = TMP / "sup"
config.SUPPORT_DIR.mkdir()
config.CONFIG_FILE, config.LOG_FILE = config.SUPPORT_DIR / "config.json", config.SUPPORT_DIR / "log"
config.TOKEN_FILE = config.SUPPORT_DIR / "token.json"
import app  # noqa: E402
import cifrado  # noqa: E402
import movil as M  # noqa: E402
import rekordbox_sync  # noqa: E402

# ---- 1) piezas sueltas
ids = lambda b: [(k, key, [o["id"] for o in g]) for k, key, g in b]
op = lambda i, k, t, f=None, to=None, **x: {"id": i, "k": k, "t": t, "from": f, "to": to, **x}
b = ids(M.batches([op("1", "mv", "a", "A", "B"), op("2", "mv", "b", "A", "B"), op("3", "cls", "x", to="A"), op("4", "mv", "a", "B", "C"),
                   op("5", "mv", "c", "A", "B"), op("6", "ord", "q", "A"), op("7", "ord", "r", "A"), op("8", "rm", "d", "A"), op("9", "mv", "a", "A", "B")]))
assert b == [("cls", None, ["3"]), ("mv", ("A", "B"), ["1", "2", "5"]), ("mv", ("B", "C"), ["4"]), ("ord", "A", ["6", "7"]),
             ("rm", ("A", None), ["8"]), ("mv", ("A", "B"), ["9"])], b
assert M.reorder(list("abcd"), [("d", None), ("a", "c")]) == list("dbca")
assert M.reorder(list("abc"), [("z", None), ("a", "z"), ("b", "b")]) == list("abc")
for bad in (None, {}, {"k": "borrar", "t": "x"}, {"k": "mv", "t": "x", "from": "A"}, {"k": "cls", "t": "", "to": "A"},
            {"k": "rm", "t": "x", "from": "A", "n": -1}, {"k": "rm", "t": "x" * 300, "from": "A"}, {"k": "ord", "t": "x", "from": "A", "after": 3}):
    assert not M.clean_op(bad), bad
assert M.clean_op({"k": "ord", "t": "x", "from": "A", "after": ""}) and M.clean_op({"k": "mv", "t": "x", "from": "A", "to": "B", "n": 1})
assert M.base_url({"movil_url": "https://brainorder.ejemplo.workers.dev/"}) == "https://brainorder.ejemplo.workers.dev"
assert not any(M.base_url({"movil_url": u}) for u in ("http://malo.com", "javascript:x", "https://a b", "file:///x"))
svg = M.qr_svg("https://brainorder.ejemplo.workers.dev/#k=" + "A" * 43)
assert svg.startswith("<svg") and svg.count("M") > 300

# ---- 2) Api real con playlists de carpeta
dest, inbox = TMP / "Música", TMP / "descargas"
inbox.mkdir()
SONGS = {"Champeta": ["Kilo - Uno", "Nena - Dos", "Kilo - Tres", "Picó - Cuatro"], "Salsa": ["Rumba - Cinco", "Barrio - Seis", "Rumba - Siete"]}
LOOSE = ["Kilo - Nueva", "Nadie - Rara", "Rumba - Otra"]
for pl, ss in {**SONGS, "_Sin Playlist": LOOSE}.items():
    (dest / pl).mkdir(parents=True)
    for s in ss:
        (dest / pl / f"{s}.mp3").write_bytes(s.encode() * 200)
cfg = config.load()
cfg.update(dest_root=str(dest), inbox=str(inbox), library_roots=[], setup_done=True, order_chosen=True, groups_folders=False,
           destinations={"rekordbox": {"enabled": False}}, movil_url="https://x.invalid")
config.save(cfg)
o = app.Api()
from fuentes import carpetas as FC  # noqa: E402

for pl in SONGS:
    o._import_playlist(pl, FC.audio_files(dest / pl), {}, {"name": pl, "path": str(dest / pl)}, FC.pid_for(dest / pl))
pid = {a["name"]: a["id"] for a in o._build_analysis(light=True)}
names = lambda n: sorted(t["name"] for a in o._analysis() if a["name"] == n for t in a["tracks"])
files = lambda: sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*.mp3"))


class Nube:  # el buzón, con el mismo cifrado de verdad
    box, packs, calls = {}, {}, []

    def __init__(self, base, key):
        self.enc = cifrado.derive(cifrado.unb64(key))["enc"]

    def create(self): return {"ok": True}
    def destroy(self): Nube.box, Nube.packs = {}, {}
    def status(self): return {"cambios": len(Nube.box), "paquetes": {k: [v, 1] for k, (v, _) in Nube.packs.items()}}
    def changes(self): return [dict(x) for x in Nube.box.values() if M.clean_op(x)], [i for i, x in Nube.box.items() if not M.clean_op(x)]
    def take(self, i): return {x for x in i if x in Nube.box}
    def release(self, i): Nube.calls.append(("soltar", list(i)))

    def done(self, i):
        for x in i:
            Nube.box.pop(x, None)

    def put(self, name, raw):
        import hashlib
        assert M.cifrado.unseal(self.enc, M.cifrado.seal(self.enc, raw, name, True), name, True) == raw
        Nube.packs[name] = (hashlib.sha256(raw).hexdigest()[:16], raw)


M.Cloud = Nube
send = lambda *ops: Nube.box.update({x["id"]: x for x in ops})
r = o.movil_link()
assert r["ok"] and r["linked"] and r["url"].startswith("https://x.invalid/#k=") and "<svg" in r["qr"], r
assert "url" not in o.movil_status() and "key" not in json.dumps(o.movil_status())  # la llave solo sale si la pides
with o._movil_lock:
    pass
r = o.movil_sync()
assert r["ok"] and not r["error"], r
raw = Nube.packs["catalogo"][1].decode()
cat = json.loads(raw)
assert str(TMP) not in raw and ".mp3" not in raw and "Música" not in raw, "el catálogo no puede llevar rutas"
assert {p["n"]: len(p["t"]) for p in cat["pls"]} == {"Champeta": 4, "Salsa": 3} and len(cat["queue"]) == 3
q = {x["t"]: x for x in cat["queue"]}
assert q["Nueva"]["s"][0][0] == pid["Champeta"] and q["Otra"]["s"][0][0] == pid["Salsa"] and q["Rara"]["s"] == [], q
assert all(p["e"] and not p["o"] for p in cat["pls"])  # de carpeta y sin Rekordbox: no hay dónde guardar otro orden
song = {cat["songs"][i][1]: cat["songs"][i][0] for p in cat["pls"] for i in p["t"]}
n0 = len(files())

# con un programa de DJ abierto, nada se mueve y nada se pierde
send(op("a1", "cls", q["Nueva"]["i"], to=pid["Salsa"], name="Nueva"), op("a2", "mv", song["Dos"], pid["Champeta"], pid["Salsa"], name="Dos"),
     op("a3", "mv", song["Dos"], pid["Salsa"], pid["Champeta"], name="Dos"), op("a4", "rm", song["Seis"], pid["Salsa"], name="Seis"),
     op("a5", "cls", q["Rara"]["i"], to="no-existe"), {"id": "a6", "k": "formatear"})
was = files()
o._movil_busy_dj = lambda: ["Rekordbox"]
r = o.movil_sync()
assert r["waiting"] == {"kind": "dj", "names": ["Rekordbox"], "count": 5} and files() == was and len(Nube.box) == 5, r["waiting"]
del o._movil_busy_dj
# al cerrarlo se hacen, en orden, y la mala se descarta
r = o.movil_sync()
log = {x["text"]: x for x in r["log"]}
assert not r["waiting"] and len(r["log"]) == 5 and not Nube.box, r
assert [x["ok"] for x in r["log"]].count(False) == 1 and "ya no está" in next(x for x in r["log"] if not x["ok"])["why"], r["log"]
assert names("Salsa") == ["Cinco", "Nueva", "Siete"] and names("Champeta") == ["Cuatro", "Dos", "Tres", "Uno"], (names("Salsa"), names("Champeta"))
assert len(files()) == n0 and "_Sin Playlist/Barrio - Seis.mp3" in files() and "Salsa/Kilo - Nueva.mp3" in files(), files()
res = json.loads(Nube.packs["catalogo"][1])["res"]
assert res["a1"][0] == 1 and res["a5"][0] == 0 and "a6" not in res
# la nube no alcanzó a borrarlos y vuelven a llegar: no se repiten
send(op("a2", "mv", song["Dos"], pid["Champeta"], pid["Salsa"]))
o.movil_sync()
assert "Dos" in names("Champeta") and not Nube.box
# lo que ya cambió en el computador
send(op("b1", "rm", "no-esta", pid["Salsa"]), op("b2", "mv", "no-esta", pid["Salsa"], pid["Champeta"]), op("b3", "ord", song["Uno"], pid["Champeta"], after=""))
r = o.movil_sync()
by = {x["text"]: x for x in r["log"][:3]}
assert sorted(x["ok"] for x in by.values()) == [False, False, True] and len(files()) == n0, by
# Spotify en pausa u otra tarea: se suelta y se reintenta
o.playlist_tracks_move = lambda *a: {"ok": False, "error": "Spotify está en pausa", "spotify_paused": 123}
send(op("c1", "mv", song["Uno"], pid["Champeta"], pid["Salsa"]))
r = o.movil_sync()
assert r["waiting"] == {"kind": "later", "count": 1} and "c1" in Nube.box and ("soltar", ["c1"]) in Nube.calls
del o.playlist_tracks_move
o.movil_sync()
assert "Uno" in names("Salsa") and not Nube.box
# quitar muchas de una vez se confirma aquí
M.BIG = 1
send(op("d1", "rm", song["Uno"], pid["Salsa"]), op("d2", "rm", song["Cinco"], pid["Salsa"]))
r = o.movil_sync()
assert r["waiting"]["kind"] == "confirm" and "Uno" in names("Salsa")
r = o.movil_sync(True)
assert names("Salsa") == ["Nueva", "Siete"] and len(files()) == n0 and not r["waiting"]
# carátulas: solo lo pedido y solo JPEG
k = next(iter(o._movil_cov))
sig = o._movil_cov[k][0]
assert not o.movil_cover_save(k, "otra", "")["ok"] and not o.movil_cover_save(k, sig, "aG9sYQ==")["ok"] and o.movil_cover_save(k, sig, "")["ok"]
assert k not in [x["k"] for x in o.movil_covers_todo()["todo"]]
# una carátula que falta no frena a las demás: suben por partes, y solo la parte que cambió
items = [(f"p{i}", "s") for i in range(40)]
for kk, ss in items[:-1]:
    f = M.cover_file(kk, ss)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"\xff\xd8\xff" + kk.encode())
parts = M.covers_parts(items)
assert len(parts) == 16 and sum(len(x) for x in parts.values()) == 39 and "p39" not in {k for x in parts.values() for k in x}
o._movil_covers_items = lambda a, l: [(kk, ss, "c", "x") for kk, ss in items]
Nube.packs = {k: v for k, v in Nube.packs.items() if not k.startswith("car")}
o.movil_sync()
had = {k: v[0] for k, v in Nube.packs.items() if k.startswith("car")}
assert had and set(had) <= set(parts), had
M.cover_file(*items[-1]).write_bytes(b"\xff\xd8\xffnueva")
o.movil_sync()
assert sum(Nube.packs[k][0] != had.get(k) for k in Nube.packs if k.startswith("car")) == 1
assert o.movil_unlink()["ok"] and not M.load() and not o.movil_status()["linked"]
print("computador ok")

# ---- 3) el orden en Rekordbox: mismas canciones, otros puestos
rekordbox_sync.rekordbox_running = lambda: False
rekordbox_sync.backup = lambda: Path("respaldo.db")
S = lambda p, n: types.SimpleNamespace(Content=types.SimpleNamespace(FolderPath=p), TrackNo=n)
PL = types.SimpleNamespace(Songs=[S("/m/a.mp3", 1), S("/m/b.mp3", 2), S("/m/c.mp3", 3), S("/m/a.mp3", 4)], Name="X")
saved = []


class DB:
    def __init__(self, path=None): pass
    def get_playlist(self, ID=None): return PL
    def commit(self): saved.append(1)
    def rollback(self): pass
    def close(self): pass


sys.modules["pyrekordbox"] = types.SimpleNamespace(MasterDatabase=DB, Rekordbox6Database=DB)
r = rekordbox_sync.edit_by_ref({}, [{"ref": "1", "order": ["/m/c.mp3", "/m/a.mp3", "/m/b.mp3"]}])
assert [Path(p).name for p in r["paths"]["1"]] == ["c.mp3", "a.mp3", "a.mp3", "b.mp3"] and saved, r
assert sorted(s.TrackNo for s in PL.Songs) == [1, 2, 3, 4] and not r["added"] and not r["removed"]
print("orden ok")

# ---- 4) lo que pasa en el celular (si hay Node)
if shutil.which("node"):
    subprocess.run(["node", str(RAIZ / "ct" / "movil_vista.mjs")], check=True)
else:
    print("(sin Node: se omite la parte del celular)")
