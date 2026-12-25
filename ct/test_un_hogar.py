"""2.61.0: un archivo, un hogar. Organizar dos veces seguidas no mueve nada la segunda vez (antes unos 7.000
archivos iban y volvían). También: listas de trabajo, emojis, vínculos con Spotify, mismo nombre y mudanzas grandes."""
import os
import random
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp()).resolve()
config.SUPPORT_DIR = TMP / "sup"
config.SUPPORT_DIR.mkdir()
config.save = lambda c: None
import app  # noqa: E402
import biblioteca  # noqa: E402
import estructura  # noqa: E402
import mismo_nombre  # noqa: E402
import orden  # noqa: E402
import reglas  # noqa: E402
import revision  # noqa: E402
from fuentes import carpetas as FC  # noqa: E402

app.organizador.relocate.__globals__["log"] = lambda *a: None
app.unificar.rb_paths = lambda progress=None: set()
app.destinos.DESTINATIONS["rekordbox"].available = lambda cfg: False
app.historial.record = lambda *a, **k: "op"
app.Api._color_groups = lambda self: None


def api(cfg):
    o = app.Api.__new__(app.Api)
    o._cfg, o._progress = cfg, lambda *a, **k: None
    o._dj_fix = lambda *a, **k: ({}, [])
    o._dj_precheck = lambda *a: None
    o._mirror_on = lambda: True
    o._groups_on = lambda: False
    o._tree = lambda pids=None: cfg["rb_tree"]
    o._files = app._FilesLock()
    o._state = app.threading.RLock()
    o._task = lambda fn, key, label, files=False: {"ok": True, **fn()}
    return o


def where(root):
    return {os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs if f.endswith(".mp3")}


def organize(o, playlists):
    an = biblioteca.analyze(o._mirror_folders(playlists), o._cfg)
    app.organizador.organize(an, o._cfg)
    an = biblioteca.analyze(o._mirror_folders(playlists), o._cfg)
    res = o._mirror_apply(an)
    return res, biblioteca.analyze(o._mirror_folders(playlists), o._cfg)


# ------------------------------------------------ bibliotecas al azar: la segunda vuelta no mueve nada
for seed in range(40):
    rnd = random.Random(seed)
    R, IN = TMP / f"L{seed}", TMP / f"I{seed}"
    names = [f"Lista {chr(65 + i)}" for i in range(7)] + ["Tech House", "Tech House ☀️", "BrainOrder · Grillas por revisar"]
    pls = [{"id": f"p{i}", "name": n, "dir": rnd.random() < .5} for i, n in enumerate(names)]
    songs = [(f"Artista {k}", f"Tema {k}") for k in range(60)]
    for a, t in songs:
        for _ in range(rnd.choice([1, 1, 1, 2])):  # a veces hay dos copias
            d = IN if rnd.random() < .2 else R / rnd.choice(["Viejo", "Grupo1/Lista A", "Grupo2/Lista B", "Orden/BrainOrder · Grillas por revisar"])
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{a} - {t}.mp3").write_bytes(t.encode())
    IN.mkdir(exist_ok=True)
    order = [p["id"] for p in pls]
    rnd.shuffle(order)
    cfg = {"dest_root": str(R), "inbox": str(IN), "library_roots": [], "rules": {"playlist_order": order}, "pl_dirs": {},
           "rb_tree": {p["id"]: [rnd.choice(["Grupo1", "Grupo2", "Orden"])] for p in pls if rnd.random() < .9}}
    data = []
    for p in pls:
        tr = []
        for a, t in rnd.sample(songs, 25):
            row = FC.track_for(str(R / f"{a} - {t}.mp3"))
            if not p["dir"]:  # la misma canción como la da Spotify: otro id y con ISRC
                row = {**row, "id": f"sp{a}{t}", "isrc": f"QZ{a[8:]:0>10}"}
            tr.append(row)
        data.append({"id": p["id"], "name": p["name"], "tracks": tr})
    before = len(where(R)) + len(where(IN))
    o = api(cfg)
    for _ in range(4):
        organize(o, data)
    first = where(R) | where(IN)
    assert len(first) == before, "se perdió música"
    res, an = organize(o, data)
    assert res is None and where(R) | where(IN) == first, (seed, res)
    homes = {}
    for pl in an:
        for r in pl["tracks"]:
            if r["source"]:
                homes.setdefault(r["source"], set()).add(r["dest_dir"])
    assert all(len(h) == 1 for h in homes.values()), seed
