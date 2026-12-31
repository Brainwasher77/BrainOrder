"""Cliente mínimo de la Web API de Spotify (PKCE, solo librería estándar).

Compatible con las reglas de Development Mode de 2026:
  - /playlists/{id}/items  (antes /tracks), campo item (antes track)
  - solo se leen playlists propias o colaborativas
"""
import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from config import TOKEN_FILE, log

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
# Lectura + modificar tus playlists (para pasar a Spotify los cambios que hagas en Rekordbox)
SCOPES = ("playlist-read-private playlist-read-collaborative user-library-read "
          "playlist-modify-public playlist-modify-private user-library-modify")
WRITE_SCOPES = {"playlist-modify-public", "playlist-modify-private"}


class SpotifyError(Exception):
    pass


class SpotifyGone(SpotifyError):
    """404 en una playlist: ya no existe en Spotify (la borraste allá o dejaste de seguirla)."""


def _gone_id(url):
    import re as _re
    m = _re.search(r"/playlists/([A-Za-z0-9]{22})", url or "")
    return m.group(1) if m else None


class SpotifyNetError(SpotifyError):
    """Se cortó la conexión con Spotify (no es culpa del pendiente: se reintenta sin contar como intento)."""


class SpotifyDown(SpotifyNetError):
    """Spotify respondió 500/502/503/504 (falla de ellos, no de BrainOrder ni de la playlist): se reintenta
    después sin contar como intento."""


class SpotifyPaused(SpotifyError):
    """Spotify castigó a la app por exceso de consultas: no se le pregunta nada hasta que pase."""


# ---------- pausa por exceso de consultas (se recuerda aunque cierres la app) ----------
PAUSE_FILE = TOKEN_FILE.with_name("spotify_pausa.json")
_PACE = {"t": 0.0, "lock": threading.Lock()}
MIN_GAP = 0.12  # como mucho ~8 consultas por segundo entre todas las tareas


def paused_until():
    """Hora (epoch) hasta la que Spotify pidió no consultar, o None."""
    try:
        until = float(json.loads(PAUSE_FILE.read_text("utf-8")).get("until", 0))
    except Exception:
        return None
    return until if until > time.time() else None


def _hora(epoch):
    return time.strftime("%H:%M", time.localtime(epoch)) + \
        (" de mañana" if time.localtime(epoch).tm_yday != time.localtime().tm_yday else "")


def _pause_error(until):
    mins = max(1, round((until - time.time()) / 60))
    when = f"{mins} min" if mins < 90 else f"{mins // 60} h {mins % 60:02d} min"
    why = ("Tu app de Spotify agotó su cuota (en modo desarrollo Spotify limita cuántas consultas hace al día cada cuenta de desarrollador)"
           if pause_reason() == "quota" else "Spotify puso a tu app en pausa por exceso de consultas")
    return SpotifyPaused(f"{why} hasta las {_hora(until)} (faltan {when}). "
                         "Mientras tanto BrainOrder usa lo último que leyó de Spotify; Deezer, archivos y todo lo demás siguen funcionando.")


def _check_pause():
    until = paused_until()
    if until:
        raise _pause_error(until)


def _pace():
    """Separa las consultas (entre todas las tareas a la vez) para no volver a exceder el límite."""
    with _PACE["lock"]:
        wait = MIN_GAP - (time.time() - _PACE["t"])
        if wait > 0:
            time.sleep(wait)
        _PACE["t"] = time.time()


def _only_spotify(url):
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or (u.hostname or "").lower() != "api.spotify.com":
        raise SpotifyError(f"Dirección inesperada para Spotify: {url[:80]}")


_5XX = (500, 502, 503, 504)
_DOWN = {"until": 0.0}
DOWN_WAIT = 180      # tras una falla de Spotify, la cola automática espera 3 min antes de volver a probar
WRITE_WAITS = (3, 8, 20)  # escribir: reintentos ante 5xx (solo PUT/DELETE, que no duplican nada)


def down_until():
    """Hora (epoch) hasta la que conviene no reintentar porque Spotify está fallando, o None."""
    return _DOWN["until"] if _DOWN["until"] > time.time() else None


def _down(e, what):
    _DOWN["until"] = time.time() + DOWN_WAIT
    log(f"Spotify falló por su lado ({e.code}) en {what}: {_body(e)[:150]}")
    return SpotifyDown(f"Spotify está fallando por su lado ahora mismo (error {e.code}; ya se reintentó). "
                       "No es BrainOrder ni tu playlist: vuelve a intentarlo en unos minutos.")


_TOKEN_LOCK = threading.Lock()  # varias tareas a la vez: un solo refresco del token
_NET_ERRORS = (urllib.error.URLError, TimeoutError, ConnectionError, OSError)


