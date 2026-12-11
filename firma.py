"""Firma de las versiones de BrainOrder (Ed25519, RFC 8032), en Python puro: no necesita nada instalado.

Cada versión publicada trae `firma.json`: la lista de todos sus archivos con su huella (SHA-256) y la firma de esa
lista hecha con la llave secreta de @BRAINWASHERDJ. El actualizador solo instala un paquete si la firma es buena
con una de las llaves públicas de abajo y cada archivo coincide con su huella. Así, aunque alguien lograra subir
algo a GitHub, sin la llave secreta tu BrainOrder no lo instala.

La llave secreta NUNCA va en el repositorio (ver empaquetar/firmar.py).
"""
import hashlib
import json
import os
from pathlib import Path

# Llaves públicas de BrainOrder (principal y respaldo). Cualquiera de las dos sirve para firmar.
PUBLIC_KEYS = {
    "principal": "7a8d13fa2b41921e0235bd83cb9a6da6d3a374fe2318e18e6bc030afaa4e8742",
    "respaldo": "d97a315e9de85d196d05daa85d8c4b11d84684f189f4c47f666d2aefd6e9231d",
}
SIG_FILE = "firma.json"

# ---------------------------------------------------------------- Ed25519 (RFC 8032, sección 5.1)
_p = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_I = pow(2, (_p - 1) // 4, _p)


def _inv(x):
    return pow(x, _p - 2, _p)


def _recover_x(y, sign):
    if y >= _p:
        return None
    x2 = (y * y - 1) * _inv(_d * y * y + 1)
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_p + 3) // 8, _p)
    if (x * x - x2) % _p != 0:
        x = x * _I % _p
    if (x * x - x2) % _p != 0:
        return None
    if (x & 1) != sign:
        x = _p - x
    return x


_gy = 4 * _inv(5) % _p
_gx = _recover_x(_gy, 0)
_G = (_gx, _gy, 1, _gx * _gy % _p)


def _add(P, Q):
    A = (P[1] - P[0]) * (Q[1] - Q[0]) % _p
    B = (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C = 2 * P[3] * Q[3] * _d % _p
    D = 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)


def _mul(s, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P)
        s >>= 1
    return Q


def _equal(P, Q):
    return (P[0] * Q[2] - Q[0] * P[2]) % _p == 0 and (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _compress(P):
    zi = _inv(P[2])
    x, y = P[0] * zi % _p, P[1] * zi % _p
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(s):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % _p)


def _h(m):
    return int.from_bytes(hashlib.sha512(m).digest(), "little")


def _expand(secret):
    if len(secret) != 32:
        raise ValueError("la llave secreta debe tener 32 bytes")
    h = hashlib.sha512(secret).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key(secret: bytes) -> bytes:
    a, _ = _expand(secret)
    return _compress(_mul(a, _G))


def sign(secret: bytes, msg: bytes) -> bytes:
    a, prefix = _expand(secret)
    A = _compress(_mul(a, _G))
    r = _h(prefix + msg) % _L
    R = _compress(_mul(r, _G))
    k = _h(R + A + msg) % _L
    s = (r + k * a) % _L
    return R + int.to_bytes(s, 32, "little")


def verify(public: bytes, msg: bytes, signature: bytes) -> bool:
    if len(public) != 32 or len(signature) != 64:
        return False
    A = _decompress(public)
    if not A:
        return False
    Rs = signature[:32]
    R = _decompress(Rs)
    if not R:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = _h(Rs + public + msg) % _L
    return _equal(_mul(s, _G), _add(R, _mul(k, A)))


# ---------------------------------------------------------------- el paquete
def _digest(path):
    """Huella de un archivo. Los saltos de línea se unifican (GitHub entrega los .bat con CRLF)."""
    data = Path(path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def manifest(root, names=None):
    """{ruta relativa con '/': huella} de todos los archivos del paquete (menos firma.json)."""
    root = Path(root)
    if names is None:
        names = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__")]
            for f in filenames:
                rel = Path(dirpath, f).relative_to(root).as_posix()
                if not f.endswith(".pyc"):
                    names.append(rel)
    return {n: _digest(root / n) for n in sorted(names) if n != SIG_FILE}


def payload(info, files):
    """Lo que se firma: versión, build y la lista de archivos, en un texto que no cambia de una compu a otra."""
    body = {"version": str(info.get("version")), "build": int(info.get("build")), "files": files}
    return json.dumps(body, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def check(root, info=None, names=None):
    """Revisa el paquete descomprimido en root (names: solo esos archivos; por defecto, todos los que hay). Devuelve {"version","build","key"} o lanza ValueError."""
    root = Path(root)
    try:
        sig = json.loads((root / SIG_FILE).read_text("utf-8"))
    except FileNotFoundError:
        raise ValueError("el paquete no viene firmado")
    except Exception:
        raise ValueError("la firma del paquete está dañada")
    files = sig.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("la firma no trae la lista de archivos")
    try:
        signature = bytes.fromhex(sig.get("signature") or "")
    except ValueError:
        raise ValueError("la firma del paquete está dañada")
    msg = payload(sig, files)
    who = next((k for k, pub in PUBLIC_KEYS.items() if verify(bytes.fromhex(pub), msg, signature)), None)
    if who is None:
        raise ValueError("la firma no es de @BRAINWASHERDJ")
    have = manifest(root, names)
    extra = sorted(set(have) - set(files))
    missing = sorted(set(files) - set(have))
    changed = sorted(n for n in set(have) & set(files) if have[n] != files[n])
    if extra or missing or changed:
        bad = (extra + missing + changed)[:3]
        raise ValueError(f"el paquete no coincide con lo firmado ({', '.join(bad)})")
    if info is not None and int(info.get("build", -1)) != int(sig["build"]):
        raise ValueError("la versión del paquete no coincide con la firmada")
    return {"version": sig["version"], "build": int(sig["build"]), "key": who}
