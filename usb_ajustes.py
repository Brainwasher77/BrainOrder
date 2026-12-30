"""Ajustes del equipo en la USB: lo que en Rekordbox se elige en Preferencias → DJ System → My Settings.

Rekordbox los guarda en su carpeta de ajustes con el mismo formato que lleva la USB, así que se copian tal cual:
  PIONEER/MYSETTING.DAT, MYSETTING2.DAT   reproductores (CDJ / XDJ)
  PIONEER/DJMMYSETTING.DAT                mezcladoras (DJM)
  PIONEER/DEVSETTING.DAT                  la USB en el equipo (colores, onda, qué imagen va en los platos)
  PIONEER/djprofile.nxs                   tu perfil de DJ
  rekordbox_customimage.jpeg              tu imagen para los platos (en la raíz de la USB)
Un equipo que guarda sus ajustes en la USB (SAVE) escribe su modelo en el archivo: esos no se pisan sin preguntar.
Cada archivo se comprueba (tamaño y suma) antes de copiarlo. Los de Rekordbox solo se leen.
"""
import base64
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

from config import log
from plataforma import IS_MAC, IS_WIN

SIZES = {"MYSETTING.DAT": 40, "MYSETTING2.DAT": 40, "DJMMYSETTING.DAT": 52, "DEVSETTING.DAT": 32}
PROFILE, IMAGE = "djprofile.nxs", "rekordbox_customimage.jpeg"
IMAGE_MODE = 0x77  # en DEVSETTING.DAT: 1 = la carátula de la canción, 2 = tu imagen
MAX_IMAGE = 5 * 1024 * 1024
MODES = ("", "vacias", "todas")  # tu imagen como carátula: no / en las que no tienen / en todas

_ON = ("No", "Sí")
_BRIGHT = ("", "1", "2", "3", "4", "5")
_TABLES = {
    "MYSETTING.DAT": ("Reproductores", (
        (33, "Plato", ("CDJ", "Vinyl")), (36, "Rango de tempo", ("±6", "±10", "±16", "WIDE")),
        (35, "Master Tempo", _ON), (10, "Quantize", _ON),
        (24, "Valor de Quantize", ("1 beat", "1/2", "1/4", "1/8")), (22, "Sync", _ON), (34, "Auto Cue", _ON),
        (11, "Nivel de Auto Cue", ("-36 dB", "-42 dB", "-48 dB", "-54 dB", "-60 dB", "-66 dB", "-72 dB", "-78 dB", "MEMORY")),
        (25, "Cargar Hot Cues solos", ("No", "Sí", "Según Rekordbox")), (26, "Color de Hot Cues", _ON),
        (32, "Tiempo", ("Transcurrido", "Restante")), (23, "Reproducción", ("Seguida", "Una sola")),
        (21, "Bloqueo de carga", _ON), (29, "Bloqueo de aguja", _ON), (8, "On Air", _ON),
        (16, "Parpadeo de Slip", _ON), (9, "Brillo de pantalla", _BRIGHT),
        (14, "Brillo del aro", ("Apagado", "Bajo", "Alto")), (37, "Medidor de fase", ("Tipo 1", "Tipo 2")),
        (12, "Idioma", ("", "Inglés", "Francés", "Alemán", "Italiano", "Neerlandés", "Español", "Ruso", "Coreano",
                        "Chino simplificado", "Chino tradicional", "Japonés", "Portugués", "Sueco", "Checo", "Húngaro",
                        "Danés", "Griego", "Turco")))),
    "MYSETTING2.DAT": ("Reproductores", (
        (1, "Pantalla del plato", ("Auto", "Info", "Simple", "Carátula")), (3, "Brillo del plato", _BRIGHT),
        (0, "Ajuste de velocidad Vinyl", ("Tocar y soltar", "Tocar", "Soltar")), (2, "Brillo de los pads", _BRIGHT),
        (12, "Salto de beats", ("1/2", "1", "2", "4", "8", "16", "32", "64")),
        (4, "Divisiones de la onda", ("Tiempo", "Frase")), (10, "Bajo la onda", ("Onda", "Medidor de fase")))),
    "DJMMYSETTING.DAT": ("Mezcladoras", (
        (12, "Curva de faders", ("Sube al final", "Lineal", "Sube al comienzo")),
        (24, "Curva de faders largos", ("Exponencial", "Suave", "Lineal")),
        (13, "Curva del crossfader", ("Constante", "Corte lento", "Corte rápido")),
        (14, "Audífonos", ("Después del EQ", "Antes del EQ")), (15, "Audífonos en mono", _ON),
        (16, "Quantize de Beat FX", _ON), (17, "Corte de graves del micrófono", _ON),
        (18, "Talk Over", ("Avanzado", "Normal")), (19, "Nivel de Talk Over", ("-24 dB", "-18 dB", "-12 dB", "-6 dB")),
        (20, "Canal MIDI", tuple(str(i) for i in range(1, 17))), (21, "Botones MIDI", ("Toggle", "Trigger")),
        (22, "Brillo de pantalla", ("Blanco", "1", "2", "3", "4", "5")), (23, "Brillo de indicadores", ("1", "2", "3")))),
}


def crc(data):
    c = 0
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = (c << 1 ^ 0x1021 if c & 0x8000 else c << 1) & 0xFFFF
    return c


def valid(name, b):
    """¿Es un archivo de ajustes sano? (un archivo dañado podría dejar el equipo con valores raros)"""
    if name == PROFILE:
        return len(b) == 160
    n = SIZES[name]
    if len(b) != 104 + n + 4 or b[:4] != b"\x60\0\0\0" or int.from_bytes(b[100:104], "little") != n:
        return False
    return crc(b[0 if name == "DJMMYSETTING.DAT" else 104:104 + n]) == int.from_bytes(b[104 + n:106 + n], "little")


