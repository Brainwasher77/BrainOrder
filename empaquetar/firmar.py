"""Firma una versión de BrainOrder antes de publicarla (lo usa solo quien publica).

    python3 empaquetar/firmar.py RUTA/brainorder-firma-principal.key     -> escribe firma.json
    python3 empaquetar/firmar.py --revisar                                -> revisa firma.json contra los archivos

Pasos al publicar: cambiar version.json -> `git add -A` -> firmar -> `git add firma.json` -> commit -> push.
Firma la lista de archivos que git va a publicar (los del índice), con su contenido tal como está en la carpeta:
si cambias algo después de firmar, hay que volver a firmar (--revisar lo detecta).

La llave secreta vive en el Mac de @BRAINWASHERDJ (~/Music/BrainOrder firma). NUNCA se sube al repositorio.
Sin una versión firmada, las copias instaladas de BrainOrder no se actualizan (por seguridad).
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import firma  # noqa: E402


def _git_files():
    out = subprocess.run(["git", "ls-files", "-z", "--cached"], cwd=ROOT, capture_output=True, check=True).stdout
    names = [n for n in out.decode("utf-8").split("\0") if n]
    missing = [n for n in names if not (ROOT / n).is_file()]
    if missing:
        raise SystemExit(f"Hay archivos borrados sin `git add -A`: {missing[:5]}")
    keys = [n for n in names if n.endswith(".key")]
    if keys:
        raise SystemExit(f"¡Hay una llave dentro del repositorio! Sácala antes de publicar: {keys}")
    return names


def main():
    info = json.loads((ROOT / "version.json").read_text("utf-8"))
    if len(sys.argv) > 1 and sys.argv[1] == "--revisar":
        r = firma.check(ROOT, info, _git_files())
        print(f"Firma buena: versión {r['version']} (build {r['build']}), llave {r['key']}")
        return
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    key = json.loads(Path(sys.argv[1]).expanduser().read_text("utf-8"))
    secret = bytes.fromhex(key["secreta"])
    pub = firma.public_key(secret).hex()
    if pub not in firma.PUBLIC_KEYS.values():
        raise SystemExit("Esa llave no es una de las llaves de BrainOrder (firma.PUBLIC_KEYS).")
    files = firma.manifest(ROOT, _git_files())
    sig = firma.sign(secret, firma.payload(info, files))
    body = {"version": info["version"], "build": int(info["build"]), "key": key.get("llave", ""),
            "files": files, "signature": sig.hex()}
    (ROOT / firma.SIG_FILE).write_text(json.dumps(body, indent=1, sort_keys=True, ensure_ascii=False) + "\n", "utf-8")
    r = firma.check(ROOT, info, _git_files())
    print(f"firma.json listo: {len(files)} archivos, versión {r['version']} (build {r['build']}), llave {r['key']}")


if __name__ == "__main__":
    main()
