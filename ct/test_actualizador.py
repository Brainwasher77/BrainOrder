"""El actualizador solo instala un paquete que sea BrainOrder, de la versión anunciada, completo y con
código que compile; no acepta rutas raras, enlaces ni descargas de otros sitios."""
import io
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

TMP = Path(tempfile.mkdtemp())
config.SUPPORT_DIR = TMP
config.LOG_FILE = TMP / "brainorder.log"
import actualizador as U  # noqa: E402

U.SUPPORT_DIR = TMP
U.UPDATE = TMP / "update"
U.installed_layout = lambda: True
U.local_version = lambda: {"version": "1.0.0", "build": 10}


import hashlib  # noqa: E402
import firma  # noqa: E402

KEY = b"\x07" * 32
OTHER = b"\x09" * 32
firma.PUBLIC_KEYS = {"prueba": firma.public_key(KEY).hex()}


def signed(base, key=KEY, build=None, tamper=None, unsigned_extra=None):
    """firma.json para estos archivos (como lo hace empaquetar/firmar.py)."""
    files = {k: hashlib.sha256(v.encode().replace(b"\r\n", b"\n")).hexdigest()
             for k, v in base.items() if v is not None}
    try:
        info = json.loads(base.get("version.json") or "{}")
    except ValueError:
        info = {}
    info = {"version": info.get("version", "1.1.0"), "build": build if build is not None else info.get("build", 11)}
    sig = firma.sign(key, firma.payload(info, files)).hex()
    return json.dumps({**info, "files": files, "signature": sig})


def pkg(build=11, files=None, extra=None, sign=True, key=KEY, after=None):
    base = {"app.py": "x = 1\n", "arranque.py": "y = 2\n", "ui.html": "<html></html>", "config.py": "z = 3\n",
            "version.json": json.dumps({"version": "1.1.0", "build": build, "notes": "n"})}
    base.update(files or {})
    if sign:
        base["firma.json"] = signed({k: v for k, v in base.items() if k != "firma.json"}, key)
    base.update(after or {})  # cambios DESPUÉS de firmar (lo que haría alguien sin la llave)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in base.items():
            if v is not None:
                z.writestr("BrainOrder-main/" + k, v)
        for info, data in extra or []:
            z.writestr(info, data)
    return b.getvalue()


def run(zip_bytes, remote_build=11):
    U._remote_version = lambda timeout=8: {"version": "1.1.0", "build": remote_build, "notes": "aviso"}
    U._get = lambda url, timeout=15, limit=0: zip_bytes
    return U.check_and_download()


# 1. paquete bueno -> listo, con la info del paquete
r = run(pkg())
assert r["status"] == "ready" and r["new"]["build"] == 11, r
assert (U.UPDATE / "app" / "app.py").is_file() and json.loads((U.UPDATE / "ready.json").read_text())["build"] == 11
# ya descargada: no se vuelve a bajar
U._get = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no debía descargar"))
U._remote_version = lambda timeout=8: {"version": "1.1.0", "build": 11}
assert U.check_and_download()["status"] == "ready"

# GitHub entrega los .bat con CRLF aunque se firmaron con LF: se acepta
shutil_ = __import__("shutil")
shutil_.rmtree(U.UPDATE, ignore_errors=True)
r = run(pkg(build=12, files={"Instalar.bat": "a\nb\n"}, after={"Instalar.bat": "a\r\nb\r\n"}), remote_build=12)
assert r["status"] == "ready", r
shutil_.rmtree(U.UPDATE, ignore_errors=True)

bad = {
    "paquete viejo (GitHub a medio publicar)": pkg(build=10),
    "código que no compila": pkg(files={"app.py": "def roto(:\n"}),
    "le falta la ventana": pkg(files={"ui.html": None}),
    "version.json ilegible": pkg(files={"version.json": "{"}),
    "ruta que se sale": pkg(extra=[("../fuera.py", "x")]),
    "ruta absoluta": pkg(extra=[("/tmp/fuera.py", "x")]),
    "no es un zip": b"<html>error</html>",
    # 2.60.0: firma
    "sin firmar": pkg(sign=False),
    "firmado con otra llave": pkg(key=OTHER),
    "archivo cambiado después de firmar": pkg(after={"app.py": "import os; os.system('malo')\n"}),
    "archivo agregado sin firmar": pkg(after={"extra.py": "x = 9\n"}),
    "version.json cambiado después de firmar": pkg(after={"version.json": json.dumps({"version": "9", "build": 99})}),
}
ln = zipfile.ZipInfo("BrainOrder-main/enlace")
ln.external_attr = 0o120777 << 16
bad["trae un enlace"] = pkg(extra=[(ln, "/etc/passwd")])
for why, z in bad.items():
    import shutil
    shutil.rmtree(U.UPDATE, ignore_errors=True)
    r = run(z)
    assert r["status"] == "error", (why, r)
    assert not U.UPDATE.exists(), f"{why}: quedó algo descargado"
    assert not (TMP.parent / "fuera.py").exists()

# 2. solo GitHub por HTTPS
for url in ("http://raw.githubusercontent.com/x", "https://evil.example/x", "file:///etc/passwd",
            "https://raw.githubusercontent.com.evil.example/x"):
    try:
        U._check_url(url)
        raise SystemExit(f"aceptó {url}")
    except RuntimeError:
        pass
U._check_url("https://codeload.github.com/Brainwasher77/BrainOrder/zip/refs/heads/main")
print("OK")
