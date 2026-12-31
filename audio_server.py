"""Servidor local (solo 127.0.0.1) para escuchar una vista previa de tus archivos dentro de BrainOrder.

Solo entrega archivos de audio que estén dentro de tus carpetas de música (la de playlists, la de
descargas y tus carpetas de música de Ajustes), y solo a quien tenga la clave de esta sesión.
Acepta pedidos por rangos (Range) para que el reproductor pueda adelantar sin leer todo el archivo.
"""
import mimetypes
import os
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from config import AUDIO_EXT

TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".mp4": "audio/mp4", ".wav": "audio/wav",
         ".aif": "audio/aiff", ".aiff": "audio/aiff", ".flac": "audio/flac", ".ogg": "audio/ogg", ".opus": "audio/ogg",
         ".alac": "audio/mp4"}

_STATE = {"server": None, "port": None, "key": secrets.token_urlsafe(16), "roots": lambda: []}
_LOCK = threading.Lock()


def _resolve_allowed(path):
    """La ruta real (ya sin enlaces) si es audio de tus carpetas; si no, None. Se entrega ESA ruta, la misma
    que se revisó (antes se revisaba la resuelta y se abría la original)."""
    if not path:
        return None
    try:
        p = Path(path).resolve()
    except (OSError, ValueError):
        return None
    if p.suffix.lower() not in AUDIO_EXT or not p.is_file():
        return None
    for r in _STATE["roots"]() or []:
        if not r:
            continue
        try:
            rr = Path(r).resolve()
        except (OSError, ValueError):
            continue
        if p == rr or rr in p.parents:
            return p
    return None


def _allowed(path):
    return _resolve_allowed(path) is not None


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _image(self, route, q):
        """/c: la carátula que trae dentro un archivo de tus carpetas · /i: un collage ya guardado."""
        import caratulas
        data = None
        try:
            if route == "/c":
                p = _resolve_allowed((q.get("p") or [""])[0])
                data = caratulas.embedded(str(p)) if p else None
            else:
                p = caratulas.file((q.get("f") or [""])[0])
                data = p.read_bytes() if p else None
        except OSError:
            data = None
        mime = caratulas.kind(data) if data else None
        if not mime:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        # la ventana dibuja el collage con estas imágenes: necesita permiso para leerlas (la clave ya va en la dirección)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store" if route == "/c" else "private, max-age=86400")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        # solo pedidos hechos a esta misma dirección local (no a un nombre de internet que apunte aquí)
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].lower()
        if host not in ("127.0.0.1", "localhost"):
            self.send_error(403)
            return
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if not secrets.compare_digest((q.get("k") or [""])[0].encode(), _STATE["key"].encode()):
            self.send_error(403)
            return
        route = urllib.parse.urlparse(self.path).path
        if route in ("/c", "/i"):
            self._image(route, q)
            return
        path = _resolve_allowed((q.get("p") or [""])[0])
        if path is None:
            self.send_error(404)
            return
        try:
            f = open(path, "rb")
            size = os.fstat(f.fileno()).st_size
        except OSError:  # lo movieron justo ahora
            self.send_error(404)
            return
        try:
            start, end = 0, size - 1
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                a, _, b = rng[6:].split(",")[0].partition("-")
                try:
                    if a:
                        start, end = int(a), (int(b) if b else size - 1)
                    else:
                        start = max(0, size - int(b))
                except ValueError:
                    start, end = 0, size - 1
                end = min(end, size - 1)
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            ext = Path(path).suffix.lower()
            self.send_header("Content-Type", TYPES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass  # el reproductor cortó (adelantaste o cerraste): normal
        finally:
            f.close()


def start(roots):
    """roots: función que devuelve las carpetas permitidas (se lee en cada pedido: sigue a tus Ajustes)."""
    with _LOCK:
        _STATE["roots"] = roots
        if _STATE["server"] is None:
            srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True, name="vista-previa").start()
            _STATE["server"], _STATE["port"] = srv, srv.server_address[1]
    return _STATE["port"]


def url_for(path):
    return (f"http://127.0.0.1:{_STATE['port']}/a?k={_STATE['key']}&p=" + urllib.parse.quote(str(path)))


def cover_url(path):
    return f"http://127.0.0.1:{_STATE['port']}/c?k={_STATE['key']}&p=" + urllib.parse.quote(str(path))


def collage_url(name):
    return f"http://127.0.0.1:{_STATE['port']}/i?k={_STATE['key']}&f={name}"