def maker(b):
    """Quién lo escribió: «rekordbox» o el modelo del equipo («CDJ-2000NXS2»)."""
    return b[36:68].split(b"\0")[0].decode("ascii", "replace").strip()


def _dirs():
    if IS_MAC:
        base = Path.home() / "Library/Application Support/Pioneer"
    elif IS_WIN and os.environ.get("APPDATA"):
        base = Path(os.environ["APPDATA"]) / "Pioneer"
    else:
        return []
    return [base / d for d in ("rekordbox6", "rekordbox7", "rekordbox")]  # Rekordbox 7 sigue usando «rekordbox6»


def _read(p, limit=4096):
    try:
        return p.read_bytes() if p.stat().st_size <= limit else b""
    except OSError:
        return b""


def source(dirs=None):
    """Lo que tiene Rekordbox en este computador -> {files: {nombre: bytes}, bad: [nombres], image: bytes, own: bool}
    own: en Rekordbox elegiste que los platos muestren tu imagen."""
    out = {"files": {}, "bad": [], "image": b"", "own": False}
    d = next((d for d in (_dirs() if dirs is None else dirs) if any((d / n).is_file() for n in SIZES)), None)
    if d is None:
        return out
    for n in [*SIZES, PROFILE]:
        b = _read(d / n)
        if b and valid(n, b):
            out["files"][n] = b
        elif (d / n).is_file():
            out["bad"].append(n)
    img = _read(d / IMAGE, MAX_IMAGE)
    if img[:3] == b"\xff\xd8\xff":
        out["image"] = img
    dev = out["files"].get("DEVSETTING.DAT")
    out["own"] = bool(dev and dev[IMAGE_MODE] == 2)
    return out


def table(src):
    """Los ajustes en palabras, para verlos antes de pasarlos: [{group, items: [[nombre, valor]]}]"""
    out = {}
    for f, (group, rows) in _TABLES.items():
        b = src["files"].get(f)
        for at, label, vals in rows if b else ():
            i = b[104 + at] - 0x80
            if 0 <= i < len(vals) and vals[i]:
                out.setdefault(group, []).append([label, vals[i]])
    return [{"group": g, "items": v} for g, v in out.items()]


def plan(root, src):
    """Qué falta o cambió en la USB. No escribe. -> {write: [rutas], kept: [{file, model}]}"""
    write, kept = [], []
    for n, b in src["files"].items():
        now = _read(Path(root) / "PIONEER" / n)
        if now == b:
            continue
        if now and n != PROFILE and valid(n, now) and maker(now) not in ("", "rekordbox"):
            kept.append({"file": n, "model": maker(now)})
        else:
            write.append(f"PIONEER/{n}")
    if src["own"] and src["image"] and _read(Path(root) / IMAGE, MAX_IMAGE) != src["image"]:
        write.append(IMAGE)
    return {"write": write, "kept": kept}


def apply(root, src, writer, force=False):
    """Escribe lo del plan. force: también los que guardó un equipo. -> cuántos archivos"""
    p = plan(root, src)
    todo = p["write"] + ([f"PIONEER/{k['file']}" for k in p["kept"]] if force else [])
    for rel in todo:
        writer(os.path.join(str(root), *rel.split("/")), src["image"] if rel == IMAGE else src["files"][rel.split("/")[1]])
    return len(todo)


# ---------------------------------------------------------------- tu imagen como carátula
def _resize(src, dst, px):
    if IS_MAC:
        cmd = ["sips", "-s", "format", "jpeg", "-z", str(px), str(px), str(src), "--out", str(dst)]
    else:
        q = lambda p: str(p).replace("'", "''")  # noqa: E731
        cmd = ["powershell", "-NoProfile", "-Command",
               "Add-Type -AssemblyName System.Drawing; "
               f"$i=[Drawing.Image]::FromFile('{q(src)}'); $b=New-Object Drawing.Bitmap {px},{px}; "
               "$g=[Drawing.Graphics]::FromImage($b); $g.InterpolationMode='HighQualityBicubic'; "
               f"$g.DrawImage($i,0,0,{px},{px}); $b.Save('{q(dst)}',[Drawing.Imaging.ImageFormat]::Jpeg); "
               "$g.Dispose(); $b.Dispose(); $i.Dispose()"]
    subprocess.run(cmd, check=True, capture_output=True, timeout=60,
                   **({"creationflags": 0x08000000} if IS_WIN else {}))


def logo(src, mode, make=_resize):
    """Tu imagen en los dos tamaños que leen los equipos (80 y 240 px). -> {mode, key, small, mid} o None"""
    if mode not in MODES[1:] or not src["image"]:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="brainorder-img-") as t:
            a = Path(t) / "a.jpg"
            a.write_bytes(src["image"])
            out = []
            for px in (80, 240):
                b = Path(t) / f"{px}.jpg"
                make(a, b, px)
                out.append(b.read_bytes())
    except (OSError, subprocess.SubprocessError) as e:
        log(f"USB: no pude preparar tu imagen: {e!r}")
        return None
    return {"mode": mode, "key": logo_key(src), "small": out[0], "mid": out[1]}


def logo_key(src):
    return "brainorder:" + hashlib.md5(src["image"]).hexdigest()


def preview(src):
    return "data:image/jpeg;base64," + base64.b64encode(src["image"]).decode() if src["image"] else None