print("estable ok")

# ------------------------------------------------ gana la de más prioridad, venga de donde venga; las listas nunca
R = TMP / "X"
G = R / "Orden" / "BrainOrder · Grillas por revisar"
G.mkdir(parents=True)
for n in ("Queen - Uno", "Queen - Dos"):
    (G / f"{n}.mp3").write_bytes(n.encode())
cfg = {"dest_root": str(R), "inbox": str(TMP / "nada"), "library_roots": [], "pl_dirs": {},
       "rules": {"playlist_order": ["g", "dj", "sp"]}, "rb_tree": {"g": ["Orden"], "dj": ["Rock"], "sp": ["Pop"]}}
uno, dos = FC.track_for(str(G / "Queen - Uno.mp3")), FC.track_for(str(G / "Queen - Dos.mp3"))
data = [{"id": "sp", "name": "Pop", "tracks": [{**uno, "id": "S" * 22, "isrc": "GBUM71029604"}]},
        {"id": "dj", "name": "Clasicos", "tracks": [uno]},
        {"id": "g", "name": "BrainOrder · Grillas por revisar", "tracks": [uno, dos]}]
o = api(cfg)
res, an = organize(o, data)
assert (R / "Rock" / "Clasicos" / "Queen - Uno.mp3").exists() and (R / "_Sin Playlist" / "Queen - Dos.mp3").exists(), where(R)
assert not G.exists() and organize(o, data)[0] is None
assert next(a for a in an if a["id"] == "g").get("list_only")
r = {"playlist_mode": {"g": "organizar"}}
assert not reglas.list_only(r, data[2]) and not reglas.list_only({"playlist_mode": {"sp": "lista"}}, data[0])
# «Solo lista» (2.61.2): va de última, y lo que solo está en ella se queda en SU carpeta (no en _Sin Playlist)
L = TMP / "L"
for d, n in (("_Sin Playlist", "Solo - Ella"), ("Orden/Favoritas", "En - Las Dos"), ("Orden/Favoritas", "De - Mi Carpeta")):
    (L / d).mkdir(parents=True, exist_ok=True)
    (L / d / f"{n}.mp3").write_bytes(n.encode())
(L / "Organizar" / "Desembale").mkdir(parents=True)
ella, dos_, mia = (FC.track_for(str(L / f"{n}.mp3")) for n in ("Solo - Ella", "En - Las Dos", "De - Mi Carpeta"))
entry = {"name": "Desembale", "path": str(L / "Organizar" / "Desembale")}
pid = FC.entry_pid(entry)
cfg = {"dest_root": str(L), "inbox": str(TMP / "nada"), "library_roots": [], "pl_dirs": {}, "folder_playlists": [entry],
       "rules": {"playlist_order": ["f", "x", pid], "playlist_mode": {"f": "lista"}}, "rb_tree": {"f": ["Orden"], "x": ["Pop"], pid: ["Organizar"]}}
data = [{"id": "f", "name": "Favoritas", "tracks": [ella, dos_, mia]}, {"id": "x", "name": "House", "tracks": [dos_]},
        {"id": pid, "name": "Desembale", "folder": entry["path"], "tracks": [mia]}]
o = api(cfg)
organize(o, data)
assert {str(Path(p).relative_to(L)) for p in where(L)} == {"Orden/Favoritas/Solo - Ella.mp3", "Pop/House/En - Las Dos.mp3",
                                                           "Organizar/Desembale/De - Mi Carpeta.mp3"}, where(L)
assert organize(o, data)[0] is None
assert reglas.clean({"playlist_mode": {"a": "lista", "b": "raro"}})[0]["playlist_mode"] == {"a": "lista"}
print("prioridad y listas ok")

