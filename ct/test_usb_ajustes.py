"""Ajustes del equipo (My Settings) y tu imagen en la USB: copiar sanos, respetar los del equipo, tu imagen de carátula."""
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import usb  # noqa: E402
import usb_ajustes as AJ  # noqa: E402

try:
    from pyrekordbox.mysettings import DevSettingFile, DjmMySettingFile, MySetting2File, MySettingFile
except ImportError:
    from pyrekordbox import DevSettingFile, DjmMySettingFile, MySetting2File, MySettingFile

T = Path(tempfile.mkdtemp())
R, stick = T / "rekordbox6", T / "STICK"
R.mkdir()
stick.mkdir()
a, b, c = MySettingFile(), MySetting2File(), DjmMySettingFile()
a.set("language", "spanish")
a.set("tempo_range", "wide")
a.set("phase_meter", "type2")
a.set("needle_lock", "unlock")
b.set("jog_display_mode", "artwork")
b.set("beat_jump_beat_value", "sixtyfour")
c.set("talk_over_level", "minus_6db")
c.set("channel_fader_curve_long", "linear")
c.set("midi_channel", "sixteen")
files = {"MYSETTING.DAT": a.build(), "MYSETTING2.DAT": b.build(), "DJMMYSETTING.DAT": c.build()}
for n, x in files.items():
    assert AJ.valid(n, x), n  # la suma coincide con la de otro lector
    assert not AJ.valid(n, x[:110] + bytes([x[110] ^ 1]) + x[111:]) and not AJ.valid(n, x[:-1])
    (R / n).write_bytes(x)


def dev(mode, soft=b"rekordbox"):
    h = b"\x60\0\0\0" + b"PIONEER DJ".ljust(32, b"\0") + soft.ljust(32, b"\0") + b"7.3.0".ljust(32, b"\0") + (32).to_bytes(4, "little")
    d = bytearray(b"xV4\x12\x02\0\0\0" + bytes(24))
    d[AJ.IMAGE_MODE - 104] = mode
    return h + bytes(d) + AJ.crc(d).to_bytes(2, "little") + b"\0\0"


assert DevSettingFile.parse(dev(2))
(R / "DEVSETTING.DAT").write_bytes(dev(1))
(R / AJ.IMAGE).write_bytes(b"\xff\xd8\xff" + b"img")
none = AJ.source([T / "no"])
assert not none["files"] and AJ.plan(stick, none) == {"write": [], "kept": []} and AJ.table(none) == []

s = AJ.source([T / "no", R])
t = {k: v for g in AJ.table(s) for k, v in g["items"]}
assert (t["Idioma"], t["Rango de tempo"], t["Medidor de fase"], t["Bloqueo de aguja"]) == ("Español", "WIDE", "Tipo 2", "No"), t
assert (t["Pantalla del plato"], t["Salto de beats"], t["Nivel de Talk Over"]) == ("Carátula", "64", "-6 dB")
assert (t["Curva de faders largos"], t["Canal MIDI"]) == ("Lineal", "16")
assert [g["group"] for g in AJ.table(s)] == ["Reproductores", "Mezcladoras"]

# copia idéntica; la imagen solo si en Rekordbox la elegiste
assert AJ.apply(stick, s, usb._write) == 4 and not (stick / AJ.IMAGE).exists()
assert all((stick / "PIONEER" / n).read_bytes() == x for n, x in s["files"].items())
assert AJ.plan(stick, s)["write"] == []
(R / "DEVSETTING.DAT").write_bytes(dev(2))
s = AJ.source([R])
assert AJ.plan(stick, s)["write"] == ["PIONEER/DEVSETTING.DAT", AJ.IMAGE]
AJ.apply(stick, s, usb._write)
assert (stick / AJ.IMAGE).read_bytes() == s["image"]

# lo que guardó un equipo se respeta, salvo que lo pidas
(stick / "PIONEER/DEVSETTING.DAT").write_bytes(dev(0, b"CDJ-2000NXS2"))
p = AJ.plan(stick, s)
assert p == {"write": [], "kept": [{"file": "DEVSETTING.DAT", "model": "CDJ-2000NXS2"}]}, p
assert AJ.apply(stick, s, usb._write) == 0 and AJ.apply(stick, s, usb._write, force=True) == 1
assert AJ.plan(stick, s) == {"write": [], "kept": []}

# uno dañado en Rekordbox no va; uno dañado en la USB se reemplaza
(R / "MYSETTING.DAT").write_bytes(files["MYSETTING.DAT"][:120] + b"\x99" + files["MYSETTING.DAT"][121:])
bad = AJ.source([R])
assert bad["bad"] == ["MYSETTING.DAT"] and "MYSETTING.DAT" not in bad["files"]
(stick / "PIONEER/DJMMYSETTING.DAT").write_bytes(b"basura")
assert AJ.plan(stick, s)["write"] == ["PIONEER/DJMMYSETTING.DAT"]

# tu imagen como carátula: en las que no tienen o en todas; al apagarla vuelven las de siempre
make = lambda a, b, px: b.write_bytes(b"L%d" % px)  # noqa: E731
assert AJ.logo(s, "") is None and AJ.logo({**s, "image": b""}, "todas") is None
share = T / "share"
(share / "PIONEER/Artwork/1").mkdir(parents=True)
(share / "PIONEER/Artwork/1/art_s.jpg").write_bytes(b"s")
(share / "PIONEER/Artwork/1/art_m.jpg").write_bytes(b"mm")
lib = {"tracks": {"1": {"image": "/PIONEER/Artwork/1/art.jpg"}, "2": {"image": ""}}}
man = {}
art = lambda mode: usb._artwork(str(stick), share, lib, ["1", "2"], man, AJ.logo(s, mode, make))  # noqa: E731
pic = lambda i: (stick / (usb._art(i) + "_m.jpg")).read_bytes()  # noqa: E731
o = art("")
assert list(o) == ["1"] and pic(o["1"]) == b"mm"
o = art("vacias")
assert pic(o["1"]) == b"mm" and pic(o["2"]) == b"L240" and (stick / (usb._art(o["2"]) + ".jpg")).read_bytes() == b"L80"
o = art("todas")
assert pic(o["1"]) == pic(o["2"]) == b"L240"
assert list(art("")) == ["1"]
shutil.rmtree(T)
print("ok ajustes")
