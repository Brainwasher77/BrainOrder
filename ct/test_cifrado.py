"""Cifrado para el celular: vectores del RFC 8439, ida y vuelta, y que cualquier cambio se detecte."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cifrado as C  # noqa: E402

# RFC 8439, 2.8.2
key = bytes(range(0x80, 0xA0))
nonce = bytes.fromhex("070000004041424344454647")
aad = bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
msg = (b"Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, "
       b"sunscreen would be it.")
box = C.encrypt(key, nonce, msg, aad)
assert box[:16].hex() == "d31a8d34648e60db7b86afbc53ef7ec2", box[:16].hex()
assert box[-16:].hex() == "1ae10b594f09e26a7e902ecbd0600691", box[-16:].hex()
assert C.decrypt(key, nonce, box, aad) == msg
# RFC 8439, 2.5.2 (Poly1305)
assert C._poly1305(bytes.fromhex("85d6be7857556d337f4452fe42d506a80103808afb0db2fd4abff6af4149f51b"),
                   b"Cryptographic Forum Research Group").hex() == "a8061dc1305136c6c22b8baf0c0127a9"
# todos los tamaños alrededor de un bloque
d = C.derive(C.new_key())
for n in (0, 1, 15, 16, 17, 63, 64, 65, 127, 128, 129, 5000):
    raw = os.urandom(n)
    assert C.unseal(d["enc"], C.seal(d["enc"], raw, "x"), "x") == raw
    assert C.unseal(d["enc"], C.seal(d["enc"], raw, "x", True), "x", True) == raw
# contra una librería conocida, si está
try:
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
except ImportError:
    print("(sin la librería cryptography: se omite la comparación)")
else:
    for n in (0, 1, 64, 100, 70000):
        k, no, raw, a = os.urandom(32), os.urandom(12), os.urandom(n), os.urandom(n % 40)
        assert ChaCha20Poly1305(k).encrypt(no, raw, a) == C.encrypt(k, no, raw, a)
# lo que se cambie, con otra llave o con otro nombre, no abre
t = C.seal(d["enc"], b"hola", "cat")
for enc, text, name in ((C.new_key(), t, "cat"), (d["enc"], t, "otro"), (d["enc"], t[:-3] + ("AAA" if t[-3:] != "AAA" else "BBB"), "cat"),
                        (d["enc"], "AAAA", "cat")):
    try:
        C.unseal(enc, text, name)
        raise SystemExit("abrió algo que no debía")
    except ValueError:
        pass
assert len({d["box"], d["token"][:32], d["enc"].hex()[:32]}) == 3
t0 = time.time()
C.seal(d["enc"], os.urandom(1_500_000), "x")
print(f"cifrado: 1,5 MB en {time.time() - t0:.2f} s")