# ------------------------------------------------ emojis: cada playlist su carpeta y su lista .m3u8
E = TMP / "E"
(E / "Tech House").mkdir(parents=True)
(E / "Tech House" / "A - b.mp3").write_bytes(b"x")
f = biblioteca.own_folders([{"id": "2", "name": "Tech House ☀️"}, {"id": "1", "name": "Tech House"}], lambda p: E)
assert f == {"1": str(E / "Tech House"), "2": str(E / "Tech House ☀️")}, f
assert biblioteca.own_folders([{"id": "2", "name": "Tech House ☀️"}], lambda p: E) == {"2": str(E / "Tech House")}  # sola: la reconoce
row = {"source": str(E / "Tech House" / "A - b.mp3"), "status": "ok", "name": "b", "artists": ["A"]}
both = [{"id": i, "name": n, "folder": str(E / "Tech House"), "tracks": [row]} for i, n in (("1", "Uno"), ("2", "Dos"))]
orden.write_lists(both)
assert {x.name for x in (E / "Tech House").glob("*.m3u8")} == {"_Uno.m3u8", "_Dos.m3u8"}
print("emojis ok")

# ------------------------------------------------ mudar canciones desde la carpeta de OTRA playlist no toca sus vínculos
V = TMP / "V"
(V / "G" / "Tropipop").mkdir(parents=True)
(V / "G" / "Tropipop" / "Martin - Animals.mp3").write_bytes(b"m")
t = FC.track_for(str(V / "G" / "Tropipop" / "Martin - Animals.mp3"))
link = {"path": str(V / "G" / "Tropipop"), "pid": "tro", "name": "Tropipop", "files": []}
cfg = {"dest_root": str(V), "inbox": str(TMP / "nada"), "library_roots": [], "pl_dirs": {}, "rules": {"playlist_order": ["el", "tro"]},
       "rb_tree": {"el": ["ADC"], "tro": ["G"]}, "spotify_links": {str(V / "G" / "Tropipop"): dict(link)}}
o = api(cfg)
res, an = organize(o, [{"id": "tro", "name": "Tropipop", "tracks": [t]}, {"id": "el", "name": "Electronica", "tracks": [t]}])
assert res["moved"] == 1 and list(o._cfg["spotify_links"].values()) == [link], o._cfg["spotify_links"]
# y los que ya estaban dañados vuelven a su carpeta
o._cfg["spotify_links"] = {str(V / "ADC" / "Electronica"): {**link, "path": str(V / "ADC" / "Electronica")}}
assert o._repair_links(an) == ["Tropipop"]
assert [x["path"] for x in o._cfg["spotify_links"].values()] == [str(V / "G" / "Tropipop")] and o._repair_links(an) == []
print("vínculos ok")

# ------------------------------------------------ una mudanza grande no se hace sin tu visto bueno
W = TMP / "W"
(W / "Suelta").mkdir(parents=True)
tr = []
for i in range(60):
    p = W / "Suelta" / f"Grupo {i} - Cancion {i}.mp3"
    p.write_bytes(str(i).encode())
    tr.append(FC.track_for(str(p)))
cfg = {"dest_root": str(W), "inbox": str(TMP / "nada"), "library_roots": [], "pl_dirs": {}, "rules": {}, "rb_tree": {"a": ["Z"]}}
o = api(cfg)
an = biblioteca.analyze(o._mirror_folders([{"id": "a", "name": "Salsa", "tracks": tr}]), cfg)
assert o._mirror_apply(an, o.MIRROR_BIG)["held"] == 60 and len(list((W / "Suelta").glob("*.mp3"))) == 60
assert o._mirror_apply(an)["moved"] == 60
print("mudanza grande ok")

# ------------------------------------------------ mismo nombre, otra duración: nada se mueve hasta que decides
N = TMP / "N"
secs = {}
biblioteca.duration = lambda p: secs.get(Path(p).read_bytes() if os.path.exists(p) else None)
secs[b"corta"], secs[b"larga"] = 180.0, 405.0


def setup():
    shutil.rmtree(N, ignore_errors=True)
    for d, data_ in (("Salsa", b"corta"), ("Otra", b"larga")):
        (N / d).mkdir(parents=True)
        (N / d / "Grupo - Tema.mp3").write_bytes(data_)
    o = api({"dest_root": str(N), "inbox": str(TMP / "nada"), "library_roots": []})
    o._build_analysis = lambda light=True: []
    keep, ch, dup = o._dups_out([(str(N / "Otra" / "Grupo - Tema.mp3"), str(N / "Salsa"))])
    assert (keep, ch, dup) == ([], {}, {})
    it = o.name_conflicts()["items"]
    assert len(it) == 1 and (it[0]["other"]["seconds"], it[0]["src"]["seconds"]) == (180.0, 405.0), it
    return o, it[0]["src"]["path"]


