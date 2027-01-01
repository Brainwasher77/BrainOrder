"""Cifrado de lo que BrainOrder comparte con tu celular: ChaCha20-Poly1305 (RFC 8439) en Python puro.

La nube solo guarda lo que sale de aquí: sin la llave (que viaja en el código QR, nunca por internet) no se puede
leer ni cambiar. Las cuentas van sobre números enormes (todos los bloques a la vez), así que cifrar 1 MB toma
centésimas de segundo sin instalar nada. Comprobado con los vectores del RFC y contra la librería `cryptography`.
"""
import base64
import hashlib
import hmac
import os
import struct
import zlib

_P = (1 << 130) - 5
_CONST = struct.unpack("<4I", b"expand 32-byte k")


def _stream(key, nonce, counter, size):
    """size bytes de la secuencia ChaCha20. Cada palabra de 32 bits va en un carril de 64, un carril por bloque."""
    n = (size + 63) // 64
    if not n:
        return b""
    ones = int.from_bytes(b"\x01\0\0\0\0\0\0\0" * n, "little")
    mask = ones * 0xFFFFFFFF
    first = [w * ones for w in (*_CONST, *struct.unpack("<8I", key))]
    first.append(int.from_bytes(struct.pack(f"<{n}Q", *range(counter, counter + n)), "little"))
    first += [w * ones for w in struct.unpack("<3I", nonce)]
    s = list(first)

    def quarter(a, b, c, d):
        s[a] = (s[a] + s[b]) & mask
        x = s[d] ^ s[a]
        s[d] = (x << 16 | x >> 16) & mask
        s[c] = (s[c] + s[d]) & mask
        x = s[b] ^ s[c]
        s[b] = (x << 12 | x >> 20) & mask
        s[a] = (s[a] + s[b]) & mask
        x = s[d] ^ s[a]
        s[d] = (x << 8 | x >> 24) & mask
        s[c] = (s[c] + s[d]) & mask
        x = s[b] ^ s[c]
        s[b] = (x << 7 | x >> 25) & mask
    for _ in range(10):
        quarter(0, 4, 8, 12)
        quarter(1, 5, 9, 13)
        quarter(2, 6, 10, 14)
        quarter(3, 7, 11, 15)
        quarter(0, 5, 10, 15)
        quarter(1, 6, 11, 12)
        quarter(2, 7, 8, 13)
        quarter(3, 4, 9, 14)
    out = bytearray(64 * n)
    for w in range(16):
        b = ((s[w] + first[w]) & mask).to_bytes(8 * n, "little")
        for i in range(4):
            out[4 * w + i::64] = b[i::8]
    return bytes(out[:size])


def _xor(a, b):
    return (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")).to_bytes(len(a), "little")


def _poly1305(key, msg):
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    acc = 0
    for i in range(0, len(msg), 16):
        acc = (acc + int.from_bytes(msg[i:i + 16] + b"\x01", "little")) * r % _P
    return ((acc + int.from_bytes(key[16:], "little")) & ((1 << 128) - 1)).to_bytes(16, "little")


def _tag(key, nonce, aad, ct):
    pad = lambda x: b"\0" * (-len(x) % 16)
    return _poly1305(_stream(key, nonce, 0, 32), aad + pad(aad) + ct + pad(ct) + struct.pack("<QQ", len(aad), len(ct)))


def encrypt(key, nonce, data, aad=b""):
    ct = _xor(data, _stream(key, nonce, 1, len(data)))
    return ct + _tag(key, nonce, aad, ct)


def decrypt(key, nonce, box, aad=b""):
    ct, tag = box[:-16], box[-16:]
    if len(box) < 16 or not hmac.compare_digest(tag, _tag(key, nonce, aad, ct)):
        raise ValueError("no se pudo descifrar (otra llave o datos cambiados)")
    return _xor(ct, _stream(key, nonce, 1, len(ct)))


# ---------------------------------------------------------------- lo que usa el celular
def b64(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def new_key():
    return os.urandom(32)


def derive(key):
    """De la llave del QR salen tres cosas distintas: el nombre del buzón, su contraseña y la llave de cifrado.
    La nube solo ve las dos primeras, y de ninguna se puede volver a la llave."""
    h = lambda what: hmac.new(key, b"brainorder-movil-1:" + what, hashlib.sha256).digest()
    return {"box": h(b"buzon").hex()[:32], "token": h(b"entrada").hex(), "enc": h(b"cifrado")}


def seal(enc, data, name, compress=False):
    """Texto listo para la nube. name queda atado al contenido: un paquete no se puede hacer pasar por otro."""
    nonce = os.urandom(12)
    return b64(nonce + encrypt(enc, nonce, zlib.compress(data, 6) if compress else data, name.encode("utf-8")))


def unseal(enc, text, name, compress=False):
    raw = unb64(text)
    data = decrypt(enc, raw[:12], raw[12:], name.encode("utf-8"))
    return zlib.decompress(data) if compress else data
