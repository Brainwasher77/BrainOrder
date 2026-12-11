"""2.60.0: una sola forma de comparar rutas. «Canción» escrita con la tilde junta (NFC) o separada (NFD, como la
guarda a veces macOS) es la MISMA ruta en todas partes; lo guardado antes con la forma separada sigue sirviendo."""
import json
import os
import sys
import tempfile
import unicodedata
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp())
config.SUPPORT_DIR = TMP
import plataforma  # noqa: E402
import carpetas_nuevas as CN  # noqa: E402
import estructura  # noqa: E402
import juntar  # noqa: E402
import novedades  # noqa: E402
import rb_perdidas  # noqa: E402
import reglas  # noqa: E402

nfc = "/m/BRAIN LIBRARY/playlist 20 años/Guayacán - Oiga.mp3"
nfd = unicodedata.normalize("NFD", nfc)
assert nfc != nfd
k = plataforma.path_key(nfc)
for f in (plataforma.path_key, CN._key, estructura._norm, juntar._k, novedades._key, rb_perdidas._key):
    assert f(nfc) == f(nfd) == k, f.__module__
assert plataforma.path_key("/a/b/../c") == plataforma.path_key("/a/c")

# exclusiones de Ajustes con la otra forma de la tilde
ex = reglas.Excluder({"exclude_dirs": [unicodedata.normalize("NFD", "/m/Años")]})
assert ex._under("/m/Años/x.mp3")

# carpetas vistas guardadas antes (con la forma separada) siguen contando como vistas
CN.STATE = TMP / "carpetas.json"
CN.STATE.write_text(json.dumps({"known": [os.path.normcase(os.path.normpath(nfd))]}), "utf-8")
st = CN.load()
assert CN._key(nfc) in st["known"], st["known"]
print("ok")
