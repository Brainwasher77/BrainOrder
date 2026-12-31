"""2.66.0: reescribir una playlist de Spotify nunca la deja recortada.
Caso real (30 dic 2026): al Organizar, «Pop» (934) quedó en 400 y «Reguetonces» (1168) en 500: el reemplazo pone 100 y
agrega el resto por tandas, y una canción que no era de Spotify hacía fallar una tanda. Además, las colaborativas de
otra persona no se reordenan (Spotify responde 502)."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import spotify_api as S  # noqa: E402

S.TOKEN_FILE = Path(tempfile.mkdtemp()) / "token.json"
S.log = lambda m: None
ID = lambda n: f"{n:022d}"  # noqa: E731
U = lambda n: "spotify:track:" + ID(n)  # noqa: E731


class Fake(S.Spotify):
    def __init__(self, uris, owner="yo"):
        self.uris, self.calls, self.fail, self.owner = list(uris), [], {}, owner

    def me(self):
        return {"id": "yo"}

    def get(self, path, params=None, _retry=3):
        if "fields" in (params or {}):
            return {"snapshot_id": f"s{len(self.calls)}", "owner": {"id": self.owner}}
        o = (params or {}).get("offset", 0)
        return {"items": [{"item": {"uri": u, "id": u[-22:], "name": "x", "artists": []}} for u in self.uris[o:]], "next": None}

    def send(self, method, path, body=None, _retry=3, _fail=0):
        self.calls.append(method)
        if len(self.calls) in self.fail:
            raise self.fail[len(self.calls)]
        self.uris = list(body["uris"]) if method == "PUT" else self.uris + body["uris"]
        return {"snapshot_id": f"s{len(self.calls)}"}


full = [U(n) for n in range(350)]
back = full[::-1]
# 1) una canción que no es de Spotify en cualquier parte: no se toca NADA
sp = Fake(full)
try:
    sp.replace_items("p", back[:250] + ["spotify:track:fc:abc"] + back[250:])
    raise SystemExit("debía negarse")
except S.SpotifyError:
    assert sp.uris == full and not sp.calls
# 2) normal: completa y sin nada anotado
sp.replace_items("p", back)
assert sp.uris == back and S._rewrites() == {}
# 3) se corta a la mitad (Spotify falla, pausa o se cierra la app): al leerla después se completa sola
for err in (S.SpotifyDown("502"), S.SpotifyPaused("pausa"), S.SpotifyError("400")):
    sp = Fake(full)
    sp.fail = {3: err}
    try:
        sp.replace_items("p", back)
        raise SystemExit("debía fallar")
    except S.SpotifyError:
        assert len(sp.uris) == 200 and "p" in S._rewrites()
    assert [t["id"] for t in sp.playlist_tracks("p")] == [u[-22:] for u in back] and sp.uris == back
    assert S._rewrites() == {}
# 4) si mientras tanto la cambiaste en Spotify, no se toca
sp = Fake(full)
sp.fail = {3: S.SpotifyDown("502")}
try:
    sp.replace_items("p", back)
except S.SpotifyError:
    pass
sp.uris = [U(999)] + sp.uris
antes = list(sp.uris)
assert sp.finish_rewrite("p") == 0 and sp.uris == antes and S._rewrites() == {}
# 5) Spotify rechaza el reemplazo: la playlist sigue como estaba y no queda nada anotado
sp = Fake(full)
sp.fail = {1: S.SpotifyError("403")}
try:
    sp.replace_items("p", back)
except S.SpotifyError:
    pass
assert sp.uris == full and S._rewrites() == {}

# --- _sp_reorder
import app  # noqa: E402

A = [v for v in vars(app).values() if isinstance(v, type) and hasattr(v, "_sp_reorder")][0]
o = A.__new__(A)
CACHE = {}
o._load_sp = lambda: CACHE
o._update_sp = lambda f: f(CACHE)
o._with_pending = lambda pid, t: t


def cache(ids):
    CACHE["playlists"] = [{"id": "p", "tracks": [{"id": i} for i in ids], "snapshot": "s0", "analyzed_snapshot": "s0"}]


ids = [u[-22:] for u in full]
job = {"pid": "p", "ids": ids[::-1]}
sp = Fake(full, owner="una amiga")
cache(ids)
assert o._sp_reorder(job, sp)["skipped"] == "es de otra persona" and not sp.calls and CACHE["playlists"][0]["shared"]
sp = Fake(full)
cache(ids[:200] + ["fc:rara"] + ids[200:])
assert "skipped" in o._sp_reorder(job, sp) and not sp.calls and sp.uris == full
# agregaste canciones en Spotify después del último análisis: no se pierden al reordenar
sp = Fake(full + [U(500)])
cache(ids)
CACHE["playlists"][0]["snapshot"] = CACHE["playlists"][0]["analyzed_snapshot"] = "viejo"
assert o._sp_reorder(job, sp)["reordered"] == 351 and sorted(sp.uris) == sorted(full + [U(500)]) and sp.uris[0] == U(349)
print("ok")
