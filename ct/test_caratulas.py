"""2.67.0: collage de carátulas por playlist. Se arma con las imágenes que traen tus archivos (que solo se leen), se
guarda y se rehace solo si cambian las canciones. El servidor local solo entrega lo permitido."""
import base64
import hashlib
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp()).resolve()
config.SUPPORT_DIR = TMP / "sup"
config.SUPPORT_DIR.mkdir()
config.save = lambda c: None
import app  # noqa: E402
import caratulas  # noqa: E402
from mutagen.id3 import APIC, ID3, TIT2  # noqa: E402

JPG = b"\xff\xd8\xff\xe0" + b"imagen"
L = TMP / "L"
L.mkdir()


def song(name, pic=None, folder=L):
    p = folder / name
    p.write_bytes((b"\xff\xfb\x90\x00" + b"\0" * 413) * 4)
    t = ID3()
    t.add(TIT2(3, name))
    if pic:
        t.add(APIC(3, "image/jpeg", 3, "", pic))
    t.save(p)
    return str(p)


rows = [{"id": str(i), "pos": i, "source": song(f"{i}.mp3", JPG + bytes([i % 12]) if i % 5 else None)} for i in range(60)]
before = {r["source"]: hashlib.sha1(Path(r["source"]).read_bytes()).hexdigest() for r in rows}
rows.append({"id": "falta", "pos": 60, "source": None})

# firma: igual aunque cambie de orden o de carpeta; distinta si entra o sale una canción
s1 = caratulas.signature(rows)
assert s1 == caratulas.signature(list(reversed(rows)))
assert s1 == caratulas.signature([{**r, "source": r["source"] and r["source"].replace("/L/", "/Otra/")} for r in rows])
assert s1 != caratulas.signature(rows[1:])

# escoge salteado, sin repetir la misma imagen, y no toca los archivos
assert sorted(caratulas.spread([str(i) for i in range(100)])) == sorted(str(i) for i in range(100))
c = caratulas.candidates(rows)
assert len(c) == 12 and len({caratulas.embedded(p) for p in c}) == 12, len(c)
assert caratulas.candidates([rows[0], rows[5]]) == [] and caratulas.embedded(str(L / "no-existe.mp3")) is None
assert before == {p: hashlib.sha1(Path(p).read_bytes()).hexdigest() for p in before}

# lo que usa la ventana
api = app.Api.__new__(app.Api)
api._cfg = {"dest_root": str(L), "inbox": "", "library_roots": []}
AN = [{"id": "a", "tracks": rows}, {"id": "b", "tracks": [rows[0]]}, {"id": "p", "pending": True}]
api._analysis = lambda: AN
r = api.covers()
assert r == {"ok": True, "ready": {}, "todo": ["a", "b"]}, r
src = api.cover_sources("a")
assert len(src["urls"]) == 12 and src["sig"] == s1 and not api.cover_sources("nada")["ok"]
b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
got = api.cover_save("a", s1, b64(JPG), b64(JPG + b"mini"))
assert got["ok"] and len(got["url"]) == 2
assert api.cover_save("b", api.cover_sources("b")["sig"])["url"] == []
r = api.covers()
assert r["todo"] == [] and r["ready"]["a"] == got["url"] and r["ready"]["b"] == [], r
assert not api.cover_save("a", s1, b64(b"<html>"), b64(JPG))["ok"] and not api.cover_save("a", "../x", b64(JPG), b64(JPG))["ok"]
assert not api.cover_save("a", s1, "%%%")["ok"] and not api.cover_save("nada", s1, b64(JPG), b64(JPG))["ok"]


def get(u, **h):
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers=h)) as x:
            return x.status, x.read(), x.headers.get("Content-Type")
    except urllib.error.HTTPError as e:
        return e.code, b"", ""


assert get(got["url"][0]) == (200, JPG, "image/jpeg") and get(got["url"][1])[1] == JPG + b"mini"
assert get(src["urls"][0])[0] == 200
key = src["urls"][0].split("k=")[1].split("&")[0]
assert get(src["urls"][0].replace(key, "x"))[0] == 403 and get(src["urls"][0], Host="malo.com")[0] in (400, 403)
out = TMP / "fuera"
out.mkdir()
import audio_server  # noqa: E402
assert get(audio_server.cover_url(song("x.mp3", JPG, out)))[0] == 404            # fuera de tus carpetas
assert get(audio_server.cover_url(rows[0]["source"]))[0] == 404                  # sin carátula
for bad in ("../../config.json", "indice.json", "..%2Findice.json", ""):
    assert get(audio_server.collage_url(bad))[0] == 404, bad

# cambia una canción: se rehace y el viejo se borra; playlist borrada: su collage también
files = lambda: sorted(p.name for p in (config.SUPPORT_DIR / "caratulas").glob("*.jpg"))  # noqa: E731
one = files()
AN[0]["tracks"] = rows[1:]
assert api.covers()["todo"] == ["a"]
api.cover_save("a", api.cover_sources("a")["sig"], b64(JPG), b64(JPG))
assert len(files()) == 2 and not set(one) & set(files()), files()
os.remove(config.SUPPORT_DIR / "caratulas" / files()[0])                          # se borró a mano: se rehace
assert api.covers()["todo"] == ["a"]
AN.pop(0)
api.covers()
assert files() == []
print("ok: collages de carátulas")