def _urlopen(req, timeout=30, tries=3):
    """urlopen con reintentos ante cortes de red y errores 5xx de Spotify."""
    delay = 1.0
    for attempt in range(tries):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code in (500, 502, 503, 504) and attempt < tries - 1:
                time.sleep(delay)
                delay *= 2
                continue
            raise
        except _NET_ERRORS as e:
            if attempt < tries - 1:
                time.sleep(delay)
                delay *= 2
                continue
            raise SpotifyNetError(f"No pude conectar con Spotify. Revisa tu conexión a internet. ({e})")


def _body(e):
    """Cuerpo de la respuesta de error (se lee una sola vez y se guarda)."""
    if not hasattr(e, "_bo_body"):
        try:
            e._bo_body = e.read().decode(errors="ignore")
        except Exception:
            e._bo_body = ""
    return e._bo_body


def pause_reason():
    try:
        return json.loads(PAUSE_FILE.read_text("utf-8")).get("reason") or ""
    except Exception:
        return ""


def _retry_after(e):
    try:
        secs = int(e.headers.get("Retry-After", "2"))
    except (TypeError, ValueError):
        secs = 2
    # desde julio de 2026 Spotify distingue la CUOTA de las apps en modo desarrollo (por cuenta de
    # desarrollador, se recupera con el tiempo) del límite normal de velocidad
    quota = "QUOTA_EXCEEDED" in _body(e)
    if quota:
        secs = max(secs, 600)
    if secs > 30:
        until = time.time() + secs
        try:
            PAUSE_FILE.parent.mkdir(parents=True, exist_ok=True)
            PAUSE_FILE.write_text(json.dumps({"until": until, "reason": "quota" if quota else "rate"}), "utf-8")
        except OSError:
            pass
        log(f"Spotify: {'cuota de la app agotada' if quota else 'pausa por exceso de consultas'} ({secs} s, hasta {_hora(until)})")
        raise _pause_error(until)
    time.sleep(secs + 1)


def _pause_short(e, secs=120):
    """Spotify siguió diciendo «espera» tras varios reintentos: pausa corta en vez de dar error."""
    try:
        secs = max(secs, int(e.headers.get("Retry-After", "0")))
    except (TypeError, ValueError):
        pass
    quota = "QUOTA_EXCEEDED" in _body(e)
    until = time.time() + max(secs, 600 if quota else secs)
    try:
        PAUSE_FILE.parent.mkdir(parents=True, exist_ok=True)
        PAUSE_FILE.write_text(json.dumps({"until": until, "reason": "quota" if quota else "rate"}), "utf-8")
    except OSError:
        pass
    log(f"Spotify: sigue pidiendo esperar tras varios reintentos; pausa hasta {_hora(until)}")
    raise _pause_error(until)


def _forbidden(detail):
    """Explica un 403 de Spotify en palabras."""
    d = (detail or "").lower()
    if "premium" in d:
        return ("Spotify exige que la cuenta dueña de tu app de desarrollador tenga Premium activo "
                "(norma de febrero de 2026). Si Premium se venció, la app deja de funcionar hasta renovarlo.")
    if "not registered" in d or "user may not be registered" in d or "developer dashboard" in d:
        return ("Tu cuenta de Spotify no está en la lista de usuarios de tu app. En developer.spotify.com/dashboard → "
                "tu app → User Management, agrega el correo de tu cuenta de Spotify.")
    return None


_TRACK_URI = re.compile(r"spotify:track:[A-Za-z0-9]{22}")
_RW_LOCK = threading.Lock()


def _rewrites(change=None):
    """Playlists que se están reescribiendo: {pid: {"uris": lista completa, "t"}} (en el disco: sobrevive a un cierre)."""
    f = TOKEN_FILE.parent / "spotify_reescrituras.json"
    with _RW_LOCK:
        try:
            d = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            d = {}
        if change:
            before = json.dumps(d)
            change(d)
            if json.dumps(d) != before:
                f.parent.mkdir(parents=True, exist_ok=True)
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(d), "utf-8")
                os.replace(tmp, f)
        return d


_POS_DEAD = {"v": False}  # Spotify no aceptó quitar por posición canciones normales (no se vuelve a probar)


