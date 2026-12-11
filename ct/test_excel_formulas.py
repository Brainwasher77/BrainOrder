"""2.60.0: en los informes Excel un título, artista o playlist que empieza con «=» queda como texto (no fórmula)
y solo se guardan links https."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp())
config.SUPPORT_DIR = TMP
import excel  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

EVIL = '=HYPERLINK("http://malo.example","clic")'
pl = {"id": "p", "name": "=1+1", "folder": str(TMP), "tracks": [
    {"id": "t1", "pos": 0, "name": EVIL, "artists": ["=2+2"], "status": "missing", "url": "file:///etc/passwd",
     "deezer": {"url": "https://www.deezer.com/track/1", "found": True}},
    {"id": "t2", "pos": 1, "name": "Normal", "artists": ["-Artista"], "status": "missing",
     "url": "https://open.spotify.com/track/abc", "deezer": {}}]}
for fn, args in ((excel.build_playlist, (pl,)), (excel.build, ([pl],))):
    out = TMP / f"{fn.__name__}.xlsx"
    fn(*args, str(out))
    wb = load_workbook(out)
    texts, links = [], []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                assert c.data_type != "f", (fn.__name__, c.coordinate, c.value)
                if c.hyperlink is not None:
                    links.append(c.hyperlink.target)
                if isinstance(c.value, str):
                    texts.append(c.value)
    assert EVIL in texts, texts
    assert all(x.startswith("https://") for x in links), links
    assert "file:///etc/passwd" not in links
print("ok")