for do, files in (("both", {"Salsa/Grupo - Tema.mp3": b"corta", "Salsa/Grupo - Tema (6m45s).mp3": b"larga"}),
                  ("other", {"Salsa/Grupo - Tema.mp3": b"corta", "_duplicados/Salsa/Grupo - Tema.mp3": b"larga"}),
                  ("src", {"Salsa/Grupo - Tema.mp3": b"larga", "_duplicados/Otra/Grupo - Tema.mp3": b"corta"})):
    o, src = setup()
    r = o.name_resolve([{"src": src, "do": do}])
    assert r["result"][do] == 1 and not r["result"]["errors"], r
    assert {str(Path(p).relative_to(N)): Path(p).read_bytes() for p in where(N)} == files, (do, where(N))
    assert o.name_conflicts()["items"] == []
print("mismo nombre ok")

# ------------------------------------------------ revisión de la configuración
rows = lambda n, d: [{"source": f"/m/{i}.mp3", "dest_dir": d} for i in range(n)]  # noqa: E731
an = [{"id": "fav", "name": "Favoritas", "folder": "/m/Fav", "tracks": rows(500, "/m/Fav")},
      {"id": "s", "name": "Salsa", "folder": "/m/Salsa", "tracks": rows(400, "/m/Fav")}]
cfg = {"dest_root": "/m", "rb_keep": ["s", "muerta"], "sources": {"archivos": {"enabled": True, "folder": "/m"}},
       "rules": {"format_order": ["mp3", "wav", "flac", "aiff", "m4a"], "playlist_order": ["fav", "vieja", "s"]}}
assert [t["id"] for t in revision.tips(cfg, an)] == ["formats", "big_lists", "keep", "dead", "files_source"]
revision.apply(cfg, an, {"formats": True, "big_lists": ["fav"], "keep": ["s"], "dead": True, "files_source": True})
assert cfg["rules"]["format_order"] == ["aiff", "wav", "flac", "mp3", "m4a"] and cfg["rb_keep"] == []
# dos copias de la misma canción y una playlist con más prioridad a la que le falta: no se turnan de carpeta (2.61.2)
V = TMP / "V"
for d, n in (("Orden/Shazam", "Hot N Juicy - Horny (98 Radio Edit)"), ("Electronica/La nevera", "Mousse T - Horny (98 Radio Edit)")):
    (V / d).mkdir(parents=True, exist_ok=True)
    (V / d / f"{n}.mp3").write_bytes(n[:9].encode())  # mismo tamaño: empate
sh = {"id": "s1", "name": "Horny - 98 Radio Edit", "artists": ["Hot N Juicy", "Mousse T"], "album": "", "url": "", "isrc": "X1", "duration_ms": 0}
cfg2 = {"dest_root": str(V), "inbox": str(TMP / "nada"), "library_roots": [], "pl_dirs": {}, "folder_playlists": [],
       "rules": {"playlist_order": ["m", "s", "n"]}, "rb_tree": {"s": ["Orden"], "n": ["Electronica"], "m": ["Organizar"]}}
data2 = [{"id": "m", "name": "Papacho", "tracks": [{**sh, "id": "m1", "name": "Horny Ninety Eight - Otra Cosa"}]},
         {"id": "s", "name": "Shazam", "tracks": [sh]}, {"id": "n", "name": "La nevera",
         "tracks": [{**sh, "id": "n1", "name": "Horny (98 Radio Edit)", "artists": ["Mousse T"], "isrc": ""}]}]
o, seen = api(cfg2), []
for _ in range(4):
    organize(o, data2)
    seen.append(sorted(where(V)))
assert seen[1] == seen[2] == seen[3], seen
only_g = [{"id": "h", "name": "House", "folder": "/m/H", "tracks": rows(900, "/m/H")},
          {"id": "g", "name": "BrainOrder · Grillas por revisar", "folder": "/m/G", "list_only": True, "tracks": rows(900, "/m/H")}]
assert not [t for t in revision.tips({"dest_root": "/m", "rules": {"format_order": ["wav", "mp3"]}}, only_g) if t["id"] == "big_lists"]
assert cfg["rules"]["playlist_mode"] == {"fav": "lista"} and cfg["rules"]["playlist_order"] == ["fav", "s"]
assert not cfg["sources"]["archivos"]["enabled"]
assert mismo_nombre.alive({"name_conflicts": [{"src": "/no", "other": "/no2"}]}) == []
print("revisión ok")
print("OK")