class Spotify:
    def __init__(self, client_id: str, redirect_uri: str):
        self.client_id = client_id.strip()
        self.redirect_uri = redirect_uri
        self.token = self._load_token()
        self.foreign = []

    # ---------- tokens ----------
    def _load_token(self):
        try:
            return json.loads(TOKEN_FILE.read_text("utf-8"))
        except Exception:
            return None

    def _save_token(self, tok):
        tok["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 60
        if self.token and "refresh_token" not in tok:
            tok["refresh_token"] = self.token.get("refresh_token")
        if self.token and "scope" not in tok and self.token.get("scope"):
            tok["scope"] = self.token["scope"]
        self.token = tok
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        # atómico y privado: otra tarea que lo lea a la vez nunca ve un archivo a medias
        tmp = TOKEN_FILE.with_name(f".{TOKEN_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(tok))
        os.replace(tmp, TOKEN_FILE)

    def logout(self):
        self.token = None
        try:
            TOKEN_FILE.unlink()
        except FileNotFoundError:
            pass

    @property
    def connected(self):
        return bool(self.token and self.token.get("refresh_token"))

    def _post_token(self, data):
        body = urllib.parse.urlencode(data).encode()
        req = urllib.request.Request(TOKEN_URL, data=body, headers={
            "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with _urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="ignore")
            if "invalid_grant" in detail:
                raise SpotifyError("La sesión de Spotify venció o se revocó. Toca «Conectar Spotify» para volver a entrar.")
            raise SpotifyError(f"Spotify rechazó el token ({e.code}): {detail[:200]}")

    def _refresh(self, stale=None):
        """Renueva el token. Si otra tarea ya lo renovó mientras tanto, se usa ese (Spotify invalida
        el refresh_token viejo al renovar: dos renovaciones a la vez dejaban la sesión rota)."""
        with _TOKEN_LOCK:
            disk = self._load_token()
            if disk and disk.get("access_token") and disk.get("access_token") != (stale or (self.token or {}).get("access_token")) \
                    and time.time() < disk.get("expires_at", 0):
                self.token = disk
                return
            if disk and disk.get("refresh_token"):
                self.token = disk
            if not self.connected:
                raise SpotifyError("No has conectado tu cuenta de Spotify.")
            tok = self._post_token({
                "grant_type": "refresh_token",
                "refresh_token": self.token["refresh_token"],
                "client_id": self.client_id,
            })
            self._save_token(tok)

    def _access(self):
        if not self.connected:
            raise SpotifyError("No has conectado tu cuenta de Spotify.")
        if time.time() >= self.token.get("expires_at", 0):
            self._refresh()
        return self.token["access_token"]

    # ---------- login PKCE ----------
    def login(self, timeout=180):
        if not self.client_id:
            raise SpotifyError("Falta el Client ID de tu app de Spotify (pestaña Ajustes).")
        verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).rstrip(b"=").decode()
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        parsed = urllib.parse.urlparse(self.redirect_uri)
        result = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if urllib.parse.urlparse(self.path).path != parsed.path:
                    self.send_response(404); self.end_headers(); return
                if (q.get("state") or [None])[0] != state:
                    # no es la respuesta a ESTE inicio de sesión (otro programa, una pestaña vieja): se ignora
                    self.send_response(400); self.end_headers(); return
                result["code"] = (q.get("code") or [None])[0]
                result["state"] = state
                result["error"] = (q.get("error") or [None])[0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                msg = "Listo, ya puedes volver a BrainOrder." if result["code"] else "No se pudo conectar."
                self.wfile.write(f"<html><body style='font-family:-apple-system;background:#111;color:#eee;"
                                 f"display:grid;place-items:center;height:100vh'><h2>{msg}</h2></body></html>".encode())

            def log_message(self, *a):
                pass

        if (parsed.hostname or "").lower() not in ("127.0.0.1", "localhost", "::1"):
            raise SpotifyError("La dirección de retorno (Redirect URI) tiene que ser de este computador, por ejemplo "
                               "http://127.0.0.1:8888/callback. Corrígela en Configuración → Conexiones y en tu app de Spotify.")
        try:
            server = HTTPServer((parsed.hostname, parsed.port or 80), Handler)
        except OSError as e:
            raise SpotifyError(f"No pude abrir el puerto {parsed.port or 80} para recibir la respuesta de Spotify "
                               f"(¿otro programa lo está usando?). Cierra ese programa o vuelve a intentar. ({e})")
        server.timeout = 1
        url = AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": self.redirect_uri,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "scope": SCOPES,
            "state": state,
        })
        webbrowser.open(url)
        end = time.time() + timeout
        try:
            while time.time() < end and "code" not in result:
                server.handle_request()
        finally:
            server.server_close()
        if result.get("error") or not result.get("code"):
            raise SpotifyError(f"Login cancelado o expirado ({result.get('error') or 'sin respuesta'}).")
        if result.get("state") != state:
            raise SpotifyError("Respuesta de Spotify inválida (state).")
        tok = self._post_token({
            "grant_type": "authorization_code",
            "code": result["code"],
            "redirect_uri": self.redirect_uri,
            "client_id": self.client_id,
            "code_verifier": verifier,
        })
        self._save_token(tok)
        return self.me()

    # ---------- API ----------
    def get(self, path_or_url, params=None, _retry=3):
        url = path_or_url if path_or_url.startswith("http") else API + path_or_url
        _only_spotify(url)  # la sesión solo viaja a api.spotify.com (también en los «next» que manda Spotify)
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        _check_pause()  # en pausa no se consulta: cada consulta extra puede alargar el castigo
        access = self._access()
        _pace()
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {access}"})
        try:
            with _urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                if _retry:
                    _retry_after(e)
                    return self.get(path_or_url, params, _retry - 1)
                _pause_short(e)
            if e.code == 401 and _retry:
                self._refresh(stale=access)
                return self.get(path_or_url, params, _retry - 1)
            if e.code in _5XX:  # _urlopen ya reintentó
                raise _down(e, "GET " + url.split("?")[0])
            detail = _body(e)
            if e.code == 403 and _forbidden(detail):
                raise SpotifyError(_forbidden(detail))
            if e.code == 404 and _gone_id(url):
                err = SpotifyGone(f"Esa playlist ya no existe en Spotify (Error 404 en {url.split('?')[0]})")
                err.pid = _gone_id(url)
                raise err
            raise SpotifyError(f"Error {e.code} en {url.split('?')[0]}: {detail[:200]}")
        except _NET_ERRORS as e:  # se cortó leyendo la respuesta (timeout, conexión reiniciada)
            if _retry:
                time.sleep(2)
                return self.get(path_or_url, params, _retry - 1)
            raise SpotifyNetError(f"Se cortó la conexión con Spotify ({e.__class__.__name__}). Se reintenta después.")

    def paged(self, path, params, on_page=None):
        data = self.get(path, params)
        seen = 0
        while True:
            items = data.get("items", [])
            seen += len(items)
            if on_page:
                on_page(seen, data.get("total"))
            for it in items:
                yield it
            nxt = data.get("next")
            if not nxt:
                break
            data = self.get(nxt)

    def me(self):
        return self.get("/me")

    def diagnose(self, force=False):
        """Una sola consulta a Spotify para saber exactamente qué pasa. -> {state, msg, ...}"""
        if not self.client_id:
            return {"state": "no_client", "msg": "Falta el Client ID de tu app de Spotify (Configuración → Conexiones)."}
        if not self.connected:
            return {"state": "no_login", "msg": "No has conectado tu cuenta de Spotify: toca «Conectar Spotify»."}
        until = paused_until()
        if until and not force:
            return {"state": "paused", "reason": pause_reason(), "until": until, "msg": str(_pause_error(until))}
        if force:
            try:
                PAUSE_FILE.unlink()
            except OSError:
                pass
        try:
            access = self._access()
        except SpotifyError as e:
            return {"state": "token", "msg": str(e)}
        req = urllib.request.Request(API + "/me", headers={"Authorization": f"Bearer {access}"})
        try:
            with _urlopen(req, timeout=20) as r:
                me = json.loads(r.read())
            return {"state": "ok", "user": me.get("display_name") or me.get("id"),
                    "msg": f"Spotify responde bien: conectado como {me.get('display_name') or me.get('id')}."}
        except urllib.error.HTTPError as e:
            body = _body(e)
            if e.code == 429:
                try:
                    _retry_after(e)
                    return {"state": "rate", "msg": "Spotify pidió esperar unos segundos. Vuelve a probar."}
                except SpotifyPaused as p:
                    return {"state": "paused", "reason": pause_reason(), "until": paused_until(), "msg": str(p)}
            if e.code == 403:
                return {"state": "forbidden", "msg": _forbidden(body) or f"Spotify no deja usar tu app (403): {body[:200]}"}
            return {"state": "error", "msg": f"Spotify respondió {e.code}: {body[:200]}"}
        except SpotifyError as e:
            return {"state": "network", "msg": str(e)}

    # ---------- escribir (Rekordbox -> Spotify) ----------
    @property
    def can_write(self):
        """La sesión guardada tiene permiso para modificar playlists (si no, hay que reconectar)."""
        granted = set(((self.token or {}).get("scope") or "").split())
        return WRITE_SCOPES <= granted

    def send(self, method, path, body=None, _retry=3, _fail=0):
        url = path if path.startswith("http") else API + path
        _only_spotify(url)
        data = json.dumps(body).encode() if body is not None else None
        _check_pause()
        access = self._access()
        _pace()
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {access}", "Content-Type": "application/json"})
        try:
            # escribir no se reintenta por cortes de red (podría duplicar canciones); sí por 429/401
            with _urlopen(req, timeout=30, tries=1) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 429:
                if _retry:
                    _retry_after(e)
                    return self.send(method, path, body, _retry - 1, _fail)
                _pause_short(e)
            if e.code == 401 and _retry:
                self._refresh(stale=access)
                return self.send(method, path, body, _retry - 1, _fail)
            if e.code in _5XX:
                # PUT (reemplazar/renombrar) y DELETE dejan lo mismo aunque se repitan: se reintentan solos.
                # POST (agregar) NO: si Spotify alcanzó a agregarlas, repetirlo las duplicaría.
                if method in ("PUT", "DELETE") and _fail < len(WRITE_WAITS):
                    log(f"Spotify {e.code} en {method} {url.split('?')[0]}: reintento en {WRITE_WAITS[_fail]} s")
                    time.sleep(WRITE_WAITS[_fail])
                    return self.send(method, path, body, _retry, _fail + 1)
                raise _down(e, f"{method} {url.split('?')[0]}")
            detail = _body(e)[:200]
            if e.code == 403 and _forbidden(detail):
                raise SpotifyError(_forbidden(detail))
            if e.code == 403:
                raise SpotifyError("Spotify no dejó modificar (403). Reconecta Spotify para dar permiso de edición; "
                                   f"si sigue, tu app de desarrollador no tiene permiso de escritura. Detalle: {detail}")
            if e.code == 404 and _gone_id(url):
                err = SpotifyGone(f"Esa playlist ya no existe en Spotify (Error 404 en {method} {url.split('?')[0]})")
                err.pid = _gone_id(url)
                raise err
            raise SpotifyError(f"Error {e.code} en {method} {url.split('?')[0]}: {detail}")
        except _NET_ERRORS as e:
            raise SpotifyNetError(f"Se cortó la conexión con Spotify ({e.__class__.__name__}). Se reintenta después.")

    def create_playlist(self, name, public=False, description="Creada desde Rekordbox con BrainOrder by @BRAINWASHERDJ"):
        return self.send("POST", "/me/playlists", {"name": name, "public": public, "description": description})

    def rename_playlist(self, pid, name):
        return self.send("PUT", f"/playlists/{pid}", {"name": name})

    def add_items(self, pid, uris, position=None):
        """-> snapshot_id nuevo de la playlist (sirve para no volver a leerla entera)."""
        snap = None
        for i in range(0, len(uris), 100):
            body = {"uris": uris[i:i + 100]}
            if position is not None:
                body["position"] = position + i
            r = self.send("POST", f"/playlists/{pid}/items", body)
            snap = (r or {}).get("snapshot_id") or snap
        return snap

    def replace_items(self, pid, uris):
        """Deja la playlist con EXACTAMENTE estas canciones en este orden. -> snapshot_id nuevo.
        Spotify solo deja reemplazar con 100: el resto se agrega después. Si algo falla en medio, la playlist queda
        recortada; por eso (1) se comprueba TODO antes de tocar nada y (2) la lista completa queda anotada en el
        disco hasta terminar: quien lea esa playlist la completa primero (finish_rewrite)."""
        bad = [u for u in uris if not _TRACK_URI.fullmatch(str(u))]
        if bad or not uris:
            raise SpotifyError("No reescribí la playlist en Spotify: tiene canciones que no son de Spotify "
                               f"({len(bad)}). No se cambió nada.")
        if len(uris) > 100:
            _rewrites(lambda d: d.__setitem__(pid, {"uris": list(uris), "t": time.time()}))
        try:
            r = self.send("PUT", f"/playlists/{pid}/items", {"uris": uris[:100]})
        except SpotifyNetError:
            raise  # no se sabe si alcanzó a hacerse: se queda anotada
        except SpotifyError:
            _rewrites(lambda d: d.pop(pid, None))  # Spotify dijo que no: la playlist está como estaba
            raise
        snap = (r or {}).get("snapshot_id")
        if len(uris) > 100:
            snap = self.add_items(pid, uris[100:]) or snap
        _rewrites(lambda d: d.pop(pid, None))
        return snap

    def finish_rewrite(self, pid):
        """Una reescritura que se cortó: agrega al final lo que faltó. Si la playlist ya no es el comienzo de esa
        lista (la cambiaste en Spotify, o el reemplazo no llegó a hacerse), no se toca."""
        want = (_rewrites().get(pid) or {}).get("uris")
        if not want:
            return 0
        now = self._uris_now(pid)[1]
        left = want[len(now):] if now and now == want[:len(now)] else []
        if left:
            log(f"Spotify: completo una playlist que quedó a medias ({len(now)} de {len(want)})")
            self.add_items(pid, left)
        _rewrites(lambda d: d.pop(pid, None))
        return len(left)

    def remove_items(self, pid, uris):
        """Quita esas canciones de la playlist (todas sus apariciones). -> snapshot_id nuevo."""
        snap = None
        for i in range(0, len(uris), 100):
            r = self.send("DELETE", f"/playlists/{pid}/items", {"items": [{"uri": u} for u in uris[i:i + 100]]})
            snap = (r or {}).get("snapshot_id") or snap
        return snap

    def _uris_now(self, pid):
        """-> (snapshot, [uri en cada posición]) leído ahora de Spotify (incluye archivos locales)."""
        for _ in range(2):
            snap = (self.get(f"/playlists/{pid}", {"fields": "snapshot_id"}) or {}).get("snapshot_id")
            uris = [((it.get("item") or it.get("track")) or {}).get("uri") or ""
                    for it in self.paged(f"/playlists/{pid}/items", {"limit": 100, "additional_types": "track"})]
            again = (self.get(f"/playlists/{pid}", {"fields": "snapshot_id"}) or {}).get("snapshot_id")
            if snap == again:
                return snap, uris
        return again, uris

    def remove_nth(self, pid, items):
        """Quita UNA aparición concreta de canciones que están repetidas (la otra copia se queda), también en
        playlists con archivos locales. items: [{"uri", "nth"}] (nth = cuál de las apariciones, desde 0).
        Primero por posición (como los archivos locales); si Spotify no lo acepta, se quita la canción y se vuelve
        a poner en su sitio las veces que debe quedar. Siempre se comprueba releyendo.
        -> {"removed", "left": [items que siguen], "restore": [uris que no se alcanzaron a volver a poner]}"""
        want = [dict(x) for x in items or [] if str(x.get("uri") or "").startswith(("spotify:track:", "spotify:local:"))]
        if not want:
            return {"removed": 0, "left": [], "restore": []}
        left = want
        if not _POS_DEAD["v"]:
            r = self.remove_local(pid, want, any_uri=True)
            left = r["left"]
            if len(left) == len(want):  # ninguna forma por posición funcionó: no se vuelve a gastar en probarlas
                _POS_DEAD["v"] = True
        restore = []
        tl = [x for x in left if x["uri"].startswith("spotify:track:")]
        if tl:
            r2 = self._remove_reinsert(pid, tl)
            left = [x for x in left if not x["uri"].startswith("spotify:track:")] + r2["left"]
            restore = r2["restore"]
        return {"removed": len(want) - len(left), "left": left, "restore": restore}

    def _remove_reinsert(self, pid, items):
        """Quita por uri (todas las apariciones) y vuelve a poner cada canción en las posiciones donde debe
        quedar. Si se corta a mitad, devuelve en «restore» las que faltó volver a poner (no se pierden)."""
        from collections import Counter
        snap, cur = self._uris_now(pid)
        need = Counter(x["uri"] for x in items)
        drop = set()
        for u, n in need.items():
            idx = [i for i, v in enumerate(cur) if v == u]
            k = min(n, len(idx) - 1)  # siempre queda al menos una
            if k <= 0:
                continue
            pick = sorted({idx[int(x.get("nth") or 0)] for x in items
                           if x["uri"] == u and int(x.get("nth") or 0) < len(idx)})[:k]
            drop |= set(pick if len(pick) == k else idx[-k:])
        if not drop:
            return {"left": [], "restore": []}
        target = [v for i, v in enumerate(cur) if i not in drop]
        aff = {cur[i] for i in drop}
        self.remove_items(pid, sorted(aff))
        ins = [(i, v) for i, v in enumerate(target) if v in aff]
        runs = []
        for i, v in ins:
            if runs and runs[-1][0] + len(runs[-1][1]) == i:
                runs[-1][1].append(v)
            else:
                runs.append((i, [v]))
        done = 0
        try:
            for p, uris in runs:
                self.add_items(pid, uris, position=p)
                done += len(uris)
        except SpotifyError as e:
            log(f"Spotify: se cortó al volver a poner {len(ins) - done} canción(es) en {pid}: {e}")
            return {"left": [], "restore": [v for _, v in ins[done:]]}
        _, now = self._uris_now(pid)
        have, goal = Counter(now), Counter(target)
        left = []
        for u in need:
            extra = have[u] - goal[u]
            left += [x for x in items if x["uri"] == u][:max(0, extra)]
        return {"left": left, "restore": []}

    def remove_local(self, pid, items, any_uri=False):
        """Quita apariciones concretas (sobre todo archivos locales, spotify:local:…). items: [{"uri", "nth"}]
        (nth = cuál de las apariciones de esa uri, desde 0). Desde febrero de 2026 Spotify solo quita por uri
        (DELETE /playlists/{id}/items {items:[{uri}]}), que se lleva TODAS las apariciones: así salen las que no
        tienen que quedar. Las repetidas de las que debe quedar una se intentan por posición (una vez por sesión;
        Spotify ya no lo acepta) y, si no, quedan para quitarlas a mano. Siempre se comprueba releyendo.
        -> {"removed": n, "left": [items que siguen], "snapshot"}"""
        from collections import Counter
        want = [dict(x) for x in items or [] if any_uri or str(x.get("uri") or "").startswith("spotify:local:")]
        if not want:
            return {"removed": 0, "left": [], "snapshot": None}
        snap, cur = self._uris_now(pid)
        before = Counter(cur)
        need = Counter(x["uri"] for x in want)
        goal = {u: max(0, before[u] - n) for u, n in need.items()}  # cuántas deben quedar de cada una

        # 1) las que no tienen que quedar: por uri
        zero = [u for u in need if goal[u] == 0 and before[u] > 0]
        for i in range(0, len(zero), 100):
            try:
                self.send("DELETE", f"/playlists/{pid}/items", {"items": [{"uri": u} for u in zero[i:i + 100]]})
            except SpotifyPaused:
                raise
            except SpotifyError as e:  # se relee igual: puede que sí se haya hecho
                log(f"Spotify no quitó por uri {len(zero[i:i + 100])} canción(es) de {pid}: {e}")
        if zero:
            snap, cur = self._uris_now(pid)

        # 2) repetidas de las que debe quedar alguna: por posición (si Spotify todavía lo acepta)
        rest = [u for u in need if goal[u] > 0 and Counter(cur)[u] > goal[u]]

        def positions(cur):
            have, out = Counter(cur), []
            for u in rest:
                k = have[u] - goal[u]
                if k <= 0:
                    continue
                idx = [i for i, v in enumerate(cur) if v == u]
                pick = sorted({idx[int(x.get("nth") or 0)] for x in want
                               if x["uri"] == u and int(x.get("nth") or 0) < len(idx)}) if have[u] == before[u] else []
                out += pick if len(pick) == k else idx[-k:]  # cambió la playlist: las últimas apariciones
            return sorted(out)

        if rest and not _POS_DEAD["v"]:
            tries = [
                lambda pos: self.send("DELETE", f"/playlists/{pid}/items", {"positions": pos, "snapshot_id": snap}),
                lambda pos: self.send("DELETE", f"/playlists/{pid}/items", {
                    "items": [{"uri": cur[i], "positions": [i]} for i in pos], "snapshot_id": snap}),
            ]
            done = False
            for t in tries:
                pos = positions(cur)
                if not pos:
                    break
                prev = sum(cur.count(u) for u in rest)
                try:
                    t(pos)
                except SpotifyPaused:
                    raise
                except SpotifyError:
                    pass
                snap, cur = self._uris_now(pid)
                have = Counter(cur)
                if sum(have[u] for u in rest) < prev:
                    done = True
                if any(have[u] < goal[u] for u in rest):  # se fue de más (no debería): no se sigue probando
                    break
            if not done:
                _POS_DEAD["v"] = True  # Spotify ya no quita por posición: no se vuelve a gastar en probarlo
        have = Counter(cur)
        left = []
        for u in need:
            extra = have[u] - goal[u]
            left += [x for x in want if x["uri"] == u][:max(0, extra)]
        return {"removed": len(want) - len(left), "left": left, "snapshot": snap}

    def save_to_library(self, uris):
        # /me/library recibe las uris en la dirección (?uris=a,b), no en el cuerpo
        for i in range(0, len(uris), 40):
            self.send("PUT", "/me/library?" + urllib.parse.urlencode({"uris": ",".join(uris[i:i + 40])}))

    def remove_from_library(self, uris):
        """También sirve para dejar de seguir (borrar de tu biblioteca) una playlist: spotify:playlist:ID."""
        for i in range(0, len(uris), 40):
            self.send("DELETE", "/me/library?" + urllib.parse.urlencode({"uris": ",".join(uris[i:i + 40])}))

    def search_track(self, isrc=None, artist="", title=""):
        """-> lista de tracks simplificados (máx. 10, límite de Spotify)."""
        q = f"isrc:{isrc}" if isrc else f'track:"{title}" artist:"{artist}"' if artist else title
        res = self.get("/search", {"q": q, "type": "track", "limit": 10})
        return [t for t in (self._track(x) for x in (res.get("tracks") or {}).get("items") or []) if t]

    @staticmethod
    def _track(raw):
        """Convierte un track de la API a un dict simple; None si no es canción."""
        if not raw or raw.get("type", "track") != "track" or raw.get("is_local") and not raw.get("name"):
            return None
        artists = [a.get("name", "") for a in raw.get("artists", []) if a.get("name")]
        return {
            "id": raw.get("id") or f"local:{raw.get('uri')}",
            "name": raw.get("name", ""),
            "artists": artists,
            "album": (raw.get("album") or {}).get("name", ""),
            "duration_ms": raw.get("duration_ms", 0),
            "url": (raw.get("external_urls") or {}).get("spotify", ""),
            "isrc": ((raw.get("external_ids") or {}).get("isrc") or ""),
            **({"year": int(y)} if (y := str((raw.get("album") or {}).get("release_date") or "")[:4]).isdigit() else {}),
        }

    def list_mine(self):
        """Solo la LISTA de tus playlists (sin canciones): rápido.
        Devuelve [{id, name, snapshot, total}] y deja las ajenas en self.foreign."""
        me = self.me()
        my_id = me.get("id")
        pls = [p for p in self.paged("/me/playlists", {"limit": 50}) if p]
        own, self.foreign, seen = [], [], set()
        for p in pls:
            if p.get("id") in seen:  # Spotify a veces manda la misma playlist en dos páginas seguidas
                continue
            seen.add(p.get("id"))
            owner = p.get("owner") or {}
            if owner.get("id") == my_id or p.get("collaborative"):
                box = p.get("items") or p.get("tracks") or {}
                own.append({"id": p["id"], "name": p.get("name") or "Sin nombre",
                            "snapshot": p.get("snapshot_id"), "total": box.get("total"),
                            # colaborativa de otra persona: se puede agregar y quitar, pero no reordenar ni reescribir
                            **({"shared": True} if owner.get("id") != my_id else {})})
            else:
                self.foreign.append({"id": p["id"], "name": p.get("name") or "Sin nombre",
                                     "owner": owner.get("display_name") or owner.get("id", ""),
                                     "url": (p.get("external_urls") or {}).get("spotify", "")})
        return own

    def playlist_tracks(self, pid, progress=None, total=None, base=0.0, span=1.0):
        self.finish_rewrite(pid)  # si quedó a medias se completa ANTES de leerla (si no, lo que falta se perdería aquí)
        tracks = []

        def on_page(n, tot):
            tot = tot or total
            if progress and tot:
                progress(f"Leyendo de Spotify: {n}/{tot} canciones", base + span * n / tot)

        for it in self.paged(f"/playlists/{pid}/items", {"limit": 100, "additional_types": "track"}, on_page):
            t = self._track(it.get("item") or it.get("track"))
            if t:
                if it.get("added_at"):
                    t["added_at"] = it["added_at"]  # para saber desde cuándo existe la playlist
                tracks.append(t)
        return tracks

    def my_playlists(self, progress=None, cached=None):
        """Playlists propias y colaborativas con sus canciones, en orden.
        cached: {id: {"snapshot", "tracks"}} lo ya leído. Si Spotify dice que la playlist no cambió
        (mismo snapshot), no se vuelven a pedir sus canciones: así «Analizar todo» hace una fracción
        de las consultas y no se excede el límite de Spotify."""
        result = []
        own = self.list_mine()
        cached = cached or {}
        reused = 0
        budget = 25  # fechas que faltan: una consulta mínima por playlist, de a poco para no exceder el límite
        for i, p in enumerate(own, 1):
            if progress:
                progress(f"Playlist {i}/{len(own)}: {p['name']}", (i - 1) / len(own))
            c = cached.get(p["id"]) or {}
            if p.get("snapshot") and c.get("tracks") is not None and c.get("snapshot") == p["snapshot"]:
                fa = c.get("first_added")
                if not fa and c["tracks"] and not any(t.get("added_at") for t in c["tracks"][:5]) and budget > 0:
                    budget -= 1
                    try:  # cuándo se agregó su primera canción (Spotify no da la fecha de creación)
                        d = self.get(f"/playlists/{p['id']}/items", {"limit": 1, "fields": "items(added_at)"})
                        fa = ((d.get("items") or [{}])[0] or {}).get("added_at")
                    except SpotifyPaused:
                        raise
                    except SpotifyError:
                        fa = None
                result.append({**p, "tracks": c["tracks"], **({"first_added": fa} if fa else {})})
                reused += 1
                continue
            try:
                tracks = self.playlist_tracks(
                    p["id"], (lambda m, f, i=i, name=p["name"]: progress(f"Playlist {i}/{len(own)} «{name}»: {m.split(': ',1)[-1]}", f)) if progress else None,
                    p.get("total"), (i - 1) / len(own), 1 / len(own))
            except SpotifyError as e:
                # no se pierde: se conserva lo que ya había guardado de esa playlist
                log(f"No se pudo leer {p['name']}: {e}")
                result.append({**p, "tracks": None, "error": str(e)})
                continue
            result.append({**p, "tracks": tracks})
        if reused:
            log(f"Spotify: {reused} de {len(own)} playlists sin cambios (no se volvieron a leer)")
        return result

    def liked(self, progress=None):
        if progress:
            progress("Leyendo tus Me gusta…", 0)
        tracks = []

        def on_page(n, tot):
            if progress and tot:
                progress(f"Leyendo tus Me gusta: {n}/{tot}", n / tot)

        for it in self.paged("/me/tracks", {"limit": 50}, on_page):
            t = self._track(it.get("track") or it.get("item"))
            if t:
                if it.get("added_at"):
                    t["added_at"] = it["added_at"]
                tracks.append(t)
        return tracks

    def try_foreign(self, pid):
        """Playlists ajenas: desde febrero de 2026 Spotify ya no da sus canciones. No se pregunta (cada intento
        gastaba consultas de la cuota): siempre None y la playlist queda «pendiente» de copiarse a una propia."""
        return None
