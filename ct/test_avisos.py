"""Notificaciones: los avisos se guardan como texto, con topes, y un archivo dañado no rompe nada."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

config.SUPPORT_DIR = Path(tempfile.mkdtemp())
import avisos  # noqa: E402

assert avisos.load() == []
avisos.save([{"t": 5, "text": " Canción lista\nñ ", "err": 0, "n": 2, "seen": True, "html": "<b>x</b>", "otra": 1},
             {"text": ""}, "basura", None, {"text": "x", "t": "no"}, {"text": "z" * 9000, "n": -4}])
got = avisos.load()
assert got[0] == {"t": 5, "text": "Canción lista\nñ", "err": False, "n": 2, "seen": True}, got[0]
assert len(got) == 2 and len(got[1]["text"]) == avisos.MAX_TEXT and got[1]["n"] == 1
assert len(avisos.save([{"text": str(i), "t": i} for i in range(1000)])) == avisos.MAX == len(avisos.load())
assert avisos.load()[0]["text"] == "0"  # el más nuevo va primero: se sueltan los viejos
assert avisos.save(None) == [] == avisos.load()
(config.SUPPORT_DIR / "avisos.json").write_text("{mal", "utf-8")
assert avisos.load() == []
print("OK")
