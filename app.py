"""BrainOrder — tus playlists (Spotify, Deezer, archivos…) ↔ tu música ↔ tus programas de DJ.

Ventana nativa de macOS (pywebview). Ejecutar: python app.py
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import config  # noqa: E402
import biblioteca  # noqa: E402
import reglas  # noqa: E402
import detalles  # noqa: E402
import historial  # noqa: E402
import estructura  # noqa: E402
import grupos  # noqa: E402
import mismo_nombre  # noqa: E402
import movil  # noqa: E402
import tildes  # noqa: E402
import anios  # noqa: E402
import armonia  # noqa: E402
import avisos  # noqa: E402
import cifrado  # noqa: E402
import vigia_spotify  # noqa: E402
import orden  # noqa: E402
import destinos  # noqa: E402
import mik_dj  # noqa: E402
import fuentes  # noqa: E402
from destinos.traktor import TraktorError  # noqa: E402
from destinos.serato import SeratoError  # noqa: E402
from destinos.engine import EngineError  # noqa: E402
from fuentes.deezer_src import DeezerError  # noqa: E402
import organizador  # noqa: E402
import plataforma  # noqa: E402
import rekordbox_sync  # noqa: E402
import reportes  # noqa: E402
import deezer  # noqa: E402


def _ticker(progress, label, total, every=0.7):
    """Avance de un paso largo sin barra propia: «label: i/total», como mucho cada `every` s (no llena el log).
    -> tick(i, force=False); no hace nada si no hay progress."""
    if not progress or not total:
        return lambda i, force=False: None
    last = [float("-inf")]

    def tick(i, force=False):
        now = time.monotonic()
        if force or now - last[0] >= every:
            last[0] = now
            progress(f"{label}: {i}/{total}")
    return tick
import unificar  # noqa: E402
import sugerencias  # noqa: E402
import actualizador  # noqa: E402
from spotify_api import Spotify, SpotifyError, SpotifyPaused, SpotifyNetError, SpotifyGone  # noqa: E402
import spotify_api  # noqa: E402

CACHE_SPOTIFY = config.SUPPORT_DIR / "spotify_cache.json"
CACHE_ANALYSIS = config.SUPPORT_DIR / "analysis_cache.json"


def _once(pls):
    """Cada playlist una sola vez (por id). Repetida salía dos veces en la lista y no se podía fusionar consigo misma."""
    out, seen = [], set()
    for p in pls or []:
        if p.get("id") not in seen:
            seen.add(p.get("id"))
            out.append(p)
    return out


def _read_json(p, default):
    try:
        return json.loads(Path(p).read_text("utf-8"))
    except Exception:
        return default


def _write_json(p, data):
    """Escritura atómica: quien lee al mismo tiempo ve el archivo viejo completo o el nuevo completo."""
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    os.replace(tmp, p)


UI_DEFAULTS = {"pl_sort": "spotify",       # orden de la lista de playlists
               "rg_remember": False,       # Reorganizar: recordar lo que dejo donde está (no volver a proponerlo)
               "cmp_sort": "list",         # Comparar: orden de las playlists para elegir
               "grp_closed": [],           # grupos de playlists cerrados en la lista de la izquierda
               "track_cols": ["key", "energy", "bpm", "status", "file"],  # columnas de la lista de canciones
               "col_w": {},                # ancho (px) de esas columnas, arrastrando el borde
               "theme": "grafito",         # apariencia: grafito (la de siempre) o Liquid Glass
               "pv_start": "skip",          # escuchar: saltar la intro o desde el inicio
               "deemix": "ask"}            # links de Deezer/Spotify: preguntar, siempre deemix o siempre navegador
UI_CHOICES = {"pl_sort": {"spotify", "missing_desc", "missing_asc", "complete", "incomplete", "organize",
                          "name", "size", "created_desc", "created_asc", "updated_desc"},
              "cmp_sort": {"list", "name", "name_desc", "created_desc", "created_asc", "updated_desc",
                           "size_desc", "size_asc", "common"},
              "theme": {"grafito", "glass"},
              "pv_start": {"skip", "start"},
              "deemix": {"ask", "deemix", "browser"}}


def _os_error_text(e):
    """Errores del sistema de archivos explicados en simple."""
    import errno
    if getattr(e, "errno", None) is None:
        return str(e)
    where = f" ({e.filename})" if getattr(e, "filename", None) else ""
    if e.errno == errno.ENOSPC:
        return f"El disco está lleno{where}. Libera espacio y vuelve a intentar: no se perdió nada."
    if e.errno in (errno.EACCES, errno.EPERM):
        return (f"El sistema no dio permiso para tocar un archivo o carpeta{where}. "
                "En Mac: Ajustes del Sistema → Privacidad y seguridad → Acceso total al disco → activa BrainOrder/Python.")
    if e.errno == errno.ENOENT:
        return f"No encontré un archivo o carpeta{where}. ¿Se desconectó un disco externo?"
    if e.errno in (errno.EROFS,):
        return f"Ese disco es de solo lectura{where}."
    if e.errno == errno.EEXIST:
        return f"Ya existe un archivo con ese nombre{where}; no se pisó nada."
    return f"Error del sistema de archivos{where}: {e.strerror or e}"


# ---------- caché de búsquedas en Spotify (archivo -> canción), para no repetir consultas ----------
_SEARCH_FILE = config.SUPPORT_DIR / "spotify_busquedas.json"
_SEARCH = {"data": None}
_SEARCH_LOCK = threading.Lock()


def _search_key(path):
    try:
        st = os.stat(path)
        return f"{path}|{st.st_size}"
    except OSError:
        return None


def _search_cache_get(path):
    """-> resultado guardado, None (se buscó y no está) o False (no se ha buscado / vencido)."""
    import time as _t
    k = _search_key(path)
    if not k:
        return False
    with _SEARCH_LOCK:
        if _SEARCH["data"] is None:
            _SEARCH["data"] = _read_json(_SEARCH_FILE, {}) or {}
        v = _SEARCH["data"].get(k)
    if not v:
        return False
    if v.get("hit") is None and _t.time() - v.get("t", 0) > 7 * 86400:
        return False  # «no está» se vuelve a buscar cada semana (Spotify suma canciones)
    return v.get("hit")


def _search_cache_put(path, hit):
    import time as _t
    k = _search_key(path)
    if not k:
        return
    with _SEARCH_LOCK:
        if _SEARCH["data"] is None:
            _SEARCH["data"] = _read_json(_SEARCH_FILE, {}) or {}
        _SEARCH["data"][k] = {"hit": hit, "t": _t.time()}
        try:
            _write_json(_SEARCH_FILE, _SEARCH["data"])
        except Exception:
            pass


class _FilesLock:
    """Turno de «mover archivos / escribir en programas de DJ». Una sola tarea a la vez, pero la tarea que ya
    tiene el turno puede volver a pedirlo sin trabarse (antes «Agregar todas» se quedaba 10 min esperándose a
    sí misma). locked(): True si alguien (cualquier hilo) lo tiene."""

    def __init__(self):
        self._lock = threading.RLock()
        self._n = 0
        self._mu = threading.Lock()

    def acquire(self, blocking=True, timeout=-1):
        ok = self._lock.acquire(blocking, timeout) if blocking else self._lock.acquire(False)
        if ok:
            with self._mu:
                self._n += 1
        return ok

    def release(self):
        with self._mu:
            self._n -= 1
        self._lock.release()

    def locked(self):
        with self._mu:
            return self._n > 0

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *a):
        self.release()


class Api:
    def __init__(self):
        self._window = None
        self._cfg = config.load()
        biblioteca.load_durations(config.SUPPORT_DIR / "durations.json")
        import armonia
        armonia.load(config.SUPPORT_DIR / "armonia.json")
        import etiquetas
        etiquetas.load(config.SUPPORT_DIR / "etiquetas.json")
        detalles.load(config.SUPPORT_DIR / "detalles.json")
        import buscar_datos
        buscar_datos.load(config.SUPPORT_DIR / "busqueda_datos.json")
        # Multitarea segura:
        #  _state: cachés de Spotify y análisis. Se toma solo en tramos cortos (leer/cruzar/escribir),
        #          así varias tareas avanzan a la vez y nunca se pisan los resultados.
        #  _files: mover archivos y tocar Rekordbox. Una sola tarea a la vez; las demás esperan en cola.
        self._state = threading.RLock()
        self._files = _FilesLock()
        self._movil_dups_busy = self._movil_dups_old = False
        self._movil_lock, self._movil_cov = threading.Lock(), {}  # BrainOrder Móvil: una vuelta a la vez
        self._grp_changed = False   # el vigilante de Rekordbox cambió algún grupo (para avisar a la ventana)
        self._reg = threading.Lock()
        self._running = {}          # clave de tarea -> id
        self._queued, self._cancel = set(), set()  # tareas esperando su turno / que pediste cancelar
        self._tl = threading.local()
        self._rev = 0               # versión del análisis (la ventana ignora resultados más viejos)
        self._task_seq = 0
        self._inbox_sig = None
        self._inbox_path = None
        self._an = None             # análisis en memoria (el archivo solo se lee una vez)
        self._inbox_n = (0.0, 0)    # (cuándo, cuántos) último conteo de descargas
        self._root_note = None      # le cambiaste el nombre a la carpeta de playlists (se avisa en la ventana)
        try:
            self._root_check()
        except Exception as e:
            config.log(f"revisar si renombraste la carpeta de playlists: {e!r}")

    # ---------- utilidades ----------
    def _sp(self):
        return Spotify(self._cfg.get("client_id", ""), self._cfg["redirect_uri"])

    # ---------- progreso por tarea ----------
    # Cada tarea corre en su propio hilo y tiene su propio porcentaje. Las etapas ocupan un tramo
    # [lo, hi] de 0-100 %; las funciones informan su avance dentro de la etapa (0..1).
    def _stage_get(self):
        return getattr(self._tl, "stage", (0.0, 100.0))

    def _set_stage(self, lo, hi, send=True):
        self._tl.stage = (float(lo), float(hi))
        self._tl.outer = None
        if send:
            self._send(None, lo)

    def _sub_stage(self, a, b):
        """Sub-tramo relativo dentro del tramo actual (a, b entre 0 y 1)."""
        if not getattr(self._tl, "outer", None):
            self._tl.outer = self._stage_get()
        lo, hi = self._tl.outer
        self._tl.stage = (lo + (hi - lo) * a, lo + (hi - lo) * b)
        self._send(None, self._tl.stage[0])

    def _progress(self, msg, frac=None):
        lo, hi = self._stage_get()
        pct = None if frac is None else lo + (hi - lo) * max(0.0, min(1.0, float(frac)))
        if msg:
            config.log(msg)
        self._send(msg, pct)

    def _send(self, msg, pct, state="progress"):
        task = getattr(self._tl, "task", None)
        if task is None:
            return  # trabajo en segundo plano (vigilante): no ensucia la pantalla
        if pct is not None:
            pct = round(pct)
            if pct == getattr(self._tl, "last", None) and msg is None and state == "progress":
                return
            self._tl.last = pct
        self._emit({**task, "msg": msg, "pct": pct, "state": state})

    def _emit(self, ev):
        if self._window:
            try:
                self._window.evaluate_js(f"window.onTask && onTask({json.dumps(ev)})")
            except Exception:
                pass

    def _task(self, fn, key, label, files=False):
        """Corre una tarea. Varias pueden correr a la vez; la misma tarea dos veces no.
        files=True: mueve archivos/Rekordbox -> espera su turno en cola."""
        with self._reg:
            if key in self._running:
                return {"ok": False, "dup": True, "error": f"{label}: ya está en curso, espera a que termine."}
            self._task_seq += 1
            tid = self._task_seq
            self._running[key] = tid
        self._tl.task = {"id": tid, "key": key, "label": label}
        self._tl.stage, self._tl.last, self._tl.rev = (0.0, 100.0), None, None
        self._tl.outer = None
        self._send(None, 0, "start")
        got = False
        try:
            if files:
                if not self._files.acquire(blocking=False):
                    self._send("En cola: esperando a que termine otra tarea que mueve archivos…", None, "queued")
                    with self._reg:
                        self._queued.add(tid)
                    try:
                        while not self._files.acquire(timeout=0.3):
                            if tid in self._cancel:  # la cancelaste antes de que empezara: no se hizo nada
                                return {"ok": False, "cancelled": True, "error": f"«{label}» cancelada (no se hizo nada)."}
                    finally:
                        with self._reg:
                            self._queued.discard(tid)
                            self._cancel.discard(tid)
                got = True
                self._send("Empezando…", 0)
            out = fn() or {}
            if "analysis" in out and self._tl.rev is not None:
                out["rev"] = self._tl.rev
            return {"ok": True, "spotify_paused": spotify_api.paused_until(), **out}
        except SpotifyPaused as e:
            return {"ok": False, "error": str(e), "spotify_paused": spotify_api.paused_until()}
        except (SpotifyError, rekordbox_sync.RekordboxError, unificar.UnifyError, TraktorError, DeezerError,
                SeratoError, EngineError, movil.MovilError) as e:
            return {"ok": False, "error": str(e)}
        except OSError as e:
            config.log(traceback.format_exc())
            return {"ok": False, "error": _os_error_text(e)}
        except Exception as e:
            config.log(traceback.format_exc())
            return {"ok": False, "error": f"Error inesperado: {e}"}
        finally:
            if got:
                self._files.release()
            with self._reg:
                self._running.pop(key, None)
            self._send(None, None, "done")
            self._tl.task = None

    def _media_server(self):
        import audio_server
        audio_server.start(lambda: [self._cfg.get("dest_root"), self._cfg.get("inbox")]
                           + list(self._cfg.get("library_roots") or []))
        return audio_server

    def covers(self):
        """Collages del cajón de vinilos: los que ya están guardados y las playlists a las que les falta (o cambiaron)."""
        import caratulas
        srv, an = self._media_server(), self._analysis() or []
        ready, todo = {}, []
        for a in an:
            if a.get("pending") or a.get("ignored"):
                continue
            sig = caratulas.signature(a.get("tracks"))
            f = caratulas.current(a["id"], sig)
            if f is None:
                todo.append(a["id"])
            else:
                ready[a["id"]] = [srv.collage_url(f), srv.collage_url(caratulas.small(f))] if f else []
        if an:
            caratulas.prune({a["id"] for a in an})
        return {"ok": True, "ready": ready, "todo": todo}

    def cover_sources(self, pid):
        """Carátulas de las canciones de una playlist, para que la ventana arme su collage."""
        import caratulas
        a = next((x for x in self._analysis() or [] if x["id"] == pid), None)
        if a is None:
            return {"ok": False, "error": "La playlist ya no está."}
        srv = self._media_server()
        paths = [p for p in caratulas.candidates(a.get("tracks")) if srv._allowed(p)]
        return {"ok": True, "sig": caratulas.signature(a.get("tracks")), "urls": [srv.cover_url(p) for p in paths]}

    def cover_save(self, pid, sig, data="", mini=""):
        """Guarda el collage que armó la ventana (data: JPEG en base64; vacío = ninguna canción trae carátula)."""
        import base64
        import caratulas
        if not re.fullmatch(r"[0-9a-f]{40}", str(sig or "")) or not any(x["id"] == pid for x in self._analysis() or []):
            return {"ok": False, "error": "La playlist ya no está."}
        try:
            f = caratulas.save(pid, sig, *(base64.b64decode(x or "", validate=True) for x in (data, mini)))
        except ValueError:
            return {"ok": False, "error": "No pude guardar el collage."}
        srv = self._media_server()
        return {"ok": True, "url": [srv.collage_url(f), srv.collage_url(caratulas.small(f))] if f else []}

    def preview(self, path=None, artist="", title="", isrc=""):
        """Vista previa de una canción: tu archivo (si lo tienes) o 30 s de Deezer (si te falta)."""
        import audio_server
        if path and os.path.isfile(path):
            self._media_server()
            if audio_server._allowed(path):
                return {"ok": True, "url": audio_server.url_for(path), "kind": "file", "cover": audio_server.cover_url(path)}
        if not title:
            return {"ok": False, "error": "No hay archivo para escuchar."}
        try:
            r = deezer.preview(artist or "", title, isrc or "")
        except Exception as e:
            config.log(f"vista previa Deezer: {e!r}")
            return {"ok": False, "error": "No pude conectar con Deezer para la vista previa."}
        if not r:
            return {"ok": False, "error": "No encontré una vista previa de esa canción."}
        return {"ok": True, "url": r["preview"], "kind": "deezer", "link": r.get("link"), "found": r.get("title")}

    def cancel_task(self, key):
        """Cancela una tarea que está en cola (esperando su turno). Una que ya empezó no se corta a mitad,
        para no dejar archivos ni programas a medio cambiar."""
        with self._reg:
            tid = self._running.get(key)
            if tid is None:
                return {"ok": False, "error": "Esa tarea ya terminó."}
            if tid not in self._queued:
                return {"ok": False, "error": "Esa tarea ya empezó: no se puede cortar a mitad (para no dejar cosas a medias)."}
            self._cancel.add(tid)
        return {"ok": True}

    def running(self):
        with self._reg:
            return {"keys": list(self._running)}

    # ---------- cachés (siempre bajo el candado de estado) ----------
    def _update_sp(self, mutate):
        with self._state:
            data = self._load_sp()
            mutate(data)
            data["playlists"] = _once(data["playlists"])
            _write_json(CACHE_SPOTIFY, data)
            return data

    def _save_analysis(self, analysis):
        try:
            from fuentes import carpetas as FC
            FC.OTHER_DIRS = {FC._nk(a["folder"]) for a in analysis or [] if a.get("folder")} | \
                {FC._nk(e["path"]) for e in FC.entries(self._cfg) if e.get("path")}
        except Exception:
            pass
        with self._state:
            self._rev += 1
            _write_json(CACHE_ANALYSIS, analysis)
            self._an = analysis
            self._tl.rev = self._rev
            return analysis

    def _analysis(self):
        """Último análisis (de memoria; la primera vez se lee del disco). Solo lectura: no modificarlo."""
        an = self._an
        if an is None:
            an = _read_json(CACHE_ANALYSIS, None)
            if an is not None:
                an = _once(an)
                self._an = an
                try:
                    from fuentes import carpetas as FC
                    FC.OTHER_DIRS = {FC._nk(a["folder"]) for a in an if a.get("folder")} | \
                        {FC._nk(e["path"]) for e in FC.entries(self._cfg) if e.get("path")}
                except Exception:
                    pass
        return an

    def _inbox_count(self, max_age=5.0):
        """Cuántos audios hay en descargas (el vigilante lo mide cada 4 s; si es reciente se reutiliza)."""
        import time
        t, n = self._inbox_n
        if time.time() - t <= max_age and getattr(self, "_watching", False):
            return n
        n = self._inbox_signature()[1]
        self._inbox_n = (time.time(), n)
        return n

    # ---------- estado ----------
    def get_state(self, rev=None):
        """Estado para la ventana. rev: la versión del análisis que ya tiene la ventana; si coincide
        no se vuelve a mandar el análisis completo (puede pesar varios MB)."""
        sp = self._sp()
        same = rev is not None and rev == self._rev and self._an is not None
        with self._reg:
            running = list(self._running)
        return {
            "connected": sp.connected,
            "settings": {k: self._cfg[k] for k in ("client_id", "redirect_uri", "dest_root", "inbox",
                                                   "library_roots", "liked_name", "include_liked",
                                                   "rekordbox_folder")},
            "analysis": None if same else self._analysis(),
            "rev": self._rev,
            "running": running,
            "foreign": self._cfg.get("foreign", {}),
            "rekordbox_running": rekordbox_sync.rekordbox_running(),
            "home": str(Path.home()),
            "pinned": self._cfg.get("pinned_paths", []),
            "mik_hidden": self._cfg.get("mik_hidden") or [], "mik_stuck": self._mik_stuck(),
            "inbox_count": self._inbox_count(),
            "rules": reglas.get(self._cfg),
            "setup_done": bool(self._cfg.get("setup_done")),
            # cada quien elige qué orden manda (se pregunta una vez, al actualizar o al terminar de instalar)
            "order_ask": not self._cfg.get("order_chosen") and destinos.DESTINATIONS["rekordbox"].enabled(self._cfg),
            "rb_master": self._rb_master(),
            "spotify_paused": spotify_api.paused_until(),
            "spotify_queue": len(__import__("cola_spotify").load()),
            "spotify_news": vigia_spotify.load()["news"],
            "spotify_watch": self._sp_watch_info(),
            "ui": {**UI_DEFAULTS, **(self._cfg.get("ui") or {})},
            "stats_hidden": list(self._cfg.get("stats_hidden") or []),
            "pl_groups": dict(self._cfg.get("pl_groups") or {}),
            # grupos como carpetas (Rekordbox + disco): se le pregunta a cada usuario una vez
            "groups_folders": self._cfg.get("groups_folders"),
            "groups_ask": self._cfg.get("groups_folders") is None,
            "groups_default": self._groups_default(),
            "rb_mik": {"auto": self._cfg.get("rb_mik_auto", True), "comment": self._cfg.get("rb_mik_comment", "key_energy"),
                       "cues": self._cfg.get("rb_mik_cues", True)},
            "sources": self._sources_status(),
            "destinations": destinos.status(self._cfg),
            "formats": reglas.FORMATS,
            "version": actualizador.local_version(),
            "win": plataforma.IS_WIN,
        }

    def pick_folder(self, current=""):
        """Abre el selector de carpetas de macOS (Finder). Devuelve la ruta o None si se cancela."""
        import webview
        start = current if current and Path(current).exists() else str(Path.home() / "Music")
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
        try:
            res = self._window.create_file_dialog(kind, directory=start)
        except Exception as e:
            config.log(f"Selector de carpetas falló: {e}")
            return None
        if not res:
            return None
        return res[0] if isinstance(res, (list, tuple)) else str(res)

    def pick_file(self, current="", kind="nml"):
        """Selector de archivo (por ahora: collection.nml de Traktor)."""
        import webview
        start = str(Path(current).parent) if current and Path(current).parent.exists() else str(Path.home() / "Documents")
        mode = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        types = {"nml": ("Colección de Traktor (*.nml)",), "xml": ("XML de Rekordbox (*.xml)",)}.get(kind, ())
        try:
            res = self._window.create_file_dialog(mode, directory=start, file_types=types)
        except Exception as e:
            config.log(f"Selector de archivos falló: {e}")
            return None
        if not res:
            return None
        return res[0] if isinstance(res, (list, tuple)) else str(res)

    # ---------- conexiones: fuentes y destinos ----------
    def _sources_status(self):
        src = self._cfg.get("sources") or {}
        out = {"spotify": {"label": "Spotify", "enabled": (src.get("spotify") or {}).get("enabled", True),
                           "connected": self._sp().connected}}
        for k, m in fuentes.SOURCES.items():
            out[k] = {"label": m.LABEL, "enabled": m.enabled(self._cfg), **(src.get(k) or {})}
        return out

    def _spotify_on(self):
        return (self._cfg.get("sources") or {}).get("spotify", {}).get("enabled", True) and self._sp().connected

    def save_connections(self, payload):
        """Guarda fuentes y destinos. Valida Deezer (por red) antes de guardar."""
        payload = payload or {}
        return self._task(lambda: self._apply_connections(payload), "connections", "Guardar conexiones")

    def _apply_connections(self, payload):
        """Guarda fuentes y destinos (lo usan Conexiones y el asistente)."""
        src = dict(self._cfg.get("sources") or {})
        dst = dict(self._cfg.get("destinations") or {})
        warnings, info = [], {}
        p = payload.get("sources") or {}
        if "spotify" in p:
            src["spotify"] = {"enabled": bool((p["spotify"] or {}).get("enabled", True))}
        if "deezer" in p:
            d = p["deezer"] or {}
            dz = {"enabled": bool(d.get("enabled")), "user": (d.get("user") or "").strip(),
                  "playlists": [x.strip() for x in d.get("playlists") or [] if x.strip()],
                  "include_loved": bool(d.get("include_loved", True))}
            if dz["enabled"] and (dz["user"] or dz["playlists"]):
                self._progress("Comprobando Deezer…", 0.3)
                chk = fuentes.deezer_src.check(dz)
                warnings += chk["errors"]
                info["deezer"] = chk
            src["deezer"] = dz
        if "archivos" in p:
            a = p["archivos"] or {}
            folder = (a.get("folder") or "").strip()
            if a.get("enabled") and folder and not Path(folder).is_dir():
                warnings.append(f"No existe la carpeta {folder}")
            src["archivos"] = {"enabled": bool(a.get("enabled")), "folder": folder}
        mk = payload.get("mik")
        if isinstance(mk, dict):
            if "auto" in mk:
                self._cfg["rb_mik_auto"] = bool(mk["auto"])
            if "cues" in mk:
                self._cfg["rb_mik_cues"] = bool(mk["cues"])
            if mk.get("comment") in ("key_energy", "energy", "none"):
                self._cfg["rb_mik_comment"] = mk["comment"]
        q = payload.get("destinations") or {}
        if "rekordbox" in q:
            v = q["rekordbox"] or {}
            dst["rekordbox"] = {"enabled": bool(v.get("enabled"))}
            if "mik_auto" in v:
                self._cfg["rb_mik_auto"] = bool(v["mik_auto"])
            if v.get("mik_comment") in ("key_energy", "energy", "none"):
                self._cfg["rb_mik_comment"] = v["mik_comment"]
        if "traktor" in q:
            t = q["traktor"] or {}
            nml = (t.get("nml") or "").strip()
            if nml and not nml.lower().endswith(".nml"):
                warnings.append("El archivo de Traktor debe ser collection.nml")
                nml = ""
            dst["traktor"] = {"enabled": bool(t.get("enabled")), "nml": nml}
        for k in ("serato", "engine"):
            if k in q:
                v = q[k] or {}
                d = (v.get("dir") or "").strip()
                if d and not Path(d).is_dir():
                    warnings.append(f"No existe la carpeta {d}")
                    d = ""
                dst[k] = {"enabled": bool(v.get("enabled")), "dir": d}
        if "m3u" in q:
            m = q["m3u"] or {}
            dst["m3u"] = {"enabled": bool(m.get("enabled")), "folder": (m.get("folder") or "").strip()}
        old_folder = self._cfg.get("rekordbox_folder") or "BrainOrder"
        if "folder_name" in payload and (payload["folder_name"] or "").strip():
            self._cfg["rekordbox_folder"] = payload["folder_name"].strip()
        self._cfg["sources"], self._cfg["destinations"] = src, dst
        config.save(self._cfg)
        info["folder_rename"] = self._folder_renamed(old_folder)
        self._progress("Conexiones guardadas.", 1)
        return {"sources": self._sources_status(), "destinations": destinos.status(self._cfg),
                "warnings": warnings, "info": info, "folder_name": self._cfg.get("rekordbox_folder")}

    # ---------- asistente de primer uso ----------
    PRECONFIG = config.SUPPORT_DIR / "preconfig.json"

    def _preconfig(self):
        """Lo que elegiste en el instalador de Windows (carpetas y Client ID de Spotify): el asistente
        lo trae ya puesto. Se borra al terminar el asistente."""
        try:
            d = json.loads(self.PRECONFIG.read_text("utf-8-sig"))
            return {k: str(d.get(k) or "").strip() for k in ("dest_root", "inbox", "client_id")} if isinstance(d, dict) else None
        except Exception:
            return None

    def set_client_id(self, client_id):
        """Guarda solo el Client ID (paso de Spotify del asistente, antes de conectar)."""
        cid = (client_id or "").strip()
        if not re.fullmatch(r"[0-9a-fA-F]{32}", cid):
            return {"ok": False, "error": "El Client ID son 32 letras y números (cópialo de tu app en developer.spotify.com)."}
        if cid != self._cfg.get("client_id"):
            self._cfg["client_id"] = cid
            config.save(self._cfg)
        return {"ok": True, "connected": self._sp().connected}

    def setup_info(self):
        """Lo que el asistente puede sugerir: programas de DJ detectados y carpetas con música."""
        home = Path.home()
        music = home / "Music"
        cands = []
        skip = {"_Serato_", "Engine Library", "PioneerDJ", "rekordbox", "Ableton", "Audio Music Apps", "GarageBand"}
        for base in (music, home / "Downloads", home / "Desktop"):
            try:
                subs = [d for d in base.iterdir() if d.is_dir() and not d.name.startswith((".", "_")) and d.name not in skip]
            except OSError:
                continue
            for d in subs:
                n = 0
                for dirpath, dirnames, filenames in os.walk(d):
                    dirnames[:] = [x for x in dirnames if not x.startswith(".")]
                    n += sum(1 for f in filenames if os.path.splitext(f)[1].lower() in config.AUDIO_EXT)
                    if n >= 5000:
                        break
                if n:
                    cands.append({"path": str(d), "count": n, "capped": n >= 5000})
        cands.sort(key=lambda x: -x["count"])
        cfg_all = {**self._cfg, "destinations": {k: {"enabled": True} for k in destinos.DESTINATIONS}}
        found = {k: {"label": m.LABEL, "available": bool(m.available(cfg_all)) if k != "m3u" else False}
                 for k, m in destinos.DESTINATIONS.items()}
        pre = None if self._cfg.get("setup_done") else self._preconfig()
        return {"ok": True, "home": str(home), "music_dirs": cands[:20], "dj": found, "preconfig": pre,
                "packaged": os.environ.get("BRAINORDER_PACKAGED") == "1", "connected": self._sp().connected,
                "defaults": {"dest_root": self._cfg.get("dest_root"), "inbox": self._cfg.get("inbox"),
                             "library_roots": self._cfg.get("library_roots") or [],
                             "client_id": self._cfg.get("client_id", ""), "redirect_uri": self._cfg.get("redirect_uri")}}

    def finish_setup(self, payload):
        payload = payload or {}

        def run():
            dest = (payload.get("dest_root") or "").strip()
            inbox = (payload.get("inbox") or "").strip()
            if not dest or not inbox:
                raise SpotifyError("Elige la carpeta para tu música organizada y la de descargas.")
            self._progress("Creando carpetas…", 0.2)
            for d in (dest, inbox):
                Path(d).expanduser().mkdir(parents=True, exist_ok=True)
            res = self.save_settings({"dest_root": dest, "inbox": inbox, "client_id": payload.get("client_id", ""),
                                      "library_roots": [r for r in payload.get("library_roots") or []
                                                        if r and r not in (dest, inbox)],
                                      "include_liked": payload.get("include_liked", True)})
            if not res.get("ok"):
                raise SpotifyError(res.get("error"))
            self._progress("Guardando conexiones…", 0.5)
            out = self._apply_connections({"sources": payload.get("sources") or {},
                                           "destinations": payload.get("destinations") or {},
                                           "folder_name": payload.get("folder_name") or "BrainOrder"})
            self._cfg["setup_done"] = True
            config.save(self._cfg)
            try:
                self.PRECONFIG.unlink()
            except OSError:
                pass
            self._progress("¡Listo!", 1)
            st = self.get_state()
            return {**out, "state": st}
        return self._task(run, "setup", "Configuración inicial")

    def _fix_moved_downloads(self, journal, keep, rb):
        """Después de Organizar: las descargas que ya estaban en Rekordbox (u otro programa) quedan apuntando
        a su lugar nuevo. Las repetidas que se apartaron pasan a usar la copia que se queda."""
        moved = {a: b for a, b in journal}
        dup_dir = os.sep + "_duplicados" + os.sep
        path_change = {a: b for a, b in moved.items() if dup_dir not in b}
        retired = {a: b for a, b in moved.items() if dup_dir in b}
        final = (lambda p: path_change.get(p, p))
        dup_of = {a: final(keep[a]) for a in retired if a in keep}
        out = {}
        if rb:
            pc = {a: b for a, b in path_change.items() if a in rb}
            do = {a: k for a, k in dup_of.items() if a in rb}
            rt = {a: retired[a] for a in retired if a in rb and a not in do}
            pc.update(rt)  # repetida sin copia conocida: su entrada apunta a donde quedó (no se pierde)
            if pc or do:
                try:
                    self._progress("Corrigiendo rutas en Rekordbox…")
                    rekordbox_sync.backup()
                    out["rekordbox"] = unificar._rb_apply(pc, do, {a: retired[a] for a in do})
                except Exception as e:
                    config.log(f"Organizar: rutas en Rekordbox: {e!r}")
                    out["rekordbox_error"] = str(e)
        fixed, warn = self._dj_fix(path_change, dup_of)
        if fixed:
            out["otros"] = fixed
        if warn:
            out["warnings"] = warn
        return out

    def _folder_renamed(self, old):
        """Cambiaste el nombre de la carpeta de BrainOrder en los programas de DJ: se renombra en cada uno
        (las playlists siguen siendo las mismas). Los que estén abiertos se hacen cuando los cierres."""
        import carpeta_dj
        if not old or old == carpeta_dj.current(self._cfg):
            return None
        carpeta_dj.changed(self._cfg, old)
        return self._apply_folder_rename()

    def _apply_folder_rename(self, only=None):
        import carpeta_dj
        if not self._cfg.get("dj_folder_pending"):
            return None
        done, warn = carpeta_dj.apply(self._cfg, only)
        rb = done.get("rekordbox") or {}
        if rb.get("deleted_ids"):
            import rb_cambios
            rb_cambios.drop_ids(rb["deleted_ids"])
        if "rekordbox" in done:
            self._cfg["dj_folder_confirmed"] = self._cfg.get("rekordbox_folder")
            config.save(self._cfg)
            self._rb_rebase()
        if done:
            self._rb_state = None
            if hasattr(self, "_dj_stamp"):
                self._dj_stamp = {}  # releer las playlists de los programas con la carpeta nueva
        config.log(f"carpeta de BrainOrder renombrada: {done} {warn}")
        return {"done": {k: v.get("label") for k, v in done.items()}, "warnings": warn,
                "pending": [destinos.DESTINATIONS[k].LABEL for k in self._cfg.get("dj_folder_pending") or {}],
                "name": self._cfg.get("rekordbox_folder")}

    def _rb_link_known(self, state, analysis):
        """Playlists dentro de la carpeta de BrainOrder en Rekordbox que la foto no tiene pero que YA son de
        BrainOrder (las que agregaste desde Rekordbox y se movieron a la carpeta de su grupo, las que BrainOrder
        llevó a la carpeta, o una con el mismo nombre que una playlist de BrainOrder): entran a la foto solas.
        Antes salían para siempre como «Creaste la playlist» en «Cambios en Rekordbox». Las de verdad nuevas
        (ningún nombre de BrainOrder) y las vacías repetidas siguen saliendo para que decidas."""
        import rb_cambios
        from fuentes import carpetas as FC
        if not state:
            return 0
        base = rb_cambios.load_baseline()
        # las que tienen canciones primero: si hay una vacía repetida con el mismo nombre, la vacía es la que sale
        new = sorted((rid for rid in state if rid not in base), key=lambda r: -len(state[r].get("paths") or []))
        if not new:
            return 0
        by_ref = {}
        for e in FC.entries(self._cfg):
            if e.get("program") == "rekordbox" and e.get("ref") is not None:
                by_ref[str(e["ref"])] = FC.entry_pid(e)
        by_name = {}
        for p in analysis or []:
            by_name.setdefault(self._norm_name(p.get("name")), p["id"])
        # pid que ya tiene su playlist en la foto (y sigue en Rekordbox): no se le asigna una segunda
        taken = {b.get("pid") for rid, b in base.items() if b.get("pid") and rid in state}
        add = {}
        for rid in new:
            cur = state[rid]
            pid = by_ref.get(str(rid))
            if not pid:
                pid = by_name.get(self._norm_name(cur.get("name")))
                if pid in taken:
                    continue  # repetida (p. ej. una vacía con el mismo nombre): que decidas tú
            if not pid:
                continue
            taken.add(pid)
            add[rid] = {"pid": pid, "name": cur["name"], "paths": cur.get("paths") or []}
        if add:
            rb_cambios.merge_baseline(add)
            config.log(f"Rekordbox: {len(add)} playlist(s) que ya son de BrainOrder entran a la foto: "
                       + ", ".join(sorted(v["name"] for v in add.values()))[:400])
        return len(add)

    def _rb_rebase(self):
        """Las playlists de BrainOrder en Rekordbox que la foto no tenga (por ejemplo si antes dijiste
        «dejar así» cuando parecían borradas) vuelven a la foto: no son cambios tuyos."""
        import rb_cambios
        try:
            state = rb_cambios.read_state(self._cfg) or {}
        except Exception as e:
            config.log(f"foto de Rekordbox: {e!r}")
            return
        by_name = {p["name"]: p["id"] for p in self._analysis() or []}
        base = rb_cambios.load_baseline()
        add = {rid: {"pid": by_name[v["name"]], "name": v["name"], "paths": v["paths"]}
               for rid, v in state.items() if rid not in base and v["name"] in by_name}
        if add:
            rb_cambios.merge_baseline(add)
            # si antes pareció que las habías borrado y elegiste «solo en Rekordbox», eso ya no aplica
            back = {v["pid"] for v in add.values()}
            if set(self._cfg.get("rb_keep") or []) & back:
                with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                    self._cfg["rb_keep"] = [x for x in self._cfg.get("rb_keep") or [] if x not in back]
                config.save(self._cfg)

    def _dj_precheck(self, keys=None):
        """Antes de mover archivos: los programas de DJ que hay que corregir deben estar cerrados."""
        for k in keys or destinos.enabled_keys(self._cfg):
            m = destinos.DESTINATIONS[k]
            if k != "rekordbox" and m.running():
                raise TraktorError(f"{m.LABEL} está abierto. Ciérralo para que BrainOrder pueda corregir sus rutas.")

    def _dj_fix(self, moved, repoint=None):
        out, warn = {}, []
        try:
            import rb_cambios  # la foto de Rekordbox sigue a los archivos (no son cambios tuyos)
            rb_cambios.follow(moved={**(repoint or {}), **(moved or {})})
            from fuentes import carpetas as FC  # y las playlists de carpeta recuerdan la ruta nueva
            FC.remap(moved or {})
        except Exception as e:
            config.log(f"foto de Rekordbox: {e!r}")
        for k in destinos.enabled_keys(self._cfg):
            if k == "rekordbox":
                continue
            try:
                r = destinos.DESTINATIONS[k].fix_paths(self._cfg, moved, repoint)
                if r:
                    out[k] = r
            except Exception as e:
                warn.append(f"{destinos.DESTINATIONS[k].LABEL}: {e}")
                config.log(f"Corregir rutas en {k} falló: {e!r}")
        return out, warn

    def save_settings(self, s):
        # validar carpetas: descargas y playlists no pueden ser la misma ni estar una dentro de la otra
        new_inbox = Path((s.get("inbox") or self._cfg["inbox"]).strip()).expanduser()
        new_dest = Path((s.get("dest_root") or self._cfg["dest_root"]).strip()).expanduser()
        try:
            a, b = new_inbox.resolve(), new_dest.resolve()
            if a == b or a in b.parents or b in a.parents:
                return {"ok": False, "error": "La carpeta de descargas y la de playlists no pueden ser la misma "
                                              "ni estar una dentro de la otra. Elige otra."}
        except Exception:
            pass
        before = (self._cfg.get("inbox"), self._cfg.get("dest_root"), list(self._cfg.get("library_roots", [])))
        old_folder = self._cfg.get("rekordbox_folder") or "BrainOrder"
        renamed = None
        old_dest = self._cfg.get("dest_root")
        if old_dest and s.get("dest_root") and not os.path.isdir(old_dest) and new_dest.is_dir() and \
                estructura.same_folders(self._pl_folder_names(old_dest), new_dest):
            # es la misma carpeta con otro nombre (la renombraste): se corrigen todas las rutas, nada sale «nuevo»
            renamed = self._root_migrate(old_dest, str(new_dest))
        for k in ("client_id", "dest_root", "inbox", "liked_name", "rekordbox_folder"):
            if k in s and isinstance(s[k], str):
                self._cfg[k] = s[k].strip()
        if "include_liked" in s:
            self._cfg["include_liked"] = bool(s["include_liked"])
        if "library_roots" in s:
            roots = s["library_roots"]
            if isinstance(roots, str):
                roots = [r.strip() for r in roots.splitlines() if r.strip()]
            self._cfg["library_roots"] = roots
        config.save(self._cfg)
        after = (self._cfg.get("inbox"), self._cfg.get("dest_root"), list(self._cfg.get("library_roots", [])))
        res = {"ok": True, "inbox_count": self._inbox_signature()[1], "analysis": None, "root_renamed": renamed}
        if (self._cfg.get("rekordbox_folder") or "BrainOrder") != old_folder:
            res["folder_rename"] = self._folder_renamed(old_folder)
        if after != before:
            # cambiaron las carpetas: el vigilante toma la nueva como punto de partida (sin avisar de
            # todo lo que ya había) y los estados se recalculan en segundo plano
            self._inbox_sig = None
            self._inbox_n = (0.0, 0)
            self._inbox_path = self._cfg.get("inbox")

            def refresh():
                try:
                    if any(p.get("tracks") is not None for p in self._load_sp()["playlists"]):
                        self._build_analysis(light=True, quiet=True)
                    self._inbox_sig, n = self._inbox_signature()
                    self._emit_inbox(n, [])
                except Exception as e:
                    config.log(f"recalcular tras Ajustes: {e!r}")
            threading.Thread(target=refresh, daemon=True).start()
        return res

    # ---------- Spotify ----------
    def spotify_check(self, force=False):
        """Diagnóstico de Spotify: una sola consulta y el motivo exacto si algo falla.
        force=True: quita la pausa guardada y vuelve a preguntarle a Spotify."""
        try:
            r = self._sp().diagnose(bool(force))
        except Exception as e:
            r = {"state": "error", "msg": str(e)}
        config.log(f"Diagnóstico de Spotify: {r.get('state')} — {r.get('msg')}")
        return {"ok": True, **r, "paused": spotify_api.paused_until()}

    def connect(self):
        def run():
            me = self._sp().login()
            return {"user": me.get("display_name") or me.get("id")}
        return self._task(run, "connect", "Conectar Spotify")

    def disconnect(self):
        self._sp().logout()
        return {"ok": True}

    def set_foreign_choice(self, pid, choice):
        f = self._cfg.setdefault("foreign", {})
        if pid in f:
            f[pid]["choice"] = choice
            config.save(self._cfg)
        return {"ok": True}

    # ---------- análisis ----------
    # ---------- datos de Spotify en caché ----------
    def _load_sp(self):
        """Caché de Spotify: {"playlists": [{id, name, snapshot, analyzed_snapshot, tracks|None, liked?}], "foreign_ok": [...]}"""
        data = _read_json(CACHE_SPOTIFY, None) or {}
        pls = list(data.get("playlists") or [])
        if data.get("liked") is not None and not any(p.get("id") == "liked" for p in pls):  # caché antiguo
            pls.append({"id": "liked", "name": self._cfg.get("liked_name", "Me gusta"), "liked": True,
                        "tracks": data["liked"]})
        for p in pls:
            if p.get("tracks") is not None and "analyzed_snapshot" not in p:
                p["analyzed_snapshot"] = p.get("snapshot")
        return {"playlists": _once(pls), "foreign_ok": data.get("foreign_ok") or []}

    def _liked_meta(self, sp):
        """Me gusta no tiene «snapshot» en Spotify: se arma con el total y la fecha del último agregado."""
        try:
            d = sp.get("/me/tracks", {"limit": 1})
            total = d.get("total", 0)
            last = ((d.get("items") or [{}])[0] or {}).get("added_at") or ""
        except SpotifyPaused:
            raise
        except SpotifyError:
            total, last = None, ""
        return {"id": "liked", "name": self._cfg.get("liked_name", "Me gusta"), "liked": True,
                "snapshot": f"n{total}-{last}" if total is not None else None, "total": total}

    def _register_foreign(self, sp):
        known = self._cfg.setdefault("foreign", {})
        for f in sp.foreign:
            if f["id"] not in known:
                known[f["id"]] = {**f, "choice": "preguntar"}
            else:
                known[f["id"]].update(name=f["name"], owner=f["owner"], url=f["url"])
        config.save(self._cfg)
        return known

    def _compute(self, progress=None):
        """Cruce local de la caché de Spotify con tus archivos (sin red). Llamar con _state tomado."""
        sp_data = self._load_sp()
        # renombradas / eliminadas desde BrainOrder (mientras Spotify no lo confirme, o donde no se puede)
        names = self._cfg.get("playlist_names") or {}
        deleted = set(self._cfg.get("deleted_playlists") or [])
        # versiones anteriores tomaban los .txt de faltantes de BrainOrder como playlists exportadas: fuera
        if any(p.get("source") == "archivos" for p in sp_data["playlists"]):
            from fuentes import archivos as FA
            root = ((self._cfg.get("sources") or {}).get("archivos") or {}).get("folder")
            own = [p["id"] for p in sp_data["playlists"] if p.get("source") == "archivos" and p.get("file")
                   and FA.is_own(self._cfg, p["file"], root)]
            if own:
                self._update_sp(lambda d: d.update(playlists=[x for x in d["playlists"] if x["id"] not in set(own)]))
                rules = dict(self._cfg.get("rules") or {})
                if rules.get("playlist_order"):
                    rules["playlist_order"] = [x for x in rules["playlist_order"] if x not in set(own)]
                    self._cfg["rules"] = rules
                    config.save(self._cfg)
                sp_data = self._load_sp()
        if names or deleted:
            sp_data = {**sp_data,
                       "playlists": [{**p, "name": names.get(p["id"], p["name"])} for p in sp_data["playlists"]
                                     if p["id"] not in deleted],
                       "foreign_ok": [{**p, "name": names.get(p["id"], p["name"])} for p in sp_data.get("foreign_ok") or []
                                      if p["id"] not in deleted]}
        include_liked = self._cfg.get("include_liked")
        meta = {p["id"]: p for p in sp_data["playlists"]}
        rules = reglas.get(self._cfg)
        loaded = [p for p in sp_data["playlists"]
                  if p.get("tracks") is not None and (include_liked or p["id"] != "liked")
                  and not reglas.ignored(rules, p["id"])]
        loaded = [{**p, "name": self._cfg.get("liked_name", "Me gusta") if p["id"] == "liked" else p["name"]}
                  for p in loaded] + list(sp_data.get("foreign_ok", []))
        loaded = self._mirror_folders(loaded)  # subcarpetas como en Rekordbox
        result = biblioteca.analyze(loaded, self._cfg, progress, alt=deezer.targets())
        if self._rb_master() and destinos.DESTINATIONS["rekordbox"].enabled(self._cfg):
            if progress:
                progress("Poniendo el orden de Rekordbox…")
            try:
                import rb_cambios
                orden.apply(result, orden.order_map(rb_cambios.load_baseline()))  # un solo orden: el de Rekordbox
            except Exception as e:
                config.log(f"orden de Rekordbox: {e!r}")
        self._prune_folder_members(result, progress)
        self._drop_local_twins(result)
        if progress:
            progress("Juntando los datos de tus playlists…")
        deezer.add_links(result, offline=True)  # links ya conocidos
        by_id = {a["id"]: a for a in result}
        analysis = []
        for p in sp_data["playlists"]:
            if p["id"] == "liked" and not include_liked:
                continue
            a = by_id.get(p["id"])
            if a is None:  # todavía sin analizar, o ignorada en Reglas (se trata igual: no se toca)
                name = self._cfg.get("liked_name", "Me gusta") if p["id"] == "liked" else p["name"]
                a = {"id": p["id"], "name": name, "tracks": [], "pending": True, "liked": p["id"] == "liked",
                     "folder": p.get("folder") or self._mirror_folders([{"id": p["id"], "name": name}])[0].get("folder")
                     or str(biblioteca.resolve_folder(Path(self._cfg["dest_root"]), name)),
                     "ignored": reglas.ignored(rules, p["id"])}
            a["snapshot"] = p.get("snapshot")
            a["source"] = p.get("source") or fuentes.source_of(p["id"])
            a["url"] = p.get("url")
            a["analyzed_snapshot"] = p.get("analyzed_snapshot")
            a["total"] = p.get("total")
            a["created"], a["updated"], a["dated_by"] = self._pl_dates(p, a)
            origin = p.get("origin") or (self._cfg.get("playlist_origin") or {}).get(p["id"])
            if origin:
                a["origin"] = origin  # nació en ese programa de DJ: no se vuelve a copiar a él
            analysis.append(a)
        analysis += [a for a in result if a["id"] not in meta]  # playlists ajenas integradas
        return analysis

    @staticmethod
    def _loose(i):
        """Fila de una playlist de Spotify que Spotify NO tiene: solo archivo («dir:») o de otra plataforma («dz:»…).
        (Las «local:» sí están allá: son los archivos locales de Spotify.)"""
        i = str(i or "")
        return bool(i) and not i.startswith("local:") and not Api._SP_ID.fullmatch(i)

    @staticmethod
    def _same_take_rows(x, t, by_source=True):
        """¿Dos filas son la misma grabación? Mismo ISRC, o misma canción (o archivo) y la misma duración (±4 s; si una no
        la trae, vale). Dos versiones de distinta duración no: esas las decides tú."""
        if x.get("isrc") and t.get("isrc") and x["isrc"].upper() == t["isrc"].upper():
            return True
        a, b = x.get("duration_ms") or 0, t.get("duration_ms") or 0
        if a and b and abs(a - b) > plataforma.REC_TOL * 1000:
            return False
        return bool((by_source and x.get("source") and x["source"] == t.get("source")) or Api._song_keys(x) & Api._song_keys(t))

    @staticmethod
    def _drop_other_twins(a):
        """Playlist de Spotify donde se juntó una de Deezer: la misma grabación salía dos veces (la fila de Spotify y la de
        Deezer). Queda la de Spotify; si solo la otra tenía tu archivo, se lo pasa."""
        from fuentes import carpetas as FC
        rows = a.get("tracks") or []
        other = [r for r in rows if Api._loose(r.get("id")) and not str(r["id"]).startswith(FC.PREFIX)]
        if not other:
            return
        real, gone = [r for r in rows if Api._SP_ID.fullmatch(str(r.get("id") or ""))], set()
        for x in other:
            t = next((t for t in real if Api._same_take_rows(x, t)), None)
            if t is None:
                continue
            gone.add(x["id"])
            if x.get("source") and not t.get("source"):
                own = {k: t.get(k) for k in ("id", "name", "artists", "album", "duration_ms", "url", "isrc", "pos")}
                t.update({**x, **own})
        if gone:
            a["tracks"] = [r for r in rows if r.get("id") not in gone]
            for pos, r in enumerate(sorted(a["tracks"], key=lambda r: r.get("pos", 0))):
                r["pos"] = pos

    @staticmethod
    def _drop_local_twins(result):
        """En una playlist de Spotify, una canción «solo archivo» con el mismo archivo que otra fila es la misma: sale una."""
        from fuentes import carpetas as FC
        for a in result:
            if fuentes.source_of(a["id"]) != "spotify":
                continue
            Api._drop_other_twins(a)
            loc = [r for r in a.get("tracks") or [] if str(r.get("id") or "").startswith(FC.PREFIX) and r.get("source")]
            if not loc:
                continue
            real = {r["source"] for r in a["tracks"] if r.get("source") and not str(r.get("id") or "").startswith(FC.PREFIX)}
            rows = [r for r in a["tracks"] if not (str(r.get("id") or "").startswith(FC.PREFIX) and r.get("source") in real)]
            if len(rows) != len(a["tracks"]):
                a["tracks"] = rows
                for pos, r in enumerate(sorted(rows, key=lambda r: r.get("pos", 0))):  # las filas vienen agrupadas por estado
                    r["pos"] = pos

    def _prune_folder_members(self, result, progress=None):
        """Playlists de carpeta: una canción cuyo archivo borraste sigue en la playlist mientras exista otra
        copia en tu música. Si ya no hay ninguna copia, sale de la playlist (la borraste de verdad)."""
        from fuentes import carpetas as FC
        roots = [self._cfg.get("dest_root")] + list(self._cfg.get("library_roots") or [])
        if not all(r and os.path.isdir(r) for r in roots):
            return  # un disco desconectado: no se decide nada
        by_pid = {FC.entry_pid(e): e for e in FC.entries(self._cfg) if e.get("path")}
        mine = [a for a in result if a["id"] in by_pid]
        tick = _ticker(progress, "Revisando playlists de carpeta", len(mine))
        tick(0, force=True)
        for i, a in enumerate(mine, 1):
            tick(i, force=i == len(mine))
            e = by_pid.get(a["id"])
            if not e or not os.path.isdir(e["path"]):
                continue
            here = {FC.track_id(f) for f in FC.audio_files(e["path"])}
            gone, out = {}, set()
            for m in FC.members(a["id"]):
                tid = FC.track_id(m)
                if tid in here:
                    continue
                out.add(tid)  # recordada: ya no está en la carpeta (borrada o en otra carpeta)
                if not os.path.exists(m):
                    gone.setdefault(tid, []).append(m)
            for r in a.get("tracks") or []:
                if r.get("id") in out:
                    r["kept"] = True  # se usa la otra copia (como en Rekordbox)
            drop = {r["id"] for r in a.get("tracks") or [] if r.get("status") == "missing" and r.get("id") in gone}
            if drop:
                a["tracks"] = [r for r in a["tracks"] if r.get("id") not in drop]
                for pos, r in enumerate(a["tracks"]):
                    r["pos"] = pos
                FC.forget(a["id"], [m for t in drop for m in gone[t]])

                def put(data, pid=a["id"], drop=drop):
                    cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                    if cur is not None and cur.get("tracks") is not None:
                        cur["tracks"] = [t for t in cur["tracks"] if t.get("id") not in drop]
                        cur["total"] = len(cur["tracks"])
                self._update_sp(put)

    def folder_forget(self, pid, track_id):
        """Quitar de una playlist de carpeta una canción cuyo archivo ya no está en esa carpeta."""
        def run():
            from fuentes import carpetas as FC
            e0 = next((x for x in FC.entries(self._cfg) if FC.entry_pid(x) == pid), None)
            inside = {plataforma.path_key(f) for f in FC.audio_files(e0["path"])} if e0 and e0.get("path") else set()
            paths = [m for m in FC.members(pid) if plataforma.path_key(m) not in inside and FC.track_id(m) == track_id]
            if not paths:
                raise unificar.UnifyError("Esa canción está en la carpeta de la playlist: para quitarla, muévela a otra carpeta.")
            FC.forget(pid, paths)
            e = next((x for x in FC.entries(self._cfg) if FC.entry_pid(x) == pid), None)
            if e:
                meta = next((m for m in FC.list_playlists(self._cfg) if m["id"] == pid), None)
                if meta:
                    tracks = FC.tracks(self._cfg, meta)

                    def put(data):
                        cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                        if cur is not None:
                            cur.update(meta, tracks=tracks, analyzed_snapshot=meta["snapshot"])
                    self._update_sp(put)
            return {"analysis": self._build_analysis(light=True)}
        return self._task(run, f"forget:{pid}", "Quitar de la playlist")

    def _pl_dates(self, p, a):
        """(creada, última canción agregada, de dónde salió la fecha). Spotify no da la fecha de creación de una
        playlist: se usa cuándo se agregó su primera canción; si no se sabe, cuándo se creó su carpeta."""
        dates = [t.get("added_at") for t in p.get("tracks") or [] if t.get("added_at")]
        if dates:
            return min(dates)[:10], max(dates)[:10], "canciones"
        if p.get("first_added"):
            return p["first_added"][:10], None, "canciones"
        folder = p.get("folder") or a.get("folder")
        try:
            st = os.stat(folder)
        except (OSError, TypeError):
            return None, None, None
        import datetime as _dt
        born = getattr(st, "st_birthtime", None) or min(st.st_ctime, st.st_mtime)
        day = lambda x: _dt.datetime.fromtimestamp(x).strftime("%Y-%m-%d")
        return day(born), day(st.st_mtime), "carpeta"

    def _attach_reports(self, analysis):
        for pl in analysis:
            txt = Path(pl["folder"]) / reportes.TXT_NAME
            pl["report"] = str(txt) if txt.exists() else None

    def _build_analysis(self, focus=None, light=False, quiet=False):
        """Cruza la caché de Spotify con tus archivos y guarda el análisis.
        focus: ids de playlists a las que se les buscan links de Deezer y se les escribe el .txt
               (None = todas). light=True: solo cruce local (rápido).
        Con varias tareas a la vez: el cruce y la escritura van con candado (tramos cortos) y la
        búsqueda en Deezer (lenta, por red) va sin candado, así no frena a las demás."""
        prog = None if quiet else self._progress
        if light:
            with self._state:
                a = self._compute(prog)
                if prog:
                    prog("Guardando el análisis…")
                self._links_check(a)
                self._mark_waiting(a)
                self._attach_reports(a)
                return self._save_analysis(a)
        self._sub_stage(0.0, 0.45)
        with self._state:
            a = self._compute(prog)
        rows = [r for pl in a if not pl.get("pending") and (focus is None or pl["id"] in focus)
                for r in pl["tracks"] if r["status"] == "missing"]
        self._sub_stage(0.45, 0.95)
        deezer.add_links([{"tracks": rows}], prog, maybe_have=biblioteca.maybe_have)
        self._sub_stage(0.95, 1.0)
        with self._state:
            self._progress("Guardando y escribiendo la lista de faltantes…", 0)
            if rows:  # mientras se buscaba en Deezer pudo llegar música: re-cruce con los archivos de ahora
                a = self._compute(None)
            self._links_check(a)
            self._mark_waiting(a)
            reportes.write_reports([p for p in a if focus is None or p["id"] in focus], self._cfg)
            self._attach_reports(a)
            self._progress(None, 1)
            return self._save_analysis(a)

    # ---------- analizar ----------
    def list_playlists(self):
        """Trae solo la lista de tus playlists (sin canciones). Rápido."""
        def run():
            if self._spotify_on():
                try:
                    self._queue_first()  # lo pendiente primero
                except Exception as e:
                    config.log(f"pendientes antes de cargar playlists: {e!r}")
            self._progress("Leyendo la lista de tus playlists…")
            metas, warnings, known, spotify_ok = self._list_all_sources()
            fresh = self._sp_find([m for m in metas if m.get("source") == "spotify"]) if spotify_ok else []

            def merge(data):
                old = {p["id"]: p for p in data["playlists"]}
                new = []
                for m in metas:
                    o = old.get(m["id"]) or {}
                    new.append({**m, "tracks": o.get("tracks"), "analyzed_snapshot": o.get("analyzed_snapshot"),
                                **({"first_added": o["first_added"]} if o.get("first_added") else {})})
                if not spotify_ok:  # Spotify apagado o sin conexión: se conserva lo que ya había
                    new = [p for p in data["playlists"] if fuentes.source_of(p["id"]) == "spotify"] + new
                data["playlists"] = new
            self._update_sp(merge)
            analysis = self._build_analysis(light=True)
            self._progress(f"{len(metas)} playlists. Elige una y dale Analizar, o Analizar todo.")
            if fresh:  # las nuevas se leen enseguida (aparte) y sale el aviso con lo que falta por descargar
                threading.Thread(target=self._sp_read_new, args=(fresh,), daemon=True).start()
            return {"analysis": analysis, "foreign": known, "warnings": warnings,
                    "ask_foreign": [pid for pid, f in known.items() if f.get("choice") == "preguntar"]}
        return self._task(run, "list", "Cargar playlists")

    def _list_all_sources(self):
        """Metadatos de las playlists de todas las fuentes activas. -> (metas, avisos, ajenas, spotify_ok)"""
        metas, warnings, known, spotify_ok = [], [], self._cfg.get("foreign", {}), False
        if self._spotify_on():
            try:
                sp = self._sp()
                own = sp.list_mine()
                metas += [{**m, "source": "spotify"} for m in own]
                if self._cfg.get("include_liked"):
                    metas.append({**self._liked_meta(sp), "source": "spotify"})
                known = self._register_foreign(sp)
                spotify_ok = True
            except SpotifyPaused as e:
                warnings.append(str(e))  # se conserva la lista de Spotify que ya había
        for k, m in fuentes.SOURCES.items():
            if not m.enabled(self._cfg):
                continue
            try:
                metas += m.list_playlists(self._cfg, self._progress)
            except Exception as e:
                warnings.append(f"{m.LABEL}: {e}")
                config.log(f"Fuente {k} falló: {e!r}")
        if not spotify_ok and not any(m.enabled(self._cfg) for m in fuentes.SOURCES.values()) \
                and not spotify_api.paused_until():
            raise SpotifyError("No hay ninguna fuente activa. Conecta Spotify o activa Deezer / archivos en Conexiones.")
        return metas, warnings, known, spotify_ok

    def _read_tracks(self, entry):
        """Canciones de una playlist desde su fuente."""
        src = entry.get("source") or fuentes.source_of(entry["id"])
        if src == "spotify":
            sp = self._sp()
            if entry["id"] == "liked":
                entry.update(self._liked_meta(sp))
                return sp.liked(self._progress)
            return self._with_pending(entry["id"], sp.playlist_tracks(entry["id"], self._progress, entry.get("total")))
        m = fuentes.SOURCES[src]
        return m.tracks(self._cfg, entry, self._progress)

    @staticmethod
    def _song_keys(t):
        """Artista + título para saber si dos filas son la misma canción (cualquiera de sus artistas, o todos juntos)."""
        arts, title = t.get("artists") or [], biblioteca.norm(t.get("name") or "")
        return {biblioteca.norm(a) + "|" + title for a in [*arts, ", ".join(arts)] if a} or {"|" + title}

    def _with_pending(self, pid, tracks):
        """Suma lo que esta playlist tiene en BrainOrder y Spotify no: las canciones de una fusión que todavía no recibió
        (cola en pausa) y las que solo tienes como archivo porque Spotify no las encontró. Estas últimas se perdían al
        volver a leer la playlist (y el siguiente Organizar las quitaba de Rekordbox)."""
        import cola_spotify
        from fuentes import carpetas as FC
        if tracks is None:
            return tracks
        extra = cola_spotify.pending_tracks(pid)
        cur = next((p for p in self._load_sp()["playlists"] if p["id"] == pid), None) or {}
        # las de otra plataforma (una playlist de Deezer que juntaste) tampoco están allá: también se quedan
        extra = list(extra) + [t for t in cur.get("tracks") or []
                               if self._loose(t.get("id")) and not str(t["id"]).startswith(FC.PREFIX)
                               and not any(self._same_take_rows(t, x) for x in tracks if self._SP_ID.fullmatch(str(x.get("id") or "")))]
        old = [t for t in cur.get("tracks") or [] if str(t.get("id") or "").startswith(FC.PREFIX)]
        if old:
            now = set().union(*(self._song_keys(t) for t in tracks)) if tracks else set()
            extra = list(extra) + [t for t in old if not (self._song_keys(t) & now)]
        if not extra:
            return tracks
        have, out = {t.get("id") for t in tracks}, list(tracks)
        for t in extra:
            if t.get("id") not in have:
                have.add(t.get("id"))
                out.append(t)
        return out

    def analyze_playlist(self, pid):
        """Lee de Spotify SOLO esta playlist y la cruza con tus archivos."""
        def run():
            if reglas.ignored(reglas.get(self._cfg), pid):
                raise SpotifyError("Esta playlist está ignorada en Reglas. Actívala allí para analizarla.")
            entry = dict(next((p for p in self._load_sp()["playlists"] if p["id"] == pid), None) or {})
            if not entry:
                raise SpotifyError("No encontré esa playlist. Dale a ⟳ para recargar la lista.")
            src = entry.get("source") or fuentes.source_of(pid)
            label = "Spotify" if src == "spotify" else fuentes.SOURCES[src].LABEL
            self._set_stage(0, 40)
            self._progress(f"Leyendo «{entry['name']}» de {label}…", 0)
            if src == "spotify" and not self._sp().connected:
                raise SpotifyError("Spotify no está conectado. Conéctalo para leer esta playlist.")
            if src == "spotify":
                q_done, q_left = self._queue_first()  # lo pendiente primero
                if q_left and spotify_api.paused_until():
                    raise SpotifyPaused(f"Spotify se pausó haciendo tus pendientes (quedan {q_left}). "
                                        "La leo cuando termine la pausa.")
                entry = dict(next((p for p in self._load_sp()["playlists"] if p["id"] == pid), None) or entry)
            tracks = self._read_tracks(entry)

            def put(data):  # guardar sobre la caché MÁS RECIENTE (otra tarea pudo cambiarla)
                cur = next((p for p in data["playlists"] if p["id"] == pid), None)
                if cur is None:
                    cur = {k: v for k, v in entry.items() if k != "tracks"}
                    data["playlists"].append(cur)
                cur.update({k: v for k, v in entry.items() if k in ("snapshot", "total", "name")})
                cur["tracks"] = tracks
                cur["analyzed_snapshot"] = cur.get("snapshot")
            self._update_sp(put)
            self._set_stage(40, 100)
            analysis = self._build_analysis(focus={pid})
            self._set_stage(0, 100, send=False)
            self._progress(f"«{entry['name']}» analizada.", 1)
            return {"analysis": analysis}
        name = next((p.get("name") for p in self._load_sp()["playlists"] if p["id"] == pid), "playlist")
        return self._task(run, f"analyze:{pid}", f"Analizar «{name}»")

    def analyze(self):
        """Analizar todo: todas tus playlists y Me gusta."""
        def run():
            self._set_stage(0, 45)
            rules = reglas.get(self._cfg)
            playlists, foreign_ok, warnings = [], None, []
            known = self._cfg.get("foreign", {})
            spotify_ok = self._spotify_on()
            if spotify_ok:
              try:
                q_done, q_left = self._queue_first()  # lo pendiente va ANTES de gastar consultas leyendo
                if q_done:
                    warnings.append(f"Primero pasé {q_done} pendiente(s) a Spotify.")
                if q_left and spotify_api.paused_until():
                    raise SpotifyPaused(f"Spotify se pausó haciendo tus pendientes (quedan {q_left}). "
                                        "Tus playlists se leen cuando termine la pausa; mientras tanto uso lo último que leí.")
                sp = self._sp()
                self._sub_stage(0, 0.7)
                cached = {p["id"]: {"snapshot": p.get("analyzed_snapshot"), "tracks": p.get("tracks"),
                                    "first_added": p.get("first_added")}
                          for p in self._load_sp()["playlists"]}
                playlists = [{**p, "source": "spotify"} for p in sp.my_playlists(self._progress, cached)]
                for p in playlists:
                    p["analyzed_snapshot"] = p.get("snapshot")
                    p["tracks"] = self._with_pending(p["id"], p.get("tracks"))
                    if p.get("error"):
                        warnings.append(f"Spotify «{p['name']}»: {p.pop('error')} (se mantiene lo último que leí)")
                if self._cfg.get("include_liked"):
                    lm = {**self._liked_meta(sp), "source": "spotify"}
                    old = cached.get("liked") or {}
                    if lm["snapshot"] and old.get("tracks") is not None and old.get("snapshot") == lm["snapshot"]:
                        lm["tracks"] = old["tracks"]  # Me gusta no cambió: no se vuelve a leer entera
                    else:
                        lm["tracks"] = sp.liked(self._progress)
                    lm["analyzed_snapshot"] = lm["snapshot"]
                    playlists.append(lm)
                known = self._register_foreign(sp)
                foreign_ok = []
                for pid, f in known.items():
                    if f.get("choice") != "integrar":
                        continue
                    self._progress(f"Intentando leer playlist ajena: {f['name']}")
                    tracks = sp.try_foreign(pid)
                    if tracks:
                        f["status"] = "integrada"
                        foreign_ok.append({"id": pid, "name": f["name"], "tracks": tracks})
                    else:
                        f["status"] = "pendiente"  # Spotify no deja leerla: hay que copiarla a una propia
                config.save(self._cfg)
              except SpotifyPaused as e:
                # Spotify en pausa: se sigue con lo último leído (y con Deezer, archivos y tu música)
                warnings.append(str(e))
                spotify_ok, playlists, foreign_ok = False, [], None
            # otras fuentes (Deezer, archivos)
            self._sub_stage(0.7, 1.0)
            others = []
            for k, m in fuentes.SOURCES.items():
                if not m.enabled(self._cfg):
                    continue
                try:
                    metas = m.list_playlists(self._cfg, self._progress)
                except Exception as e:
                    warnings.append(f"{m.LABEL}: {e}")
                    continue
                for i, meta in enumerate(metas):
                    if meta.get("error") or reglas.ignored(rules, meta["id"]):
                        others.append({**meta, "tracks": None})
                        continue
                    try:
                        tr = m.tracks(self._cfg, meta, None)
                        self._progress(f"{m.LABEL}: {meta['name']}", (i + 1) / max(1, len(metas)))
                        others.append({**meta, "tracks": tr, "analyzed_snapshot": meta.get("snapshot")})
                    except Exception as e:
                        warnings.append(f"{m.LABEL} «{meta['name']}»: {e}")
                        others.append({**meta, "tracks": None})
            if not spotify_ok and not any(m.enabled(self._cfg) for m in fuentes.SOURCES.values()) \
                    and not spotify_api.paused_until():
                raise SpotifyError("No hay ninguna fuente activa. Conecta Spotify o activa Deezer / archivos en Conexiones.")

            fresh = self._sp_find(playlists) if spotify_ok else []

            def put(data):
                old = {p["id"]: p for p in data["playlists"]}
                for p in playlists + others:  # lo que no se pudo leer conserva lo guardado
                    o = old.get(p["id"]) or {}
                    if p.get("tracks") is None and o.get("tracks") is not None:
                        p["tracks"], p["analyzed_snapshot"] = o["tracks"], o.get("analyzed_snapshot")
                keep = [] if spotify_ok else [p for p in data["playlists"] if fuentes.source_of(p["id"]) == "spotify"]
                data["playlists"] = (playlists if spotify_ok else keep) + others
                if foreign_ok is not None:
                    data["foreign_ok"] = foreign_ok
            self._update_sp(put)
            self._set_stage(45, 100)
            analysis = self._build_analysis()
            self._sp_announce([m["id"] for m in fresh], analysis)
            self._set_stage(0, 100, send=False)
            self._progress("Análisis listo.", 1)
            return {"analysis": analysis, "foreign": known, "warnings": warnings,
                    "ask_foreign": [pid for pid, f in known.items() if f.get("choice") == "preguntar"]}
        return self._task(run, "analyze:all", "Analizar todo")

    # ---------- playlists nuevas en Spotify -> aviso con lo que falta por descargar ----------
    def _sp_watch_info(self):
        return {**vigia_spotify.options(self._cfg), "last": getattr(self, "_sp_last", None),
                "choices": list(vigia_spotify.EVERY), "can_notify": plataforma.IS_MAC or plataforma.IS_WIN}

    def _sp_find(self, metas):
        """Playlists tuyas de Spotify que BrainOrder no conocía. Llamar ANTES de guardarlas en la caché."""
        self._sp_last = time.time()
        cached = [p["id"] for p in self._load_sp()["playlists"] if fuentes.source_of(p["id"]) == "spotify"]
        try:
            return vigia_spotify.find([m for m in metas if m["id"] != "liked"], [i for i in cached if i != "liked"],
                                      self._cfg.get("deleted_playlists") or [])
        except OSError as e:
            config.log(f"playlists nuevas de Spotify: {e!r}")
            return []

    def _sp_announce(self, pids, analysis):
        """Avisa (en la ventana y con una notificación del sistema) de las playlists nuevas ya leídas."""
        by = {p["id"]: p for p in analysis or []}
        items, later = [], []
        for pid in pids:
            p = by.get(pid)
            if not p or p.get("pending"):
                later.append(pid)
                continue
            if p.get("ignored"):
                continue
            rows = p.get("tracks") or []
            items.append({"id": pid, "name": p["name"], "total": len(rows),
                          "missing": sum(1 for r in rows if r["status"] == "missing"),
                          "inbox": sum(1 for r in rows if r["status"] == "inbox")})
        if later:
            vigia_spotify.retry(later)
        if not items:
            return items
        vigia_spotify.add(items)
        focused = False
        if self._window:
            try:
                self._window.evaluate_js(f"window.onSpotifyNew && onSpotifyNew({json.dumps(items)})")
                focused = bool(self._window.evaluate_js("document.hasFocus()"))
            except Exception as e:
                config.log(f"aviso de playlists nuevas: {e!r}")
        if vigia_spotify.options(self._cfg)["system"] and not focused:
            n = sum(x["missing"] for x in items)
            what = "No te falta ninguna canción." if not n else \
                "1 canción por descargar." if n == 1 else f"{n} canciones por descargar."
            title = f"Playlist nueva: {items[0]['name']}" if len(items) == 1 else f"{len(items)} playlists nuevas en Spotify"
            threading.Thread(target=vigia_spotify.notify, args=(title, what), daemon=True).start()
        return items

    def _sp_read_new(self, fresh):
        """Lee las canciones de las playlists nuevas, las cruza con tu música y avisa."""
        todo = fresh[:vigia_spotify.MAX_ROUND]

        def run():
            sp, got = self._sp(), []
            self._set_stage(0, 60)
            for i, m in enumerate(todo):
                self._progress(f"Leyendo «{m['name']}»…", i / len(todo))
                try:
                    tracks = sp.playlist_tracks(m["id"], None, m.get("total"))
                except SpotifyPaused:
                    if not got:
                        raise
                    break  # las que faltan siguen sin conocerse: se leen en la próxima revisión
                except SpotifyError as e:
                    config.log(f"playlist nueva «{m['name']}»: {e}")
                    continue
                got.append({**m, "source": "spotify", "tracks": tracks, "analyzed_snapshot": m.get("snapshot")})
            if not got:
                return {"items": []}

            def put(data):
                new = {p["id"]: p for p in got}
                have = {p["id"] for p in data["playlists"]}
                for p in data["playlists"]:
                    if p["id"] in new:
                        p.update(new[p["id"]])
                data["playlists"] = [p for i, p in new.items() if i not in have] + data["playlists"]
            self._update_sp(put)
            self._set_stage(60, 100)
            ids = [p["id"] for p in got]
            analysis = self._build_analysis(focus=set(ids))
            self._set_stage(0, 100, send=False)
            return {"items": self._sp_announce(ids, analysis)}
        return self._task(run, "spotify_new", "Playlists nuevas de Spotify")

    def spotify_check_new(self, auto=False):
        """Pregunta a Spotify si hay playlists nuevas (solo la lista: pocas consultas). auto: lo llama el vigilante."""
        def look():
            sp = self._sp()
            metas = sp.list_mine()
            if auto and self._running:  # empezó otra tarea (puede estar creando una playlist): en un momento se repite
                return None
            self._register_foreign(sp)
            return self._sp_find(metas)
        if not self._spotify_on():
            return {"ok": False, "error": "Conecta Spotify para revisar si hay playlists nuevas."}
        out = {"fresh": look()} if auto else self._task(lambda: {"fresh": look()}, "spotify_look", "Buscar playlists nuevas")
        fresh = out.pop("fresh", None)
        if out.get("ok") is False:
            return out
        if fresh:
            r = self._sp_read_new(fresh)
            if not r.get("ok"):
                return r
            out["items"] = r.get("items") or []
        return {"ok": True, "items": [], **out, "busy": fresh is None, "watch": self._sp_watch_info()}

    def spotify_watch_set(self, opts):
        """Aviso de playlists nuevas: {on, every (minutos), system (notificación del sistema)}."""
        with config.CFG_LOCK:
            cur = {**vigia_spotify.options(self._cfg), **{k: v for k, v in (opts or {}).items() if k in vigia_spotify.DEFAULTS}}
            self._cfg["spotify_watch"] = vigia_spotify.options({"spotify_watch": cur})
            config.save(self._cfg)
        return {"ok": True, "watch": self._sp_watch_info()}

    def spotify_notify_test(self):
        ok = vigia_spotify.notify("BrainOrder", "Así te aviso cuando haya una playlist nueva en Spotify.")
        return {"ok": ok, "error": None if ok else "No pude mostrar la notificación del sistema."}

    def spotify_news_seen(self, pid=None):
        vigia_spotify.seen(pid)
        return {"ok": True, "news": vigia_spotify.load()["news"]}

    def _watch_spotify(self):
        """Al abrir y luego cada N minutos (Ajustes; 30 por defecto) mira si creaste playlists en Spotify."""
        wait = 25
        while True:
            time.sleep(20)
            wait -= 20
            opts = vigia_spotify.options(self._cfg)
            wait = min(wait, opts["every"] * 60)
            if wait > 0 or not opts["on"] or not self._cfg.get("setup_done"):
                continue
            try:
                if self._running or spotify_api.paused_until() or spotify_api.down_until() or not self._spotify_on():
                    continue  # se vuelve a mirar en 20 s, sin gastar consultas
                r = self.spotify_check_new(auto=True)
                wait = 60 if r.get("busy") else opts["every"] * 60
            except Exception as e:
                wait = 300  # sin internet o Spotify fallando: se reintenta en 5 min
                config.log(f"vigilante de playlists de Spotify: {e!r}")

    # ---------- reglas ----------
    def _roots(self):
        out = []
        for r in [self._cfg.get("dest_root"), self._cfg.get("inbox")] + list(self._cfg.get("library_roots") or []):
            if r and r not in out:
                out.append(r)
        return out

    def preview_rules(self, rules):
        """«Probar»: cuántos archivos quedan fuera con estas reglas (no guarda nada)."""
        r, errs = reglas.clean(rules or {})

        def run():
            ex = reglas.Excluder(r)
            roots = self._roots()
            out, total_in, total_out, sample = [], 0, 0, []
            for i, root in enumerate(roots):
                self._progress(f"Revisando {Path(root).name}…", i / max(1, len(roots)))
                if not Path(root).is_dir():
                    out.append({"root": root, "exists": False, "in": 0, "out": 0})
                    continue
                n_in = n_out = 0
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                    dir_out = ex.dir_excluded(dirpath) if dirpath != root else False
                    for fn in filenames:
                        if fn.startswith(".") or Path(fn).suffix.lower() not in config.AUDIO_EXT:
                            continue
                        p = os.path.join(dirpath, fn)
                        if dir_out or ex.file_excluded(p, biblioteca.duration):
                            n_out += 1
                            if len(sample) < 12:
                                sample.append(p)
                        else:
                            n_in += 1
                out.append({"root": root, "exists": True, "in": n_in, "out": n_out})
                total_in += n_in
                total_out += n_out
            biblioteca.save_durations()
            return {"roots": out, "in": total_in, "out": total_out, "sample": sample, "warnings": errs}
        return self._task(run, "rules_preview", "Probar reglas")

    def save_rules(self, rules):
        r, errs = reglas.clean(rules or {})

        def run():
            self._cfg["rules"] = r
            config.save(self._cfg)
            self._inbox_sig = None
            self._inbox_n = (0.0, 0)
            analysis = None
            if any(p.get("tracks") is not None for p in self._load_sp()["playlists"]):
                self._progress("Aplicando las reglas a tu música…", 0)
                analysis = self._build_analysis(light=True)
                with self._state:
                    reportes.write_reports(analysis, self._cfg)
            self._progress("Reglas guardadas.", 1)
            return {"rules": r, "warnings": errs, "analysis": analysis,
                    "inbox_count": self._inbox_signature()[1]}
        return self._task(run, "rules", "Aplicar reglas")

    # ---------- organizar ----------
    def organize(self, targets=True, pid=None, extra=None):
        label = "Organizar" + (f" «{next((p['name'] for p in (self._analysis() or []) if p['id'] == pid), '')}»" if pid else " descargas")
        """Organiza todo, o solo una playlist (pid).
        extra (solo en el general): {"groups": [nombres de subcarpetas de descargas],
                                     "files": [{"src", "dest"}]} para descargas sin playlist.
        extra["mirror"]: True = también mudar carpetas (viste cuántos archivos son); False = no; sin decirlo, solo si son
        pocos (MIRROR_BIG)."""
        mirror_ok = (extra or {}).get("mirror")
        def run():
            # mientras se mueven archivos, nadie más cruza ni guarda (sus resultados quedarían viejos)
            with self._state:
                self._set_stage(0, 50)
                sp_data = self._load_sp()
                analysis = self._analysis() or []
                mirror = None
                if not pid and analysis:
                    # primero las carpetas quedan como en Rekordbox (así lo nuevo ya cae en su subcarpeta)
                    try:
                        if self._cfg.get("root_repoint"):
                            self._root_repoint(have_lock=True)
                        changed = self._rb_tree_refresh()
                        if changed or self._mirror_stale(analysis):
                            analysis = self._build_analysis(light=True)
                        if self._mirror_on() and mirror_ok is not False:
                            mirror = self._mirror_apply(analysis, None if mirror_ok else self.MIRROR_BIG)
                            if mirror and not mirror.get("held"):
                                analysis = self._build_analysis(light=True)
                    except Exception as e:
                        config.log(f"carpetas como en Rekordbox: {e!r}")
                        mirror = {"error": str(e)}
                subset = [p for p in analysis if p["id"] == pid] if pid else analysis
                if pid and not subset:
                    raise SpotifyError("No encontré esa playlist.")
                # descargas que YA usas en Rekordbox (por ejemplo en una playlist que armaste allá): al moverlas
                # hay que corregir su ruta en Rekordbox, o quedarían «perdidas» allá
                _pl = organizador.plan(subset) if subset else None  # una sola vez (recorre todas las canciones)
                moving = (set(_pl[0]) | set(_pl[1])) if _pl else set()
                if extra and not pid:
                    inbox_p = Path(self._cfg["inbox"])
                    for name in extra.get("groups") or []:
                        moving |= {str(p) for p in (inbox_p / name).rglob("*") if p.is_file()}
                    moving |= {it.get("src") for it in extra.get("files") or [] if it.get("src")}
                rb = set()
                if moving and destinos.DESTINATIONS["rekordbox"].available(self._cfg):
                    rb = unificar.rb_paths(self._progress) or set()
                    if any(p in rb for p in moving) and rekordbox_sync.rekordbox_running():
                        raise rekordbox_sync.RekordboxError(
                            "Rekordbox está abierto y algunas descargas ya están en tu librería de Rekordbox: ciérralo y vuelve "
                            "a Organizar (así se corrigen sus rutas allá y no quedan perdidas).")
                if moving:
                    self._dj_precheck()
                keep = organizador.keepers(subset) if subset else {}
                files = organizador.organize(subset, self._cfg, self._progress) if subset else \
                    {"moved": 0, "duplicates": 0, "errors": []}
                extra_res = None
                if extra and not pid:
                    inbox = Path(self._cfg["inbox"]).resolve()
                    dest_root = Path(self._cfg["dest_root"])
                    groups = []
                    for name in extra.get("groups") or []:
                        folder = (inbox / name).resolve()
                        if folder.parent == inbox and folder.is_dir() and not name.startswith("_"):
                            groups.append((str(folder), str(biblioteca.resolve_folder(dest_root, name.strip()))))
                    sel = []
                    for it in extra.get("files") or []:
                        src, dest = Path(it.get("src", "")).resolve(), Path(it.get("dest", ""))
                        if inbox in src.parents and src.is_file() and dest.is_dir():
                            sel.append((str(src), str(dest)))
                    if groups or sel:
                        import carpetas_nuevas
                        for _src, d in groups:  # carpetas que crea BrainOrder al organizar: no preguntar por ellas
                            carpetas_nuevas.mark(d, known=True)
                        extra_res = organizador.move_unmatched(groups, sel, self._cfg, self._progress)
                ask = files.pop("conflicts", []) + ((extra_res or {}).pop("conflicts", []) if extra_res else [])
                self._name_ask(ask)
                files["ask"] = len(ask)
                journal = files.pop("journal", []) + ((extra_res or {}).pop("journal", []) if extra_res else [])
                # cuál copia se queda por cada descarga apartada (la que decidió Organizar, no la del análisis)
                dup_of = {**files.pop("dup_of", {}), **((extra_res or {}).pop("dup_of", {}) if extra_res else {})}
                keep = {**keep, **dup_of}
                where = dict(journal)
                op_id = historial.record("organize", label, journal,
                                         {"dup_of": {where[a]: k for a, k in dup_of.items() if a in where}})
                files["dj_paths"] = self._fix_moved_downloads(journal, keep, rb)
                if not sp_data["playlists"] or not analysis:
                    self._inbox_sig = None
                    self._inbox_n = (0.0, 0)
                    return {"files": files, "extra": extra_res, "rekordbox": None, "rekordbox_error": None,
                            "analysis": analysis or None, "op_id": op_id, "mirror": mirror}
                self._progress("Re-escaneando tu música…")
                self._set_stage(50, 85)
                analysis = self._build_analysis(light=True)
                try:  # nombres con «\\» («Axwell /\\ Ingrosso»): Rekordbox no los encuentra
                    ops = organizador.rename_ops([p for p in analysis if not pid or p["id"] == pid])
                    if ops and self._relocate_ops(ops, f"Quitar «\\» del nombre de {len(ops)} archivo(s)").get("changes"):
                        analysis = self._build_analysis(light=True)
                except Exception as e:
                    config.log(f"nombres con barra invertida: {e!r}")
            self._set_stage(85, 100)
            # programas de DJ: True = todos los activos; lista = los marcados en la ventana
            keys = destinos.enabled_keys(self._cfg) if targets is True else \
                [k for k in (targets or []) if k in destinos.enabled_keys(self._cfg)]
            dj, target = {}, ([p for p in analysis if p["id"] == pid] if pid else analysis)
            rb_auto = None
            ren = self._apply_folder_rename(keys)  # si cambiaste el nombre de la carpeta: renombrarla antes
            for j, k in enumerate(keys):
                m = destinos.DESTINATIONS[k]
                self._sub_stage(j / len(keys), (j + 1) / len(keys))
                if k in (self._cfg.get("dj_folder_pending") or {}):  # no crear otra carpeta: primero renombrarla
                    dj[k] = {"label": m.LABEL, "error": f"falta renombrar su carpeta «{self._cfg['dj_folder_pending'][k]}»"
                                                      f" a «{self._cfg.get('rekordbox_folder')}» (ciérralo y vuelve a Organizar)."}
                    continue
                try:
                    cfg_k = self._cfg
                    if k == "rekordbox":
                        import rb_cambios
                        # Rekordbox manda: primero pasa a BrainOrder lo que cambiaste allá (así no se pisa)
                        try:
                            auto = rb_auto = self._rb_auto()
                        except Exception as e:
                            auto = None
                            config.log(f"Rekordbox manda (antes de Organizar): {e!r}")
                        # no pisar playlists con cambios tuyos en Rekordbox que aún no decidiste
                        pend = self._rb_pending_pids()
                        alive, refs = self._rb_link_maps()
                        cfg_k = {**self._cfg, "_rb_pending": pend, "_rb_base": rb_cambios.load_baseline(),
                                 "_rb_place": self._rb_place_map(), "_rb_alive": alive, "_rb_refs": refs}
                        if auto:  # el análisis cambió con lo que pasaste
                            analysis = self._analysis() or analysis
                            target = [p for p in analysis if p["id"] == pid] if pid else analysis
                    if k != "rekordbox" and self._groups_on():
                        # grupos como carpetas: también en Traktor, Serato, Engine DJ y M3U (sin grupo: «Organizar»)
                        cfg_k = {**cfg_k, "_trails": self._dj_trails()}
                    # una playlist que creaste en este mismo programa no se duplica dentro de la carpeta de BrainOrder
                    st = m.sync([p for p in target if p.get("origin") != k], cfg_k, self._progress)
                    if k == "rekordbox" and isinstance(st, dict):
                        import rb_cambios
                        base = st.pop("baseline", None)
                        self._rb_held = held = st.pop("held_remove", None) or []
                        st["held"] = [{"pid": h["pid"], "name": h["name"], "count": len(h["paths"])} for h in held]
                        self._cfg.pop("rb_allow_remove", None)  # el permiso vale para un solo Organizar
                        rb_cambios.drop_ids(st.pop("twins_ids", None))  # repetidas quitadas: fuera de la foto
                        rb_cambios.merge_baseline(base)
                        self._cfg["dj_folder_confirmed"] = self._cfg.get("rekordbox_folder")
                        synced = {v["pid"] for v in (base or {}).values()}
                        if self._cfg.get("rb_revert"):
                            with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                                self._cfg["rb_revert"] = [p for p in self._cfg["rb_revert"] if p not in synced]
                            config.save(self._cfg)
                    if isinstance(st, dict) and k in mik_dj.PROGRAMS and self._cfg.get("rb_mik_auto", True):
                        # lo que analizó Mixed In Key (key, energía y hot cues) va también a ese programa
                        try:
                            # el programa ya se respaldó al sincronizar: no se hace otro respaldo enorme
                            mres = mik_dj.run(self._cfg, k, apply=True, progress=self._progress,
                                              backup=not st.get("backup"))
                            sm = mik_dj.summary(mres["changes"])
                            st["mik"], st["mik_cues"] = sm["count"], sm["cues"]
                        except Exception as e:
                            st["mik_error"] = str(e)
                    dj[k] = {"label": m.LABEL, "stats": st}
                except Exception as e:
                    config.log(f"{m.LABEL} falló: {e!r}")
                    dj[k] = {"label": m.LABEL, "error": str(e)}
            if not pid and self._cfg.get("rb_years") and (dj.get("rekordbox") or {}).get("stats") is not None:
                try:
                    self._years_run("Poner el año de la música nueva", backup=False)
                except Exception as e:
                    config.log(f"años al organizar: {e!r}")
            names = None
            if not pid and (self._cfg.get("no_tildes") or {}).get("on"):
                try:  # la música nueva, también sin tildes (los programas ya se respaldaron al sincronizar)
                    ok = [k for k in keys if k in tildes.PROGRAMS and (dj.get(k) or {}).get("stats") is not None]
                    names = self._tildes_run(tildes.stripper(), "Quitar tildes de la música nueva", ok, backup=False)
                except Exception as e:
                    config.log(f"tildes al organizar: {e!r}")
            rb = (dj.get("rekordbox") or {}).get("stats")
            rb_error = (dj.get("rekordbox") or {}).get("error")
            order_sp = None
            if not pid and self._rb_master() and "rekordbox" in keys and not rb_error:
                try:
                    import rb_cambios
                    analysis = self._build_analysis(light=True)  # con la foto nueva: el orden de Rekordbox
                    order_sp = self._order_push(None, analysis)
                    if "ok" in (order_sp or {}).values():  # cambió el orden guardado de Spotify: el análisis también
                        analysis = self._build_analysis(light=True)
                except Exception as e:
                    config.log(f"orden en Spotify: {e!r}")
            with self._state:
                reportes.write_reports([p for p in analysis if not pid or p["id"] == pid], self._cfg)
            self._inbox_sig = None  # forzar que el vigilante vuelva a mirar descargas
            self._inbox_n = (0.0, 0)
            self._progress("Organización terminada.", 1)
            return {"folder_rename": ren if ren and ren["done"] else None,
                    "files": files, "extra": extra_res, "rekordbox": rb, "rekordbox_error": rb_error,
                    "dj": dj, "analysis": analysis, "op_id": op_id, "rb_auto": rb_auto, "mirror": mirror,
                    "order_spotify": order_sp, "names": names}
        return self._task(run, f"organize:{pid or 'all'}", label, files=True)

    def rb_held_resolve(self, keep):
        """Canciones que están en Rekordbox y ya no en la playlist (el último Organizar no las quitó, son muchas).
        keep=True: vuelven a la playlist en BrainOrder (como canciones que solo tienes como archivo; Spotify no cambia).
        keep=False: el próximo Organizar las quita de Rekordbox. Los archivos no se tocan en ningún caso."""
        held = getattr(self, "_rb_held", None) or []

        def run():
            from fuentes import carpetas as FC
            if not held:
                raise unificar.UnifyError("Ya no hay canciones por decidir. Dale Organizar para revisarlo otra vez.")
            n = sum(len(h["paths"]) for h in held)
            if not keep:
                self._cfg["rb_allow_remove"] = [h["pid"] for h in held]
                config.save(self._cfg)
                self._rb_held = []
                return {"count": n, "kept": False, "analysis": self._analysis()}
            local = {}
            for k, h in enumerate(held):
                self._progress(f"Devolviendo canciones a «{h['name']}»…", k / len(held))
                paths = [p for p in h["paths"] if os.path.isfile(p)]
                if fuentes.source_of(h["pid"]) == "carpetas":
                    FC.remember(h["pid"], paths)
                else:
                    local[h["pid"]] = [FC.track_for(p) for p in paths]

            def put(data):
                for p in data["playlists"]:
                    if p["id"] in local and p.get("tracks") is not None:
                        hv = {t.get("id") for t in p["tracks"]}
                        for t in local[p["id"]]:
                            if t["id"] not in hv:
                                hv.add(t["id"])
                                p["tracks"].append(t)
            with self._state:
                self._update_sp(put)
                analysis = self._build_analysis(light=True)
            self._rb_held = []
            config.log(f"Rekordbox: {n} canciones que ya no estaban en su playlist se quedan ({len(held)} playlists)")
            return {"count": n, "kept": True, "analysis": analysis}
        return self._task(run, "rb_held", "Canciones por decidir", files=True)

    # ---------- historial y deshacer ----------
    def history(self):
        return {"ok": True, "ops": historial.list_ops()}

    def undo(self, op_id):
        op = historial.get(op_id)
        label = (op or {}).get("label") or "operación"

        def run():
            if not op:
                raise unificar.UnifyError("No encontré esa operación en el historial.")
            if op.get("undone"):
                raise unificar.UnifyError("Esa operación ya se deshizo.")
            if op.get("rb") is not None:
                return self._undo_rb(op)
            if op.get("years"):
                anios.run(op["years"], undo=True, progress=self._progress)
                self._cfg["rb_years"] = False  # si no, el próximo Organizar los volvería a poner
                config.save(self._cfg)
                historial.mark_undone(op["id"])
                return {"restored": len(op["years"]), "skipped": [], "analysis": None, "rb_only": True}
            if op.get("names"):
                return self._undo_names(op)
            if op.get("tags") and not op.get("moves"):
                return self._undo_tags(op, {})
            todo, skipped = historial.plan_undo(op)
            if not todo:
                if op.get("tags"):
                    return self._undo_tags(op, {})
                return {"restored": 0, "skipped": skipped, "analysis": None}
            back = {cur: orig for cur, orig in todo}
            # Rekordbox: si alguna pista movida está en la librería, hay que corregirla (cerrado y con respaldo)
            rb = unificar.rb_paths(self._progress) or set()
            rb_change = {cur: orig for cur, orig in back.items() if cur in rb}
            if rb_change and rekordbox_sync.rekordbox_running():
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo y vuelve a deshacer: hay pistas de tu librería entre los archivos.")
            self._dj_precheck()
            with self._state:
                self._set_stage(0, 60)
                protect = [self._cfg.get("dest_root"), self._cfg.get("inbox")] + list(self._cfg.get("library_roots") or [])
                done = historial.apply_undo(op, todo, protect, self._progress)
                self._set_stage(60, 80)
                rb_stats, warnings = None, []
                if rb_change:
                    try:
                        self._progress("Corrigiendo rutas en Rekordbox…")
                        rekordbox_sync.backup()
                        rb_stats = unificar._rb_apply({k: v for k, v in rb_change.items() if k in done}, {}, {})
                    except Exception as e:
                        warnings.append(f"Rekordbox: {e}")
                dj, w2 = self._dj_fix(done)
                warnings += w2
                if op.get("tags"):  # etiquetas que se cambiaron junto con el nombre
                    self._restore_tags(op, dict(done))
                self._set_stage(80, 100)
                self._progress("Actualizando el análisis…")
                analysis = None
                if any(p.get("tracks") is not None for p in self._load_sp()["playlists"]):
                    analysis = self._build_analysis(light=True)
                    reportes.write_reports(analysis, self._cfg)
            self._inbox_sig = None
            self._inbox_n = (0.0, 0)
            self._progress("Listo.", 1)
            return {"restored": len(done), "skipped": skipped, "rekordbox": rb_stats, "dj": dj,
                    "warnings": warnings, "analysis": analysis}
        return self._task(run, f"undo:{op_id}", f"Deshacer «{label}»", files=True)

    def _restore_tags(self, op, moved_back):
        """Vuelve a poner las etiquetas como estaban. moved_back: {ruta actual: ruta original} de lo devuelto."""
        import etiquetas
        done, skipped = 0, 0
        for path, old in op.get("tags") or []:
            p = moved_back.get(path, path)
            if not os.path.isfile(p):
                skipped += 1
                continue
            try:
                etiquetas.write(p, old)
                done += 1
            except Exception as e:
                config.log(f"deshacer etiquetas {p}: {e!r}")
                skipped += 1
        etiquetas.save()
        return done, skipped

    def _undo_tags(self, op, moved_back):
        done, skipped = self._restore_tags(op, moved_back)
        historial.mark_undone(op["id"])
        analysis = self._build_analysis(light=True) if any(p.get("tracks") is not None for p in self._load_sp()["playlists"]) else None
        self._progress("Listo.", 1)
        return {"restored": done, "skipped": [{"file": "", "why": f"{skipped} ya no existen"}] if skipped else [],
                "analysis": analysis}

    # ---------- el año en Rekordbox (2.61.0) ----------
    def years_scan(self):
        """Canciones sin año en Rekordbox cuyo archivo sí lo trae (solo lee)."""
        def run():
            con = rekordbox_sync.connect_ro()
            try:
                r = anios.scan(con, self._progress)
            finally:
                con.close()
            self._progress("Listo.", 1)
            return {"count": len(r["rows"]), "empty": r["empty"], "total": r["total"],
                    "running": rekordbox_sync.rekordbox_running(),
                    "sample": [{"name": Path(p).stem, "year": y} for _, y, p in r["rows"][:6]]}
        return self._task(run, "years_scan", "Buscar años")

    def _years_run(self, label, backup=True):
        rows = anios.run(progress=self._progress, backup=backup)
        op_id = historial.record_tags(label, [("", {})], {"years": rows}) if rows else None
        config.log(f"{label}: {len(rows)}")
        return {"count": len(rows), "op_id": op_id}

    def years_apply(self):
        """Pone en Rekordbox el año que traen los archivos (solo donde está vacío) y lo hace con lo nuevo al Organizar."""
        def run():
            res = self._years_run("Poner el año en Rekordbox")
            self._cfg["rb_years"] = True
            config.save(self._cfg)
            self._progress("Listo.", 1)
            return res
        return self._task(run, "years_apply", "Poner el año en Rekordbox", files=True)

    # ---------- sin tildes, con ñ (2.61.0) ----------
    def _tildes_programs(self):
        return [k for k in destinos.enabled_keys(self._cfg) if k in tildes.PROGRAMS]

    def tildes_scan(self):
        """Cuántos títulos y artistas tienen tilde en tus programas de DJ y en tus archivos (solo lee)."""
        def run():
            fn, progs, songs, sample = tildes.stripper(), [], set(), []
            names = {}
            for k in self._tildes_programs():
                m = destinos.DESTINATIONS[k]
                self._progress(f"Buscando tildes en {m.LABEL}…", 0.1)
                try:
                    rows = tildes.program(self._cfg, k, fn)
                except Exception as e:
                    progs.append({"key": k, "label": m.LABEL, "error": str(e)})
                    continue
                progs.append({"key": k, "label": m.LABEL, "count": len(rows), "running": m.running()})
                for p, old, new in rows:
                    songs.add(plataforma.path_key(p))
                    for f in old:
                        names.setdefault(f, {})[old[f]] = new[f]
            rows, _ = tildes.files(self._all_music_files(), fn, progress=self._progress)
            for p, old, new in rows:
                songs.add(plataforma.path_key(p))
            for f in ("artist", "title"):
                sample += [{"old": a, "new": b} for a, b in sorted((names.get(f) or {}).items())[:6]]
            self._progress("Listo.", 1)
            return {"songs": len(songs), "files": len(rows), "programs": progs, "sample": sample,
                    "auto": bool((self._cfg.get("no_tildes") or {}).get("on"))}
        return self._task(run, "tildes_scan", "Buscar tildes")

    def _tildes_run(self, fn, label, keys=None, backup=True):
        """Cambia los nombres en cada programa (cerrados y con respaldo) y en los archivos. Lo que se alcance a hacer
        queda en Historial aunque un programa falle."""
        names, errors, counts = {}, [], {}
        for k in self._tildes_programs() if keys is None else keys:
            m = destinos.DESTINATIONS[k]
            self._progress(f"Cambiando los nombres en {m.LABEL}…")
            try:
                rows = tildes.program(self._cfg, k, fn, True, self._progress, backup)
                counts[m.LABEL] = len(rows)
                if rows:
                    names[k] = rows
            except Exception as e:
                config.log(f"tildes en {m.LABEL}: {e!r}")
                errors.append(f"{m.LABEL}: {e}")
        rows, bad = tildes.files(self._all_music_files(), fn, True, self._progress)
        errors += bad
        op_id = None
        if names or rows:
            # «names» guarda lo de antes y lo de después de cada programa y de cada archivo (_undo_names)
            op_id = historial.record_tags(label, [(p, old) for p, old, _ in rows] or [("", {})],
                                          {"names": {**names, "files": rows}})
        songs = {plataforma.path_key(p) for v in list(names.values()) + [rows] for p, _, _ in v}
        config.log(f"{label}: {len(songs)} canciones, archivos {len(rows)}, {counts}, {len(errors)} errores")
        return {"songs": len(songs), "files": len(rows), "programs": counts, "errors": errors[:20], "op_id": op_id}

    def tildes_apply(self, auto=True):
        """Quita las tildes (la ñ se queda) de títulos y artistas. auto: también en la música nueva, al Organizar."""
        def run():
            self._names_precheck(self._tildes_programs())
            res = self._tildes_run(tildes.stripper(), "Quitar tildes de títulos y artistas")
            self.tildes_auto(auto)
            analysis = self._build_analysis(light=True) if self._analysis() else None
            self._progress("Listo.", 1)
            return {**res, "analysis": analysis}
        return self._task(run, "tildes_apply", "Quitar tildes", files=True)

    def tildes_auto(self, on=True):
        with config.CFG_LOCK:
            self._cfg["no_tildes"] = {"on": bool(on)}
        config.save(self._cfg)
        return {"ok": True, "auto": bool(on)}

    def _names_precheck(self, keys):
        """Todos los programas cerrados ANTES de cambiar nada: si no, unos quedarían con tildes y otros sin."""
        if "rekordbox" in keys and rekordbox_sync.rekordbox_running():
            raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo y vuelve a intentarlo.")
        if keys:
            self._dj_precheck(keys)

    def _undo_names(self, op):
        progs = [k for k in op["names"] if k in tildes.PROGRAMS]
        self._names_precheck(progs)
        done, warnings = set(), []
        import rb_perdidas
        moves = self._rb_moves()  # lo que BrainOrder movió después: se sigue al archivo hasta donde está hoy
        now = lambda rows: [[p if os.path.exists(p) else (rb_perdidas.follow_moves(p, moves) or p), a, b]  # noqa: E731
                            for p, a, b in rows]
        op = {**op, "names": {k: now(v) for k, v in op["names"].items()}}
        for k in progs:
            try:
                rows = tildes.program(self._cfg, k, tildes.restorer(op["names"][k]), True, self._progress)
                done |= {plataforma.path_key(p) for p, _, _ in rows}
            except Exception as e:
                config.log(f"deshacer nombres en {k}: {e!r}")
                warnings.append(f"{destinos.DESTINATIONS[k].LABEL}: {e}")
        mine = op["names"].get("files") or []
        rows, bad = tildes.files([p for p, _, _ in mine if os.path.isfile(p)], tildes.restorer(mine), True, self._progress)
        done |= {plataforma.path_key(p) for p, _, _ in rows}
        warnings += bad[:5]
        self.tildes_auto(False)  # si no, el próximo Organizar las volvería a quitar
        if not warnings:
            historial.mark_undone(op["id"])
        analysis = self._build_analysis(light=True) if self._analysis() else None
        self._progress("Listo.", 1)
        return {"restored": len(done), "skipped": [], "warnings": warnings, "analysis": analysis}

    def _undo_rb(self, op):
        """Deshace una operación que solo cambió la librería de Rekordbox."""
        import rb_perdidas
        if rekordbox_sync.rekordbox_running():
            raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo y vuelve a deshacer.")
        try:
            from pyrekordbox import MasterDatabase as DB
        except ImportError:  # pragma: no cover
            from pyrekordbox import Rekordbox6Database as DB
        bk = rekordbox_sync.backup().name
        db = DB(path=rekordbox_sync.RB_DIR / "master.db")
        try:
            if op.get("v") == 2:
                import rb_coleccion
                done, skipped = rb_coleccion.revert(db, op["rb"], self._progress)
            else:
                done, skipped = rb_perdidas.revert_v1(db, op["rb"], self._progress)
            db.commit()
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            raise rekordbox_sync.RekordboxError(f"No pude deshacer en Rekordbox (no se guardó nada): {e}")
        finally:
            try:
                db.close()
            except Exception:
                pass
        historial.mark_undone(op["id"], {"done": done, "skipped": skipped, "backup": bk})
        self._progress("Listo.", 1)
        skip = [{"file": f"{skipped} entrada(s) de playlist", "why": "cambiaron en Rekordbox desde entonces"}] if skipped else []
        return {"restored": done, "skipped": skip, "rekordbox": None, "dj": {}, "warnings": [], "analysis": None,
                "rb_only": True}

    # ---------- reorganizar por playlist ----------
    def relocate(self, pid, moves, keep, remember=True):
        """moves: [{src, dest}] archivos a mover; keep: rutas que se dejan donde están."""
        def run():
            with self._state:
                analysis = self._analysis() or []
                pl = next((p for p in analysis if p["id"] == pid), None)
                if not pl:
                    raise SpotifyError("No encontré esa playlist. Vuelve a analizarla.")
                valid_src = {r["source"] for r in pl["tracks"] if r.get("source") and r["status"] in ("ok", "elsewhere")}
                allowed = {a["folder"] for a in analysis} | {r["dest_dir"] for r in pl["tracks"] if r.get("dest_dir")}
                roots = [Path(x).resolve() for x in [self._cfg.get("dest_root")] + list(self._cfg.get("library_roots") or []) if x]

                def dest_ok(dest):
                    """Carpeta de una playlist, o una carpeta que elegiste dentro de tu biblioteca (no descargas)."""
                    if dest in allowed:
                        return True
                    try:
                        d = Path(dest).resolve()
                    except (OSError, TypeError):
                        return False
                    inbox = Path(self._cfg["inbox"]).resolve()
                    return d.is_dir() and d != inbox and inbox not in d.parents and \
                        any(d == r or r in d.parents for r in roots) and "_duplicados" not in d.parts
                ops, seen = [], set()
                for m in moves or []:
                    src, dest = m.get("src"), m.get("dest")
                    if src in valid_src and dest and dest_ok(dest) and src not in seen and str(Path(src).parent) != dest:
                        ops.append((src, dest))
                        seen.add(src)
                if ops:
                    self._dj_precheck()
                res = organizador.relocate(ops, self._cfg, self._progress) if ops else \
                    {"moved": 0, "skipped": [], "rekordbox": None, "backup": None, "changes": {}}
                okset = {o[0] for o in ops}
                for m in moves or []:
                    if m.get("src") and m["src"] not in okset and str(Path(m["src"]).parent) != m.get("dest"):
                        why = ("esa carpeta no está dentro de tu biblioteca (Configuración → General)" if m["src"] in valid_src
                               else "ya no está en esta playlist; vuelve a analizarla")
                        res["skipped"].append({"file": Path(m["src"]).name, "why": why})
                pinned = set(self._cfg.get("pinned_paths", []))
                if remember:
                    pinned |= {p for p in (keep or []) if p in valid_src}
                    # lo que moviste a una carpeta que no es "su" carpeta también queda fijado
                    home = {r["source"]: r.get("dest_dir") for r in pl["tracks"] if r.get("source")}
                    for src, new in res["changes"].items():
                        if str(Path(new).parent) != home.get(src):
                            pinned.add(new)
                res["dj"], res["dj_warnings"] = self._dj_fix(res["changes"]) if res["changes"] else ({}, [])
                res["op_id"] = historial.record("relocate", f"Reorganizar «{pl['name']}»", list(res["changes"].items()))
                pinned -= set(res["changes"])  # las rutas viejas ya no existen
                self._cfg["pinned_paths"] = sorted(pinned)
                config.save(self._cfg)
                analysis = self._build_analysis(light=True)
                reportes.write_reports([p for p in analysis if p["id"] == pid], self._cfg)
                res.pop("changes", None)
                return {"result": res, "analysis": analysis, "pinned": self._cfg["pinned_paths"]}
        return self._task(run, f"relocate:{pid}", "Reorganizar", files=True)

    def track_details(self, paths):
        """Datos de los archivos para las columnas de la lista de canciones (género, año, bitrate, tamaño…).
        -> {ok, d: {ruta: {...}}}. Con caché: solo se lee lo que no se había leído."""
        def run():
            return {"d": detalles.many(list(paths or [])[:20000], self._progress)}
        return self._task(run, "track_details", "Leer datos de las canciones")

    def save_ui(self, prefs):
        """Preferencias de la ventana (orden de las playlists, recordar en Reorganizar…)."""
        cur = dict(self._cfg.get("ui") or {})
        for k, v in (prefs or {}).items():
            if k not in UI_DEFAULTS:
                continue
            if k in UI_CHOICES and v not in UI_CHOICES[k]:
                continue
            if isinstance(UI_DEFAULTS[k], list):
                v = [str(x)[:40] for x in v][:200] if isinstance(v, list) else []
            elif isinstance(UI_DEFAULTS[k], dict):
                v = {str(a)[:20]: int(max(30, min(2000, b))) for a, b in (v.items() if isinstance(v, dict) else [])
                     if isinstance(b, (int, float))}
            cur[k] = bool(v) if isinstance(UI_DEFAULTS[k], bool) else v
        self._cfg["ui"] = cur
        config.save(self._cfg)
        return {"ok": True, "ui": {**UI_DEFAULTS, **cur}}

    # ---------- notificaciones (los avisos de la esquina) ----------
    def notices(self):
        return {"ok": True, "items": avisos.load()}

    def notices_save(self, items):
        return {"ok": True, "count": len(avisos.save(items))}

    def set_stats_hidden(self, pid, hidden=True):
        """Ocultar (o volver a mostrar) una playlist de tus estadísticas y conteos. La playlist sigue funcionando
        igual: se organiza y va a tus programas de DJ; solo no cuenta en los números."""
        cur = list(self._cfg.get("stats_hidden") or [])
        if hidden and pid not in cur:
            cur.append(pid)
        elif not hidden:
            cur = [x for x in cur if x != pid]
        self._cfg["stats_hidden"] = cur
        config.save(self._cfg)
        return {"ok": True, "stats_hidden": cur}

    # ---------- grupos de playlists (solo para ordenarlas y encontrarlas en BrainOrder) ----------
    @staticmethod
    def _group_name(g):
        return " ".join(str(g or "").split())[:40]

    def set_pl_group(self, pids, group=""):
        """Pone una o varias playlists en un grupo («Techno», «Para eventos»…). Grupo vacío = sin grupo.
        Con grupos como carpetas (cfg groups_folders) además quedan pendientes de mudarse en Rekordbox y en el
        disco (la pantalla llama a groups_apply); si no, solo cambia cómo se ven en BrainOrder."""
        g = self._group_name(group)
        cur = dict(self._cfg.get("pl_groups") or {})
        before = dict(cur)
        g = next((v for v in cur.values() if g and v.casefold() == g.casefold()), g)  # «techno» = «Techno»
        for pid in ([pids] if isinstance(pids, str) else list(pids or [])):
            if g:
                cur[pid] = g
            else:
                cur.pop(pid, None)
        self._cfg["pl_groups"] = cur
        moved = self._grp_queue(before, cur)
        config.save(self._cfg)
        return {"ok": True, "pl_groups": cur, "folders": self._groups_on(), "moved": moved}

    def rename_pl_group(self, old, new=""):
        """Renombra un grupo en todas sus playlists (o lo deshace si el nombre nuevo está vacío).
        Si ya existe un grupo con ese nombre, quedan juntos."""
        old, g = self._group_name(old), self._group_name(new)
        if not old:
            return {"ok": False, "error": "Falta el grupo."}
        d = self._groups_default()
        if d and grupos.same(old, d):
            # la carpeta de las sin grupo («Organizar»): cambia su nombre (no se puede deshacer)
            if not g:
                return {"ok": False, "error": f"«{d}» es la carpeta de las playlists sin grupo: no se deshace (puedes renombrarla)."}
            groups = self._cfg.get("pl_groups") or {}
            pend = dict(self._cfg.get("grp_moves") or {})
            for pid in self._group_pids():
                if not grupos.to_trail(groups.get(pid)):
                    pend[pid] = grupos.to_trail(g)
            self._cfg["groups_default"] = g
            self._cfg["grp_moves"] = pend
            config.save(self._cfg)
            return {"ok": True, "pl_groups": dict(groups), "folders": True, "moved": len(pend), "groups_default": g}
        cur = dict(self._cfg.get("pl_groups") or {})
        before = dict(cur)
        same = next((v for v in cur.values() if g and v.casefold() == g.casefold()), g)
        cur = {k: (same if v == old else v) for k, v in cur.items() if v != old or g}
        self._cfg["pl_groups"] = cur
        moved = self._grp_queue(before, cur)
        config.save(self._cfg)
        return {"ok": True, "pl_groups": cur, "folders": self._groups_on(), "moved": moved}

    # ---------- grupos como carpetas (en Rekordbox y en el disco) ----------
    def _groups_on(self):
        return self._cfg.get("groups_folders") is True

    def _grp_queue(self, before, after):
        """Con grupos como carpetas: las playlists cuyo grupo cambió quedan pendientes de mudarse en Rekordbox
        (cfg grp_moves). El disco las sigue solo (ver _tree). -> cuántas cambiaron."""
        if not self._groups_on():
            return 0
        pend = dict(self._cfg.get("grp_moves") or {})
        n = 0
        for pid in set(before) | set(after):
            if grupos.norm(before.get(pid, "")) != grupos.norm(after.get(pid, "")):
                pend[pid] = grupos.trail_for(pid, after, self._groups_default())
                n += 1
        self._cfg["grp_moves"] = pend
        return n

    def _groups_default(self):
        """Carpeta de las playlists sin grupo (con grupos como carpetas): «Organizar»."""
        return (self._cfg.get("groups_default", grupos.DEFAULT) or "") if self._groups_on() else ""

    def _group_pids(self, pids=None):
        if pids is not None:
            return list(pids)
        return [a["id"] for a in self._analysis() or [] if not a.get("ignored")]

    def _tree(self, pids=None):
        """Subcarpetas de cada playlist en el disco: las de Rekordbox y, con grupos como carpetas, las del grupo
        (las sin grupo, en «Organizar»)."""
        return grupos.effective_tree(self._cfg.get("rb_tree") or {}, self._cfg.get("pl_groups") or {},
                                     self._cfg.get("grp_moves") or {}, self._groups_on(),
                                     self._cfg.get("rb_mirror", True), self._groups_default(),
                                     self._group_pids(pids) if self._groups_on() else ())

    def _dj_trails(self):
        """Para Traktor, Serato, Engine DJ y M3U: {pid: [subcarpetas]} dentro de la carpeta de BrainOrder (solo con
        grupos como carpetas; si no, quedan sueltas como siempre)."""
        if not self._groups_on():
            return {}
        d, g = self._groups_default(), self._cfg.get("pl_groups") or {}
        return {pid: grupos.trail_for(pid, g, d) for pid in self._group_pids()}

    def _mirror_on(self):
        return bool(self._cfg.get("rb_mirror", True) or self._groups_on())

    def _rb_place_map(self):
        """Para Organizar en Rekordbox: dónde va cada playlist (las pendientes y las que aún no están allá)."""
        if not self._groups_on():
            return {}
        import rb_cambios
        there = {(b or {}).get("pid") for b in rb_cambios.load_baseline().values()}
        d, groups = self._groups_default(), self._cfg.get("pl_groups") or {}
        out = {pid: grupos.trail_for(pid, groups, d) for pid in set(groups) | set(self._group_pids())
               if pid not in there and grupos.trail_for(pid, groups, d)}
        out.update({pid: list(t) for pid, t in (self._cfg.get("grp_moves") or {}).items()})
        return out

    def _rb_present(self, state):
        import rb_cambios
        from fuentes import carpetas as FC
        refs = {str(e["ref"]): FC.entry_pid(e) for e in FC.entries(self._cfg) if e.get("program") == "rekordbox"}
        return estructura.present(state, rb_cambios.load_baseline(), refs)

    def groups_folders_preview(self):
        """Para la pregunta del inicio: qué pasaría si tus grupos pasan a ser carpetas."""
        try:
            import rb_cambios
            rb_on = destinos.DESTINATIONS["rekordbox"].enabled(self._cfg)
            state = None
            if rb_on:
                try:
                    state = rb_cambios.read_state(self._cfg)
                except Exception as e:
                    config.log(f"grupos como carpetas (vista previa): {e!r}")
            tree, present = {}, set()
            if state:
                from fuentes import carpetas as FC
                refs = {str(e["ref"]): FC.entry_pid(e) for e in FC.entries(self._cfg) if e.get("program") == "rekordbox"}
                tree = estructura.trails(state, rb_cambios.load_baseline(), self._analysis() or [], refs)
                present = self._rb_present(state)
            groups = self._cfg.get("pl_groups") or {}
            plan = grupos.activation_plan(groups, tree, present, "rekordbox")
            names = {p["id"]: p["name"] for p in self._analysis() or []}
            grouped = [pid for pid, g in plan["groups"].items() if grupos.to_trail(g) and pid in names]
            return {"ok": True, "rekordbox": bool(rb_on), "rb_found": bool(state),
                    "folder": self._cfg.get("rekordbox_folder") or "BrainOrder",
                    "root": Path(self._cfg.get("dest_root") or "").name,
                    "groups": len({grupos.norm(plan["groups"][p]).casefold() for p in grouped}),
                    "playlists": len(grouped),
                    "from_rb": len([p for p in plan["from_rb"] if p in names]),
                    "examples": sorted({grupos.norm(plan["groups"][p]) for p in grouped})[:6],
                    "conflicts": [{"name": names.get(c["pid"], c["pid"]), "group": c["group"], "folder": c["folder"]}
                                  for c in plan["conflicts"] if c["pid"] in names][:30]}
        except Exception as e:
            config.log(traceback.format_exc())
            return {"ok": False, "error": str(e)}

    def groups_folders_set(self, on, conflict="rekordbox"):
        """Respuesta a la pregunta del inicio (o en Ajustes). on=None: «decidir después» (se vuelve a preguntar).
        Al activarlo: las que ya están en subcarpetas de Rekordbox sin grupo toman esa subcarpeta como grupo; si
        no coinciden manda conflict; las demás quedan pendientes de mudarse (la pantalla llama a groups_apply)."""
        import rb_cambios
        if on is None:
            return {"ok": True, "groups_folders": None}
        on = bool(on)
        was = self._groups_on()
        self._cfg["groups_folders"] = on
        self._cfg["groups_conflict"] = "group" if conflict == "group" else "rekordbox"
        out = {"ok": True, "groups_folders": on, "moves": 0, "from_rb": 0, "conflicts": 0}
        if on and not was:
            state = None
            if destinos.DESTINATIONS["rekordbox"].enabled(self._cfg):
                try:
                    state = rb_cambios.read_state(self._cfg)
                except Exception as e:
                    config.log(f"grupos como carpetas: no pude leer Rekordbox: {e!r}")
            tree, present = {}, set()
            if state:
                from fuentes import carpetas as FC
                refs = {str(e["ref"]): FC.entry_pid(e) for e in FC.entries(self._cfg) if e.get("program") == "rekordbox"}
                tree = estructura.trails(state, rb_cambios.load_baseline(), self._analysis() or [], refs)
                present = self._rb_present(state)
                self._cfg["rb_tree"] = tree
            plan = grupos.activation_plan(self._cfg.get("pl_groups") or {}, tree, present,
                                          self._cfg["groups_conflict"])
            self._cfg["pl_groups"] = {k: v for k, v in plan["groups"].items() if grupos.to_trail(v)}
            self._cfg["grp_moves"] = plan["moves"] if state else {}
            out.update(moves=len(plan["moves"]), from_rb=len(plan["from_rb"]), conflicts=len(plan["conflicts"]))
        elif not on:
            self._cfg["grp_moves"] = {}  # vuelven a ser solo para ordenar: nada se muda (lo hecho se queda)
        config.save(self._cfg)
        out["pl_groups"] = dict(self._cfg.get("pl_groups") or {})
        out["groups_default"] = self._groups_default()
        config.log(f"Grupos como carpetas: {'sí' if on else 'no'} ({ {k: v for k, v in out.items() if k != 'pl_groups'} })")
        return out

    def _grp_rb_run(self, interactive=False):
        """Muda en Rekordbox las playlists cuyo grupo cambió (necesita Rekordbox cerrado; si está abierto queda
        pendiente y se hace al cerrarlo). -> resultado o None si no había nada / había que esperar."""
        import rb_cambios
        pend = dict(self._cfg.get("grp_moves") or {})
        if not pend:
            return None
        if not destinos.DESTINATIONS["rekordbox"].enabled(self._cfg):
            self._cfg["grp_moves"] = {}  # sin Rekordbox: solo el disco (que no espera)
            config.save(self._cfg)
            return None
        if rekordbox_sync.rekordbox_running():
            if interactive:
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto: ciérralo para pasar tus grupos a carpetas "
                                                    "(queda pendiente y se hace solo al cerrarlo).")
            return None
        from fuentes import carpetas as FC
        rid_of = {}
        for rid, b in rb_cambios.load_baseline().items():
            if (b or {}).get("pid"):
                rid_of.setdefault(b["pid"], str(rid))
        for e in FC.entries(self._cfg):
            if e.get("program") == "rekordbox" and e.get("ref"):
                rid_of[FC.entry_pid(e)] = str(e["ref"])
        jobs = [{"ref": rid_of[pid], "trail": t, "pid": pid} for pid, t in pend.items() if pid in rid_of]
        res = {"moved": 0, "folders_removed": 0, "missing": len(pend) - len(jobs), "done": []}
        if jobs:
            res = rekordbox_sync.place(self._cfg, jobs, self._progress)
        done = set(res.get("done") or [])
        # hechas, y las que no están en Rekordbox (nacen en su carpeta al Organizar: _rb_place_map)
        self._cfg["grp_moves"] = {pid: t for pid, t in pend.items()
                                  if pid in rid_of and rid_of[pid] not in done}
        config.save(self._cfg)
        if res.get("moved"):
            self._rb_log([f"🏷 {res['moved']} playlist(s) movida(s) a la carpeta de su grupo en Rekordbox"
                          + (f"; {res['folders_removed']} carpeta(s) vacía(s) quitada(s)" if res.get("folders_removed") else "")])
        try:
            self._rb_tree_refresh()
        except Exception as e:
            config.log(f"árbol de Rekordbox después de mover grupos: {e!r}")
        return res

    def _grp_apply_locked(self, interactive=False, limit=None):
        """Rekordbox + disco (con _files tomado). -> {"rekordbox": …, "disk": …, "waiting": bool}"""
        out = {"rekordbox": None, "disk": None, "waiting": False}
        try:
            out["rekordbox"] = self._grp_rb_run(interactive=interactive)
        except rekordbox_sync.RekordboxError as e:
            out["error"] = str(e)
        if rekordbox_sync.rekordbox_running() and destinos.DESTINATIONS["rekordbox"].available(self._cfg):
            # los archivos de tu librería no se mueven con Rekordbox abierto (se corrigen sus rutas allá)
            out["waiting"] = True
            return out
        with self._state:
            analysis = self._analysis() or []
            if self._mirror_stale(analysis):
                analysis = self._build_analysis(light=True)
            out["disk"] = self._mirror_apply(analysis, limit)
            if out["disk"] and not out["disk"].get("held"):
                analysis = self._build_analysis(light=True) or analysis
            else:
                try:
                    c = self._clean_empty_dirs()
                    if c:
                        out["disk"] = {"moved": 0, "cleaned": c}
                except Exception as e:
                    config.log(f"carpetas vacías: {e!r}")
                self._color_groups()
        # tus otros programas de DJ: cada playlist en la carpeta de su grupo (sin grupo: «Organizar»)
        trails = self._dj_trails()
        for k in destinos.enabled_keys(self._cfg):
            if k == "rekordbox" or not trails:
                continue
            m = destinos.DESTINATIONS[k]
            try:
                if m.running():
                    out.setdefault("dj_waiting", []).append(m.LABEL)
                    continue
                st = m.sync([p for p in analysis or [] if p.get("origin") != k and not p.get("pending")],
                            {**self._cfg, "_trails": trails}, self._progress)
                out.setdefault("dj", {})[m.LABEL] = (st or {}).get("playlists_updated", 0)
            except Exception as e:
                config.log(f"grupos como carpetas en {k}: {e!r}")
                out.setdefault("dj_errors", []).append(f"{m.LABEL}: {e}")
        return out

    def groups_status(self):
        """¿Falta acomodar algo de los grupos? (para mostrar «Acomodar ya» solo cuando hace falta)"""
        try:
            if not self._groups_on():
                return {"ok": True, "on": False}
            analysis = self._analysis() or []
            moves, _ = self._mirror_plan(analysis) if analysis else ([], {})
            stale = self._mirror_stale(analysis) if analysis else False
            rb = len(self._cfg.get("grp_moves") or {})
            empty = self._clean_empty_dirs(dry=True)
            return {"ok": True, "on": True, "rb": rb, "disk": len(moves), "files": sum(len(m["files"]) for m in moves),
                    "stale": bool(stale), "empty": empty, "needed": bool(rb or moves or stale or empty),
                    "names": [m["name"] for m in moves[:5]], "rekordbox_running": rekordbox_sync.rekordbox_running()}
        except Exception as e:
            config.log(f"estado de grupos: {e!r}")
            return {"ok": False, "error": str(e)}

    def groups_apply(self, confirmed=False):
        """Botón / después de cambiar grupos: muda las playlists a la carpeta de su grupo en Rekordbox y en tu
        carpeta de música. Con Rekordbox abierto queda pendiente y se hace solo al cerrarlo.
        confirmed: ya viste cuántos archivos se mudan (si son muchos, sin eso no se mueven)."""
        def run():
            self._set_stage(0, 100)
            self._progress("Pasando tus grupos a carpetas…")
            res = self._grp_apply_locked(interactive=False, limit=None if confirmed else self.MIRROR_BIG)
            return {"result": res, "analysis": self._analysis(), "pl_groups": dict(self._cfg.get("pl_groups") or {}),
                    "pending": len(self._cfg.get("grp_moves") or {})}
        return self._task(run, "groups_apply", "Grupos como carpetas", files=True)

    def pin(self, paths):
        """Fijar archivos donde están: Reorganizar no los vuelve a proponer."""
        with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
            self._cfg["pinned_paths"] = sorted(set(self._cfg.get("pinned_paths", [])) | set(paths or []))
        config.save(self._cfg)
        return {"ok": True, "pinned": self._cfg["pinned_paths"]}

    def unpin(self, paths):
        with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
            self._cfg["pinned_paths"] = sorted(set(self._cfg.get("pinned_paths", [])) - set(paths or []))
        config.save(self._cfg)
        return {"ok": True, "pinned": self._cfg["pinned_paths"]}

    def inbox_status(self):
        """Qué hay en descargas: listos para su playlist, repetidos y sin playlist (por subcarpeta)."""
        sig, n = self._inbox_signature()
        files = [p for p, _, _ in sig]
        analysis = self._analysis() or []
        ready, dups = set(), set()
        for pl in analysis:
            for r in pl["tracks"]:
                if r["status"] == "inbox" and r.get("source") and not r.get("ask"):
                    ready.add(r["source"])
                dups.update(r.get("inbox_dups") or [])
        dups -= ready
        # parecidas a una que ya tienes pero con otra duración: esperan que decidas (no son «sin playlist»)
        fkeys = {plataforma.path_key(f): f for f in files}
        waiting = [(fkeys[plataforma.path_key(c["src"])], c["other"]) for c in mismo_nombre.alive(self._cfg)
                   if plataforma.path_key(c["src"]) in fkeys]
        wset = {f for f, _ in waiting}
        inbox = Path(self._cfg["inbox"])
        dest_root = Path(self._cfg["dest_root"])
        groups, loose = {}, []
        for f in files:
            if f in ready or f in dups or f in wset:
                continue
            try:
                rel = Path(f).relative_to(inbox)
            except ValueError:
                continue
            if len(rel.parts) > 1:
                groups.setdefault(rel.parts[0], []).append(f)
            else:
                loose.append(f)
        out_groups = []
        for name, fs in sorted(groups.items(), key=lambda x: -len(x[1])):
            dest = biblioteca.resolve_folder(dest_root, name.strip())
            out_groups.append({"name": name, "path": str(inbox / name), "count": len(fs),
                               "dest": str(dest), "dest_exists": dest.exists(),
                               "sample": [Path(x).name for x in fs[:4]]})
        fset = set(files)
        rest = [f for f in files if f not in ready and f not in dups and f not in wset]
        return {"count": n, "ready": len(ready & fset), "dups": len(dups & fset),
                "waiting": [{"file": Path(f).name, "seconds": biblioteca.duration(f), "other": Path(o).name,
                             "folder": Path(o).parent.name, "other_seconds": biblioteca.duration(o)} for f, o in waiting[:200]],
                "groups": out_groups, "loose": loose, "similar": self._similar_downloads(rest, analysis),
                "in_dj": self._downloads_in_dj(rest),
                "analyzed": sum(1 for p in analysis if not p.get("pending")),
                "pending": sum(1 for p in analysis if p.get("pending") and not p.get("ignored"))}

    def _downloads_in_dj(self, files):
        """Descargas que no son de ninguna playlist de BrainOrder pero que ya pusiste en una playlist de tu
        programa de DJ (por ejemplo una que armaste en Rekordbox). -> [{program, label, ref, name, count, files}]"""
        import dj_playlists as DJ
        from fuentes import carpetas as FC
        if not files:
            return []
        want = {plataforma.path_key(f): f for f in files}
        imported = {(e.get("program"), str(e.get("ref"))) for e in FC.entries(self._cfg) if e.get("program")}
        out = []
        for prog in DJ.enabled_programs(self._cfg):
            lists = (getattr(self, "_dj_last", None) or {}).get(prog)
            if lists is None:
                lists = DJ.read(self._cfg, prog) or {}
            for ref, v in lists.items():
                hits = [want[k] for k in (plataforma.path_key(p) for p in v.get("paths") or []) if k in want]
                if hits:
                    out.append({"program": prog, "label": DJ.LABELS.get(prog, prog), "ref": str(ref), "name": v["name"],
                                "count": len(hits), "total": len(v.get("paths") or []), "files": [Path(h).name for h in hits[:6]],
                                "imported": (prog, str(ref)) in imported})
        out.sort(key=lambda x: -x["count"])
        return out

    def _similar_downloads(self, files, analysis):
        """Descargas que no se reconocieron pero son la misma canción que una que te falta en una playlist,
        en otra versión o con otra duración (por ejemplo bajaste la «Dream Version» y la playlist tiene la
        normal). -> [{path, file, why, options: [{pid, playlist, tid, name, artists}]}]"""
        if not files:
            return []
        by_core = {}
        for pl in analysis:
            if pl.get("pending"):
                continue
            for r in pl["tracks"]:
                if r["status"] == "missing":
                    by_core.setdefault(biblioteca.core_title(r["name"]), []).append((pl, r))
        out = []
        for f in files[:500]:
            a, t = biblioteca.parse_file(Path(f))
            an = biblioteca.norm(a)
            opts, seen = [], set()
            for pl, r in by_core.get(biblioteca.core_title(t), []):
                if (r["id"], pl["id"]) in seen or not biblioteca.artist_ok(r["artists"], an):
                    continue
                seen.add((r["id"], pl["id"]))
                opts.append({"pid": pl["id"], "playlist": pl["name"], "tid": r["id"], "name": r["name"],
                             "artists": r["artists"], "duration_ms": r.get("duration_ms") or 0})
            if opts:
                dur = biblioteca.duration(f)
                fx, ex = biblioteca.extras(t), biblioteca.extras(opts[0]["name"])
                why = "otra versión" if (fx != ex) else "otra duración" if dur else "no coincide exacto"
                out.append({"path": f, "file": Path(f).name, "why": why, "seconds": dur, "options": opts[:4]})
        return out

    def accept_version(self, tid, path):
        """«Usar esta versión»: ese archivo cuenta como esa canción de tus playlists (aunque sea otra versión).
        2.52.0: se guarda también la ruta del archivo (cuenta aunque tus Reglas lo dejen fuera, por ejemplo por
        la duración mínima) y, si aun así no se pudo ubicar, se dice el motivo real (antes siempre decía
        «dale Analizar», aunque la playlist ya estuviera analizada)."""
        def run():
            key = biblioteca.norm(Path(path).stem)
            vl = dict(self._cfg.get("version_links") or {})
            vl[tid] = sorted(set(vl.get(tid) or []) | {key})
            self._cfg["version_links"] = vl
            vf = dict(self._cfg.get("version_files") or {})
            vf[tid] = sorted(set(vf.get(tid) or []) | {str(path)})[-5:]
            self._cfg["version_files"] = vf
            config.save(self._cfg)
            analysis = self._build_analysis(light=True)
            rows = [(p, r) for p in analysis for r in p.get("tracks") or [] if r["id"] == tid]
            ok = any(r["status"] != "missing" for _, r in rows)
            why = None
            if not ok:
                busy = [k for k in self._running if k != f"version:{tid}"]
                if not rows:
                    why = "Esa canción ya no está en tus playlists analizadas (¿la quitaste de la playlist?)."
                elif not os.path.isfile(path):
                    why = (f"El archivo ya no está en {Path(path).parent.name}: " +
                           ("otra tarea lo está moviendo ahora. Quedó anotado: se cruza solo cuando termine."
                            if busy else "lo moviste o lo movió Organizar. Quedó anotado: se cruza solo en el próximo análisis."))
                elif all(p.get("pending") for p, _ in rows):
                    why = f"Quedó anotado, pero «{rows[0][0]['name']}» está sin analizar: dale Analizar a esa playlist."
                else:
                    why = "Quedó anotado, pero no pude cruzarla todavía. Dale ⟳ Analizar y si sigue igual avísame."
                config.log(f"usar esta versión sin cruce: {tid} {path} -> {why}")
            return {"analysis": analysis, "matched": ok, "why": why, "inbox": self.inbox_status()}
        return self._task(run, f"version:{tid}", "Usar esta versión")

    # ---------- vigilante de la carpeta de descargas ----------
    def _inbox_signature(self):
        inbox = Path(self._cfg["inbox"])
        skip = {self._cfg.get("inbox_done", "_organizadas"), "_duplicados"}
        ex = reglas.Excluder({**reglas.get(self._cfg), "min_seconds": 0})  # sin leer duraciones: es cada 4 s
        sig = []
        if not inbox.is_dir():
            return (), 0
        for dirpath, dirnames, filenames in os.walk(inbox):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in skip
                           and not ex.dir_excluded(os.path.join(dirpath, d))]
            for fn in filenames:
                if fn.startswith(".") or Path(fn).suffix.lower() not in config.AUDIO_EXT:
                    continue
                if ex.file_excluded(os.path.join(dirpath, fn)):
                    continue
                try:
                    st = os.stat(os.path.join(dirpath, fn))
                except OSError:
                    continue
                sig.append((os.path.join(dirpath, fn), st.st_size, int(st.st_mtime)))
        sig.sort()
        return tuple(sig), len(sig)

    def _watch_inbox(self):
        """Cada pocos segundos mira la carpeta de descargas. Si cambió (y el archivo terminó
        de copiarse), recalcula lo que hay por organizar y avisa a la ventana."""
        import time
        self._inbox_sig = None
        self._inbox_n = (0.0, 0)
        self._inbox_path = self._cfg.get("inbox")
        last_seen, stable = None, 0
        tick = 0
        while True:
            time.sleep(4)
            tick += 1
            if tick % 2 == 0:  # cada ~8 s: ¿creaste una carpeta nueva en tus carpetas de música?
                try:
                    self._check_new_folders()
                    self._check_linked_folders()
                except Exception as e:
                    config.log(f"vigilante de carpetas nuevas: {e!r}")
            if tick % 15 == 3:  # cada ~60 s: ¿terminó la pausa de Spotify? hacer lo que quedó pendiente
                try:
                    if not any(k.startswith(("analyze", "list", "spotify_queue")) for k in list(self._running)):
                        self.spotify_queue_run(auto=True)
                except Exception as e:
                    config.log(f"cola de Spotify: {e!r}")
            if tick % 6 == 1:  # cada ~24 s: ¿creaste una playlist en tu programa de DJ?
                try:
                    if tick == 1:  # nombre de la carpeta cambiado antes de esta versión
                        import carpeta_dj
                        carpeta_dj.detect(self._cfg, [p["name"] for p in self._analysis() or []])
                    if self._cfg.get("dj_folder_pending") and not self._running:
                        r = self._apply_folder_rename()  # el programa que estaba abierto ya se cerró
                        if r and r["done"] and self._window:
                            self._window.evaluate_js(f"window.onFolderRenamed && onFolderRenamed({json.dumps(r)})")
                    self._check_new_dj()
                except Exception as e:
                    config.log(f"vigilante de playlists de DJ: {e!r}")
            try:
                if self._cfg.get("inbox") != self._inbox_path:   # cambiaste la carpeta en Ajustes
                    self._inbox_path = self._cfg.get("inbox")
                    self._inbox_sig, last_seen, stable = None, None, 0
                sig, n = self._inbox_signature()
                self._inbox_n = (time.time(), n)
                if sig != last_seen:          # algo cambió: esperar a que deje de cambiar (descarga en curso)
                    last_seen, stable = sig, 0
                    continue
                stable += 1
                if sig == self._inbox_sig or stable < 1:
                    continue
                prev = set(p for p, _, _ in (self._inbox_sig or ()))
                nuevos = [p for p, _, _ in sig if p not in prev] if self._inbox_sig is not None else []
                if self._files.locked():
                    continue  # se están moviendo archivos: se revisa cuando termine
                if not self._state.acquire(blocking=False):
                    continue  # otra tarea está guardando; se reintenta en unos segundos
                try:
                    self._inbox_sig = sig
                    if any(p.get("tracks") is not None for p in self._load_sp()["playlists"]):
                        self._build_analysis(light=True, quiet=True)
                finally:
                    self._state.release()
                self._emit_inbox(n, nuevos)
            except Exception as e:
                config.log(f"vigilante de descargas: {e!r}")

    # ---------- carpetas y playlists nuevas -> ¿importarlas como playlist? ----------
    def _retire_old_folders(self):
        """Carpetas de playlists que fusionaste o eliminaste antes de esta versión y quedaron con algo adentro:
        no son playlists nuevas (se reconocen por los movimientos de «Fusionar» / «Eliminar» en Historial)."""
        import carpetas_nuevas as CN
        try:
            for f in sorted(historial.DIR.glob("*.json")) if historial.DIR.is_dir() else []:
                op = json.loads(f.read_text("utf-8"))
                if op.get("undone") or not str(op.get("label") or "").startswith(("Fusionar «", "Eliminar «")):
                    continue
                for d in {str(Path(a).parent) for a, _ in op.get("moves") or []}:
                    if os.path.isdir(d):
                        CN.mark(d, known=True, dismissed=True)
        except Exception as e:
            config.log(f"carpetas de playlists eliminadas: {e!r}")

    def _check_new_folders(self):
        """Avisa (una vez por sesión) de carpetas nuevas en tus carpetas de música, aunque estén vacías.
        Espera a que la carpeta deje de cambiar (por si todavía estás copiando archivos)."""
        import carpetas_nuevas as CN
        seen = getattr(self, "_fold_seen", None)
        if seen is None:
            seen = self._fold_seen = {}
            self._retire_old_folders()
        told = self._told()
        new = [x for x in CN.pending(self._cfg, self._analysis(), with_counts=False) if x["new"]]
        ready = []
        for x in new:
            n = CN.count_audio(x["path"])
            if seen.get(x["path"]) == n and ("f:" + x["path"]) not in told:
                ready.append({**x, "kind": "folder", "count": n})
            seen[x["path"]] = n
        self._announce(ready)

    def _told(self):
        if getattr(self, "_fold_told", None) is None:
            self._fold_told = set()
        return self._fold_told

    def _announce(self, items):
        if not items or not self._window:
            return
        for x in items:
            self._told().add(("f:" + x["path"]) if x["kind"] == "folder" else f"d:{x['program']}:{x['ref']}")
        self._window.evaluate_js(f"window.onNewFolders && onNewFolders({json.dumps(items)})")

    def _imported_dj_keys(self):
        import carpetas_nuevas as CN
        return {CN.dj_key(e["program"], e["ref"]) for e in self._cfg.get("folder_playlists") or [] if e.get("program")}

    def _check_new_dj(self, force=False):
        """Playlists que creaste en Rekordbox / Traktor / Serato / Engine. Avisa cuando ya tienen canciones
        y dejaron de cambiar. La primera vez solo toma nota de las que ya existen."""
        import carpetas_nuevas as CN
        import dj_playlists as DJ
        if not hasattr(self, "_dj_last"):
            self._dj_last, self._dj_stamp, self._dj_counts = {}, {}, {}
        ready = []
        for prog in DJ.enabled_programs(self._cfg):
            stamp = DJ.stamp(self._cfg, prog)
            if not force and stamp is not None and stamp == self._dj_stamp.get(prog) and prog in self._dj_last:
                lists = self._dj_last[prog]
            else:
                lists = DJ.read(self._cfg, prog)
                if lists is None:
                    continue
                self._dj_last[prog], self._dj_stamp[prog] = lists, stamp
                if CN.dj_baseline(prog, lists):
                    continue
            for ref, v in CN.dj_new(prog, lists, self._imported_dj_keys()).items():
                k = f"{prog}:{ref}"
                n = len(v["paths"])
                if reglas.is_work_name(v["name"]):
                    continue
                if n and self._dj_counts.get(k) == n and f"d:{k}" not in self._told():
                    nov = self._dj_novelty(v["name"], v["paths"])
                    if not nov["new"]:
                        # todo lo de esa playlist ya está en BrainOrder: no hay nada nuevo que preguntar
                        self._told().add(f"d:{k}")
                        config.log(f"{DJ.LABELS[prog]}: «{v['name']}» no trae música nueva ({len(nov['have'])} ya estaban)")
                    else:
                        ready.append({"kind": "dj", "program": prog, "label": DJ.LABELS[prog], "ref": ref,
                                      "name": v["name"], "count": n, **self._nov_summary(nov)})
                self._dj_counts[k] = n
        self._announce(ready)

    def _dj_novelty(self, name, paths, lib=None):
        import novedades
        return novedades.novelty(self._cfg, self._analysis() or [], name, paths, lib)

    @staticmethod
    def _nov_files(nov):
        """Canciones de la playlist: las nuevas + tu archivo de siempre en lugar de cada repetida."""
        out, seen = [], set()
        for f in list(nov["new"]) + [h["existing"] for h in nov["have"] if h["why"] != "repetida_en_la_playlist"]:
            k = plataforma.path_key(os.path.normpath(f))
            if k not in seen:
                seen.add(k)
                out.append(f)
        return out

    @staticmethod
    def _nov_summary(nov):
        why = {}
        for h in nov["have"]:
            why[h["why"]] = why.get(h["why"], 0) + 1
        return {"new_count": len(nov["new"]), "have_count": len(nov["have"]), "have_why": why,
                "missing": nov["missing"], "existing": nov["existing"]}

    def folders(self):
        """Carpetas sin playlist, playlists nuevas de tus programas de DJ y lo que ya importaste."""
        import carpetas_nuevas as CN
        import dj_playlists as DJ
        try:
            pend = CN.pending(self._cfg, self._analysis())
        except Exception as e:
            return {"ok": False, "error": str(e)}
        dj = []
        import novedades
        lib = novedades.Biblioteca(self._analysis() or [])
        for prog, lists in (getattr(self, "_dj_last", None) or {}).items():
            for ref, v in CN.dj_new(prog, lists, self._imported_dj_keys()).items():
                try:
                    extra = self._nov_summary(self._dj_novelty(v["name"], v["paths"], lib))
                except Exception as e:
                    config.log(f"novedades de «{v['name']}»: {e!r}")
                    extra = {}
                dj.append({"kind": "dj", "program": prog, "label": DJ.LABELS[prog], "ref": ref, "name": v["name"],
                           "count": len(v["paths"]), "new": True, **extra})
        sp = self._sp()
        imported = [{**e, "label": DJ.LABELS.get(e.get("program"), "")} for e in self._cfg.get("folder_playlists") or []]
        import cola_spotify
        return {"ok": True, "folders": [{**x, "kind": "folder"} for x in pend], "dj": dj, "imported": imported,
                "queue": cola_spotify.summary(),
                "spotify": {"connected": sp.connected, "can_write": sp.can_write,
                            "paused": spotify_api.paused_until()}}

    def folder_dismiss(self, path, forever=False):
        import carpetas_nuevas as CN
        if forever:
            CN.mark(path, dismissed=True)
        self._told().add("f:" + path)
        return {"ok": True}

    def dj_dismiss(self, program, ref, forever=False):
        import carpetas_nuevas as CN
        if forever:
            CN.dj_mark(program, ref, dismissed=True)
        self._told().add(f"d:{program}:{ref}")
        return {"ok": True}

    def folder_import(self, path, opts=None):
        """Convierte una carpeta (de tu carpeta de playlists o de tus carpetas de música) en playlist."""
        opts = opts or {}

        def run():
            import carpetas_nuevas as CN
            from fuentes import carpetas as FC
            p = Path(path)
            roots = CN.watched_roots(self._cfg)

            def within(r):
                # también las que están dentro de subcarpetas (como en Rekordbox: «Latino / Bachata»), y aunque
                # la carpeta de música sea un acceso directo o esté escrita distinto (mayúsculas, ~, /private…)
                for a, b in ((p, r), (p.resolve(), Path(r).resolve())):
                    if estructura.inside(a, b) and CN._key(a) != CN._key(b):
                        return True
                return False
            offered = {CN._key(x["path"]) for x in CN.unmatched(self._cfg, self._analysis() or [])}
            if not (p.is_dir() and (CN._key(p) in offered or any(within(r) for r in roots))):
                raise unificar.UnifyError("Esa carpeta ya no está dentro de tus carpetas de música.")
            files = FC.audio_files(p)
            entry = {"name": p.name, "path": str(p)}
            out = self._import_playlist(p.name, files, opts, entry, FC.pid_for(p), src_folder=p)
            CN.mark(p, known=True, imported=True)  # ya no aparece en «Playlists nuevas»
            return out
        return self._task(run, f"folder:{path}", f"Importar «{Path(path).name}»")

    def dj_import(self, program, ref, opts=None):
        """Convierte una playlist que creaste en un programa de DJ en playlist de BrainOrder."""
        return self._task(lambda: self._dj_import_one(program, ref, opts or {}), f"djimport:{program}:{ref}",
                          "Importar playlist")

    def dj_import_all(self, program, refs, opts=None):
        """Agrega de una vez varias playlists del programa (pedido de Frank: que estén TODAS las de Rekordbox).
        opts.keep_folder: su carpeta en Rekordbox pasa a ser su grupo («Crossover / MGNO»); sin carpeta, sin grupo
        («Organizar»). Spotify solo si lo pides (gasta la cuota)."""
        opts = dict(opts or {})

        def run():
            import dj_playlists as DJ
            lists = DJ.read(self._cfg, program) or {}
            refs_ = [str(r) for r in refs or [] if str(r) in lists and not reglas.is_work_name(lists[str(r)]["name"])]
            res = {"done": [], "errors": [], "total": len(refs_)}
            for i, ref in enumerate(refs_, 1):
                v = lists[ref]
                self._progress(f"Agregando «{v['name']}» ({i}/{len(refs_)})…", (i - 1) / max(1, len(refs_)))
                o = {k: x for k, x in opts.items() if k != "keep_folder"}
                o["adopt_later"] = True
                if opts.get("keep_folder") and v.get("folder"):
                    o["group"] = grupos.norm(v["folder"])
                try:
                    out = self._dj_import_one(program, ref, o, lists)
                    res["done"].append({"name": v["name"], "group": o.get("group", ""),
                                        "new": (out.get("result") or {}).get("files", 0)})
                except Exception as e:
                    config.log(f"agregar «{v['name']}» de {program}: {e!r}")
                    res["errors"].append({"name": v["name"], "error": str(e)})
            if program == "rekordbox" and res["done"] and not rekordbox_sync.rekordbox_running():
                # las originales a la carpeta de BrainOrder y, con grupos como carpetas, a la de su grupo
                self._progress("Moviendo las originales a la carpeta de BrainOrder en Rekordbox…", 0.95)
                try:
                    res["adopt"] = bool(self._rb_adopt_run())
                    self._grp_rb_run()
                except Exception as e:
                    config.log(f"mover las originales: {e!r}")
                    res["adopt_error"] = str(e)
            res["pending"] = len(self._cfg.get("rb_adopt") or []) + len(self._cfg.get("grp_moves") or {})
            with self._state:
                analysis = self._build_analysis(light=True) if self._analysis() else self._analysis()
            config.log(f"Agregar todas de {program}: {len(res['done'])} agregadas, {len(res['errors'])} con error")
            return {"result": res, "analysis": analysis, "pl_groups": dict(self._cfg.get("pl_groups") or {})}
        return self._task(run, f"djimportall:{program}", "Agregar playlists de Rekordbox", files=True)

    def _dj_import_one(self, program, ref, opts, lists=None):
        """Lo de dj_import (sin tarea propia, para poder agregar varias seguidas)."""
        import carpetas_nuevas as CN
        import dj_playlists as DJ
        from fuentes import carpetas as FC
        if lists is None:
            lists = DJ.read(self._cfg, program)
        pl = (lists or {}).get(str(ref))
        if not pl:
            raise unificar.UnifyError(f"No encontré esa playlist en {DJ.LABELS.get(program, program)}.")
        # dónde dejarla: con otro nombre (opts.name) o sumada a una playlist que ya tienes (opts.into)
        name = " ".join(str(opts.get("name") or "").split()) or pl["name"]
        pl = {**pl, "name": name}
        nov = self._dj_novelty(name, pl["paths"])
        into = opts.get("into")
        if into:
            ex = next((p for p in self._analysis() or [] if p["id"] == into), None)
            if ex is None:
                raise unificar.UnifyError("No encontré la playlist a la que la querías sumar.")
            nov["existing"] = {"id": ex["id"], "name": ex["name"], "source": ex.get("source") or fuentes.source_of(ex["id"])}
        summary = self._nov_summary(nov)
        if nov["existing"]:
            # ya hay una playlist de BrainOrder con ese nombre (o la elegiste): no se crea otra, se le suma lo nuevo
            out = self._dj_add_to_existing(nov, opts)
            out["result"].update(summary)
            CN.dj_mark(program, ref, done=True)
            mk = CN.dj_key(program, ref)  # sumada a otra: no vuelve a salir como «perdida» (ver rb_outside)
            if mk not in (self._cfg.get("dj_merged") or []):
                with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                    self._cfg["dj_merged"] = (self._cfg.get("dj_merged") or []) + [mk]
                config.save(self._cfg)
            self._dj_group(out.get("pid"), opts)
            out["result"]["adopt"] = self._rb_adopt_after_import(program, ref, out, opts)
            if out["result"]["adopt"] and out["result"]["adopt"].get("state") == "done":
                out["analysis"] = self._analysis()
            return out
        # la playlist queda completa, pero lo que ya tenías se usa desde tu archivo de siempre:
        # solo la música nueva se pasa a tu carpeta de playlists (nada se copia dos veces)
        files = self._nov_files(nov)
        entry = {"name": pl["name"], "program": program, "ref": str(ref)}
        if not files:
            # 2.53.0: antes se marcaba «ya agregada» SIN crearla y desaparecía de todas partes. Ahora queda como
            # playlist de BrainOrder (sus canciones se leen de Rekordbox; no se copia ni se mueve ningún archivo)
            o2 = {**opts, "move": False, "csv": False, "origin": program}
            out = self._import_playlist(pl["name"], list(pl["paths"]) if opts.get("spotify") else [], o2, entry,
                                        FC.dj_pid(program, ref))
            out["result"].update(summary)
            out["result"]["nothing_new"] = True
            CN.dj_mark(program, ref, done=True)
            self._dj_group(out.get("pid"), opts)
            out["result"]["adopt"] = self._rb_adopt_after_import(program, ref, out, opts)
            return out
        out = self._import_playlist(pl["name"], files, {**opts, "origin": program}, entry, FC.dj_pid(program, ref))
        out["result"].update(summary)
        CN.dj_mark(program, ref, done=True)
        self._dj_group(out.get("pid"), opts)
        out["result"]["adopt"] = self._rb_adopt_after_import(program, ref, out, opts)
        if out["result"]["adopt"] and out["result"]["adopt"].get("state") == "done":
            out["analysis"] = self._analysis()
        return out

    def _dj_group(self, pid, opts):
        """Si al importarla elegiste un grupo, la playlist queda en ese grupo."""
        if pid and (opts or {}).get("group"):
            try:
                self.set_pl_group([pid], opts["group"])
            except Exception as e:
                config.log(f"grupo al importar: {e!r}")

    def rb_outside(self):
        """TODAS tus playlists de Rekordbox fuera de la carpeta de BrainOrder (también las que ya estaban antes
        de usar BrainOrder), con lo que traen de nuevo, para que elijas si las agregas y dónde."""
        def run():
            import carpetas_nuevas as CN
            import dj_playlists as DJ
            import novedades
            if not destinos.DESTINATIONS["rekordbox"].available(self._cfg):
                raise rekordbox_sync.RekordboxError("No encontré la librería de Rekordbox en este computador.")
            self._progress("Leyendo tus playlists de Rekordbox…", 0.05)
            lists = DJ.read(self._cfg, "rekordbox")
            if lists is None:
                raise rekordbox_sync.RekordboxError("No pude leer las playlists de Rekordbox.")
            st = CN.load()
            linked = self._imported_dj_keys()
            lib = novedades.Biblioteca(self._analysis() or [])
            bo_names = {self._norm_name(p.get("name")) for p in self._analysis() or []}
            merged = set(self._cfg.get("dj_merged") or [])
            items, n = [], len(lists)
            for i, (ref, v) in enumerate(sorted(lists.items(), key=lambda kv: (kv[1].get("folder", ""), kv[1]["name"].lower()))):
                if i % 10 == 0:
                    self._progress(f"Revisando «{v['name']}» ({i + 1}/{n})…", 0.1 + 0.85 * i / max(1, n))
                k = CN.dj_key("rekordbox", ref)
                if k in linked or reglas.is_work_name(v["name"]):
                    continue  # ya es una playlist de BrainOrder, o una lista de trabajo (no es música nueva)
                lost = False
                if k in st["dj_done"]:
                    if k in merged or self._norm_name(v["name"]) in bo_names:
                        continue  # la sumaste a una (o ya hay una con ese nombre)
                    lost = True  # antes de 2.53 se marcaba «agregada» sin crearla: vuelve a salir
                try:
                    extra = self._nov_summary(self._dj_novelty(v["name"], v["paths"], lib))
                except Exception as e:
                    config.log(f"novedades de «{v['name']}»: {e!r}")
                    extra = {}
                state = "dismissed" if k in st["dj_dismissed"] else ("new" if lost else ("old" if k in st["dj_known"] else "new"))
                items.append({"kind": "dj", "program": "rekordbox", "label": DJ.LABELS["rekordbox"], "ref": ref,
                              "name": v["name"], "folder": v.get("folder") or "", "count": len(v["paths"]),
                              "state": state, "new": state == "new", **extra})
            self._progress("Listo.", 1)
            try:
                adopt_old = len(self._rb_adopt_candidates())
            except Exception as e:
                config.log(f"playlists agregadas fuera de la carpeta: {e!r}")
                adopt_old = 0
            return {"items": items, "total": n, "adopt_old": adopt_old,
                    "adopt_pending": len(self._cfg.get("rb_adopt") or [])}
        return self._task(run, "rb_outside", "Playlists de Rekordbox")

    @staticmethod
    def _norm_name(name):
        return " ".join(unicodedata.normalize("NFC", str(name or "")).casefold().split())

    def dj_undismiss(self, program, ref):
        import carpetas_nuevas as CN
        CN.dj_undismiss(program, ref)
        self._told().discard(f"d:{program}:{ref}")
        return {"ok": True}

    # ---------- la original de Rekordbox pasa a la carpeta de BrainOrder (sin tenerla dos veces) ----------
    def _rb_adopt_add(self, jobs):
        cur = [j for j in self._cfg.get("rb_adopt") or [] if str(j["ref"]) not in {str(x["ref"]) for x in jobs}]
        self._cfg["rb_adopt"] = cur + list(jobs)
        config.save(self._cfg)

    def _rb_adopt_run(self, interactive=False):
        """Mueve (o quita, si la sumaste a otra) en Rekordbox las playlists originales que agregaste a
        BrainOrder. Necesita Rekordbox cerrado; si está abierto queda pendiente y se hace al cerrarlo."""
        import rb_cambios
        jobs = list(self._cfg.get("rb_adopt") or [])
        if not jobs:
            return None
        if rekordbox_sync.rekordbox_running():
            if interactive:
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto: ciérralo para mover tus playlists a la carpeta de BrainOrder.")
            return None
        names = {p["id"]: p["name"] for p in self._analysis() or []}
        for j in jobs:  # el nombre que tiene hoy en BrainOrder (por si la renombraste mientras tanto)
            if j.get("pid") in names and j.get("mode") != "delete":
                j["name"] = names[j["pid"]]
        res = rekordbox_sync.adopt(self._cfg, jobs, self._progress)
        rb_cambios.merge_baseline(res.pop("baseline", None))
        done = {str(j["ref"]) for j in res.pop("done", [])}
        # sigue marcada como nacida en Rekordbox: Organizar no la reescribe (no hay copia) y lo que cambies en
        # ella pasa solo a BrainOrder / Spotify (Rekordbox manda)
        with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
            self._cfg["rb_adopt"] = [j for j in self._cfg.get("rb_adopt") or [] if str(j["ref"]) not in done]
        config.save(self._cfg)
        folder = self._cfg.get("rekordbox_folder") or "BrainOrder"
        msg = []
        if res["moved"] or res["merged"]:
            msg.append(f"{res['moved'] + res['merged']} playlist(s) movida(s) a «{folder}» en Rekordbox")
        if res["deleted"]:
            msg.append(f"{res['deleted']} original(es) quitada(s) de Rekordbox (sus canciones ya están en la playlist donde las sumaste)")
        self._rb_log(msg)
        try:
            self._build_analysis(light=True)
        except Exception as e:
            config.log(f"análisis después de mover playlists: {e!r}")
        return {**res, "messages": msg}

    def _rb_adopt_after_import(self, program, ref, out, opts):
        """Después de agregar una playlist de Rekordbox: la original va a la carpeta de BrainOrder (o se quita
        si la sumaste a otra). -> dict para el resultado (estado y motivo)."""
        if program != "rekordbox" or not opts.get("adopt", True):
            return None
        res = out.get("result") or {}
        pid = out.get("pid")
        if not pid:
            return None
        if res.get("merged_into"):
            sp = res.get("spotify") or {}
            if sp.get("state") == "queued":
                return {"state": "kept", "why": "Spotify está en pausa: la original se queda hasta confirmar que todas sus canciones llegaron"}
            if sp.get("unresolved"):
                return {"state": "kept", "why": f"{len(sp['unresolved'])} de sus canciones no están en Spotify: la original se queda para no perderlas"}
            job = {"ref": str(ref), "pid": pid, "name": res["merged_into"], "mode": "delete"}
        else:
            job = {"ref": str(ref), "pid": pid, "name": res.get("name"), "mode": "move"}
        self._rb_adopt_add([job])
        if opts.get("adopt_later"):
            return {"state": "pending", "mode": job["mode"]}  # varias seguidas: se mueven todas juntas al final
        try:
            r = self._rb_adopt_run()
        except Exception as e:
            config.log(f"mover la original a la carpeta de BrainOrder: {e!r}")
            return {"state": "pending", "why": str(e)}
        return {"state": "done", "mode": job["mode"]} if r is not None else {"state": "pending", "mode": job["mode"]}

    def rb_adopt_existing(self):
        """Las playlists de Rekordbox que agregaste ANTES de esta opción (siguen fuera de la carpeta): se
        mueven a la carpeta de BrainOrder."""
        def run():
            jobs = self._rb_adopt_candidates()
            if not jobs:
                return {"queued": 0, "result": None}
            self._rb_adopt_add(jobs)
            r = self._rb_adopt_run()
            return {"queued": len(jobs), "result": r, "pending": r is None,
                    "analysis": self._analysis() if r else None}
        return self._task(run, "rb_adopt", "Mover playlists a la carpeta de BrainOrder")

    def _rb_adopt_candidates(self, lists=None):
        """Las que agregaste de Rekordbox y siguen fuera de la carpeta de BrainOrder (sin moverlas)."""
        import dj_playlists as DJ
        if lists is None:
            lists = DJ.read(self._cfg, "rekordbox") or {}
        outside = {ref: v for ref, v in lists.items()}
        jobs, seen = [], set()
        from fuentes import carpetas as FC
        for e in self._cfg.get("folder_playlists") or []:
            if e.get("program") == "rekordbox" and str(e.get("ref")) in outside:
                jobs.append({"ref": str(e["ref"]), "pid": FC.entry_pid(e), "name": e.get("name") or outside[str(e["ref"])]["name"], "mode": "move"})
                seen.add(str(e["ref"]))
        origin = self._cfg.get("playlist_origin") or {}
        by_name = {}
        for ref, v in outside.items():
            by_name.setdefault(biblioteca.folder_key(v["name"]), []).append(ref)
        for p in self._analysis() or []:
            if (p.get("origin") or origin.get(p["id"])) != "rekordbox":
                continue
            refs = [r for r in by_name.get(biblioteca.folder_key(p["name"]), []) if r not in seen]
            if len(refs) == 1:  # solo si no hay duda de cuál es
                jobs.append({"ref": refs[0], "pid": p["id"], "name": p["name"], "mode": "move"})
                seen.add(refs[0])
        pend = {str(j["ref"]) for j in self._cfg.get("rb_adopt") or []}
        # solo las que de verdad están fuera de la carpeta (y no están ya en cola)
        return [j for j in jobs if j["ref"] not in pend and not self._rb_inside_folder(j["ref"])]

    def rb_adopt_run(self):
        def run():
            r = self._rb_adopt_run(interactive=True) or {}
            return {"result": r, "analysis": self._analysis()}
        return self._task(run, "rb_adopt", "Mover playlists a la carpeta de BrainOrder")

    def _rb_inside_folder(self, ref):
        """¿Esa playlist de Rekordbox ya está dentro de la carpeta de BrainOrder?"""
        try:
            import rb_cambios
            state = rb_cambios.read_state(self._cfg) or {}
            return str(ref) in state
        except Exception:
            return False

    def _dj_add_to_existing(self, nov, opts):
        """La playlist de Rekordbox se llama igual que una de BrainOrder: se le suman solo las canciones nuevas."""
        from fuentes import carpetas as FC
        ex = nov["existing"]
        pid, name, src = ex["id"], ex["name"], ex.get("source") or fuentes.source_of(ex["id"])
        files = self._nov_files(nov)
        res = {"name": name, "files": len(nov["new"]), "merged_into": name}
        if not files:
            res["nothing_new"] = True
            return {"analysis": self._analysis() or [], "result": res, "pid": pid,
                    "index": next((i for i, a in enumerate(self._analysis() or []) if a["id"] == pid), None)}
        self._set_stage(0, 40)
        if opts.get("move", True):
            files, res["move"] = self._move_to_root(name, files)
        self._set_stage(40, 85)
        if src == "spotify":
            if opts.get("spotify", True):
                res["spotify"] = self._spotify_do({"kind": "merge_add", "pid": pid, "name": name, "uris": [],
                                                   "paths": files, "queries": []})
        elif src == FC.KEY:
            FC.remember(pid, files)
            meta = next((m for m in FC.list_playlists(self._cfg) if m["id"] == pid), None)
            if meta:
                tracks = FC.tracks(self._cfg, meta, self._progress)

                def put(data):
                    cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                    if cur is not None:
                        cur.update(meta, tracks=tracks, analyzed_snapshot=meta["snapshot"])
                self._update_sp(put)
        else:
            res["platform_note"] = "Esa playlist es de otra plataforma: las canciones quedan en su carpeta; en la plataforma agrégalas tú."
        self._set_stage(85, 100)
        analysis = self._build_analysis(light=True)
        self._progress(f"«{name}»: {len(nov['new'])} canción(es) nueva(s) sumada(s).", 1)
        idx = next((i for i, a in enumerate(analysis) if a["id"] == pid), None)
        return {"analysis": analysis, "result": res, "pid": pid, "index": idx}

    def _move_to_root(self, name, files, src_folder=None):
        """Pasa los archivos de la playlist importada a su carpeta dentro de tu carpeta de playlists
        (<carpeta de playlists>/<nombre>). Corrige rutas en Rekordbox y tus otros programas, queda en
        Historial y, si era una carpeta, se quita la carpeta vieja si quedó vacía. -> (archivos, resumen)"""
        import carpetas_nuevas as CN
        root = Path(self._cfg["dest_root"])
        if src_folder is not None and estructura.inside(src_folder, root) and \
                CN._key(Path(src_folder).parent) != CN._key(root):
            dest = Path(src_folder)  # ya está en tu carpeta de playlists, dentro de una subcarpeta: ahí se queda
        else:
            dest = biblioteca.resolve_folder(root, name)
            if any(plataforma.path_key(a.get("folder") or "") == plataforma.path_key(dest) and
                   rekordbox_sync.twin_key(a["name"]) != rekordbox_sync.twin_key(name) for a in self._analysis() or []):
                dest = root / config.safe_name(name)  # esa carpeta es de otra playlist (solo cambia el emoji…)
        # la crea BrainOrder para esta playlist: no es una «carpeta nueva» por la que haya que preguntar
        CN.mark(dest, known=True, imported=True)
        # las que ya son de OTRA playlist de BrainOrder se quedan en su carpeta (no se le quitan a esa playlist)
        used = {CN._key(r["source"]) for p in self._analysis() or [] for r in p["tracks"]
                if r.get("source") and r.get("status") in ("ok", "elsewhere")}
        ops = [(f, str(dest)) for f in files if os.path.exists(f) and CN._key(Path(f).parent) != CN._key(dest)
               and CN._key(f) not in used]
        info = {"dest": str(dest), "moved": 0, "skipped": [], "already": len(files) - len(ops)}
        if not ops:
            dest.mkdir(parents=True, exist_ok=True)
            if src_folder is not None and CN._key(src_folder) != CN._key(dest):
                self._remove_if_empty(Path(src_folder))
            return files, info
        self._dj_precheck()
        dest.mkdir(parents=True, exist_ok=True)
        # la mudanza de siempre (rutas en tus programas, Historial, fijadas): la misma que usa todo lo demás
        res = self._relocate_ops(ops, f"Importar «{name}»")
        changes = res.get("changes") or {}
        if res.get("op_id"):
            info["op_id"] = res["op_id"]
        info["moved"], info["skipped"] = res["moved"], res["skipped"]
        info["rekordbox"] = res.get("rekordbox")
        if src_folder is not None and CN._key(src_folder) != CN._key(dest):
            self._remove_if_empty(Path(src_folder))
        new_files = [changes.get(f, f) for f in files]
        return new_files, info

    # ---------- cola de Spotify (lo que quedó pendiente por la pausa) ----------
    _Q_ORDER = {"rename": 0, "delete": 1, "remove": 2, "remove_nth": 2, "replace": 2, "merge_add": 2, "add": 3, "import": 4, "reorder": 5}

    def _queue_blocked(self):
        """¿Por qué no se pueden hacer los pendientes ahora mismo? -> texto o None."""
        until = spotify_api.paused_until()
        if until:
            import time as _t
            return f"Spotify pidió esperar hasta las {_t.strftime('%H:%M', _t.localtime(until))}"
        if not self._spotify_on():
            return "Spotify está apagado en Conexiones"
        sp = self._sp()
        if not sp.connected:
            return "Spotify no está conectado"
        if not sp.can_write:
            return "Falta el permiso de editar playlists: dale a Reconectar Spotify y acéptalo"
        return None

    def _queue_first(self):
        """Antes de leer NADA de Spotify se hacen los pendientes (así la cuota se gasta primero en lo que
        quedó a medias y no en volver a leer playlists). -> (hechos, quedan)"""
        import cola_spotify as Q
        if not Q.load():
            return 0, 0
        if self._queue_blocked():
            return 0, len(Q.load())
        self._progress("Primero, lo pendiente en Spotify…")
        r = self._process_spotify_queue(rebuild=False) or {}
        return len(r.get("done") or []), len(Q.load())

    def _process_spotify_queue(self, force=False, rebuild=True, auto=False):
        """Hace lo pendiente en Spotify si ya se puede: lo barato primero (renombrar, eliminar), después
        agregar canciones y crear playlists. Lo que ya se buscó queda guardado en cada pendiente."""
        import cola_spotify as Q
        from fuentes import carpetas as FC
        lock = self.__dict__.setdefault("_q_lock", threading.Lock())
        if not Q.load():
            return None
        why = self._queue_blocked()
        if why:
            self._queue_report(blocked=why)
            return None
        if not lock.acquire(blocking=False):
            return {"busy": True, "done": [], "failed": []}  # ya lo está haciendo otra tarea
        sp = self._sp()
        done, failed, errors, stopped = [], [], [], None
        self._q_mine, self._q_in_run = None, True  # la lista de tus playlists se lee UNA vez por vuelta
        try:
            # lo barato primero: renombrar/eliminar, y entre las playlists a crear, las que menos búsquedas
            # necesitan (las gigantes al final: con la cuota de un día alcanzan a pasar muchas pequeñas)
            jobs = sorted(Q.load(), key=lambda j: (self._Q_ORDER.get(j.get("kind"), 9), self._job_cost(j), j.get("created") or ""))
            import time as _t
            for n, job in enumerate(jobs, 1):
                # el vigilante no repite cada minuto un pendiente que viene fallando: espera cada vez más
                # (5, 10, 20… min, hasta 6 h) para no gastar la cuota de Spotify; «Hacerlos ya» lo intenta igual
                tr = int(job.get("tries") or 0)
                if auto and tr and _t.time() - float(job.get("last_try") or 0) < min(6 * 3600, 300 * 2 ** (tr - 1)):
                    continue
                self._progress(f"Pendiente {n}/{len(jobs)} para Spotify: {job.get('name')}", (n - 1) / max(1, len(jobs)))
                try:
                    if job["kind"] == "import":
                        entry = job["entry"]
                        keyf = (lambda e: (e.get("path"), e.get("program"), str(e.get("ref"))))
                        files = FC.member_paths(self._cfg, entry)
                        if files is None or not any(keyf(e) == keyf(entry) for e in self._cfg.get("folder_playlists") or []):
                            Q.remove(job["id"])  # la quitaste de BrainOrder o ya no existe: nada que hacer
                            continue
                        if not job.get("_resolved"):
                            job["paths"] = list(files)
                            Q.update(job["id"], paths=job["paths"], _resolved=True)
                        uris, unresolved = self._job_uris(job, sp)
                        pid, url, snap, reused, tracks = self._spotify_fill_uris(sp, job["name"], uris, job.get("_meta") or {})
                        pl_entry = {"id": pid, "name": job["name"], "source": "spotify", "snapshot": snap,
                                    "analyzed_snapshot": snap, "total": len(tracks), "tracks": tracks, "url": url}
                        # deja de ser «importada sin plataforma»: ahora es la playlist de Spotify
                        with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                            self._cfg["folder_playlists"] = [e for e in self._cfg.get("folder_playlists") or []
                                                             if keyf(e) != keyf(entry)]
                        if job.get("origin"):
                            pl_entry["origin"] = job["origin"]
                            self._cfg.setdefault("playlist_origin", {})[pid] = job["origin"]
                        config.save(self._cfg)
                        if entry.get("path") and os.path.isdir(entry["path"]):
                            self._link_folder(entry["path"], pid, job["name"], FC.audio_files(entry["path"]))

                        def put(data, pid=pid, pl_entry=pl_entry, local=job.get("local_pid")):
                            data["playlists"] = [x for x in data["playlists"] if x["id"] not in (pid, local)] + [pl_entry]
                        self._update_sp(put)
                        done.append({"name": job["name"], "kind": "import", "found": len(uris),
                                     "unresolved": unresolved, "reused": reused})
                    elif job["kind"] in ("rename", "delete", "merge_add", "remove", "reorder", "replace", "remove_nth"):
                        out = self._spotify_exec(job, sp) or {}
                        done.append({"name": job["name"], "kind": job["kind"], "found": out.get("added", out.get("removed", out.get("replaced", 0))),
                                     "unresolved": out.get("unresolved", 0), "reused": True})
                    elif job["kind"] == "add":
                        out = self._link_add_now(job["path"], job.get("files"), job=job)
                        done.append({"name": job["name"], "kind": "add", "found": out["added"],
                                     "unresolved": len(out["unresolved"]), "reused": True})
                    Q.remove(job["id"])
                except SpotifyPaused as e:
                    stopped = str(e)
                    break  # otra vez en pausa: lo que falta sigue en la cola (con lo ya buscado guardado)
                except SpotifyNetError as e:
                    # se cortó la conexión: no es culpa del pendiente (no cuenta como intento) y no se sigue
                    # golpeando a Spotify; lo ya buscado quedó guardado
                    Q.update(job["id"], error=str(e))
                    stopped = str(e)
                    break
                except SpotifyGone as e:
                    # la playlist ya no existe en Spotify (la borraste allá): el pendiente no tiene a dónde ir
                    gone = self._forget_gone(getattr(e, "pid", None) or job.get("pid"))
                    Q.remove(job["id"])
                    failed.append({"name": job.get("name"), "error": f"«{job.get('name')}» ya no existe en Spotify"
                                   + (" (desvinculada)" if gone else "")})
                except Exception as e:  # cualquier error: se anota en ESE pendiente y se sigue con los demás
                    if not isinstance(e, SpotifyError):
                        config.log(f"pendiente de Spotify «{job.get('name')}»: {traceback.format_exc()}")
                    msg = str(e) if isinstance(e, SpotifyError) else f"error interno ({e.__class__.__name__}: {e})"
                    tries = int(job.get("tries") or 0) + 1
                    errors.append({"name": job.get("name"), "kind": job.get("kind"), "error": msg})
                    if tries >= 3 and job.get("kind") not in ("merge_add", "add"):  # canciones agregadas no se pierden
                        Q.remove(job["id"])
                        failed.append({"name": job.get("name"), "error": msg})
                    else:
                        Q.update(job["id"], tries=tries, error=msg, last_try=_t.time())
        finally:
            self._q_mine, self._q_in_run = None, False
            lock.release()
            try:
                self._queue_report(done=done, failed=failed, errors=errors, stopped=stopped)
            except Exception as e:
                config.log(f"informe de pendientes: {e!r}")
        if done and rebuild:
            try:
                self._build_analysis(light=True, quiet=True)
            except Exception as e:
                config.log(f"cola de Spotify: {e!r}")
        if (done or failed) and self._window:
            payload = json.dumps({"done": done, "failed": failed, "left": len(Q.load())})
            self._window.evaluate_js(f"window.onSpotifyQueue && onSpotifyQueue({payload})")
        return {"done": done, "failed": failed, "errors": errors, "stopped": stopped, "left": len(Q.load())}

    def _job_cost(self, job):
        """Cuántas búsquedas en Spotify le faltan a un pendiente (para hacer primero los pequeños)."""
        if job.get("_resolved"):
            return len(job.get("paths") or []) + len(job.get("queries") or [])
        if job.get("kind") == "import":
            try:
                from fuentes import carpetas as FC
                return len(FC.member_paths(self._cfg, job.get("entry") or {}) or [])
            except Exception:
                return 10 ** 6
        return len(job.get("files") or []) + len(job.get("paths") or []) + len(job.get("queries") or [])

    def _queue_report(self, done=(), failed=(), errors=(), stopped=None, blocked=None):
        """Deja en _Informes un .txt con el último intento de pasar pendientes a Spotify (qué se hizo,
        por qué se detuvo, cada pendiente con su error) y lo último del registro sobre Spotify."""
        import time as _t
        import cola_spotify as Q
        until = spotify_api.paused_until()
        L = [f"BrainOrder — pendientes de Spotify · {config.CREDIT}",
             f"Último intento: {_t.strftime('%Y-%m-%d %H:%M:%S')} · versión {(actualizador.local_version() or {}).get('version')}", ""]
        if blocked:
            L.append(f"NO SE INTENTÓ: {blocked}")
        if until:
            L.append(f"Pausa de Spotify hasta {_t.strftime('%Y-%m-%d %H:%M', _t.localtime(until))} "
                     f"({'cuota de la app agotada' if spotify_api.pause_reason() == 'quota' else 'exceso de consultas'})")
        if stopped:
            L.append(f"SE DETUVO: {stopped}")
        sp = self._sp()
        granted = ((sp.token or {}).get("scope") or "")
        L.append(f"Spotify: {'conectado' if sp.connected else 'NO conectado'} · permiso de editar: {'sí' if sp.can_write else 'NO'}"
                 f" · encendido: {'sí' if self._spotify_on() else 'NO'} · scopes: {granted}")
        L += ["", f"HECHOS EN ESTE INTENTO ({len(done)})"] + [f"  ✓ {d.get('kind')} «{d.get('name')}» "
                                                           f"(agregadas {d.get('found')}, sin encontrar {d.get('unresolved')})" for d in done]
        L += ["", f"ERRORES EN ESTE INTENTO ({len(errors)})"] + [f"  ✗ {x.get('kind')} «{x.get('name')}»: {x.get('error')}" for x in errors]
        if failed:
            L += ["", f"DESCARTADOS TRAS 3 INTENTOS ({len(failed)})"] + [f"  ✗ «{x.get('name')}»: {x.get('error')}" for x in failed]
        jobs = Q.load()
        L += ["", f"QUEDAN EN LA COLA ({len(jobs)})"]
        for j in jobs:
            L.append(f"  • {j.get('kind')} «{j.get('name')}» · creado {j.get('created')} · intentos {j.get('tries') or 0}"
                     f" · por buscar {self._job_cost(j)} · ya encontradas {len(j.get('uris') or [])}"
                     f" · sin encontrar {j.get('_unresolved') or 0}" + (f"\n      último error: {j['error']}" if j.get("error") else ""))
        try:
            lines = config.LOG_FILE.read_text("utf-8", errors="ignore").splitlines()[-400:]
            sp_lines = [x for x in lines if "potify" in x or "pendiente" in x or "Traceback" in x or "Error" in x][-60:]
        except OSError:
            sp_lines = []
        L += ["", "REGISTRO (lo último sobre Spotify)"] + ["  " + x[:400] for x in sp_lines]
        Path(self._reports_dir(), "Pendientes de Spotify.txt").write_text("\n".join(L) + "\n", "utf-8")

    def _spotify_fill_uris(self, sp, name, uris, meta):
        """Crea la playlist con esas canciones o usa la tuya que ya se llama así (solo agrega lo que falte).
        Sin volver a leerla: las canciones se arman con lo que ya se sabe. -> (pid, url, snapshot, reutilizada, tracks)"""
        if not uris:
            raise SpotifyError(f"No encontré en Spotify ninguna canción de «{name}». Impórtala solo en BrainOrder.")
        existing = self._spotify_playlist_named(sp, name)
        if existing:
            pid = existing["id"]
            have = self._sp_have(pid, sp)
            add = [u for u in uris if u not in have]
            snap = sp.add_items(pid, add) if add else existing.get("snapshot")
            self._sp_append(pid, add, meta, snap)
            cur = next((x for x in self._load_sp()["playlists"] if x["id"] == pid), None)
            if cur and cur.get("tracks") is not None:
                return pid, existing.get("url"), cur.get("snapshot"), True, cur["tracks"]
            return pid, existing.get("url"), None, True, self._read_tracks({"id": pid, "name": name, "source": "spotify"})
        created = sp.create_playlist(name, description=f"Importada con {config.CREDIT}")
        if getattr(self, "_q_in_run", False) and self._q_mine is not None:  # otro pendiente con ese nombre la reutiliza
            self._q_mine.append({"id": created["id"], "name": name, "snapshot": None})
        snap = sp.add_items(created["id"], uris)
        tracks = []
        for u in dict.fromkeys(uris):
            tid, m = u.rsplit(":", 1)[-1], meta.get(u) or {}
            tracks.append({"id": tid, "name": m.get("name", ""), "artists": m.get("artists") or [], "album": m.get("album", ""),
                           "duration_ms": m.get("duration_ms") or 0, "url": f"https://open.spotify.com/track/{tid}",
                           "isrc": m.get("isrc", "")})
        return created["id"], (created.get("external_urls") or {}).get("spotify"), snap, False, tracks

    # ---------- clic derecho en una playlist: renombrar, eliminar, fusionar (en todas partes) ----------
    _SP_ID = __import__("re").compile(r"[A-Za-z0-9]{22}")

    def _pl_ctx(self, pid, analysis=None):
        """-> (playlist del análisis, fuente, entrada importada o None, carpeta real o None)"""
        from fuentes import carpetas as FC
        analysis = analysis if analysis is not None else (self._analysis() or [])
        pl = next((p for p in analysis if p["id"] == pid), None)
        if not pl:
            raise unificar.UnifyError("No encontré esa playlist. Vuelve a analizar.")
        src = pl.get("source") or fuentes.source_of(pid)
        entry = next((e for e in FC.entries(self._cfg) if FC.entry_pid(e) == pid), None) if src == "carpetas" else None
        folder = entry["path"] if entry and entry.get("path") else pl.get("folder")
        return pl, src, entry, folder

    def _is_foreign(self, pid):
        return pid in {p["id"] for p in self._load_sp().get("foreign_ok") or []}

    def _dj_closed(self):
        """Para renombrar / eliminar en los programas de DJ tienen que estar cerrados (todos, también Rekordbox)."""
        for k in destinos.enabled_keys(self._cfg):
            m = destinos.DESTINATIONS[k]
            if hasattr(m, "edit") and m.running():
                raise unificar.UnifyError(f"{m.LABEL} está abierto. Ciérralo para que el cambio quede también ahí.")

    def _dj_edit(self, renames=None, deletes=None):
        out, warn = {}, []
        for k in destinos.enabled_keys(self._cfg):
            m = destinos.DESTINATIONS[k]
            if not hasattr(m, "edit"):
                continue
            try:
                r = m.edit(self._cfg, renames, deletes)
                if r and (r.get("renamed") or r.get("deleted")):
                    out[k] = {**r, "label": m.LABEL}
            except Exception as e:
                warn.append(f"{m.LABEL}: {e}")
                config.log(f"editar playlists en {k}: {e!r}")
        try:
            import rb_cambios
            rb_cambios.follow(renames=renames, deletes=deletes)
        except Exception as e:
            config.log(f"foto de Rekordbox: {e!r}")
        return out, warn

    def _relocate_ops(self, ops, label, extra=None):
        """Mueve archivos con todo lo de siempre: rutas en tus programas, Historial (Deshacer), fijadas.
        extra(changes) -> dict que se guarda con la operación en Historial (por ejemplo dup_of)."""
        if not ops:
            return {"moved": 0, "skipped": [], "changes": {}}
        self._dj_precheck()
        if not self._files.acquire(timeout=600):
            raise unificar.UnifyError("Hay otra tarea moviendo archivos. Vuelve a intentar en un momento.")
        try:
            res = organizador.relocate(ops, self._cfg, self._progress)
            changes = res.get("changes") or {}
            if changes:
                self._dj_fix(changes)
                res["op_id"] = historial.record("relocate", label, list(changes.items()), extra(changes) if extra else None)
                pinned = set(self._cfg.get("pinned_paths") or [])
                if pinned & set(changes):
                    self._cfg["pinned_paths"] = sorted((pinned - set(changes)) | {changes[p] for p in pinned & set(changes)})
                    config.save(self._cfg)
        finally:
            self._files.release()
        return res

    def _folder_files(self, folder):
        junk = {".DS_Store", "Thumbs.db", "desktop.ini", reportes.TXT_NAME}
        root = Path(folder)
        out = []
        for f in sorted(root.rglob("*")):
            rel = f.relative_to(root)
            if f.is_file() and f.name not in junk and not any(x.startswith(".") for x in rel.parts):
                out.append(f)
        return out

    @staticmethod
    def _plan_dest(src, dest_dir, planned, dupdir):
        """Carpeta destino para src. None = ya está ahí (es el mismo archivo por otro camino: mayúsculas,
        tildes, acceso directo) y no hay que moverlo. Si en el destino hay OTRO archivo con el mismo nombre,
        src va a _duplicados (el del destino se queda); nunca se pisa nada."""
        name = Path(src).name
        target = Path(dest_dir) / name
        if target.exists() and plataforma.same_file(src, target):
            return None
        d, n = Path(dest_dir), 1
        while (d / name).exists() or str(d / name) in planned:
            d = Path(dupdir) if n == 1 else Path(dupdir) / str(n)
            n += 1
        planned.add(str(d / name))
        return str(d)

    def _leftover(self, folder):
        """Si la carpeta no se pudo vaciar del todo, no se toma por una «playlist nueva»."""
        import carpetas_nuevas as CN
        folder = Path(folder)
        if not folder.is_dir():
            return None
        CN.mark(folder, known=True, dismissed=True)
        left = [f for f in folder.rglob("*") if f.is_file() and not f.name.startswith(".")]
        return {"path": str(folder), "count": len(left), "files": [f.name for f in left[:5]]}

    def _move_folder(self, old, new, label):
        """Todo lo de la carpeta old pasa a new (con sus subcarpetas)."""
        old, new = Path(old), Path(new)
        if not old.is_dir() or old == new or (new.exists() and plataforma.same_file(old, new)):
            return None  # misma carpeta (p. ej. solo cambian mayúsculas en un disco que no las distingue)
        planned, dupdir = set(), Path(self._cfg["dest_root"]) / "_duplicados" / config.safe_name(new.name)
        ops = [(str(f), self._plan_dest(f, new / f.relative_to(old).parent, planned, dupdir)) for f in self._folder_files(old)]
        ops = [o for o in ops if o[1]]
        new.mkdir(parents=True, exist_ok=True)
        res = self._relocate_ops(ops, label)
        rep = old / reportes.TXT_NAME
        if rep.exists() and not (new / reportes.TXT_NAME).exists():
            os.replace(rep, new / reportes.TXT_NAME)  # el informe de faltantes lo genera BrainOrder
        self._remove_if_empty(old)
        return {"from": str(old), "to": str(new), "moved": res["moved"], "skipped": res["skipped"],
                "op_id": res.get("op_id"), "changes": res.get("changes") or {}, "leftover": self._leftover(old)}

    def _clear_folder(self, pl, folder, analysis, name, target=None, dup_of=None):
        """Vacía la carpeta de una playlist que se elimina (sin borrar música):
        - canciones que están en otras playlists -> a la carpeta de la siguiente según tu prioridad
        - repetidas de la playlist destino (al fusionar) -> _duplicados
        - el resto -> target (al fusionar) o «_Playlists eliminadas/<nombre>»."""
        from fuentes import carpetas as FC
        root = Path(self._cfg["dest_root"])
        folder = Path(folder)
        if not folder.is_dir():
            return None
        dir_ids = {FC.entry_pid(e) for e in FC.entries(self._cfg) if e.get("path")}
        into = dup_of["id"] if dup_of is not None else None
        others = [p for p in analysis if p["id"] != pl["id"] and not p.get("pending") and not p.get("ignored")
                  and not (p.get("list_only") and p["id"] != into) and (p["id"] not in dir_ids or p["id"] == into)]
        # al fusionar, la playlist destino ya tiene también las canciones de esta y su carpeta es target
        others = [{**p, "tracks": p["tracks"] + pl["tracks"], "folder": str(target)} if p["id"] == into else p
                  for p in others]
        ordered = reglas.ordered_playlists(others, reglas.get(self._cfg))
        home = {}
        nk = (lambda x: plataforma.path_key(x))  # macOS guarda tildes en otra forma
        for p in ordered:
            for r in p["tracks"]:
                home.setdefault(r["id"], p["folder"])
                if r.get("source"):  # la misma canción puede tener otro id en otra playlist: también por archivo
                    home.setdefault(nk(r["source"]), p["folder"])
        dup_keep = {}
        if dup_of is not None:
            # la playlist destino ya tiene esa canción, pero SOLO cuenta si su archivo existe de verdad ahora,
            # no está en _duplicados y no es este mismo archivo (antes un análisis viejo podía mandar la
            # única copia a _duplicados)
            for r in dup_of["tracks"]:
                src = r.get("source")
                if src and not str(src).startswith(str(folder) + os.sep) and os.path.isfile(src) \
                        and not plataforma.is_dup_dir(src):
                    dup_keep.setdefault(r["id"], src)
        dup_ids = set(dup_keep)
        by_src = {nk(r["source"]): r for r in pl["tracks"] if r.get("source")}
        rest = Path(target) if target else root / "_Playlists eliminadas" / config.safe_name(name)
        dupdir = root / "_duplicados" / config.safe_name(name)
        ops, n, planned = [], {"home": 0, "dup": 0, "rest": 0}, set()
        for f in self._folder_files(folder):
            r = by_src.get(nk(f))
            rel = f.relative_to(folder).parent
            if r and r["id"] in dup_ids and not plataforma.same_file(f, dup_keep[r["id"]]):
                ops.append((str(f), self._plan_dest(f, dupdir / rel, planned, dupdir)))
                n["dup"] += 1
            elif r and (home.get(nk(f)) or home.get(r["id"])) and Path(home.get(nk(f)) or home[r["id"]]) != folder:
                ops.append((str(f), self._plan_dest(f, home.get(nk(f)) or home[r["id"]], planned, dupdir)))
                n["home"] += 1
            else:
                ops.append((str(f), self._plan_dest(f, rest / rel, planned, dupdir)))
                n["rest"] += 1
        ops = [o for o in ops if o[1]]
        res = self._relocate_ops(ops, f"Eliminar «{name}»" if target is None else f"Fusionar «{name}»")
        rep = folder / reportes.TXT_NAME
        if rep.exists():
            try:
                rep.unlink()  # lo genera BrainOrder: se vuelve a crear si hace falta
            except OSError:
                pass
        self._remove_if_empty(folder)
        return {**n, "moved": res["moved"], "skipped": res["skipped"], "op_id": res.get("op_id"), "leftover": self._leftover(folder),
                "rest_dir": str(rest), "dup_dir": str(dupdir), "changes": res.get("changes") or {}}

    def _spotify_ready(self):
        sp = self._sp()
        if not sp.connected:
            raise SpotifyError("Spotify no está conectado: conéctalo para que el cambio quede también en Spotify.")
        if not sp.can_write:
            raise SpotifyError("Reconecta Spotify (Conectar) y acepta el permiso de editar playlists.")
        return sp

    def playlist_push_spotify(self, pid):
        """Las canciones de una playlist tuya de Spotify que vinieron de Deezer y nunca entraron allá: las busca y las agrega.
        Las que Spotify no tiene se quedan en la playlist como canciones que solo tienes como archivo."""
        def run():
            from fuentes import carpetas as FC
            analysis = self._analysis() or []
            A, sa, _e, _f = self._pl_ctx(pid, analysis)
            if sa != "spotify" or pid == "liked" or self._is_foreign(pid):
                raise unificar.UnifyError(f"«{A['name']}» no es una playlist tuya de Spotify.")
            self._spotify_ready()
            tr = A.get("tracks") or []
            used = {r["source"] for r in tr if r.get("source") and self._SP_ID.fullmatch(str(r.get("id") or ""))}
            rows = [r for r in tr if self._loose(r.get("id")) and not str(r["id"]).startswith(FC.PREFIX)
                    and r.get("source") not in used]  # con el mismo archivo que otra: son «repetidas», las decides tú
            if not rows:
                raise unificar.UnifyError("Todas las canciones de esta playlist ya están en Spotify.")
            job = {"kind": "merge_add", "pid": pid, "name": A["name"], "uris": [], "paths": [], "queries": [],
                   "local_tracks": [], "local_ids": [r["id"] for r in rows], "local_lab": {}}
            for r in rows:
                art = (r.get("artists") or [""])[0]
                if r.get("source"):
                    job["paths"].append(r["source"])
                    job["local_lab"][r["id"]] = r["source"]
                else:
                    job["queries"].append({"artist": art, "title": r.get("name") or "", "isrc": r.get("isrc") or "",
                                           "strict": {k: r.get(k) for k in ("name", "artists", "duration_ms")}})
                    job["local_lab"][r["id"]] = f"{art} - {r.get('name') or ''}"
            self._progress(f"Buscando {len(rows)} canciones de «{A['name']}» en Spotify…", 0.2)
            res = self._spotify_do(job)
            res["name"], res["asked"] = A["name"], len(rows)
            config.log(f"pasar a Spotify «{A['name']}»: {len(rows)} -> {({k: res.get(k) for k in ('state', 'added', 'unresolved')})}")
            return {"analysis": self._build_analysis(light=True), "result": res}
        return self._task(run, f"pledit:{pid}", "Pasar canciones a Spotify")

    def _spotify_do(self, job):
        """Lo hace ya en Spotify o, si Spotify está en pausa, lo deja en la cola. -> "ok" | "queued" + detalle"""
        import cola_spotify
        if not spotify_api.paused_until():
            try:
                return {"state": "ok", **(self._spotify_exec(job, self._sp()) or {})}
            except SpotifyPaused:
                pass
            except SpotifyNetError as e:
                # Spotify falló por su lado (5xx) o se cortó la conexión: no es error tuyo; queda pendiente y
                # el vigilante lo reintenta solo. Al reintentar se relee la playlist (pudo quedar a medias).
                job = {**job, "fresh": True, "error": str(e)}
                cola_spotify.add(job)
                return {"state": "queued", "why": "down" if isinstance(e, spotify_api.SpotifyDown) else "net",
                        "msg": str(e), "until": None}
        cola_spotify.add(job)
        return {"state": "queued", "until": spotify_api.paused_until()}

    def _spotify_exec(self, job, sp):
        k = job["kind"]
        if k == "rename":
            sp.rename_playlist(job["pid"], job["name"])
            names = dict(self._cfg.get("playlist_names") or {})
            if names.get(job["pid"]) == job["name"]:
                names.pop(job["pid"])  # Spotify ya lo tiene: el nombre vuelve a mandarlo Spotify
                self._cfg["playlist_names"] = names
                config.save(self._cfg)

            def put(data):
                for x in data["playlists"]:
                    if x["id"] == job["pid"]:
                        x["name"] = job["name"]
            self._update_sp(put)
            return {}
        if k == "delete":
            sp.remove_from_library([f"spotify:playlist:{job['pid']}"])
            return {}
        if k == "remove":
            import cola_spotify
            uris = list(dict.fromkeys(job.get("uris") or []))
            snap = sp.remove_items(job["pid"], uris) if uris else None
            self._sp_drop(job["pid"], uris, snap)
            out = {"removed": len(uris)}
            if job.get("local"):  # archivos locales de Spotify: por posición, y se comprueba releyendo
                lr = sp.remove_local(job["pid"], job["local"])
                self._sp_drop_local(job["pid"], job["local"], lr.get("left") or [])
                out["local_removed"], out["local_left"] = lr["removed"], len(lr.get("left") or [])
                out["local_left_names"] = [self._local_name(x["uri"]) for x in lr.get("left") or []]
                if lr.get("left"):
                    config.log(f"Spotify no dejó quitar {len(lr['left'])} archivo(s) local(es) de «{job.get('name')}»: "
                              + ", ".join(x["uri"] for x in lr["left"][:5]))
            if job.get("id"):
                cola_spotify.remove(job["id"])
            return out
        if k == "merge_add":
            import cola_spotify
            pid = job["pid"]
            have = self._sp_have(pid, sp, fresh=job.get("fresh"))
            uris, unresolved = self._job_uris(job, sp)
            add = [u for u in uris if u not in have]
            snap = sp.add_items(pid, add) if add else None
            meta = {u: m for u, m in (job.get("_meta") or {}).items()}
            for t in job.get("local_tracks") or []:
                meta.setdefault("spotify:track:" + t["id"], t)
            # las que Spotify no encontró NO salen de la playlist: se quedan como canciones que solo tienes como archivo
            from fuentes import carpetas as FC
            unres, lab = set(job.get("_unres") or []), job.get("local_lab") or {}
            left = {i for i, v in lab.items() if v in unres or os.path.basename(v) in unres} | {FC.track_id(n) for n in unres}
            self._sp_append(pid, add, meta, snap, [i for i in job.get("local_ids") or () if i not in left])
            files = {i: lab[i] for i in left if i in lab and os.path.isfile(lab[i])}
            if files:
                def put(data):
                    cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                    if cur is not None and cur.get("tracks") is not None:
                        cur["tracks"] = [FC.track_for(files[t["id"]]) if t.get("id") in files else t for t in cur["tracks"]]
                self._update_sp(put)
            if job.get("id"):
                cola_spotify.remove(job["id"])
            return {"added": len(add), "unresolved": unresolved}
        if k == "remove_nth":  # una aparición concreta de una canción repetida (la otra se queda)
            import cola_spotify
            r = sp.remove_nth(job["pid"], job.get("items") or [])
            if r.get("restore"):  # se cortó al volver a ponerla: que no se pierda, se agrega al final
                self._spotify_do({"kind": "merge_add", "pid": job["pid"], "name": job.get("name"),
                                  "uris": r["restore"], "paths": [], "queries": []})
            if job.get("id"):
                cola_spotify.remove(job["id"])
            return {"removed": r["removed"], "left": r["left"]}
        if k == "replace":  # dejar la playlist exactamente con estas canciones (PUT: repetirlo no duplica)
            import cola_spotify
            uris = list(job.get("uris") or [])
            snap = sp.replace_items(job["pid"], uris)
            keep = [u.rsplit(":", 1)[-1] for u in uris]

            def put(data, pid=job["pid"]):
                x = next((y for y in data["playlists"] if y["id"] == pid), None)
                if x is None or x.get("tracks") is None:
                    return
                by = {}
                for t in x["tracks"]:
                    by.setdefault(t.get("id"), []).append(t)
                x["tracks"] = [by[i].pop(0) for i in keep if by.get(i)]
                x["total"] = len(x["tracks"])
                if snap and x.get("snapshot") == x.get("analyzed_snapshot"):
                    x["snapshot"] = x["analyzed_snapshot"] = snap
            self._update_sp(put)
            if job.get("id"):
                cola_spotify.remove(job["id"])
            return {"replaced": len(uris)}
        if k == "reorder":
            import cola_spotify
            out = self._sp_reorder(job, sp)
            if job.get("id"):
                cola_spotify.remove(job["id"])
            return out
        raise SpotifyError(f"Trabajo desconocido: {k}")

    def _sp_reorder(self, job, sp):
        """Pone una playlist de Spotify en el orden común (el de Rekordbox). Nunca quita nada: lo que Spotify
        tiene y el orden común no menciona queda al final, en el orden que tenía. No se toca si es de otra
        persona, o si tiene archivos locales, episodios o canciones que esperan para entrar (no se pueden volver a
        poner con su dirección: en 2.65.0 y antes eso cortaba la reescritura y dejaba la playlist recortada)."""
        pid = job["pid"]
        head = sp.get(f"/playlists/{pid}", {"fields": "snapshot_id,owner(id)"}) or {}
        if (head.get("owner") or {}).get("id") != sp.me().get("id"):
            # colaborativa de otra persona: Spotify no deja reordenarla (responde 502) y el orden es de todos
            def shared(data):
                x = next((y for y in data["playlists"] if y["id"] == pid), None)
                if x is not None:
                    x["shared"] = True
            self._update_sp(shared)
            return {"reordered": 0, "skipped": "es de otra persona"}
        now = [t.get("id") for t in self._sp_fresh_tracks(pid, sp)]  # la de HOY: lo que agregaste allá no se pierde
        if any(not self._SP_ID.fullmatch(str(i or "")) for i in now):
            return {"reordered": 0, "skipped": "tiene canciones que no son del catálogo de Spotify"}
        want = orden.merge_order(now, job.get("ids") or [])
        if want == now:
            return {"reordered": 0}
        snap = sp.replace_items(pid, ["spotify:track:" + i for i in want])

        def put(data):
            x = next((y for y in data["playlists"] if y["id"] == pid), None)
            if x is None or x.get("tracks") is None:
                return
            by = {}
            for t in x["tracks"]:
                by.setdefault(t.get("id"), []).append(t)
            x["tracks"] = [by[i].pop(0) for i in want if by.get(i)]
            if snap and x.get("snapshot") == x.get("analyzed_snapshot"):
                x["snapshot"] = x["analyzed_snapshot"] = snap
        self._update_sp(put)
        return {"reordered": len(want)}

    def _sp_fresh_tracks(self, pid, sp):
        """Canciones de una playlist de Spotify como están HOY: las guardadas si allá no cambió nada (una consulta
        mínima); si cambió, se vuelve a leer y se guarda. Así nadie tiene que analizarla a mano."""
        cur = next((x for x in self._load_sp()["playlists"] if x["id"] == pid), None) or {}
        snap = (sp.get(f"/playlists/{pid}", {"fields": "snapshot_id"}) or {}).get("snapshot_id")
        if cur.get("tracks") is not None and snap and snap == cur.get("analyzed_snapshot"):
            return list(cur["tracks"])
        tracks = self._with_pending(pid, sp.playlist_tracks(pid))

        def put(data):
            x = next((y for y in data["playlists"] if y["id"] == pid), None)
            if x is not None:
                x.update(tracks=tracks, total=len(tracks), snapshot=snap, analyzed_snapshot=snap)
        self._update_sp(put)
        return list(tracks)

    @staticmethod
    def _drop_index(rows, drop, now):
        """Las filas marcadas en pantalla (drop: sus «pos») -> qué posiciones salen de la lista de hoy.
        Se buscan por canción y número de copia, no por posición: la lista pudo cambiar de orden. Nunca sale una
        copia que en pantalla se queda: si la repetida ya no está, no se quita nada."""
        seen, pick = {}, {}
        for r in sorted(rows or [], key=lambda r: r.get("pos", 0)):
            i = r.get("id")
            k = seen[i] = seen.get(i, -1) + 1
            if r.get("pos") in drop:
                pick.setdefault(i, []).append(k)
        at = {}
        for n, t in enumerate(now):
            at.setdefault(t.get("id"), []).append(n)
        out = set()
        for i, ks in pick.items():
            have = at.get(i) or []
            can = max(0, len(have) - (seen[i] + 1 - len(ks)))
            order = [k for k in ks if k < len(have)] + [k for k in reversed(range(len(have))) if k not in ks]
            out |= {have[k] for k in order[:min(can, len(ks))]}
        return out

    def _sp_have(self, pid, sp, fresh=False):
        """Canciones que ya tiene una playlist de Spotify: de la caché si está al día (0 consultas); si no,
        se lee una vez. fresh: leer siempre de Spotify (tras una falla pudo quedar a medias)."""
        cur = None if fresh else next((x for x in self._load_sp()["playlists"] if x["id"] == pid), None)
        if cur and cur.get("tracks") is not None and cur.get("snapshot") and cur.get("snapshot") == cur.get("analyzed_snapshot"):
            import cola_spotify
            pend = {t.get("id") for t in cola_spotify.pending_tracks(pid)}  # lo pendiente no está en Spotify
            return {"spotify:track:" + t["id"] for t in cur["tracks"] if t.get("id") and t["id"] not in pend}
        return {"spotify:track:" + t["id"] for t in sp.playlist_tracks(pid) if t.get("id")}

    def _sp_drop(self, pid, uris, snap=None):
        """Lo que se quitó (o se va a quitar) de una playlist de Spotify sale de la caché sin volver a leerla."""
        gone = {u.rsplit(":", 1)[-1] for u in uris or []}

        def put(data):
            cur = next((x for x in data["playlists"] if x["id"] == pid), None)
            if cur is None or cur.get("tracks") is None:
                return
            cur["tracks"] = [t for t in cur["tracks"] if t.get("id") not in gone]
            cur["total"] = len(cur["tracks"])
            if snap and cur.get("snapshot") == cur.get("analyzed_snapshot"):
                cur["snapshot"] = cur["analyzed_snapshot"] = snap
        if gone:
            self._update_sp(put)

    def _sp_drop_local(self, pid, items, left=()):
        """Saca de la caché los archivos locales quitados (items [{"uri", "nth"}]), menos los que siguen (left)."""
        from collections import Counter
        keep = Counter(x["uri"] for x in left or [])
        gone = Counter(x["uri"] for x in items or [])
        for u in keep:
            gone[u] -= keep[u]
        if not +gone:
            return

        def put(data):
            cur = next((x for x in data["playlists"] if x["id"] == pid), None)
            if cur is None or cur.get("tracks") is None:
                return
            todo, out = Counter(+gone), []
            for t in reversed(cur["tracks"]):
                u = str(t.get("id") or "")[len("local:"):] if str(t.get("id") or "").startswith("local:") else None
                if u and todo[u] > 0:
                    todo[u] -= 1
                    continue
                out.append(t)
            cur["tracks"] = out[::-1]
            cur["total"] = len(cur["tracks"])
        self._update_sp(put)

    @staticmethod
    def _fc_gone_members(pid, rows, all_rows, stay=()):
        """Playlist de carpeta: la canción que sale puede ser un archivo que la playlist RECUERDA (lo moviste o
        se apartó) y que hoy se ve con el archivo de otra fila (la misma canción en otra versión). Quitarla por
        su archivo no basta: hay que olvidar ese recuerdo por el id de la canción (artista + título del nombre).
        -> rutas recordadas a olvidar (nunca las que siguen usando las filas que se quedan)."""
        from fuentes import carpetas as FC
        nk = (lambda x: plataforma.path_key(x))
        out_pos = {r.get("pos") for r in rows}
        kept = [r for r in all_rows or [] if r.get("pos") not in out_pos]
        out_ids = {r.get("id") for r in rows if str(r.get("id") or "").startswith(FC.PREFIX)} - {r.get("id") for r in kept}
        if not out_ids:
            return []
        keep_src = {nk(r["source"]) for r in kept if r.get("source")} | set(stay or ())
        return [m for m in FC.members(pid) if nk(m) not in keep_src and FC.track_id(m) in out_ids]

    @staticmethod
    def _fc_shared_memories(pid, rows, all_rows, stay=(), folder=None):
        """Playlist de carpeta con la misma canción dos veces y el MISMO archivo: una fila es el archivo de verdad
        y la otra un recuerdo (un nombre viejo que se resuelve a ese archivo). Al quitar «una» de las dos, sea cual
        sea la que marcaste, se olvida el recuerdo y se queda el archivo: si no, las dos volvían a salir.
        -> rutas recordadas a olvidar."""
        from fuentes import carpetas as FC
        nk = (lambda x: plataforma.path_key(x))
        mem = FC.members(pid)
        have = {nk(m) for m in mem}
        inside = (nk(folder).rstrip(os.sep) + os.sep) if folder else None
        out = []
        for r in rows:
            s = nk(r["source"]) if r.get("source") else None
            if not s or s not in stay:
                continue
            # el archivo de verdad sigue en la playlist (está recordado o vive en su carpeta, que se relee siempre)
            if s not in have and not (inside and s.startswith(inside) and os.path.isfile(r["source"])):
                continue
            ids = {x.get("id") for x in all_rows or [] if x.get("source") and nk(x["source"]) == s}
            drop = [m for m in mem if nk(m) != s and FC.track_id(m) in ids]
            config.log(f"repetida en carpeta {pid}: {os.path.basename(r['source'])} · filas {len(ids)} · "
                       f"recuerdos olvidados {[os.path.basename(m) for m in drop]}")
            out += drop
        return out

    @staticmethod
    def _dj_shared_paths(paths, rows, all_rows):
        """Playlist que se lee de un programa de DJ (Rekordbox…) con dos versiones de la misma canción que en
        BrainOrder se ven con el MISMO archivo: allá son dos archivos distintos. Por la ruta que se ve no hay ninguna
        repetida que quitar (y no se quitaba nada): hay que quitar allá la otra versión, la que no se está usando.
        paths: archivos de la playlist en el programa. -> los que salen de allá. Siempre queda al menos uno."""
        from fuentes import carpetas as FC
        nk = plataforma.path_key
        by_id = {}
        for p in dict.fromkeys(paths or []):
            by_id.setdefault(FC.track_id(p), []).append(p)
        groups = {}
        for r in rows:
            if r.get("source"):
                groups.setdefault(nk(r["source"]), []).append(r)
        out = []
        for s, picked in groups.items():
            ids = list(dict.fromkeys(x.get("id") for x in all_rows or [] if x.get("source") and nk(x["source"]) == s))
            ids = [i for i in ids if i in by_id]
            real = {i for i in ids if any(nk(p) == s for p in by_id[i])}
            want = {r.get("id") for r in picked}
            # primero la que marcaste; el archivo que se usa, de último (es el que se queda)
            order = sorted(ids, key=lambda i: (i in real, i not in want))
            for i in order[:max(0, min(len(picked), len(ids) - 1))]:
                out += by_id[i]
        return out

    @staticmethod
    def _local_name(uri):
        """spotify:local:artista:álbum:título:segundos -> «Artista - Título»."""
        import urllib.parse
        p = [urllib.parse.unquote_plus(x) for x in str(uri).split(":")[2:]]
        art, tit = (p[0] if p else ""), (p[2] if len(p) > 2 else "")
        return " - ".join(x for x in (art, tit) if x) or str(uri)

    @staticmethod
    def _local_items(rows, all_rows):
        """Filas que son archivos locales de Spotify -> [{"uri", "nth"}] (nth = cuál aparición de esa uri)."""
        from collections import Counter
        seen, nth = Counter(), {}
        for r in sorted(all_rows or [], key=lambda r: r.get("pos", 0)):
            i = str(r.get("id") or "")
            if i.startswith("local:spotify:local:"):
                nth[r.get("pos")] = seen[i]
                seen[i] += 1
        return [{"uri": str(r["id"])[len("local:"):], "nth": nth.get(r.get("pos"), 0)} for r in rows
                if str(r.get("id") or "").startswith("local:spotify:local:")]

    def _sp_append(self, pid, uris, meta, snap, drop_ids=()):
        """Lo que se acaba de agregar en Spotify se suma a la caché (sin volver a leer la playlist).
        drop_ids: canciones provisionales (de tus archivos) que estaban mientras Spotify no la tenía."""
        drop = set(drop_ids or ())

        def put(data):
            cur = next((x for x in data["playlists"] if x["id"] == pid), None)
            if cur is None or cur.get("tracks") is None:
                return
            if drop:
                cur["tracks"] = [t for t in cur["tracks"] if t.get("id") not in drop]
            ids = {t.get("id") for t in cur["tracks"]}
            for u in uris:
                tid = u.rsplit(":", 1)[-1]
                if tid in ids:
                    continue
                m = meta.get(u) or {}
                cur["tracks"].append({"id": tid, "name": m.get("name", ""), "artists": m.get("artists") or [],
                                      "album": m.get("album", ""), "duration_ms": m.get("duration_ms") or 0,
                                      "url": f"https://open.spotify.com/track/{tid}", "isrc": m.get("isrc", "")})
                ids.add(tid)
            cur["total"] = len(cur["tracks"])
            if snap and cur.get("snapshot") == cur.get("analyzed_snapshot"):
                cur["snapshot"] = cur["analyzed_snapshot"] = snap  # al día: Analizar no la vuelve a leer
        self._update_sp(put)

    def _job_uris(self, job, sp):
        """URIs de un pendiente. Lo que se busca queda guardado en el pendiente: si Spotify se pausa a la
        mitad, al reintentar no se vuelve a buscar lo ya encontrado. -> (uris, no_encontradas)"""
        import cola_spotify
        uris = list(dict.fromkeys(job.get("uris") or []))
        meta = dict(job.get("_meta") or {})
        unresolved = int(job.get("_unresolved") or 0)
        unres = list(job.get("_unres") or [])
        paths, queries = list(job.get("paths") or []), list(job.get("queries") or [])
        analysis, cache = self._analysis() or [], {}

        def save():
            if job.get("id"):
                cola_spotify.update(job["id"], uris=uris, paths=paths, queries=queries, _meta=meta, _unresolved=unresolved,
                                    _unres=unres, _resolved=True)
            job.update(uris=uris, paths=paths, queries=queries, _meta=meta, _unresolved=unresolved, _unres=unres)
        try:
            while paths:
                r = self._spotify_uri_for(paths[0], analysis, sp, cache)
                if r:
                    if r["uri"] not in uris:
                        uris.append(r["uri"])
                    meta[r["uri"]] = {k: r.get(k) for k in ("name", "artists", "album", "duration_ms", "isrc")}
                else:
                    unresolved += 1
                    unres.append(Path(paths[0]).name)
                paths.pop(0)
                if len(paths) % 20 == 0:
                    save()
            while queries:
                q = queries[0]
                hits = sp.search_track(isrc=q.get("isrc") or None, artist=q.get("artist", ""), title=q.get("title", ""))
                if not hits and q.get("isrc"):
                    hits = sp.search_track(artist=q.get("artist", ""), title=q.get("title", ""))
                    if q.get("strict"):  # por nombre solo si de verdad es esa canción
                        hits = [h for h in hits or [] if self._same_take_rows(q["strict"], {**h, "isrc": ""})]
                if hits:
                    u = "spotify:track:" + hits[0]["id"]
                    if u not in uris:
                        uris.append(u)
                    meta[u] = {k: hits[0].get(k) for k in ("name", "artists", "album", "duration_ms", "isrc")}
                else:
                    unresolved += 1
                    unres.append(f"{q.get('artist', '')} - {q.get('title', '')}")
                queries.pop(0)
        finally:
            save()
        return uris, unresolved

    def _forget_playlist(self, pid, pl, src, entry, res, into=None):
        """Saca la playlist de BrainOrder y de su plataforma (si se puede).
        into=(pid, nombre): se fusionó en esa playlist de Spotify; lo que estaba pendiente de agregarle
        a esta en Spotify pasa a la otra en vez de perderse."""
        import carpetas_nuevas as CN
        import cola_spotify
        from fuentes import carpetas as FC
        deleted = set(self._cfg.get("deleted_playlists") or [])
        ref = self._rb_ref(pid, pl, entry)
        if ref:  # nació en un programa de DJ: la original allá también se elimina (las canciones siguen en tu colección)
            try:
                res["rekordbox_origin"] = self._rb_write([{"ref": ref, "delete": True}])
            except (rekordbox_sync.RekordboxError, TraktorError, SeratoError, EngineError) as e:
                res.setdefault("dj_warnings", []).append(str(e))
        if src == "spotify" and self._is_foreign(pid):
            f = self._cfg.setdefault("foreign", {})
            if pid in f:
                f[pid]["choice"] = "no"
            res["spotify"] = self._spotify_do({"kind": "delete", "pid": pid, "name": pl["name"]})
            deleted.add(pid)
        elif src == "spotify":
            res["spotify"] = self._spotify_do({"kind": "delete", "pid": pid, "name": pl["name"]})
            deleted.add(pid)
        elif src == "carpetas" and entry:
            keyf = (lambda e: (e.get("path"), e.get("program"), str(e.get("ref"))))
            with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                self._cfg["folder_playlists"] = [e for e in self._cfg.get("folder_playlists") or [] if keyf(e) != keyf(entry)]
            if entry.get("path"):
                CN.undismiss(entry["path"])  # si la carpeta sigue, aparece en «Playlists nuevas» (sin preguntar)
                CN.mark(entry["path"], known=True)
            else:
                CN.dj_mark(entry["program"], entry["ref"], dismissed=True)  # no se vuelve a preguntar por ella
                if not ref:
                    import dj_playlists
                    res["origin_untouched"] = dj_playlists.LABELS.get(entry["program"], entry["program"])
            FC.forget(pid, FC.members(pid))
        else:
            deleted.add(pid)
            res["platform_untouched"] = fuentes.SOURCES[src].LABEL if src in fuentes.SOURCES else src
        for j in cola_spotify.load():  # pendientes de esa playlist en la cola: ya no
            if into and j.get("kind") == "merge_add" and j.get("pid") == pid:
                cola_spotify.remove(j["id"])
                cola_spotify.add({**{k: v for k, v in j.items() if k not in ("id", "created", "tries", "error")},
                                  "pid": into[0], "name": into[1]})
            elif j.get("local_pid") == pid or (j.get("pid") == pid and j["kind"] != "delete"):
                cola_spotify.remove(j["id"])
        self._cfg["deleted_playlists"] = sorted(deleted)
        names = dict(self._cfg.get("playlist_names") or {})
        names.pop(pid, None)
        self._cfg["playlist_names"] = names
        with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
            self._cfg["spotify_links"] = {k: v for k, v in (self._cfg.get("spotify_links") or {}).items() if v.get("pid") != pid}
        rules = dict(self._cfg.get("rules") or {})
        if rules:
            rules["playlist_order"] = [x for x in rules.get("playlist_order") or [] if x != pid]
            rules["playlist_mode"] = {k: v for k, v in (rules.get("playlist_mode") or {}).items() if k != pid}
            self._cfg["rules"] = rules
        with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
            self._cfg["rb_keep"] = [x for x in self._cfg.get("rb_keep") or [] if x != pid]
        (self._cfg.get("playlist_origin") or {}).pop(pid, None)
        with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
            self._cfg["stats_hidden"] = [x for x in self._cfg.get("stats_hidden") or [] if x != pid]
        config.save(self._cfg)
        self._update_sp(lambda d: d.update(playlists=[x for x in d["playlists"] if x["id"] != pid],
                                           foreign_ok=[x for x in d.get("foreign_ok") or [] if x["id"] != pid]))

    def _migrate_pid(self, old, new):
        """Una playlist importada de carpeta cambió de carpeta (y por eso de id)."""
        from fuentes import carpetas as FC
        if old == new:
            return
        mem = FC.members(old)
        FC.forget(old, mem)
        FC.remember(new, mem)
        rules = dict(self._cfg.get("rules") or {})
        if rules:
            rules["playlist_order"] = [new if x == old else x for x in rules.get("playlist_order") or []]
            mode = dict(rules.get("playlist_mode") or {})
            if old in mode:
                mode[new] = mode.pop(old)
            rules["playlist_mode"] = mode
            self._cfg["rules"] = rules
        with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
            self._cfg["rb_keep"] = [new if x == old else x for x in self._cfg.get("rb_keep") or []]
        with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
            self._cfg["stats_hidden"] = [new if x == old else x for x in self._cfg.get("stats_hidden") or []]
        gr = dict(self._cfg.get("pl_groups") or {})
        if old in gr:
            gr[new] = gr.pop(old)
            self._cfg["pl_groups"] = gr
        gm = dict(self._cfg.get("grp_moves") or {})
        if old in gm:
            gm[new] = gm.pop(old)
            self._cfg["grp_moves"] = gm
        po = self._cfg.get("playlist_origin") or {}
        if old in po:
            po[new] = po.pop(old)

        def put(data):
            for x in data["playlists"]:
                if x["id"] == old:
                    x["id"] = new
        self._update_sp(put)

    def playlist_rename(self, pid, new_name):
        """Renombra la playlist en BrainOrder, su carpeta, tus programas de DJ y su plataforma (si se puede)."""
        new_name = " ".join(str(new_name or "").split())

        def run():
            import carpetas_nuevas as CN
            from fuentes import carpetas as FC
            analysis = self._analysis() or []
            pl, src, entry, folder = self._pl_ctx(pid, analysis)
            old = pl["name"]
            if not new_name:
                raise unificar.UnifyError("Escribe el nombre nuevo.")
            if new_name == old:
                return {"analysis": None, "result": {"name": old, "same": True}, "pid": pid}
            clash = next((p for p in analysis if p["id"] != pid and
                          biblioteca.folder_key(p["name"]) == biblioteca.folder_key(new_name)), None)
            if clash:
                raise unificar.UnifyError(f"Ya tienes una playlist llamada «{clash['name']}». Si quieres juntarlas usa «Fusionar con…».")
            foreign = src == "spotify" and self._is_foreign(pid)
            if src == "spotify" and pid != "liked" and not foreign:
                self._spotify_ready()
            self._dj_closed()
            self._rb_ready(self._rb_ref(pid, pl, entry))
            res = {"name": new_name, "old": old}
            new_folder = None
            if folder and os.path.isdir(folder):
                base = Path(folder).parent if (entry and entry.get("path")) else Path(self._cfg["dest_root"])
                new_folder = base / config.safe_name(new_name)
                if new_folder.exists() and CN._key(new_folder) != CN._key(folder) and \
                        any(x for x in new_folder.iterdir() if not x.name.startswith(".")):
                    raise unificar.UnifyError(f"Ya existe la carpeta «{new_folder.name}» con archivos. Elige otro nombre.")
                CN.mark(new_folder, known=True, imported=bool(entry and entry.get("path")))  # la crea BrainOrder
                self._set_stage(0, 70)
                res["move"] = self._move_folder(folder, new_folder, f"Renombrar «{old}» → «{new_name}»")
                for k, ln in list((self._cfg.get("spotify_links") or {}).items()):
                    if CN._key(ln.get("path") or "") == CN._key(folder):  # carpeta vinculada a Spotify
                        links = dict(self._cfg["spotify_links"])
                        links.pop(k)
                        moved = (res["move"] or {}).get("changes") or {}
                        links[CN._key(new_folder)] = {**ln, "path": str(new_folder), "name": new_name,
                                                     "files": sorted(CN._key(moved.get(f, f)) for f in ln.get("files") or [])}
                        self._cfg["spotify_links"] = links
            self._set_stage(70, 85)
            res["dj"], res["dj_warnings"] = self._dj_edit({old: new_name}, [])
            ref = self._rb_ref(pid, pl, entry)
            names = dict(self._cfg.get("playlist_names") or {})
            new_pid = pid
            if pid == "liked":
                self._cfg["liked_name"] = new_name
                res["platform"] = "liked"
            elif src == "spotify" and not foreign:
                names[pid] = new_name  # hasta que Spotify lo confirme
                self._cfg["playlist_names"] = names
                config.save(self._cfg)
                res["spotify"] = self._spotify_do({"kind": "rename", "pid": pid, "name": new_name})
                names = dict(self._cfg.get("playlist_names") or {})
            elif src == "carpetas" and entry:
                new_entry = {**entry, "name": new_name}
                if entry.get("path") and new_folder is not None and res.get("move"):
                    new_entry["path"] = str(new_folder)
                keyf = (lambda e: (e.get("path"), e.get("program"), str(e.get("ref"))))
                with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                    self._cfg["folder_playlists"] = [new_entry if keyf(e) == keyf(entry) else e
                                                     for e in self._cfg.get("folder_playlists") or []]
                new_pid = FC.entry_pid(new_entry)
                self._migrate_pid(pid, new_pid)
                if entry.get("program") and not ref:
                    import dj_playlists
                    res["origin_untouched"] = dj_playlists.LABELS.get(entry["program"], entry["program"])
            else:
                names[pid] = new_name  # Deezer, archivos exportados u otra persona: solo en BrainOrder y tus programas
                res["platform_untouched"] = "Spotify (no es tuya)" if foreign else \
                    (fuentes.SOURCES[src].LABEL if src in fuentes.SOURCES else src)
            self._cfg["playlist_names"] = names
            config.save(self._cfg)
            if ref:  # nació en un programa de DJ: la original allá también cambia de nombre
                try:
                    res["rekordbox_origin"] = self._rb_write([{"ref": ref, "rename": new_name}])
                    if src == "carpetas" and entry:  # Serato cambia el id del crate al renombrar: se sigue
                        e2 = next((e for e in self._cfg.get("folder_playlists") or []
                                   if e.get("program") == entry.get("program") and e.get("name") == new_name), None)
                        new_pid = FC.entry_pid(e2) if e2 else new_pid
                except (rekordbox_sync.RekordboxError, TraktorError, SeratoError, EngineError) as e:
                    res["dj_warnings"] = list(res["dj_warnings"] or []) + [str(e)]

            def put(data):
                for x in data["playlists"]:
                    if x["id"] == new_pid and src != "spotify":
                        x["name"] = new_name
                        if src == "carpetas" and entry and entry.get("path") and res.get("move"):
                            x["folder"] = str(new_folder)
            self._update_sp(put)
            self._set_stage(85, 100)
            analysis = self._build_analysis(light=True)
            idx = next((i for i, a in enumerate(analysis) if a["id"] == new_pid), None)
            return {"analysis": analysis, "result": res, "pid": new_pid, "index": idx}
        return self._task(run, f"pledit:{pid}", "Renombrar playlist")

    def playlist_delete(self, pid, files="move"):
        """Elimina la playlist en BrainOrder, tus programas de DJ y su plataforma. La música nunca se borra:
        files="move" reparte sus archivos (a otras playlists que la tengan o a «_Playlists eliminadas»);
        files="keep" los deja en su carpeta."""
        def run():
            import carpetas_nuevas as CN
            analysis = self._analysis() or []
            pl, src, entry, folder = self._pl_ctx(pid, analysis)
            if pid == "liked":
                raise unificar.UnifyError("«Me gusta» no se puede eliminar. Si no la quieres aquí, desactívala en Configuración → Conexiones.")
            if src == "spotify":
                self._spotify_ready()
            self._dj_closed()
            self._rb_ready(self._rb_ref(pid, pl, entry))
            res = {"name": pl["name"]}
            if folder and os.path.isdir(folder):
                self._set_stage(0, 70)
                if files == "move":
                    res["files"] = self._clear_folder(pl, folder, analysis, pl["name"])
                else:
                    CN.mark(folder, known=True)
                    res["files"] = {"kept": str(folder)}
            self._set_stage(70, 90)
            res["dj"], res["dj_warnings"] = self._dj_edit({}, [pl["name"]])
            self._forget_playlist(pid, pl, src, entry, res)
            self._set_stage(90, 100)
            return {"analysis": self._build_analysis(light=True), "result": res}
        return self._task(run, f"pledit:{pid}", "Eliminar playlist")

    def playlist_merge(self, src_pid, dst_pid):
        """Junta la playlist src dentro de dst (en BrainOrder, su carpeta, tus programas y su plataforma)
        y después elimina src en todas partes."""
        def run():
            from fuentes import carpetas as FC
            analysis = self._analysis() or []
            A, sa, ea, fa = self._pl_ctx(src_pid, analysis)
            B, sb, eb, fb = self._pl_ctx(dst_pid, analysis)
            if src_pid == dst_pid:
                raise unificar.UnifyError("Elige otra playlist.")
            if "liked" in (src_pid, dst_pid):
                raise unificar.UnifyError("«Me gusta» no se puede fusionar.")
            b_folder_pl = sb == "carpetas" and eb and eb.get("path")
            if not ((sb == "spotify" and not self._is_foreign(dst_pid)) or
                    (sb == "carpetas" and self._pl_can_remove(dst_pid, sb, eb))):
                raise unificar.UnifyError(f"Solo se puede fusionar dentro de una playlist tuya de Spotify o de una carpeta: "
                                          f"«{B['name']}» no deja agregarle canciones desde BrainOrder.")
            if A.get("pending") or B.get("pending"):
                raise unificar.UnifyError("Analiza las dos playlists antes de fusionarlas.")
            if sb == "spotify" or sa == "spotify":
                self._spotify_ready()
            self._dj_closed()
            rbb = self._rb_ref(dst_pid, B, eb)
            self._rb_ready(rbb, self._rb_ref(src_pid, A, ea))
            res = {"name": A["name"], "into": B["name"]}
            target = Path(fb) if b_folder_pl else Path(B["folder"])
            changes = {}
            if fa and os.path.isdir(fa):
                self._set_stage(0, 60)
                target.mkdir(parents=True, exist_ok=True)
                res["files"] = self._clear_folder(A, fa, analysis, A["name"], target=str(target), dup_of=B)
                changes = res["files"]["changes"]
            self._set_stage(60, 80)
            b_ids = {r["id"] for r in B["tracks"]}
            todo = [r for r in A["tracks"] if r["id"] not in b_ids]
            if sb == "spotify":
                cache = self._load_sp()
                raw_a = next((x.get("tracks") for x in (cache["playlists"] + list(cache.get("foreign_ok") or []))
                              if x["id"] == src_pid), None) or []
                raw_b = next((x.get("tracks") for x in cache["playlists"] if x["id"] == dst_pid), None) or []
                have_b = {t.get("id") for t in raw_b}
                local = [t for t in raw_a if t.get("id") and t["id"] not in have_b]
                job = {"kind": "merge_add", "pid": dst_pid, "name": B["name"], "uris": [], "paths": [], "queries": [],
                       "local_tracks": local}
                for r in todo:
                    if self._SP_ID.fullmatch(r.get("id") or ""):
                        job["uris"].append("spotify:track:" + r["id"])
                    elif r.get("source"):
                        job["paths"].append(changes.get(r["source"], r["source"]))
                    else:
                        job["queries"].append({"artist": (r.get("artists") or [""])[0], "title": r["name"],
                                               "isrc": r.get("isrc") or ""})
                res["spotify"] = self._spotify_do(job)
                res["count"] = len(todo)
                if res["spotify"].get("state") == "queued" and local:
                    # Spotify en pausa: mientras tanto se ven en la playlist destino (con sus archivos)
                    def put(data, local=local):
                        cur = next((x for x in data["playlists"] if x["id"] == dst_pid), None)
                        if cur is not None and cur.get("tracks") is not None:
                            ids = {t.get("id") for t in cur["tracks"]}
                            cur["tracks"] = cur["tracks"] + [t for t in local if t.get("id") not in ids]
                    self._update_sp(put)
            else:
                paths = [changes.get(r["source"], r["source"]) for r in todo if r.get("source")]
                FC.remember(dst_pid, paths)
                res["count"], res["no_file"] = len(paths), len(todo) - len(paths)
            if rbb:  # nació en Rekordbox: las canciones entran también a la playlist original allá
                res["rekordbox"] = self._rb_write([{"ref": rbb, "add": [
                    {"source": changes.get(r["source"], r["source"]), "name": r.get("name"), "artists": r.get("artists")}
                    for r in todo if r.get("source")]}])
            self._set_stage(80, 95)
            res["dj"], res["dj_warnings"] = self._dj_edit({}, [A["name"]])
            self._forget_playlist(src_pid, A, sa, ea, res, into=(dst_pid, B["name"]) if sb == "spotify" else None)
            if sb == "carpetas":  # la playlist de carpeta (o la que se lee de Rekordbox) se relee con sus canciones
                meta = next((m for m in FC.list_playlists(self._cfg) if m["id"] == dst_pid), None)
                if meta:
                    tracks = FC.tracks(self._cfg, meta)

                    def put(data):
                        cur = next((x for x in data["playlists"] if x["id"] == dst_pid), None)
                        if cur is not None:
                            cur.update(meta, tracks=tracks, analyzed_snapshot=meta["snapshot"])
                    self._update_sp(put)
            analysis = self._build_analysis(light=True)
            idx = next((i for i, a in enumerate(analysis) if a["id"] == dst_pid), None)
            return {"analysis": analysis, "result": res, "pid": dst_pid, "index": idx}
        return self._task(run, f"pledit:{src_pid}", "Fusionar playlists")

    # ---- playlists repetidas (gemelas) ----------------------------------------------------------------
    # Pedido de Frank (1 dic 2026): la misma playlist estaba dos veces en BrainOrder (la de Spotify y la copia
    # que agregó de Rekordbox o Deezer, con el mismo nombre) y por eso Organizar creaba otra en Rekordbox.
    # Eligió: queda UNA, la de Spotify, con TODAS las canciones de las dos, usando la playlist original de
    # Rekordbox; y en Rekordbox las repetidas de nombre se juntan en una sumando sus canciones.

    @staticmethod
    def _song_key(r):
        t = re.sub(r"\s*[\(\[].*?[\)\]]", "", r.get("name") or "")
        t = re.sub(r"\s+-\s+.*$", "", t)
        return (rekordbox_sync.twin_key((r.get("artists") or [""])[0]), rekordbox_sync.twin_key(t))

    def _twin_pairs(self, analysis=None):
        """Gemelas en BrainOrder: mismo nombre, una es tu playlist de Spotify y la otra la copia que agregaste
        desde Rekordbox (o una de Deezer). -> [{"keep", "lose", "name", "kind", "extra", "lose_name"}]"""
        from fuentes import carpetas as FC
        analysis = analysis if analysis is not None else (self._analysis() or [])
        ents = {FC.entry_pid(e): e for e in FC.entries(self._cfg)}
        groups = {}
        for p in analysis:
            if p["id"] != "liked" and not p.get("pending"):
                groups.setdefault(rekordbox_sync.twin_key(p["name"]), []).append(p)
        out = []
        for ps in groups.values():
            if len(ps) < 2:
                continue
            ks = [p for p in ps if (p.get("source") or fuentes.source_of(p["id"])) == "spotify" and not self._is_foreign(p["id"])]
            if len(ks) != 1:
                continue  # sin una sola de Spotify tuya no hay cuál dejar sin preguntar
            k = ks[0]
            ids = {r.get("id") for r in k["tracks"]}
            srcs = {r.get("source") for r in k["tracks"]} - {None, ""}
            isrc = {r.get("isrc") for r in k["tracks"]} - {None, ""}
            names = {self._song_key(r) for r in k["tracks"]}
            for p in ps:
                src = p.get("source") or fuentes.source_of(p["id"])
                e = ents.get(p["id"])
                if src == "carpetas" and e and e.get("program") == "rekordbox" and e.get("ref"):
                    kind = "rekordbox"
                elif src == "deezer":
                    kind = "deezer"
                else:
                    continue
                extra = [r for r in p["tracks"] if not (r.get("id") in ids or r.get("source") in srcs or
                                                        (r.get("isrc") and r["isrc"] in isrc) or self._song_key(r) in names)]
                out.append({"keep": k["id"], "lose": p["id"], "name": k["name"], "lose_name": p["name"], "kind": kind,
                            "extra": len(extra), "keep_n": len(k["tracks"]), "lose_n": len(p["tracks"]),
                            "_extra": extra})
        return out

    def _rb_link_maps(self):
        """Para no repetir playlists en Rekordbox: las playlists vivas de BrainOrder y las originales de
        Rekordbox que agregaste ({id en Rekordbox: pid})."""
        from fuentes import carpetas as FC
        alive = {p["id"] for p in self._analysis() or []}
        refs = {str(e["ref"]): FC.entry_pid(e) for e in FC.entries(self._cfg)
                if e.get("program") == "rekordbox" and e.get("ref")}
        return alive, refs

    def twins_scan(self):
        """Solo mira: gemelas en BrainOrder y repetidas en Rekordbox. -> {"pairs", "rb", "rb_error"}"""
        pairs = [{k: v for k, v in p.items() if not k.startswith("_")} for p in self._twin_pairs()]
        out = {"pairs": pairs, "rb": [], "songs": [], "rb_error": None}
        if destinos.DESTINATIONS["rekordbox"].available(self._cfg):
            try:
                alive, refs = self._rb_link_maps()
                out["rb"] = rekordbox_sync.twins_preview(self._cfg, {p["lose"]: p["keep"] for p in pairs}, refs, alive)
                out["songs"] = rekordbox_sync.dupes_preview(self._cfg)
            except Exception as e:
                out["rb_error"] = str(e)
        return out

    def twins_join(self):
        """Junta todas las gemelas (ver _twin_pairs) y las repetidas de Rekordbox. Nunca se borra música."""
        def run():
            from fuentes import carpetas as FC
            import carpetas_nuevas as CN
            import cola_spotify
            import rb_cambios
            analysis = self._analysis() or []
            pairs = self._twin_pairs(analysis)
            rb_on = destinos.DESTINATIONS["rekordbox"].available(self._cfg)
            if rb_on and rekordbox_sync.rekordbox_running():
                raise unificar.UnifyError("Rekordbox está abierto. Ciérralo para juntar las repetidas (también allá).")
            if any(p["extra"] for p in pairs):
                self._spotify_ready()
            by_id = {p["id"]: p for p in analysis}
            res = {"pairs": [], "spotify": {"ok": 0, "queued": 0, "songs": 0}, "rekordbox": None, "songs": None, "errors": []}
            groups = dict(self._cfg.get("pl_groups") or {})
            tree = dict(self._cfg.get("rb_tree") or {})
            ents = {FC.entry_pid(e): e for e in FC.entries(self._cfg)}
            links = {}
            self._set_stage(0, 50)
            for i, pr in enumerate(pairs, 1):
                K, L = by_id[pr["keep"]], by_id[pr["lose"]]
                self._progress(f"Juntando «{K['name']}» {i}/{len(pairs)}…")
                # 1) lo que solo tenía la copia entra a la de Spotify
                if pr["_extra"]:
                    job = {"kind": "merge_add", "pid": K["id"], "name": K["name"], "uris": [], "paths": [],
                           "queries": [], "local_tracks": []}
                    for r in pr["_extra"]:
                        if self._SP_ID.fullmatch(r.get("id") or ""):
                            job["uris"].append("spotify:track:" + r["id"])
                        elif r.get("source"):
                            job["paths"].append(r["source"])
                        else:
                            job["queries"].append({"artist": (r.get("artists") or [""])[0], "title": r.get("name") or "",
                                                   "isrc": r.get("isrc") or ""})
                    try:
                        st = self._spotify_do(job)
                        res["spotify"]["queued" if st.get("state") == "queued" else "ok"] += 1
                        res["spotify"]["songs"] += len(pr["_extra"])
                    except Exception as e:
                        res["errors"].append(f"«{K['name']}» en Spotify: {e}")
                        continue  # sin Spotify no se suelta la copia (no se pierde nada)
                # 2) la de Spotify queda donde tenías la copia (su grupo / subcarpeta de Rekordbox)
                if pr["kind"] == "rekordbox" or not grupos.norm(groups.get(K["id"], "")):
                    if groups.get(L["id"]):
                        groups[K["id"]] = groups[L["id"]]
                    if tree.get(L["id"]):
                        tree[K["id"]] = tree[L["id"]]
                groups.pop(L["id"], None)
                tree.pop(L["id"], None)
                # 3) la copia sale de BrainOrder (la original de Rekordbox NO se borra: pasa a ser la de K)
                e = ents.get(L["id"])
                if e:
                    keyf = (lambda x: (x.get("path"), x.get("program"), str(x.get("ref"))))
                    with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                        self._cfg["folder_playlists"] = [x for x in self._cfg.get("folder_playlists") or [] if keyf(x) != keyf(e)]
                    if e.get("program") and e.get("ref"):
                        CN.dj_mark(e["program"], e["ref"], done=True)
                    FC.forget(L["id"], FC.members(L["id"]))
                else:
                    with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                        self._cfg["deleted_playlists"] = sorted(set(self._cfg.get("deleted_playlists") or []) | {L["id"]})
                for j in cola_spotify.load():
                    if j.get("local_pid") == L["id"] or (j.get("pid") == L["id"] and j.get("kind") != "delete"):
                        cola_spotify.remove(j["id"])
                po = self._cfg.get("playlist_origin") or {}
                po.pop(L["id"], None)
                if po.get(K["id"]) == "rekordbox":
                    po.pop(K["id"], None)  # ahora es tu playlist de Spotify con su playlist en Rekordbox
                with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                    self._cfg["rb_keep"] = [x for x in self._cfg.get("rb_keep") or [] if x not in (L["id"], K["id"])]
                rules = dict(self._cfg.get("rules") or {})
                if rules.get("playlist_order"):
                    order = [K["id"] if x == L["id"] else x for x in rules["playlist_order"]]
                    rules["playlist_order"] = list(dict.fromkeys(order))
                    self._cfg["rules"] = rules
                with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                    self._cfg["stats_hidden"] = [x for x in self._cfg.get("stats_hidden") or [] if x != L["id"]]
                (self._cfg.get("playlist_names") or {}).pop(L["id"], None)
                with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                    self._cfg["grp_moves"] = {k: v for k, v in (self._cfg.get("grp_moves") or {}).items() if k != L["id"]}
                links[L["id"]] = K["id"]
                res["pairs"].append({"name": K["name"], "kind": pr["kind"], "added": len(pr["_extra"])})
            self._cfg["pl_groups"] = groups
            self._cfg["rb_tree"] = tree
            config.save(self._cfg)
            gone = set(links)
            self._update_sp(lambda d: d.update(playlists=[x for x in d["playlists"] if x["id"] not in gone]))
            # 4) Rekordbox: una sola por nombre (la original), con todas las canciones
            if rb_on:
                self._set_stage(50, 85)
                alive = {p["id"] for p in analysis} - gone
                refs = {str(e["ref"]): links.get(FC.entry_pid(e), FC.entry_pid(e)) for e in ents.values()
                        if e.get("program") == "rekordbox" and e.get("ref")}
                desired = {p["id"]: [r["source"] for r in p["tracks"] if r.get("source") and r.get("status") in ("ok", "elsewhere")]
                           for p in analysis if p["id"] in alive}
                try:
                    rb = rekordbox_sync.join_twins(self._cfg, links, refs, alive, desired, self._progress)
                    rb_cambios.drop_ids(rb.pop("drop", None))
                    rb_cambios.merge_baseline(rb.pop("baseline", None))
                    res["rekordbox"] = rb
                    # y las canciones repetidas DENTRO de cada playlist (misma pista o la misma canción en otro archivo)
                    res["songs"] = rekordbox_sync.remove_dupes(self._cfg, self._progress)
                except rekordbox_sync.RekordboxError as e:
                    res["errors"].append(str(e))
            self._set_stage(85, 100)
            analysis = self._build_analysis(light=True)
            config.log(f"Juntar repetidas: {res}")
            return {"analysis": analysis, "result": res}
        return self._task(run, "twins", "Juntar playlists repetidas", files=True)

    def _playlist_common(self, keep_pid, lose_pid, pairs):
        """Una sola playlist se queda con las comunes (ver playlist_common_multi)."""
        return self.playlist_common_multi(lose_pid, [{"keep": keep_pid, "pairs": pairs}])

    def playlist_common_multi(self, lose_pid, groups):
        """Desmantelar lose_pid: las canciones que tiene en común con las playlists elegidas se quedan SOLO en
        esas y salen de lose_pid (en BrainOrder, su carpeta, Spotify y, al actualizarla, tus programas de DJ).
        Lo que no está en ninguna de las elegidas se queda en lose_pid. Las elegidas no se tocan.
        groups: [{"keep": pid, "pairs": [[pos en lose, pos en keep]]}] (lo que Comparar encontró como la misma canción).
        Archivos: el de lose_pid, si está en SU carpeta, pasa a la carpeta de la primera elegida que tiene la
        canción (según tu prioridad en Reglas); si alguna elegida ya tiene su propio archivo de la MISMA grabación,
        va a _duplicados. Nunca se borra música y se puede deshacer en Historial."""
        def run():
            from fuentes import carpetas as FC
            analysis = self._analysis() or []
            keep_ids = list(dict.fromkeys(g.get("keep") for g in groups or [] if g.get("keep")))
            if not keep_ids or lose_pid in keep_ids:
                raise unificar.UnifyError("Elige otra playlist.")
            L, sl, el, fl = self._pl_ctx(lose_pid, analysis)
            if lose_pid == "liked":
                raise unificar.UnifyError("De «Me gusta» no se quitan canciones desde aquí: elige que se queden ahí.")
            l_folder_pl = sl == "carpetas" and el and el.get("path")
            if not ((sl == "spotify" and not self._is_foreign(lose_pid)) or
                    (sl == "carpetas" and self._pl_can_remove(lose_pid, sl, el))):
                raise unificar.UnifyError(f"A «{L['name']}» no se le pueden quitar canciones desde BrainOrder "
                                          f"(no es tuya o su plataforma no lo deja): elige que las comunes se queden ahí.")
            ctx = {pid: self._pl_ctx(pid, analysis) for pid in keep_ids}
            if L.get("pending") or any(c[0].get("pending") for c in ctx.values()):
                raise unificar.UnifyError("Analiza las playlists primero.")
            byl = {r["pos"]: r for r in L["tracks"]}
            # cada canción de lose -> las elegidas que la tienen, en tu orden de prioridad
            order = [p["id"] for p in reglas.ordered_playlists([c[0] for c in ctx.values()], reglas.get(self._cfg))]
            rank = {pid: i for i, pid in enumerate(order)}
            match = {}  # pos en lose -> [(keep_pid, fila en keep)]
            for g in groups or []:
                K = ctx.get(g.get("keep"), (None,))[0]
                if K is None:
                    continue
                byk = {r["pos"]: r for r in K["tracks"]}
                for pr in g.get("pairs") or []:
                    try:
                        lr, kr = byl.get(int(pr[0])), byk.get(int(pr[1]))
                    except (TypeError, ValueError, IndexError):
                        continue
                    if lr is not None and kr is not None:
                        match.setdefault(lr["pos"], []).append((K["id"], kr))
            for v in match.values():
                v.sort(key=lambda x: rank.get(x[0], 99))
            if not match:
                raise unificar.UnifyError("No hay canciones en común (o cambiaron): vuelve a analizarlas.")
            if sl == "spotify":
                self._spotify_ready()
            self._dj_closed()
            self._rb_ready(self._rb_ref(lose_pid, L, el))
            names = [ctx[pid][0]["name"] for pid in keep_ids]
            res = {"name": L["name"], "keep": names[0] if len(names) == 1 else None, "keeps": names, "count": len(match)}
            # 1) archivos que viven en la carpeta de la que se desmantela
            nk = (lambda x: plataforma.path_key(x))

            def folder_of(pid):
                K, sk, ek, fk = ctx[pid]
                if sk == "carpetas" and ek and ek.get("path"):
                    return Path(fk)
                return Path(K["folder"]) if K.get("folder") else None
            lfolder = Path(fl) if l_folder_pl else (Path(L["folder"]) if L.get("folder") else None)
            dupdir = Path(self._cfg["dest_root"]) / "_duplicados" / config.safe_name(L["name"])
            ops, planned, dup_keep, n = [], set(), {}, {"home": 0, "dup": 0, "kept": 0}
            per = {}  # carpeta destino -> cuántos archivos
            if lfolder and lfolder.is_dir():
                inside = nk(lfolder) + os.sep
                seen = set()
                for pos, ks in match.items():
                    src = byl[pos].get("source")
                    if not src or nk(src) in seen or not nk(src).startswith(inside) or not os.path.isfile(src):
                        continue
                    seen.add(nk(src))
                    # ¿alguna elegida ya tiene su propio archivo de esta canción?
                    own = [kr["source"] for _, kr in ks if kr.get("source") and os.path.isfile(kr["source"])
                           and not plataforma.same_file(src, kr["source"]) and not plataforma.is_dup_dir(kr["source"])]
                    if own:
                        same = next((o for o in own if plataforma.same_recording(src, o)), None)
                        if same:  # ya está su copia: esta sobra
                            d = self._plan_dest(src, dupdir, planned, dupdir)
                            if d:
                                ops.append((src, d))
                                dup_keep[src] = same
                                n["dup"] += 1
                        else:
                            n["kept"] += 1  # otra versión: no se aparta nada (ante la duda, nunca)
                        continue
                    kfolder = next((f for f in (folder_of(pid) for pid, _ in ks) if f), None)
                    if not kfolder:
                        n["kept"] += 1
                        continue
                    d = self._plan_dest(src, kfolder, planned, dupdir)
                    if d and Path(d) != kfolder:  # chocaría por nombre con otro archivo: se deja donde está
                        planned.discard(str(Path(d) / Path(src).name))
                        n["kept"] += 1
                        continue
                    if d:
                        kfolder.mkdir(parents=True, exist_ok=True)
                        ops.append((src, d))
                        per[str(kfolder)] = per.get(str(kfolder), 0) + 1
                        n["home"] += 1
            self._set_stage(0, 60)
            label = f"Desmantelar «{L['name']}» en " + ", ".join(f"«{x}»" for x in names[:4]) + ("…" if len(names) > 4 else "")
            mv = self._relocate_ops(ops, label, extra=lambda ch: {"dup_of": {ch[a]: k for a, k in dup_keep.items() if a in ch}})
            res["files"] = {**n, "moved": mv.get("moved", 0), "skipped": mv.get("skipped") or [], "op_id": mv.get("op_id"),
                            "to": next(iter(per), "") if len(per) == 1 else "", "folders": len(per), "dup_dir": str(dupdir)}
            # 2) sacarlas de la que se desmantela
            self._set_stage(60, 90)
            lrows = [byl[pos] for pos in match]
            rbl = self._rb_ref(lose_pid, L, el)
            if rbl:  # nació en Rekordbox: salen también de la playlist original allá
                ch0 = mv.get("changes") or {}
                outp = [r["source"] for r in lrows if r.get("source")]
                res["rekordbox"] = self._rb_write([{"ref": rbl, "remove": outp + [ch0.get(x, x) for x in outp]}])
            if sl == "spotify":
                uris = list(dict.fromkeys("spotify:track:" + r["id"] for r in lrows if self._SP_ID.fullmatch(r.get("id") or "")))
                local = self._local_items(lrows, L.get("tracks"))
                pend = {r["id"] for r in lrows if self._loose(r.get("id"))}  # no están en Spotify: solo salen de BrainOrder
                res["no_uri"] = len(lrows) - len(uris) - len(local) - sum(1 for r in lrows if r.get("id") in pend)
                if pend:
                    import cola_spotify
                    cola_spotify.drop_pending(lose_pid, {r.get("source") for r in lrows if r.get("id") in pend and r.get("source")}, pend)

                    def put(data, pend=pend):
                        cur = next((x for x in data["playlists"] if x["id"] == lose_pid), None)
                        if cur is not None and cur.get("tracks") is not None:
                            cur["tracks"] = [t for t in cur["tracks"] if t.get("id") not in pend]
                            cur["total"] = len(cur["tracks"])
                    self._update_sp(put)
                if uris or local:
                    job = {"kind": "remove", "pid": lose_pid, "name": L["name"], "uris": uris}
                    if local:
                        job["local"] = local
                    res["spotify"] = self._spotify_do(job)
                    res["no_uri"] += res["spotify"].get("local_left", 0)
                    res["manual"] = res["spotify"].get("local_left_names") or []
                    if res["spotify"].get("state") == "queued":
                        self._sp_drop(lose_pid, uris)  # mientras Spotify lo permite, en BrainOrder ya no están
                        self._sp_drop_local(lose_pid, local)
            else:
                ch = mv.get("changes") or {}
                gone = {nk(r["source"]) for r in lrows if r.get("source")} | {nk(v) for v in ch.values()}
                FC.forget(lose_pid, [m for m in FC.members(lose_pid) if nk(m) in gone]
                          + self._fc_gone_members(lose_pid, lrows, L.get("tracks")))
                meta = next((m for m in FC.list_playlists(self._cfg) if m["id"] == lose_pid), None)
                if meta:
                    tracks = FC.tracks(self._cfg, meta)
                    left = {r["id"] for r in tracks}
                    res["still"] = sum(1 for r in lrows if r["id"] in left)  # su archivo no se pudo sacar de la carpeta

                    def put(data):
                        cur = next((x for x in data["playlists"] if x["id"] == lose_pid), None)
                        if cur is not None:
                            cur.update(meta, tracks=tracks, analyzed_snapshot=meta["snapshot"])
                    self._update_sp(put)
            for pid in keep_ids:  # las de carpeta que se quedan se releen (con los archivos que llegaron)
                K, sk, ek, fk = ctx[pid]
                if sk == "carpetas" and ek and ek.get("path"):
                    meta = next((m for m in FC.list_playlists(self._cfg) if m["id"] == pid), None)
                    if meta:
                        tracks = FC.tracks(self._cfg, meta)

                        def put(data, pid=pid, meta=meta, tracks=tracks):
                            cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                            if cur is not None:
                                cur.update(meta, tracks=tracks, analyzed_snapshot=meta["snapshot"])
                        self._update_sp(put)
            self._set_stage(90, 100)
            analysis = self._build_analysis(light=True)
            lp = next((p for p in analysis if p["id"] == lose_pid), None)
            res["left"] = len(lp["tracks"]) if lp else 0
            idx = next((i for i, a in enumerate(analysis) if a["id"] == lose_pid), None)
            return {"analysis": analysis, "result": res, "pid": lose_pid, "keep_pid": keep_ids[0], "keep_pids": keep_ids,
                    "index": idx}
        return self._task(run, f"pledit:{lose_pid}", "Desmantelar playlist")

    def _pl_can_remove(self, pid, src, entry):
        """¿Se le pueden quitar (o agregar) canciones desde BrainOrder? Spotify tuya, «Me gusta», carpeta o una
        playlist que agregaste desde Rekordbox (el cambio se hace en esa misma playlist de Rekordbox)."""
        if pid == "liked":
            return True
        if src == "spotify":
            return not self._is_foreign(pid)
        return src == "carpetas" and bool(entry and (entry.get("path") or
                                                     (entry.get("program") in destinos.DESTINATIONS and entry.get("ref"))))

    def _rb_ref(self, pid, pl=None, entry=None):
        """La playlist original en un programa de DJ de una playlist que nació allá: (programa, id) o None.
        (La original es la única copia: Organizar no la duplica en la carpeta de BrainOrder de ese programa.)"""
        from fuentes import carpetas as FC
        if not pid or pid == "liked":
            return None
        e = entry or next((x for x in FC.entries(self._cfg) if FC.entry_pid(x) == pid), None)
        if e and e.get("program") and e.get("ref"):
            return (e["program"], str(e["ref"])) if e["program"] in destinos.DESTINATIONS else None
        origin = (pl or {}).get("origin") or (self._cfg.get("playlist_origin") or {}).get(pid)
        if not origin or origin not in destinos.DESTINATIONS:
            return None
        try:
            if origin == "rekordbox":
                import rb_cambios
                for rid, b in rb_cambios.load_baseline().items():
                    if b.get("pid") == pid:
                        return (origin, str(rid))
            import dj_playlists as DJ
            name = biblioteca.folder_key((pl or {}).get("name") or "")
            hits = [ref for ref, v in (DJ.read(self._cfg, origin) or {}).items()
                    if name and biblioteca.folder_key(v["name"]) == name]
            return (origin, str(hits[0])) if len(hits) == 1 else None  # solo si no hay duda de cuál es
        except Exception as e:
            config.log(f"buscar la playlist original en {origin}: {e!r}")
            return None

    def _rb_ready(self, *refs):
        """Los programas donde viven esas playlists tienen que estar cerrados (antes de tocar nada)."""
        for r in refs:
            if not r:
                continue
            m = destinos.DESTINATIONS.get(r[0])
            running = rekordbox_sync.rekordbox_running() if r[0] == "rekordbox" else (m is not None and m.running())
            if running:
                label = getattr(m, "LABEL", r[0])
                raise unificar.UnifyError(f"{label} está abierto. Ciérralo para que el cambio quede también en tu playlist "
                                          f"de {label} (BrainOrder, Spotify y {label} quedan iguales).")

    def _rb_write(self, ops):
        """Escribe en las playlists originales de los programas de DJ. ops: [{"ref": (programa, id), …}].
        En Rekordbox también actualiza la foto (para que no parezca un cambio que hiciste tú allá). Si un programa
        cambia el id de la playlist (Serato al renombrar), BrainOrder la sigue. -> {"added", "removed", …, "labels"}"""
        from fuentes import carpetas as FC
        by = {}
        for o in ops or []:
            if o.get("ref"):
                by.setdefault(o["ref"][0], []).append({**o, "ref": o["ref"][1]})
        if not by:
            return None
        total = {"added": 0, "removed": 0, "renamed": 0, "deleted": 0, "missing": 0, "labels": [], "backup": None}
        for prog, pops in by.items():
            if prog == "rekordbox":
                r = rekordbox_sync.edit_by_ref(self._cfg, pops)
                try:
                    import rb_cambios
                    state = rb_cambios.read_state(self._cfg)
                    rids = [o["ref"] for o in pops if not o.get("delete") and state and o["ref"] in state]
                    if rids:
                        rb_cambios.accept(state, rids)
                    rb_cambios.drop_ids([o["ref"] for o in pops if o.get("delete")])
                except Exception as e:
                    config.log(f"foto de Rekordbox: {e!r}")
            else:
                m = destinos.DESTINATIONS.get(prog)
                if m is None or not hasattr(m, "edit_by_ref"):
                    continue
                r = m.edit_by_ref(self._cfg, pops)
            if not r:
                continue
            for k in ("added", "removed", "renamed", "deleted", "missing"):
                total[k] += r.get(k) or 0
            total["labels"].append(getattr(destinos.DESTINATIONS.get(prog), "LABEL", prog))
            total["backup"] = total["backup"] or r.get("backup")
            for old, new in (r.get("refs") or {}).items():  # el id cambió: la entrada de BrainOrder lo sigue
                for e in self._cfg.get("folder_playlists") or []:
                    if e.get("program") == prog and str(e.get("ref")) == old:
                        opid = FC.entry_pid(e)
                        e["ref"] = new
                        self._migrate_pid(opid, FC.entry_pid(e))
                config.save(self._cfg)
        return total

    def _new_pl_for_move(self, name, spotify, rows, analysis):
        """Playlist nueva (vacía) para «Mover a otra playlist» -> (pid, creada). Si ya tienes una que se llama
        así, se usa esa. spotify: también en Spotify (si no, queda solo en BrainOrder como playlist de carpeta)."""
        from fuentes import carpetas as FC
        import carpetas_nuevas as CN
        name, same = self._new_playlist_name(name, analysis)
        if same:
            return same, False
        if spotify:
            sp = self._spotify_ready()
            if spotify_api.paused_until():
                raise SpotifyPaused("Spotify está en pausa y ahora no se pueden crear playlists allá. Quita la casilla "
                                    "«También en Spotify» para crearla solo en BrainOrder, o inténtalo cuando vuelva.")
            created = sp.create_playlist(name, description=f"Creada con {config.CREDIT}")
            pid, snap = created["id"], created.get("snapshot_id")
            pl_entry = {"id": pid, "name": name, "source": "spotify", "snapshot": snap, "analyzed_snapshot": snap,
                        "total": 0, "tracks": [], "url": (created.get("external_urls") or {}).get("spotify")}

            def put(data):
                data["playlists"] = [x for x in data["playlists"] if x["id"] != pid] + [pl_entry]
            self._update_sp(put)
            self._build_analysis(light=True)
            return pid, True
        if not any(r.get("source") and os.path.isfile(r["source"]) for r in rows):
            raise unificar.UnifyError("No tienes el archivo de esa canción: una playlist solo de BrainOrder (de carpeta) "
                                      "necesita el archivo. Marca «También en Spotify» para crearla allá.")
        folder = self._new_playlist_folder(str(Path(self._cfg["dest_root"]) / config.safe_name(name)), analysis)
        folder.mkdir(parents=True, exist_ok=True)
        r = self._import_playlist(name, [], {}, {"name": name, "path": str(folder)}, FC.pid_for(folder))
        CN.mark(folder, known=True, imported=True)  # no aparece en «Playlists nuevas»
        return r.get("pid") or FC.pid_for(folder), True

    def playlist_tracks_move(self, src_pid, positions, dst_pid=None, new=None, fresh=False):
        """Clic derecho en una (o varias) canciones de una playlist:
        - dst_pid=None: «Quitar de esta playlist»: sale de src (en BrainOrder, su carpeta y su plataforma).
        - dst_pid: «Mover a otra playlist»: entra al final de dst (si no la tenía) y sale de src.
        - new={"name", "spotify"}: igual, pero a una playlist nueva que se crea aquí (en Spotify o solo en BrainOrder).
        Archivos (nunca se borra música; Deshacer en Historial): si el archivo vive en la carpeta de src, va a la
        carpeta de dst (al mover) o a la de otra playlist que lo tenga / «_Sin Playlist» (al quitar). Si dst ya
        tiene su propia copia de la misma grabación, la de src va a _duplicados; si es otra versión, no se toca.
        Los programas de DJ se ponen al día al organizar (la ventana lo hace enseguida si se lo pides).
        fresh: el celular ya pudo hacerlo en Spotify: se relee la playlist antes de agregar, para no repetir."""
        def run():
            nonlocal dst_pid
            from fuentes import carpetas as FC
            analysis = self._analysis() or []
            A, sa, ea, fa = self._pl_ctx(src_pid, analysis)
            if A.get("pending"):
                raise unificar.UnifyError("Analiza la playlist primero.")
            want = set()
            for p in positions if isinstance(positions, (list, tuple)) else [positions]:
                try:
                    want.add(int(p))
                except (TypeError, ValueError):
                    pass
            rows = [r for r in A.get("tracks") or [] if r.get("pos") in want]
            if not rows:
                raise unificar.UnifyError("Esa canción ya no está en la playlist (cambió): vuelve a analizarla.")
            if not self._pl_can_remove(src_pid, sa, ea):
                raise unificar.UnifyError(f"A «{A['name']}» no se le pueden quitar canciones desde BrainOrder "
                                          f"(no es tuya o su plataforma no lo deja).")
            a_folder_pl = sa == "carpetas" and bool(ea and ea.get("path"))
            created = False
            if new and not dst_pid:
                dst_pid, created = self._new_pl_for_move((new or {}).get("name"), bool((new or {}).get("spotify")),
                                                         rows, analysis)
                if dst_pid == src_pid:
                    raise unificar.UnifyError("Ya estás en una playlist con ese nombre. Escribe otro.")
                analysis = self._analysis() or []
                A, sa, ea, fa = self._pl_ctx(src_pid, analysis)
                rows = [r for r in A.get("tracks") or [] if r.get("pos") in want]
            B = sb = eb = fb = None
            b_folder_pl = False
            if dst_pid:
                if dst_pid == src_pid:
                    raise unificar.UnifyError("Elige otra playlist.")
                B, sb, eb, fb = self._pl_ctx(dst_pid, analysis)
                if B.get("pending"):
                    raise unificar.UnifyError(f"Analiza «{B['name']}» primero.")
                if not self._pl_can_remove(dst_pid, sb, eb):
                    raise unificar.UnifyError(f"A «{B['name']}» no se le pueden agregar canciones desde BrainOrder "
                                              f"(no es tuya o su plataforma no lo deja).")
                b_folder_pl = sb == "carpetas" and bool(eb and eb.get("path"))
            sp = None
            if sa == "spotify" or sb == "spotify":
                sp = self._spotify_ready()
            twin = []  # filas que salen pero su MISMA canción de Spotify (mismo id) se queda en otra posición
            twin_nth = False
            if sa == "spotify" and src_pid != "liked":
                kept_ids = {r.get("id") for r in A.get("tracks") or [] if r.get("pos") not in want}
                twin = [r for r in rows if r.get("id") in kept_ids and self._SP_ID.fullmatch(r.get("id") or "")]
                if twin:
                    sp = sp or self._spotify_ready()
                    if spotify_api.paused_until():
                        raise SpotifyPaused("Spotify está en pausa: esa canción está dos veces con la misma versión y "
                                            "para quitar solo una hay que reescribir la playlist en Spotify. "
                                            "Inténtalo cuando vuelva.")
                    cur = next((x for x in self._load_sp()["playlists"] if x["id"] == src_pid), None)
                    ctr = (cur or {}).get("tracks") or []
                    # con archivos locales de Spotify o canciones que esperan para entrar no se puede reescribir la
                    # lista entera (esas no se pueden volver a poner): la repetida se quita por su posición
                    twin_nth = bool((cur or {}).get("shared")) or \
                        any(not self._SP_ID.fullmatch(str(t.get("id") or "")) for t in ctr)
                    if not twin_nth:
                        # se va a reescribir la lista: tiene que ser la que hay HOY en Spotify (lo que agregaste allá
                        # después del último análisis no se puede perder)
                        ctr = self._sp_fresh_tracks(src_pid, sp)
                        twin_nth = any(not self._SP_ID.fullmatch(str(t.get("id") or "")) for t in ctr)
            ra, rbb = self._rb_ref(src_pid, A, ea), (self._rb_ref(dst_pid, B, eb) if B else None)
            self._rb_ready(ra, rbb)
            if "liked" in (src_pid, dst_pid) and spotify_api.paused_until():
                raise SpotifyPaused("Spotify está en pausa: «Me gusta» se cambia directo en Spotify, inténtalo cuando "
                                    "vuelva (lo ves arriba, en Spotify).")
            nk = (lambda x: plataforma.path_key(x))
            names = [r.get("name") or "" for r in rows]
            res = {"name": A["name"], "into": B["name"] if B else None, "count": len(rows), "created": created,
                   "song": names[0] if len(rows) == 1 else None}
            # 1) archivos que viven en la carpeta de src
            self._set_stage(0, 50)
            afold = Path(fa) if a_folder_pl else (Path(A["folder"]) if A.get("folder") else None)
            bfold = (Path(fb) if b_folder_pl else (Path(B["folder"]) if B.get("folder") else None)) if B else None
            dupdir = Path(self._cfg["dest_root"]) / "_duplicados" / config.safe_name(A["name"])
            b_by_id = {}
            for r in (B.get("tracks") or []) if B else []:
                b_by_id.setdefault(r.get("id"), r)
            ops, planned, dup_keep, n = [], set(), {}, {"home": 0, "dup": 0, "kept": 0}
            # un archivo que también usa otra fila de src que se queda (la misma canción dos veces en la
            # playlist, por ejemplo dos versiones de Spotify con el mismo archivo) no se mueve: sigue siendo de src
            stay = {nk(r["source"]) for r in A.get("tracks") or [] if r.get("source") and r.get("pos") not in want}
            if afold and afold.is_dir():
                inside = nk(afold) + os.sep
                seen = set()
                for r in rows:
                    src = r.get("source")
                    if not src or nk(src) in seen or not nk(src).startswith(inside) or not os.path.isfile(src):
                        continue
                    seen.add(nk(src))
                    if nk(src) in stay:
                        res["shared"] = res.get("shared", 0) + 1
                        res.setdefault("shared_names", []).append(r.get("name") or Path(src).stem)
                        continue
                    if B is not None:
                        kr = b_by_id.get(r.get("id")) or {}
                        own = kr.get("source")
                        if own and os.path.isfile(own) and not plataforma.same_file(src, own) \
                                and not plataforma.is_dup_dir(own):
                            if plataforma.same_recording(src, own):  # dst ya tiene su copia: esta sobra
                                d = self._plan_dest(src, dupdir, planned, dupdir)
                                if d:
                                    ops.append((src, d))
                                    dup_keep[src] = own
                                    n["dup"] += 1
                            else:
                                n["kept"] += 1  # otra versión: ante la duda, nunca se aparta
                            continue
                        target = bfold
                    else:
                        target = Path(self._rb_home_for(src, src_pid, analysis))
                    if not target:
                        n["kept"] += 1
                        continue
                    d = self._plan_dest(src, target, planned, dupdir)
                    if d and Path(d) != target:  # chocaría por nombre con otro archivo: se deja donde está
                        planned.discard(str(Path(d) / Path(src).name))
                        n["kept"] += 1
                        continue
                    if d:
                        target.mkdir(parents=True, exist_ok=True)
                        ops.append((src, d))
                        n["home"] += 1
                        res.setdefault("to", str(target))
            song = f"«{names[0]}»" if len(rows) == 1 else f"{len(rows)} canciones"
            label = (f"Mover {song} de «{A['name']}» a «{B['name']}»" if B else f"Quitar {song} de «{A['name']}»")
            mv = self._relocate_ops(ops, label, extra=lambda ch: {"dup_of": {ch[a]: k for a, k in dup_keep.items() if a in ch}})
            ch = mv.get("changes") or {}
            res["files"] = {**n, "moved": mv.get("moved", 0), "skipped": mv.get("skipped") or [], "op_id": mv.get("op_id"),
                            "to": res.get("to", ""), "dup_dir": str(dupdir)}
            now = lambda p: ch.get(p, p) if p else p
            # 2) entra a dst (solo las que no tenía)
            self._set_stage(50, 75)
            rows_all, todo = list(rows), []
            if B is not None:
                todo = [r for r in rows if r.get("id") not in b_by_id]
                res["already"] = len(rows) - len(todo)
                if todo and dst_pid == "liked":
                    uris, cache = [], {}
                    for r in todo:
                        if self._SP_ID.fullmatch(r.get("id") or ""):
                            uris.append("spotify:track:" + r["id"])
                        elif r.get("source"):
                            u = self._spotify_uri_for(now(r["source"]), analysis, sp, cache)
                            if u:
                                uris.append(u["uri"])
                    if uris:
                        sp.save_to_library(list(dict.fromkeys(uris)))
                    res["added"], res["not_found"] = len(uris), len(todo) - len(uris)
                    res["spotify"] = {"state": "ok"}
                elif todo and sb == "spotify":
                    cache = self._load_sp()
                    ids = {r.get("id") for r in todo}
                    raw_a = next((x.get("tracks") for x in (cache["playlists"] + list(cache.get("foreign_ok") or []))
                                  if x["id"] == src_pid), None) or []
                    local = [t for t in raw_a if t.get("id") in ids]
                    job = {"kind": "merge_add", "pid": dst_pid, "name": B["name"], "uris": [], "paths": [], "queries": [],
                           "local_tracks": local, **({"fresh": True} if fresh else {})}
                    for r in todo:
                        if self._SP_ID.fullmatch(r.get("id") or ""):
                            job["uris"].append("spotify:track:" + r["id"])
                        elif r.get("source"):
                            job["paths"].append(now(r["source"]))
                        else:
                            job["queries"].append({"artist": (r.get("artists") or [""])[0], "title": r.get("name") or "",
                                                   "isrc": r.get("isrc") or ""})
                    res["spotify"] = self._spotify_do(job)
                    res["added"] = len(todo)
                    if res["spotify"].get("state") == "queued" and local:
                        self._sp_put_local(dst_pid, local)  # mientras tanto se ven en dst
                elif todo:  # carpeta: entra con su archivo
                    paths = [now(r["source"]) for r in todo if r.get("source")]
                    if paths:
                        FC.remember(dst_pid, paths)
                    res["added"], res["no_file"] = len(paths), len(todo) - len(paths)
                else:
                    res["added"] = 0
            # 3) sale de src
            self._set_stage(75, 95)
            if src_pid == "liked":
                uris = list(dict.fromkeys("spotify:track:" + r["id"] for r in rows if self._SP_ID.fullmatch(r.get("id") or "")))
                res["no_uri"] = len(rows) - len(uris)
                if uris:
                    sp.remove_from_library(uris)
                    self._sp_drop(src_pid, uris)
                res["spotify_src"] = {"state": "ok"}
            elif sa == "spotify":
                if twin and twin_nth:  # la repetida sale por su posición (cuál aparición de esa canción es)
                    seen, nth = {}, {}
                    for t in sorted(A.get("tracks") or [], key=lambda t: t.get("pos", 0)):
                        nth[t.get("pos")] = seen.get(t.get("id"), 0)
                        seen[t.get("id")] = nth[t.get("pos")] + 1
                    items = [{"uri": "spotify:track:" + r["id"], "nth": nth.get(r["pos"], 0)} for r in twin]
                    res["spotify_twin"] = self._spotify_do({"kind": "remove_nth", "pid": src_pid, "name": A["name"],
                                                            "items": items})
                    tw = {r["pos"] for r in twin}

                    def put(data, tw=tw):  # en BrainOrder ya no está (si quedó pendiente, se hace después)
                        x = next((y for y in data["playlists"] if y["id"] == src_pid), None)
                        if x is None or x.get("tracks") is None:
                            return
                        drop = {}
                        for r in twin:
                            drop[r["id"]] = drop.get(r["id"], 0) + 1
                        keep = []
                        for t in reversed(x["tracks"]):  # salen las últimas apariciones de cada una
                            if drop.get(t.get("id")):
                                drop[t["id"]] -= 1
                                continue
                            keep.append(t)
                        x["tracks"] = keep[::-1]
                        x["total"] = len(x["tracks"])
                    self._update_sp(put)
                    res["spotify_src"] = res["spotify_twin"]
                    by_uri = {"spotify:track:" + r["id"]: r for r in twin}
                    res["twin_left"] = [", ".join(by_uri[x["uri"]].get("artists") or []) + " - " + (by_uri[x["uri"]].get("name") or "")
                                        for x in res["spotify_twin"].get("left") or [] if x.get("uri") in by_uri]
                    rows = [r for r in rows if r["pos"] not in tw]
                elif twin:  # Spotify quita TODAS las apariciones de una canción: se reescribe la lista sin esas posiciones
                    # salen TODAS las filas elegidas (no solo las repetidas): si esto queda pendiente, al hacerse
                    # después no puede volver a poner las que el «remove» de abajo ya quitó
                    drop = {r["pos"] for r in rows}
                    gone = self._drop_index(A.get("tracks"), drop, ctr)
                    left = [t for i, t in enumerate(ctr) if i not in gone]
                    # «replace» se hace ya o, si Spotify está en pausa o fallando, queda pendiente (en BrainOrder
                    # ya se ve sin esas filas)
                    res["spotify_src"] = {"state": "ok"} if not gone else \
                        self._spotify_do({"kind": "replace", "pid": src_pid, "name": A["name"],
                                          "uris": ["spotify:track:" + t["id"] for t in left]})

                    def put(data, left=left):
                        x = next((y for y in data["playlists"] if y["id"] == src_pid), None)
                        if x is None or x.get("tracks") is None:
                            return
                        x["tracks"], x["total"] = left, len(left)
                    self._update_sp(put)
                    rows = [r for r in rows if r["pos"] not in drop]  # ya van en el «replace»
                uris = list(dict.fromkeys("spotify:track:" + r["id"] for r in rows if self._SP_ID.fullmatch(r.get("id") or "")))
                pend = [r for r in rows if self._loose(r.get("id"))]  # no están en Spotify: solo salen de BrainOrder
                local = self._local_items(rows, A.get("tracks"))
                res["no_uri"] = len(rows) - len(uris) - len(pend) - len(local)
                if uris or local:
                    job = {"kind": "remove", "pid": src_pid, "name": A["name"], "uris": uris}
                    if local:
                        job["local"] = local
                    tw_st = res.get("spotify_twin")
                    res["spotify_src"] = self._spotify_do(job)
                    if tw_st and tw_st.get("state") == "queued":  # que el aviso diga que algo quedó pendiente
                        res["spotify_src"] = {**res["spotify_src"], "state": "queued", "why": tw_st.get("why")}
                    res["no_uri"] += res["spotify_src"].get("local_left", 0)
                    res["manual"] = res["spotify_src"].get("local_left_names") or []
                    res["local_done"] = res["spotify_src"].get("local_removed", 0)
                    if res["spotify_src"].get("state") == "queued":
                        self._sp_drop(src_pid, uris)  # mientras Spotify lo permite, en BrainOrder ya no están
                        self._sp_drop_local(src_pid, local)
                        res["local_queued"] = len(local)
                if pend:
                    import cola_spotify
                    gone_ids = {r["id"] for r in pend}
                    cola_spotify.drop_pending(src_pid, {r.get("source") for r in pend if r.get("source")}, gone_ids)

                    def put(data, gone_ids=gone_ids):
                        cur = next((x for x in data["playlists"] if x["id"] == src_pid), None)
                        if cur is not None and cur.get("tracks") is not None:
                            cur["tracks"] = [t for t in cur["tracks"] if t.get("id") not in gone_ids]
                            cur["total"] = len(cur["tracks"])
                    self._update_sp(put)
            else:
                gone = ({nk(r["source"]) for r in rows if r.get("source")} - stay) | {nk(v) for v in ch.values()}
                FC.forget(src_pid, [m for m in FC.members(src_pid) if nk(m) in gone]
                          + self._fc_gone_members(src_pid, rows, A.get("tracks"), stay)
                          + self._fc_shared_memories(src_pid, rows, A.get("tracks"), stay,
                                                     (ea or {}).get("path") or A.get("folder")))
            # Rekordbox: la playlist original de las que nacieron allá cambia igual
            ops = []
            if rbb:
                ops.append({"ref": rbb, "add": [{"source": now(r["source"]), "name": r.get("name"), "artists": r.get("artists")}
                                                for r in todo if r.get("source")]})
            if ra:
                out_paths = [r["source"] for r in rows_all if r.get("source") and nk(r["source"]) not in stay]
                # repetida en la playlist: allá también se quita UNA de las copias, no todas
                shared = [r for r in rows_all if r.get("source") and nk(r["source"]) in stay]
                one = [r["source"] for r in shared]
                if shared and sa == "carpetas":
                    try:
                        import dj_playlists as DJ
                        there = ((DJ.read(self._cfg, ra[0]) or {}).get(ra[1]) or {}).get("paths") or []
                        alt = self._dj_shared_paths(there, shared, A.get("tracks"))
                    except Exception as e:
                        config.log(f"repetida en {ra[0]}: {e!r}")
                        alt = []
                    if alt:
                        config.log(f"repetida en {ra[0]} {A['name']}: sale {[os.path.basename(p) for p in alt]}")
                        out_paths, one = out_paths + alt, []
                        res["alt_out"] = [Path(p).stem for p in alt]
                ops.append({"ref": ra, "remove": out_paths + [now(x) for x in out_paths],
                            "remove_one": one + [now(x) for x in one]})
            if ops:
                res["rekordbox"] = self._rb_write(ops)
            # las de carpeta (y las que se leen de Rekordbox) se releen con lo que llegó o salió
            for pid, folder_pl in ((src_pid, sa == "carpetas"), (dst_pid, sb == "carpetas")):
                if not (pid and folder_pl):
                    continue
                meta = next((m for m in FC.list_playlists(self._cfg) if m["id"] == pid), None)
                if not meta:
                    continue
                tracks = FC.tracks(self._cfg, meta)
                if pid == src_pid:
                    left = {r["id"] for r in tracks}
                    # su archivo no se pudo sacar (no cuentan las repetidas: la otra copia sigue a propósito)
                    res["still"] = sum(1 for r in rows if r.get("id") in left
                                       and not (r.get("source") and nk(r["source"]) in stay))
                    # repetidas: tiene que haber quedado una fila menos por cada una; si no, se dice (antes la app
                    # decía «listo» y la repetida seguía ahí)
                    for s in {nk(r["source"]) for r in rows if r.get("source")} & stay:
                        was = {x.get("id") for x in A.get("tracks") or [] if x.get("source") and nk(x["source"]) == s}
                        if len(was) > 1 and was <= left:
                            res["still_rep"] = res.get("still_rep", 0) + 1

                def put(data, pid=pid, meta=meta, tracks=tracks):
                    cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                    if cur is not None:
                        cur.update(meta, tracks=tracks, analyzed_snapshot=meta["snapshot"])
                self._update_sp(put)
            self._set_stage(95, 100)
            analysis = self._build_analysis(light=True)
            idx = next((i for i, a in enumerate(analysis) if a["id"] == src_pid), None)
            return {"analysis": analysis, "result": res, "pid": src_pid, "dst_pid": dst_pid, "index": idx}
        return self._task(run, f"pledit:{src_pid}", "Mover a otra playlist" if (dst_pid or new) else "Quitar de la playlist")

    def spotify_queue(self):
        import cola_spotify as Q
        try:
            why = self._queue_blocked() if Q.load() else None
        except Exception:
            why = None
        return {"ok": True, "jobs": Q.summary(), "paused": spotify_api.paused_until(), "blocked": why}

    def spotify_queue_run(self, auto=False):
        """Pasar ya a Spotify lo pendiente (si Spotify lo permite). auto: lo llama el vigilante."""
        import cola_spotify as Q
        import time as _t
        if auto and (not Q.load() or spotify_api.paused_until() or spotify_api.down_until()):
            # en pausa también se deja el informe (cada 10 min), para saber qué espera y hasta cuándo
            if Q.load() and _t.time() - getattr(self, "_q_rep_t", 0) > 600:
                self._q_rep_t = _t.time()
                try:
                    self._queue_report(blocked=self._queue_blocked())
                except Exception as e:
                    config.log(f"informe de pendientes: {e!r}")
            return {"ok": True, "idle": True}
        why = self._queue_blocked() if Q.load() else None
        if why:
            try:
                self._queue_report(blocked=why)
            except Exception as e:
                config.log(f"informe de pendientes: {e!r}")
            return {"ok": True, "idle": True, "blocked": why, "jobs": Q.summary(),
                    "report": str(Path(self._reports_dir(), "Pendientes de Spotify.txt"))}
        out = self._task(lambda: self._process_spotify_queue(auto=auto) or {"idle": True}, "spotify_queue", "Pasar pendientes a Spotify")
        out["jobs"] = Q.summary()
        out["report"] = str(Path(self._reports_dir(), "Pendientes de Spotify.txt"))
        return out

    def spotify_queue_cancel(self, job_id):
        """Quita un pendiente de la cola (lo ya importado en BrainOrder se queda como está)."""
        import cola_spotify as Q
        Q.remove(job_id)
        return {"ok": True, "jobs": Q.summary()}

    def _spotify_playlist_named(self, sp, name):
        """Tu playlist de Spotify con ese nombre (sin distinguir mayúsculas), si existe."""
        want = name.strip().lower()
        try:
            in_run = getattr(self, "_q_in_run", False)
            mine = getattr(self, "_q_mine", None) if in_run else None
            if mine is None:
                mine = sp.list_mine()
                if in_run:
                    self._q_mine = mine
            for p in mine:
                if (p.get("name") or "").strip().lower() == want:
                    return {**p, "url": f"https://open.spotify.com/playlist/{p['id']}"}
        except SpotifyError:
            raise
        return None

    # ---------- carpetas vinculadas a una playlist de Spotify ----------
    def _forget_gone(self, pid):
        """Una playlist de Spotify que ya no existe (404, la borraste allá): las carpetas vinculadas a ella se
        desvinculan (la carpeta y su música se quedan como playlist de carpeta) y sale de la cola. -> nombres"""
        if not pid:
            return []
        import cola_spotify
        links = dict(self._cfg.get("spotify_links") or {})
        gone = [ln.get("name") or ln.get("path") for ln in links.values() if ln.get("pid") == pid]
        if gone:
            self._cfg["spotify_links"] = {k: v for k, v in links.items() if v.get("pid") != pid}
        alive = {p["id"] for p in self._analysis() or []}
        if pid not in alive:  # restos de la playlist borrada (grupo, carpeta, orden)
            for key in ("pl_groups", "pl_dirs", "rb_tree"):
                if pid in (self._cfg.get(key) or {}):
                    self._cfg[key] = {k: v for k, v in self._cfg[key].items() if k != pid}
            rules = dict(self._cfg.get("rules") or {})
            if pid in (rules.get("playlist_order") or []):
                rules["playlist_order"] = [x for x in rules["playlist_order"] if x != pid]
                self._cfg["rules"] = rules
        for j in cola_spotify.load():
            if j.get("pid") == pid and j.get("kind") in ("add", "merge_add", "remove", "reorder", "replace", "remove_nth", "rename"):
                cola_spotify.remove(j["id"])
        config.save(self._cfg)
        config.log(f"Spotify: la playlist {pid} ya no existe (404); desvinculadas: {gone}")
        return gone

    def _dead_links(self):
        """Carpetas vinculadas a una playlist de Spotify que ya no está entre tus playlists. Solo se cuenta
        como muerta si Spotify respondió (la lista de tus playlists está al día)."""
        sp_ids = {p["id"] for p in (self._load_sp() or {}).get("playlists") or []}
        if not sp_ids:
            return []
        return [ln["pid"] for ln in (self._cfg.get("spotify_links") or {}).values() if ln.get("pid") not in sp_ids]

    def _link_folder(self, folder, pid, name, files):
        import carpetas_nuevas as CN
        links = dict(self._cfg.get("spotify_links") or {})
        links[CN._key(folder)] = {"path": str(folder), "pid": pid, "name": name, "files": sorted(CN._key(f) for f in files)}
        self._cfg["spotify_links"] = links
        config.save(self._cfg)

    def _check_linked_folders(self):
        """¿Agregaste canciones a una carpeta que importaste a Spotify? Pregunta si van a esa misma playlist."""
        from fuentes import carpetas as FC
        seen = getattr(self, "_link_seen", None)
        if seen is None:
            seen = self._link_seen = {}
        ready = []
        dead = set(self._dead_links())
        for pid in dead:  # la borraste en Spotify: se desvincula (la carpeta sigue) para no dar «Error 404»
            self._forget_gone(pid)
        for k, ln in (self._cfg.get("spotify_links") or {}).items():
            if not os.path.isdir(ln["path"]) or ln.get("pid") in dead:
                continue
            files = FC.audio_files(ln["path"])
            new = self._link_new(ln, files)
            sig = tuple(new)
            if new and seen.get(k) == sig and f"l:{k}:{len(new)}" not in self._told():
                ready.append({"kind": "link", "path": ln["path"], "name": ln["name"], "pid": ln["pid"],
                              "count": len(new), "files": [Path(f).name for f in new[:8]]})
                self._told().add(f"l:{k}:{len(new)}")
            seen[k] = sig
        if ready and self._window:
            self._window.evaluate_js(f"window.onLinkedAdded && onLinkedAdded({json.dumps(ready)})")

    def _link_new(self, ln, files):
        """Canciones de la carpeta vinculada que todavía no conoces. No cuentan: las que ya respondiste antes y
        las que ya están en la playlist de Spotify aunque su archivo viva en otra carpeta (por ejemplo una
        canción que está en dos playlists y pasa un momento por esta carpeta antes de ir a su carpeta hogar)."""
        import carpetas_nuevas as CN
        pl = next((p for p in self._analysis() or [] if p["id"] == ln["pid"]), None)
        srcs = [r["source"] for r in (pl or {}).get("tracks") or [] if r.get("source")]
        mine = {CN._key(x) for x in srcs}
        names = {plataforma.path_key(Path(x).name) for x in srcs}
        known = set(ln.get("files") or []) | mine
        return sorted(f for f in files if CN._key(f) not in known and plataforma.path_key(Path(f).name) not in names)

    def link_add(self, path, add=True):
        """Canciones nuevas en una carpeta vinculada: agregarlas a su playlist de Spotify (o solo tomar nota)."""
        import carpetas_nuevas as CN
        from fuentes import carpetas as FC

        def run():
            links = dict(self._cfg.get("spotify_links") or {})
            ln = links.get(CN._key(path))
            if not ln:
                raise unificar.UnifyError("Esa carpeta ya no está vinculada a una playlist de Spotify.")
            files = FC.audio_files(ln["path"])
            new = self._link_new(ln, files)
            out = {"name": ln["name"], "added": 0, "unresolved": []}
            do_add = bool(add and new)
            if do_add:
                sp = self._sp()
                if not sp.can_write:
                    raise SpotifyError("Reconecta Spotify (Conectar) y acepta el permiso de editar playlists.")
                try:
                    if spotify_api.paused_until():
                        raise SpotifyPaused("pausa")
                    r = self._link_add_now(ln["path"], new, self._progress)  # a la MISMA playlist: nunca otra
                    out["added"], out["unresolved"] = r["added"], r["unresolved"]
                except SpotifyGone:
                    self._forget_gone(ln["pid"])
                    raise unificar.UnifyError(
                        f"La playlist «{ln['name']}» ya no existe en Spotify (la borraste allá), así que desvinculé "
                        "la carpeta: sigue en BrainOrder como playlist de carpeta y su música no se toca. Si la "
                        "quieres otra vez en Spotify, usa «Importar a Spotify» en esa playlist.")
                except SpotifyPaused:
                    import cola_spotify  # Spotify en pausa: se agregan solas en cuanto se pueda
                    cola_spotify.add({"kind": "add", "name": ln["name"], "path": ln["path"], "pid": ln["pid"], "files": new})
                    out["queued"] = {"until": spotify_api.paused_until(), "count": len(new)}
                    do_add = False
            # lo que ya respondiste (Agregar o «solo en la carpeta») no se vuelve a preguntar nunca, aunque el
            # archivo salga de la carpeta y vuelva (antes solo se recordaba lo que había en ese momento)
            ln["files"] = sorted(set(ln.get("files") or []) | {CN._key(f) for f in files} | {CN._key(f) for f in new})
            links[CN._key(path)] = ln
            self._cfg["spotify_links"] = links
            config.save(self._cfg)
            out["analysis"] = self._build_analysis(light=True) if do_add else None
            return out
        return self._task(run, f"link:{path}", "Agregar a Spotify")

    def _link_add_now(self, path, files, progress=None, job=None):
        """Agrega esas canciones a la playlist vinculada a la carpeta (para la cola de Spotify)."""
        import carpetas_nuevas as CN
        ln = (self._cfg.get("spotify_links") or {}).get(CN._key(path))
        if not ln:
            return {"added": 0, "unresolved": []}
        sp = self._sp()
        have = self._sp_have(ln["pid"], sp)
        work = job if job is not None else {}
        if not work.get("_resolved"):
            work["paths"] = [f for f in files or [] if os.path.exists(f)]
            work["_resolved"] = True
        if progress:
            progress(f"Buscando en Spotify {len(work['paths'])} canción(es)…", 0.2)
        uris, unresolved = self._job_uris(work, sp)
        add = [u for u in uris if u not in have]
        snap = sp.add_items(ln["pid"], add) if add else None
        self._sp_append(ln["pid"], add, work.get("_meta") or {}, snap)
        return {"added": len(add), "unresolved": work.get("_unres") or []}

    @staticmethod
    def _remove_if_empty(folder):
        """Borra la carpeta (y subcarpetas) solo si quedó sin nada más que basura del sistema
        (.DS_Store, los «._archivo» que macOS deja en discos externos, Thumbs.db…) o el informe de faltantes."""
        junk = {".DS_Store", "Thumbs.db", "desktop.ini", ".localized", "Icon\r", reportes.TXT_NAME}
        is_junk = (lambda d, n: n in junk or n.startswith("._") or (orden.is_list_file(n) and orden.is_ours(d / n)))
        for d in sorted((x for x in folder.rglob("*") if x.is_dir()), key=lambda x: -len(x.parts)) + [folder]:
            try:
                names = os.listdir(d)
                if all(is_junk(d, n) for n in names):
                    for n in names:
                        (d / n).unlink()
                    d.rmdir()
            except OSError:
                pass

    def _import_playlist(self, name, files, opts, entry, local_pid, src_folder=None):
        """Común a carpetas y programas de DJ. opts: spotify (crearla allí), csv (archivo para otras plataformas),
        move (pasar sus archivos a tu carpeta de playlists)."""
        from fuentes import carpetas as FC
        res = {"name": name, "files": len(files)}
        if opts.get("move"):
            self._set_stage(0, 30)
            self._progress(f"Pasando «{name}» a tu carpeta de playlists…", 0)
            files, res["move"] = self._move_to_root(name, files, src_folder)
            if entry.get("path") and src_folder is not None:
                entry = {**entry, "path": res["move"]["dest"]}  # la playlist ahora vive en tu carpeta de playlists
                local_pid = FC.pid_for(res["move"]["dest"])
            self._set_stage(30, 80)
        else:
            self._set_stage(0, 80)
        done_sp, queued = False, False
        if opts.get("spotify"):
            sp = self._sp()
            if not sp.connected:
                raise SpotifyError("Spotify no está conectado. Conéctalo o impórtala solo en BrainOrder.")
            if not sp.can_write:
                raise SpotifyError("Para crear playlists en Spotify reconecta Spotify (Conectar) y acepta el permiso de editar playlists.")
            if spotify_api.paused_until():
                queued = True  # Spotify en pausa: se importa ya aquí y se pasa a Spotify cuando se pueda
            else:
                try:
                    work = {"paths": list(files)}
                    self._progress(f"Buscando en Spotify {len(files)} canción(es)…", 0.5)
                    uris, n_unres = self._job_uris(work, sp)
                    unresolved = work.get("_unres") or []
                    pid, url, snap, reused, tracks = self._spotify_fill_uris(sp, name, uris, work.get("_meta") or {})
                    done_sp = True
                    if reused:
                        res["spotify_reused"] = True
                except SpotifyPaused:
                    queued = True  # se cortó a mitad: queda en la cola (lo ya buscado no se vuelve a buscar)
        if done_sp:
            pl_entry = {"id": pid, "name": name, "source": "spotify", "snapshot": snap, "analyzed_snapshot": snap,
                        "total": len(tracks), "tracks": tracks, "url": url}
            if entry.get("path"):
                # carpeta vinculada: si después le agregas canciones, te pregunto si van a ESTA misma playlist
                folder = res["move"]["dest"] if res.get("move") else entry["path"]
                self._link_folder(folder, pid, name, FC.audio_files(folder) if os.path.isdir(folder) else files)
            if opts.get("origin"):
                pl_entry["origin"] = opts["origin"]
                self._cfg.setdefault("playlist_origin", {})[pid] = opts["origin"]  # se conserva al releer Spotify
                config.save(self._cfg)
            res["spotify"] = {"found": len(uris), "unresolved": unresolved, "url": pl_entry["url"]}
        else:
            keyf = (lambda e: (e.get("path"), e.get("program"), str(e.get("ref"))))
            fp = [e for e in self._cfg.get("folder_playlists") or [] if keyf(e) != keyf(entry)]
            self._cfg["folder_playlists"] = fp + [entry]
            config.save(self._cfg)
            pid = local_pid
            meta = next((m for m in FC.list_playlists(self._cfg) if m["id"] == pid), None) or \
                {"id": pid, "name": name, "source": FC.KEY, "snapshot": "0", "total": 0, "url": None}
            tracks = FC.tracks(self._cfg, meta, self._progress)
            pl_entry = {**meta, "analyzed_snapshot": meta["snapshot"], "tracks": tracks}
            res["local"] = {"tracks": len(tracks)}
            if queued:
                import cola_spotify
                cola_spotify.add({"kind": "import", "name": name, "entry": entry, "local_pid": pid,
                                  "origin": opts.get("origin")})
                res["queued"] = {"until": spotify_api.paused_until()}

        def put(data):
            data["playlists"] = [x for x in data["playlists"] if x["id"] != pid] + [pl_entry]
        self._update_sp(put)
        if opts.get("csv"):
            res["csv"] = self._export_platform_csv(name, files)
        self._set_stage(80, 100)
        analysis = self._build_analysis(light=True)
        self._progress(f"«{name}» importada.", 1)
        idx = next((i for i, a in enumerate(analysis) if a["id"] == pid), None)
        return {"analysis": analysis, "result": res, "pid": pid, "index": idx}

    def _export_platform_csv(self, name, files):
        """CSV para importar la playlist en Deezer, Apple Music, Tidal, SoundCloud… con TuneMyMusic o Soundiiz
        (esas plataformas no dejan que una app personal cree playlists)."""
        import csv
        from fuentes import carpetas as FC
        out = Path(self._reports_dir()) / f"{config.safe_name(name)} (para importar).csv"
        with open(out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["Track name", "Artist name", "Album", "Duration", "Playlist name"])
            for path in files:
                t = FC.track_for(path)
                secs = t["duration_ms"] // 1000
                w.writerow([t["name"], ", ".join(t["artists"]), t["album"], f"{secs // 60}:{secs % 60:02d}" if secs else "", name])
        plataforma.reveal(out)
        return str(out)

    def folder_unimport(self, path=None, program=None, ref=None):
        """Deja de usar como playlist una carpeta o una playlist de un programa de DJ (no toca nada más)."""
        import carpetas_nuevas as CN
        from fuentes import carpetas as FC

        def run():
            if path:
                pid = FC.pid_for(path)
                keep = [e for e in self._cfg.get("folder_playlists") or [] if CN._key(e.get("path") or "") != CN._key(path)]
                CN.mark(path, known=True)
            else:
                pid = FC.dj_pid(program, ref)
                keep = [e for e in self._cfg.get("folder_playlists") or []
                        if not (e.get("program") == program and str(e.get("ref")) == str(ref))]
                CN.dj_mark(program, ref)
            self._cfg["folder_playlists"] = keep
            config.save(self._cfg)
            import cola_spotify  # si estaba esperando para pasar a Spotify, ya no
            for j in cola_spotify.load():
                if j.get("local_pid") == pid:
                    cola_spotify.remove(j["id"])
            self._update_sp(lambda d: d.__setitem__("playlists", [x for x in d["playlists"] if x["id"] != pid]))
            return {"analysis": self._build_analysis(light=True)}
        return self._task(run, f"folder_un:{path or ref}", "Quitar playlist importada")

    def _emit_inbox(self, n, nuevos):
        if self._window:
            payload = json.dumps({"count": n, "new": [Path(p).name for p in nuevos][:20],
                                  "new_count": len(nuevos), "rev": self._rev})
            try:
                self._window.evaluate_js(f"window.onInboxChange && onInboxChange({payload})")
            except Exception:
                pass

    def start_watch(self):
        if getattr(self, "_watching", False):
            return {"ok": True}
        self._watching = True

        def first_look():  # la primera vez, las carpetas que ya tienes no generan preguntas
            try:
                import carpetas_nuevas
                carpetas_nuevas.baseline_if_needed(self._cfg, self._analysis())
            except Exception as e:
                config.log(f"carpetas nuevas: {e!r}")
        threading.Thread(target=first_look, daemon=True).start()
        threading.Thread(target=self._watch_inbox, daemon=True).start()
        threading.Thread(target=self._watch_rekordbox, daemon=True).start()
        threading.Thread(target=self._watch_mik, daemon=True).start()
        threading.Thread(target=self._watch_spotify, daemon=True).start()
        threading.Thread(target=self._watch_movil, daemon=True).start()
        return {"ok": True}

    # ---------- BrainOrder Móvil: el celular ve tu música y deja cambios; aquí se hacen ----------
    def _movil_busy_dj(self):
        """Programas de DJ abiertos: los cambios del celular esperan a que los cierres (así quedan iguales en todos)."""
        out = []
        for k in destinos.enabled_keys(self._cfg):
            m = destinos.DESTINATIONS[k]
            if rekordbox_sync.rekordbox_running() if k == "rekordbox" else (hasattr(m, "running") and m.running()):
                out.append(getattr(m, "LABEL", k))
        return out

    def _movil_foreign(self):
        return {p["id"] for p in self._load_sp().get("foreign_ok") or []}

    def movil_status(self, code=False):
        """Para la pantalla «Celular». code: también el código QR (solo cuando lo pides: trae la llave)."""
        st = movil.load()
        out = {"ok": True, "available": bool(movil.base_url(self._cfg)), "linked": bool(st.get("key")),
               "last": st.get("last"), "error": st.get("error"), "waiting": st.get("waiting") or {},
               "log": (st.get("log") or [])[:60], "songs": st.get("songs"), "pls": st.get("pls"),
               "busy": self._movil_lock.locked(), "site": movil.base_url(self._cfg) + "/"}
        if code and out["linked"] and out["available"]:
            url = movil.link_url(self._cfg, st)
            out.update(url=url, qr=movil.qr_svg(url))
        return out

    def movil_link(self):
        """Crea el buzón cifrado y devuelve el código QR. La llave solo queda en este computador y en tu celular."""
        def run():
            if not movil.base_url(self._cfg):
                raise movil.MovilError("BrainOrder Móvil todavía no está disponible en esta versión.")
            if not movil.load().get("key"):
                key = cifrado.b64(cifrado.new_key())
                movil.Cloud(movil.base_url(self._cfg), key).create()
                movil.save({"key": key})
            return self.movil_status(True)
        r = self._task(run, "movil_link", "Vincular el celular")
        if r.get("ok"):
            threading.Thread(target=self._movil_round, daemon=True).start()
        return r

    def movil_unlink(self):
        """Borra el buzón de la nube y olvida la llave. El celular deja de recibir y mandar."""
        def run():
            st = movil.load()
            if st.get("key"):
                try:
                    movil.Cloud(movil.base_url(self._cfg), st["key"]).destroy()
                except movil.MovilError as e:
                    if getattr(e, "code", 0) != 404:  # si ya no existe, listo
                        raise
            movil.save({})
            movil.covers_prune([])
            return self.movil_status()
        with self._movil_lock:
            return self._task(run, "movil_unlink", "Desvincular el celular")

    def movil_sync(self, confirm=False):
        """Recibe los cambios del celular, los hace y le manda el catálogo al día. confirm: ya viste los que quitan muchas."""
        if not movil.load().get("key"):
            return {"ok": False, "error": "Todavía no has vinculado un celular."}
        r = self._movil_round(confirm=bool(confirm), wait=True)
        return {**self.movil_status(), "analysis": self._analysis() if r.get("applied") else None, "rev": self._rev,
                **({"ok": False, "error": r["error"]} if r.get("error") else {})}

    def _watch_movil(self):
        time.sleep(25)
        while True:
            try:
                if movil.load().get("key") and movil.base_url(self._cfg):
                    self._movil_round()
            except Exception as e:
                config.log(f"BrainOrder Móvil: {e!r}")
            time.sleep(120)

    def _movil_tell(self, data):
        if self._window:
            try:
                self._window.evaluate_js(f"window.onMovil && onMovil({json.dumps(data, ensure_ascii=False)})")
            except Exception:
                pass

    def _movil_round(self, confirm=False, wait=False):
        """Una vuelta completa: recoger → hacer → publicar. Nunca dos a la vez."""
        if not self._movil_lock.acquire(blocking=wait):
            return {}
        try:
            st = movil.load()
            if not st.get("key"):
                return {}
            cloud = movil.Cloud(movil.base_url(self._cfg), st["key"])
            applied = []
            try:
                try:
                    info = cloud.status()
                except movil.MovilError as e:
                    if e.code != 404:
                        raise
                    cloud.create()  # la nube borra los buzones sin uso: se vuelve a crear con la misma llave
                    info = cloud.status()
                if info.get("cambios"):
                    applied = self._movil_receive(cloud, confirm)
                elif st.get("waiting"):
                    movil.update(waiting={})
                self._movil_publish(cloud, info)
                movil.update(last=int(time.time()), error=None)
            except movil.MovilError as e:
                movil.update(error=str(e))
                self._movil_tell({"applied": applied, "rev": self._rev})
                return {"applied": applied, "error": str(e)}
            self._movil_tell({"applied": applied, "rev": self._rev})
            self._movil_dups_look()
            return {"applied": applied}
        finally:
            self._movil_lock.release()

    def _movil_receive(self, cloud, confirm=False):
        """Hace los cambios del celular. -> [{text, ok, why}] de los que se intentaron"""
        ops, bad = cloud.changes()
        results = movil.load().get("results") or {}
        again = [o["id"] for o in ops if o["id"] in results]  # ya se hicieron y la nube no alcanzó a saberlo
        if again or bad:
            cloud.done(again + bad)
        ops = [o for o in ops if o["id"] not in results]
        if not ops:
            movil.update(waiting={})
            return []
        why = None
        open_dj = self._movil_busy_dj()
        if open_dj:
            why = {"kind": "dj", "names": open_dj}
        elif sum(o["k"] in ("rm", "dup") for o in ops) > movil.BIG and not confirm:
            why = {"kind": "confirm", "removes": sum(o["k"] in ("rm", "dup") for o in ops)}
        elif not self._analysis():
            why = {"kind": "analysis"}
        if why:
            movil.update(waiting={**why, "count": len(ops)})
            return []
        taken = cloud.take([o["id"] for o in ops])
        ops = [o for o in ops if o["id"] in taken]  # los que deshiciste en el celular en este instante ya no están
        later, out = [], []
        names = {p["id"]: p["name"] for p in self._analysis() or []}

        def finish(group, state, note=""):
            """Cada cambio queda anotado apenas se hace: si BrainOrder se cierra a mitad, no se repite."""
            if state == "later":
                later.extend(group)
                return
            now = int(time.time())
            lines = [{"t": now, "ok": state == "ok", "text": movil_text(o, names), "why": note} for o in group]
            out.extend(lines)
            with movil._LOCK:
                d = movil.load()
                res = d.get("results") or {}
                res.update({o["id"]: [1 if state == "ok" else 0, note, now] for o in group})
                keep = sorted(res.items(), key=lambda x: -x[1][2])[:800]
                movil.update(results=dict(keep), log=(lines + (d.get("log") or []))[:200])
        pids = []
        for kind, key, group in movil.batches(ops):
            try:
                pids += getattr(self, f"_movil_{kind}")(key, group, finish) or []
            except Exception as e:
                config.log(f"cambio del celular: {traceback.format_exc()}")
                finish([o for o in group if o["id"] not in (movil.load().get("results") or {})], "no", str(e)[:200])
        for pid in dict.fromkeys(p for p in pids if p and p != "liked"):  # y a tus programas de DJ, como al mover aquí
            g = self.organize(True, pid, None)
            if not g.get("ok"):
                config.log(f"celular → programas de DJ: {g.get('error')}")
        if later:
            cloud.release([o["id"] for o in later])
        movil.update(waiting={"kind": "later", "count": len(later)} if later else {})
        return out

    @staticmethod
    def _movil_later(r):
        """¿Ese error se arregla solo más tarde (Spotify en pausa, otra tarea en curso, un programa abierto)?"""
        return bool(r.get("spotify_paused") or r.get("dup") or r.get("cancelled") or "está abierto" in (r.get("error") or "")
                    or "Hay otra tarea" in (r.get("error") or ""))

    def _movil_cls(self, _key, group, finish):
        where = {movil.song_id(x["path"]): x["path"] for x in self._noplaylist_scan()["rows"]}
        by = {p["id"]: p for p in self._analysis() or []}
        foreign, items, todo = self._movil_foreign(), [], []
        for o in group:
            src, pl = where.get(o["t"]), by.get(o["to"])
            if not src:
                finish([o], "no", "Ya no estaba sin playlist.")
            elif not pl or o["to"] == "liked" or o["to"] in foreign or not self._movil_edit(pl, foreign):
                finish([o], "no", "Esa playlist ya no está o no se le pueden agregar canciones.")
            else:
                items.append({"src": src, "pid": o["to"]})
                todo.append((o, src))
        if not items:
            return []
        r = self.assign_downloads(items)
        if not r.get("ok"):
            finish([o for o, _ in todo], "later" if self._movil_later(r) else "no", r.get("error") or "")
            return []
        why = {x.get("file"): x.get("why") for x in r.get("skipped") or []}
        for o, src in todo:
            if os.path.exists(src):
                finish([o], "no", why.get(os.path.basename(src)) or "El archivo no se pudo mover.")
            else:
                finish([o], "ok")
        return [o["to"] for o, _ in todo]

    def _movil_edit_rows(self, src, dst, group, finish):
        by = {p["id"]: p for p in self._analysis() or []}
        A, B = by.get(src), by.get(dst) if dst else None
        if not A or (dst and not B):
            finish(group, "no", "Esa playlist ya no está en BrainOrder.")
            return []
        todo, seen = [], []
        for o in group:
            row = movil.find_row(A, o["t"], o.get("n", 0))
            if row is not None:
                todo.append((o, row["pos"]))
            elif not dst or movil.find_row(B, o["t"]) is not None:
                finish([o], "ok", "" if o.get("sp") else "Ya estaba hecho.")
                seen.append(o)
            else:
                finish([o], "no", f"Ya no estaba en «{A['name']}».")
        if not todo:
            return [src, dst] if seen else []
        r = self.playlist_tracks_move(src, [p for _, p in todo], dst, None, any(o.get("sp") for o, _ in todo))
        ops = [o for o, _ in todo]
        if not r.get("ok"):
            finish(ops, "later" if self._movil_later(r) else "no", r.get("error") or "")
            return []
        x = r.get("result") or {}
        note = ("Spotify no dejó quitar un archivo local: quítalo a mano allá." if x.get("no_uri") else
                "No tienes el archivo: no entró a la playlist de carpeta." if x.get("no_file") else
                "Su archivo no se pudo sacar de la carpeta." if x.get("still") else "")
        finish(ops, "ok", note)
        return [src, dst]

    def _movil_mv(self, key, group, finish):
        return self._movil_edit_rows(key[0], key[1], group, finish)

    def _movil_rm(self, key, group, finish):
        return self._movil_edit_rows(key[0], None, group, finish)

    def _movil_grp(self, _key, group, finish):
        """Cambiar una playlist de grupo (y de carpeta, si tus grupos son carpetas)."""
        have, by, moved = {p["id"] for p in self._analysis() or []}, {}, False
        for o in group:
            if o["from"] not in have:
                finish([o], "no", "Esa playlist ya no está en BrainOrder.")
            else:
                by[o["from"]] = o  # si la cambiaste varias veces, vale la última
        for o in group:
            if o["from"] in by:
                if by[o["from"]] is o:
                    moved = bool(self.set_pl_group([o["from"]], o.get("to") or "").get("moved")) or moved
                finish([o], "ok")
        if moved:
            r = self.groups_apply(False)
            held = (((r.get("result") or {}).get("disk")) or {}).get("held")
            if held or not r.get("ok"):
                self._movil_tell({"note": f"Hay {held} archivos por mudar a la carpeta de su grupo: Playlists → Grupos → Acomodar ya."
                                  if held else f"Los grupos cambiaron; las carpetas quedan pendientes: {r.get('error')}"})
        if self._window:
            try:
                self._window.evaluate_js(f"window.onGroups && onGroups({json.dumps(self._cfg.get('pl_groups') or {})})")
            except Exception:
                pass
        return []

    def _movil_dup(self, _key, group, finish):
        """Repetidas: se queda la que escogiste y las otras van a _duplicados (con Deshacer en Historial)."""
        scan = movil.dups_load().get("scan") or {}
        by, choices, todo = {g["id"]: g for g in scan.get("groups") or []}, {}, []
        for o in group:
            g = by.get(o["t"])
            keep = next((f["path"] for f in (g or {}).get("files") or [] if movil.song_id(f["path"]) == o["to"]), None)
            if not keep or not movil.dup_alive(g):
                finish([o], "no", "Esos archivos cambiaron: se revisan de nuevo.")
                self._movil_dups_old = True
            else:
                choices[g["id"]] = {"keep": keep, "remove": [f["path"] for f in g["files"] if f["path"] != keep]}
                todo.append((o, g))
        if not todo:
            return []
        r = self._dup_apply(choices, {**scan, "groups": list(scan["groups"])})
        if not r.get("ok"):
            finish([o for o, _ in todo], "later" if self._movil_later(r) else "no", r.get("error") or "")
            return []
        for o, g in todo:
            left = [p for p in choices[g["id"]]["remove"] if os.path.exists(p)]
            finish([o], "no" if left else "ok", "Alguna copia no se pudo apartar." if left else "")
        return []

    def _movil_dups_look(self):
        """Una vez al día (o si algo cambió), busca repetidas para que las decidas desde el celular. Aparte y sin frenar nada."""
        old = time.time() - (movil.dups_load().get("t") or 0)
        if old < 600 or (old < 86400 and not self._movil_dups_old) or self._movil_dups_busy or self._running or not self._analysis():
            return

        def work():
            try:
                import duplicados
                try:
                    rb = unificar.rb_index(None) or {}
                except Exception as e:
                    config.log(f"repetidas para el celular, sin Rekordbox: {e!r}")
                    rb = {}
                movil.dups_save(duplicados.scan(self._cfg, self._analysis(), rb, None), int(time.time()))
                self._movil_dups_old = False
            except Exception as e:
                config.log(f"repetidas para el celular: {e!r}")
            finally:
                self._movil_dups_busy = False
        self._movil_dups_busy = True
        threading.Thread(target=work, daemon=True).start()

    def _movil_ord(self, pid, group, finish):
        """Orden nuevo de una playlist, en el sitio que manda: la playlist de Rekordbox (de ahí pasa sola a la lista del
        disco y a Spotify) o, si manda la plataforma, Spotify."""
        pl = next((p for p in self._analysis() or [] if p["id"] == pid), None)
        if not pl:
            finish(group, "no", "Esa playlist ya no está en BrainOrder.")
            return []
        good, moves = [], []
        for o in group:
            a, b = movil.find_row(pl, o["t"], o.get("n", 0)), movil.find_row(pl, o["after"]) if o.get("after") else None
            if a is None or (o.get("after") and b is None):
                finish([o], "no", f"«{pl['name']}» cambió y esa canción ya no estaba ahí.")
            else:
                good.append(o)
                moves.append((a, b))
        if not good:
            return []
        import rb_cambios
        rid = next((r for r, b in rb_cambios.load_baseline().items() if b.get("pid") == pid), None) \
            if self._rb_master() and destinos.DESTINATIONS["rekordbox"].enabled(self._cfg) else None
        if rid:
            state = rb_cambios.read_state(self._cfg) or {}
            paths = (state.get(rid) or {}).get("paths") or []
            real = {rekordbox_sync._k(p): p for p in paths}
            at = lambda r: real.get(rekordbox_sync._k(r.get("source"))) if r and r.get("source") else None
            mv = [(at(a), at(b) if b else None) for a, b in moves]
            if any(x is None or (b and y is None) for (x, y), (_, b) in zip(mv, moves)):
                finish(good, "no", "Esa canción todavía no está en la playlist de Rekordbox: organiza primero.")
                return []
            order = movil.reorder(paths, mv)
            if order != paths:
                if not self._files.acquire(timeout=600):
                    finish(good, "later")
                    return []
                try:
                    rekordbox_sync.edit_by_ref(self._cfg, [{"ref": rid, "order": order}])
                except rekordbox_sync.RekordboxError as e:
                    finish(good, "later" if "está abierto" in str(e) else "no", str(e))
                    return []
                finally:
                    self._files.release()
                self._rb_reorders()
            finish(good, "ok")
            return []
        if (pl.get("source") or "spotify") != "spotify" or self._is_foreign(pid) or pid == "liked":
            finish(good, "no", "El orden de esta playlist lo manda su plataforma y no se puede cambiar desde aquí.")
            return []
        now = [r.get("id") for r in pl.get("tracks") or []]
        cur = next((x for x in self._load_sp()["playlists"] if x["id"] == pid), None) or {}
        if cur.get("shared") or any(not self._SP_ID.fullmatch(str(i or "")) for i in now) or len(set(now)) != len(now):
            finish(good, "no", "Esa playlist tiene archivos locales o canciones repetidas en Spotify: ordénala allá.")
            return []
        r = self._task(lambda: {"r": self._spotify_do({"kind": "reorder", "pid": pid, "name": pl["name"],
                                                       "ids": movil.reorder(now, [(a["id"], b["id"] if b else None) for a, b in moves])})},
                       f"movil_ord:{pid}", "Ordenar en Spotify")
        if not r.get("ok"):
            finish(good, "later" if self._movil_later(r) else "no", r.get("error") or "")
            return []
        self._build_analysis(light=True)
        finish(good, "ok", "Queda en los pendientes de Spotify." if (r["r"] or {}).get("state") == "queued" else "")
        return []

    def _movil_edit(self, pl, foreign):
        from fuentes import carpetas as FC
        src = pl.get("source") or fuentes.source_of(pl["id"])
        if pl["id"] == "liked" or src == "spotify":
            return pl["id"] not in foreign
        entry = next((e for e in FC.entries(self._cfg) if FC.entry_pid(e) == pl["id"]), None) if src == "carpetas" else None
        return self._pl_can_remove(pl["id"], src, entry)

    def _movil_can_order(self, foreign):
        """Las que se pueden ordenar desde el celular: las que están en Rekordbox (si manda Rekordbox) o las tuyas de Spotify."""
        import rb_cambios
        rb = {b.get("pid") for b in rb_cambios.load_baseline().values()} \
            if self._rb_master() and destinos.DESTINATIONS["rekordbox"].enabled(self._cfg) else set()
        return lambda a: a["id"] in rb or ((a.get("source") or "spotify") == "spotify" and a["id"] not in foreign)

    def _movil_facts(self, path):
        a, d = armonia.info(path) or {}, detalles.info(path) or {}
        return {"bpm": a.get("bpm") or d.get("bpm"), "key": a.get("key"), "energy": a.get("energy"), "genre": d.get("genre")}

    def _movil_covers_items(self, analysis, loose):
        """Qué carátulas lleva el celular: el collage de cada playlist y la imagen de cada canción sin playlist."""
        import caratulas
        out = []
        for a in analysis or []:
            if a.get("pending") or a.get("ignored"):
                continue
            sig = caratulas.signature(a.get("tracks"))
            f = caratulas.current(a["id"], sig)
            if f:
                out.append((a["id"], sig, "c", f))
        for s in (loose or [])[:150]:
            try:
                st = os.stat(s["path"])
            except OSError:
                continue
            out.append((movil.song_id(s["path"]), f"{st.st_size}:{int(st.st_mtime)}", "f", s["path"]))
        return out

    def _movil_publish(self, cloud, info):
        """Sube el catálogo y las carátulas, solo si cambiaron. Después la nube olvida los cambios ya hechos."""
        analysis = self._analysis()
        if not analysis:
            return
        st, foreign = movil.load(), self._movil_foreign()
        loose = self._noplaylist_scan()["rows"]
        res = {k: v[:2] for k, v in (st.get("results") or {}).items() if v[2] > time.time() - 45 * 86400}
        cat = movil.catalog(analysis, dict(self._cfg.get("pl_groups") or {}), loose, lambda a: self._movil_edit(a, foreign),
                            self._movil_facts, res, self._movil_can_order(foreign),
                            lambda a: a["id"] != "liked" and (a.get("source") or "spotify") == "spotify" and a["id"] not in foreign,
                            [g for g in (movil.dups_load().get("scan") or {}).get("groups") or [] if movil.dup_alive(g)],
                            [x.get("id") for x in vigia_spotify.load().get("news") or [] if isinstance(x, dict)],
                            self._cfg.get("client_id") or "")
        armonia.save()
        detalles.save()
        raw = movil.pack(cat)
        have = (info.get("paquetes") or {}).get("catalogo") or [None]
        if hashlib.sha256(raw).hexdigest()[:16] != have[0]:
            cloud.put("catalogo", raw)
        movil.update(songs=len(cat["songs"]), pls=len(cat["pls"]), queue=len(cat["queue"]))
        ids = [o["id"] for o in cloud.changes()[0] if o["id"] in (st.get("results") or {})] if info.get("cambios") else []
        if ids:
            cloud.done(ids)
        items = self._movil_covers_items(analysis, loose)
        self._movil_cov = {k: (sig, kind, src) for k, sig, kind, src in items}
        # en 16 partes y con las que ya estén dibujadas: una que falle no frena a las demás, y un cambio sube poco
        packs = info.get("paquetes") or {}
        for name, part in movil.covers_parts([(k, s) for k, s, _, _ in items]).items():
            raw = movil.pack(part)
            if hashlib.sha256(raw).hexdigest()[:16] != (packs.get(name) or [None])[0] and (part or name in packs):
                cloud.put(name, raw)
        movil.covers_prune([(k, s) for k, s, _, _ in items])

    def movil_covers_done(self):
        """La ventana terminó de dibujar: se suben ya, sin esperar la próxima vuelta."""
        if movil.load().get("key"):
            threading.Thread(target=self._movil_round, daemon=True).start()
        return {"ok": True}

    def movil_covers_todo(self):
        """Carátulas que le faltan al celular, para que la ventana las dibuje en pequeño."""
        srv, out = self._media_server(), []
        for k, (sig, kind, src) in list(self._movil_cov.items()):
            if not movil.cover_file(k, sig).exists():
                out.append({"k": k, "sig": sig, "url": srv.collage_url(src) if kind == "c" else srv.cover_url(src)})
        return {"ok": True, "todo": out[:400]}

    def movil_cover_save(self, k, sig, data=""):
        """Guarda una carátula pequeña (JPEG en base64; vacío = esa canción no trae imagen)."""
        import base64
        import caratulas
        if (self._movil_cov.get(k) or [None])[0] != sig:
            return {"ok": False, "error": "Esa carátula ya cambió."}
        try:
            raw = base64.b64decode(data or "", validate=True)
        except ValueError:
            raw = b"x"
        if raw and (caratulas.kind(raw) != "image/jpeg" or len(raw) > 60_000):
            return {"ok": False, "error": "Imagen no válida."}
        f = movil.cover_file(k, sig)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(raw)
        return {"ok": True}

    # ---------- cambios hechos a mano en Rekordbox -> ¿también en Spotify? ----------
    def _rb_changes(self):
        """(cambios, estado actual). La primera vez solo toma la foto (no hay nada que preguntar)."""
        import rb_cambios
        if not rekordbox_sync.RB_DIR.joinpath("master.db").exists():
            return [], None
        if not destinos.DESTINATIONS["rekordbox"].enabled(self._cfg):
            return [], None
        state = rb_cambios.read_state(self._cfg)
        analysis = self._analysis() or []
        try:
            self._rb_tree_refresh(state)  # subcarpetas de Rekordbox -> carpetas en el disco
        except Exception as e:
            config.log(f"árbol de Rekordbox: {e!r}")
        if not rb_cambios.BASELINE.exists():
            by_name = {p["name"]: p["id"] for p in analysis}
            rb_cambios.save_baseline({rid: {"pid": by_name.get(v["name"]), "name": v["name"], "paths": v["paths"]}
                                      for rid, v in (state or {}).items()})
            return [], state
        try:
            self._rb_link_known(state, analysis)
        except Exception as e:
            config.log(f"foto de Rekordbox (playlists conocidas): {e!r}")
        if rb_cambios.FOUND.get("renamed") and rb_cambios.FOUND.get("name"):
            import carpeta_dj
            found = rb_cambios.FOUND["name"]
            rb_cambios.FOUND["renamed"] = False
            confirmed = self._cfg.get("dj_folder_confirmed")
            if confirmed != carpeta_dj.current(self._cfg) or found in set(carpeta_dj.names(self._cfg)) | set(carpeta_dj.LEGACY):
                # le cambiaste el nombre en BrainOrder y Rekordbox todavía tiene el viejo: se renombra allá
                pend = dict(self._cfg.get("dj_folder_pending") or {})
                pend["rekordbox"] = found
                self._cfg["dj_folder_pending"] = pend
                with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                    self._cfg["dj_folder_old"] = list(dict.fromkeys(list(self._cfg.get("dj_folder_old") or []) + [found]))
                config.save(self._cfg)
                return rb_cambios.diff(rb_cambios.load_baseline(), state, analysis), state
            # le cambiaste el nombre a la carpeta en Rekordbox: BrainOrder usa ese nombre y lo pasa a tus otros programas
            old = carpeta_dj.for_program(self._cfg, "rekordbox")
            pend = dict(self._cfg.get("dj_folder_pending") or {})
            pend.pop("rekordbox", None)
            self._cfg["dj_folder_pending"] = pend
            self._cfg["rekordbox_folder"] = rb_cambios.FOUND["name"]
            config.save(self._cfg)
            carpeta_dj.changed(self._cfg, old)
            pend = dict(self._cfg.get("dj_folder_pending") or {})
            pend.pop("rekordbox", None)  # en Rekordbox ya está hecho
            self._cfg["dj_folder_pending"] = pend
            config.save(self._cfg)
            rb_cambios.FOUND["renamed"] = False
        import carpeta_dj
        if rb_cambios.FOUND.get("name") and rb_cambios.FOUND["name"] == carpeta_dj.current(self._cfg) \
                and self._cfg.get("dj_folder_confirmed") != rb_cambios.FOUND["name"]:
            self._cfg["dj_folder_confirmed"] = rb_cambios.FOUND["name"]  # Rekordbox y BrainOrder están de acuerdo
            config.save(self._cfg)
        return rb_cambios.diff(rb_cambios.load_baseline(), state, analysis), state

    # ---------- recuperar playlists de Rekordbox desde un respaldo (2.33.1) ----------
    def rb_backups(self):
        """Respaldos de Rekordbox, más nuevo primero. Se recomienda el último en el que todavía existían
        las playlists sueltas repetidas que 2.33.0 juntó por error con las de tus subcarpetas."""
        items = rekordbox_sync.list_backups()[:12]
        rec = None
        try:
            now = rekordbox_sync.playlists_of(rekordbox_sync.RB_DIR / "master.db")
            nested_names = {v["name"] for v in now.values() if v["trail"].count("/") >= 2}
            for it in items:
                old = rekordbox_sync.playlists_of(it["path"])
                loose = {v["name"] for v in old.values() if v["trail"].count("/") == 1}
                diff = [k for k in now if k in old and old[k]["ids"] != now[k]["ids"] and now[k]["trail"].count("/") >= 2]
                if diff and (loose & nested_names):
                    rec = it["name"]
                    break
        except Exception as e:
            config.log(f"respaldos de Rekordbox: {e!r}")
        return {"ok": True, "items": [{"name": x["name"], "time": x["time"], "recommended": x["name"] == rec} for x in items]}

    def rb_restore_scan(self, name):
        """Playlists que cambiaron desde ese respaldo: antes → ahora."""
        bk = rekordbox_sync.RB_DIR / Path(name).name
        if not bk.is_file():
            return {"ok": False, "error": "No encontré ese respaldo."}
        try:
            old = rekordbox_sync.playlists_of(bk)
            now = rekordbox_sync.playlists_of(rekordbox_sync.RB_DIR / "master.db")
        except Exception as e:
            return {"ok": False, "error": str(e)}
        out = []
        for k, v in now.items():
            o = old.get(k)
            if o is None or o["ids"] == v["ids"]:
                continue
            a, b = set(o["ids"]), set(v["ids"])
            out.append({"id": k, "trail": v["trail"], "before": len(o["ids"]), "now": len(v["ids"]),
                        "added": len(b - a), "removed": len(a - b), "order_only": a == b})
        # las de tus subcarpetas que 2.33.0 «casó» por el nombre con otra playlist de BrainOrder (por ejemplo
        # MGNO/Pop latino con tu «Pop latino» de Spotify): aunque no hayan cambiado, se separan al recuperarlas
        for x in out:
            x["glued"] = bool(self._glued(x["id"], now[x["id"]]))
        listed = {x["id"] for x in out}
        for k, v in now.items():
            if k in listed or k not in old:
                continue
            g = self._glued(k, v)
            if g:
                out.append({"id": k, "trail": v["trail"], "before": len(old[k]["ids"]), "now": len(v["ids"]),
                            "added": 0, "removed": 0, "order_only": False, "glued": True, "empty": g == "empty"})
        out.sort(key=lambda x: x["trail"].casefold())
        gone = sorted(o["trail"] for k, o in old.items() if k not in now)
        return {"ok": True, "items": out, "gone": gone}

    def _glued(self, rid, v):
        """¿Esa playlist de una subcarpeta de Rekordbox quedó «casada» por el nombre con otra de BrainOrder que NO
        es ella? -> "empty" (la de BrainOrder es una carpeta vacía que se reemplaza), True (otra distinta, se
        separan) o None. No cuenta si la de BrainOrder salió de esa misma playlist de Rekordbox (origen
        rekordbox y la pasaste a BrainOrder desde ahí)."""
        import carpetas_nuevas as CN
        import rb_cambios
        from fuentes import carpetas as FC
        if v["trail"].count("/") < 2:
            return None
        rid = str(rid)
        if any(e.get("program") == "rekordbox" and str(e.get("ref")) == rid for e in FC.entries(self._cfg)):
            return None  # ya es suya
        an = {p["name"]: p for p in self._analysis() or []}
        p = an.get(v["name"])
        pid = (rb_cambios.load_baseline().get(rid) or {}).get("pid")
        if pid and pid != (p or {}).get("id"):
            p = next((x for x in self._analysis() or [] if x["id"] == pid), p)
        if not p:
            return None
        origin = (self._cfg.get("playlist_origin") or {}).get(p["id"]) or p.get("origin")
        if origin == "rekordbox" and CN.dj_key("rekordbox", rid) in CN.load()["dj_done"]:
            return None  # es la misma: la pasaste de Rekordbox a BrainOrder/Spotify
        e = next((x for x in FC.entries(self._cfg) if FC.entry_pid(x) == p["id"]), None)
        if e and e.get("path") and not FC.audio_files(e["path"]):
            return "empty"
        return True

    def rb_restore_run(self, name, ids):
        """Deja esas playlists como estaban en el respaldo (canciones y orden). Rekordbox cerrado."""
        import carpetas_nuevas as CN
        import rb_cambios

        def run():
            bk = rekordbox_sync.RB_DIR / Path(name).name
            self._set_stage(0, 70)
            self._progress("Recuperando tus playlists en Rekordbox…")
            res = rekordbox_sync.restore_playlists(bk, [str(i) for i in ids])
            # la foto: como están ahora, y sin el id de BrainOrder que se les había pegado por el nombre
            rb_cambios.drop_ids([str(i) for i in ids])
            state = rb_cambios.read_state(self._cfg) or {}
            rb_cambios.accept(state, [str(i) for i in ids if str(i) in state])
            # las de tus subcarpetas son playlists de BrainOrder leídas de Rekordbox (con su música y su carpeta)
            from fuentes import carpetas as FC
            entries = list(self._cfg.get("folder_playlists") or [])
            known = {(e.get("program"), str(e.get("ref"))) for e in entries}
            linked, replaced = [], []
            an = {p["name"]: p for p in self._analysis() or []}
            for i in map(str, ids):
                v = state.get(i)
                if not v or not v.get("folder") or ("rekordbox", i) in known:
                    continue
                g = self._glued(i, {**v, "trail": "/".join(["x"] + list(v["folder"]) + [v["name"]])})
                new_e = {"program": "rekordbox", "ref": i, "name": v["name"]}
                if g == "empty":
                    # la de BrainOrder era una carpeta vacía con el mismo nombre: la reemplaza la de Rekordbox
                    # (con su música); grupos, orden y demás pasan a la nueva
                    old_pid = an[v["name"]]["id"]
                    old_dir = next((e.get("path") for e in entries if FC.entry_pid(e) == old_pid), None)
                    entries = [e for e in entries if FC.entry_pid(e) != old_pid]
                    if old_dir and os.path.isdir(old_dir):
                        self._remove_if_empty(Path(old_dir))
                    entries.append(new_e)
                    self._cfg["folder_playlists"] = entries
                    self._migrate_pid(old_pid, FC.entry_pid(new_e))
                    entries = list(self._cfg.get("folder_playlists") or [])
                    replaced.append(v["name"])
                else:
                    entries.append(new_e)
                CN.dj_mark("rekordbox", i, done=True)
                linked.append(i)
            self._cfg["folder_playlists"] = entries
            config.save(self._cfg)
            self._set_stage(70, 100)
            self._progress("Poniendo cada canción en su carpeta…")
            from fuentes import carpetas as FC
            with self._state:
                pids = {FC.dj_pid("rekordbox", i) for i in map(str, ids)}
                metas = [m for m in FC.list_playlists(self._cfg) if m["id"] in pids]
                fresh = [{**m, "analyzed_snapshot": m["snapshot"], "tracks": FC.tracks(self._cfg, m)} for m in metas]
                if fresh:
                    keep = {m["id"] for m in fresh}
                    self._update_sp(lambda d: d.update(playlists=[x for x in d["playlists"] if x["id"] not in keep] + fresh))
                self._rb_tree_refresh(state)
                analysis = self._build_analysis(light=True)
                mirror = self._mirror_apply(analysis) if self._mirror_on() else None
                if mirror:
                    analysis = self._build_analysis(light=True)
                reportes.write_reports(analysis, self._cfg)
            return {"result": {**res, "linked": len(linked), "replaced": replaced, "mirror": mirror}, "analysis": analysis}
        return self._task(run, "rb_restore", "Recuperar playlists de Rekordbox", files=True)

    # ---------- playlists que se tragaron una carpeta de Rekordbox (2.33.0) ----------
    def _rb_stale_roots(self):
        """Rekordbox todavía apunta a la carpeta de playlists con su nombre viejo (no se detectó el cambio de
        nombre): se agenda corregirlo. Mira las rutas de Rekordbox que no existen y que sí existen dentro de la
        carpeta de playlists actual con el mismo resto de la ruta."""
        dest = Path(self._cfg.get("dest_root") or "")
        if not dest.is_dir():
            return []
        rb = unificar.rb_paths() or set()
        count = {}
        for p in list(rb)[:200000]:
            p = plataforma.native(p) if hasattr(plataforma, "native") else p
            pp = Path(p)
            try:
                rel_parts = pp.relative_to(dest.parent).parts
            except ValueError:
                continue
            if len(rel_parts) < 2 or rel_parts[0] == dest.name:
                continue
            old = dest.parent / rel_parts[0]
            if old.exists():
                continue
            if (dest / Path(*rel_parts[1:])).exists():
                count[str(old)] = count.get(str(old), 0) + 1
        have = {tuple(x) for x in self._cfg.get("root_repoint") or []}
        added = []
        for old, n in count.items():
            if n >= 20 and (old, str(dest)) not in have:
                with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                    self._cfg["root_repoint"] = list(self._cfg.get("root_repoint") or []) + [[old, str(dest)]]
                added.append(old)
        if added:
            config.save(self._cfg)
            config.log(f"Rekordbox apunta a la carpeta vieja {added}: se corrige")
        return added

    def absorbed_scan(self):
        """Playlists de BrainOrder que se tragaron una carpeta entera de Rekordbox (por ejemplo «Crossover» con
        MGNO / ADC adentro): la playlist global tiene casi todo lo de las playlists de la carpeta."""
        import carpeta_dj
        import rb_arbol
        import rb_cambios
        try:
            con = rekordbox_sync.connect_ro()
        except Exception as e:
            return {"ok": False, "error": str(e)}
        try:
            rows = rb_arbol.sql_rows(con)
            base = rb_cambios.load_baseline()
            root, _n, _r = rb_arbol.locate(rows, [carpeta_dj.for_program(self._cfg, "rekordbox")], list(base))
            if not root:
                return {"ok": True, "items": []}
            ours = rb_arbol.subtree(rows, root) | {str(root)}
            mine = rb_arbol.playlists(rows, root)
            by_name = {v["name"].casefold(): rid for rid, v in mine.items() if not v["folder"]}
            analysis = self._analysis() or []
            an_name = {p["name"].casefold(): p for p in analysis}

            def songs(rid):
                return {rekordbox_sync._k(r[0]) for r in con.execute(
                    "SELECT c.FolderPath FROM djmdSongPlaylist sp JOIN djmdContent c ON c.ID = sp.ContentID "
                    "WHERE sp.PlaylistID = ? AND COALESCE(sp.rb_local_deleted, 0) = 0", (rid,)) if r[0]}
            out = []
            for r in rows:
                fid, name = str(r[0]), r[1]
                if int(r[3] or 0) != 1 or fid in ours:
                    continue
                g = by_name.get(name.casefold())
                if not g:
                    continue
                pls = rb_arbol.playlists(rows, fid)
                if len(pls) < 2:
                    continue
                union = set().union(*[songs(x) for x in pls])
                gs = songs(g)
                common = len(union & gs)
                if not gs or common < 0.6 * len(gs):
                    continue
                pid = (base.get(g) or {}).get("pid") or (an_name.get(name.casefold()) or {}).get("id")
                out.append({"folder_id": fid, "name": name, "global_rid": g, "pid": pid, "playlists": len(pls),
                            "songs": len(union), "global_songs": len(gs), "common": common,
                            "subs": sorted({(v["folder"][0] if v["folder"] else "") for v in pls.values()} - {""})})
            # solo las de más arriba (si una carpeta de adentro también calza, la de afuera ya la incluye)
            ids = {x["folder_id"] for x in out}
            by_id = {str(r[0]): r for r in rows}

            def has_parent(fid):
                cur, n = str(by_id[fid][2]), 0
                while cur in by_id and n < 50:
                    if cur in ids:
                        return True
                    cur, n = str(by_id[cur][2]), n + 1
                return False
            return {"ok": True, "items": [x for x in out if not has_parent(x["folder_id"])]}
        finally:
            con.close()

    def absorbed_fix(self, folder_ids=None):
        """Desarma esas playlists globales: en Rekordbox la carpeta pasa (tal cual) dentro de la de BrainOrder y
        se quita la global; en BrainOrder la global sale (en Spotify se queda) y cada playlist de la carpeta queda
        con su música y su carpeta (como en Rekordbox). Nunca se borra música."""
        import carpetas_nuevas as CN
        import cola_spotify
        import rb_arbol
        import rb_cambios
        from fuentes import carpetas as FC

        def run():
            if rekordbox_sync.rekordbox_running():
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo para desarmar las playlists.")
            self._dj_precheck()
            self._set_stage(0, 15)
            self._progress("Revisando Rekordbox…")
            # antes que nada, Rekordbox tiene que apuntar a tus archivos (si cambiaste el nombre de la carpeta)
            self._rb_stale_roots()
            if self._cfg.get("root_repoint"):
                self._root_repoint(have_lock=True)
            items = (self.absorbed_scan() or {}).get("items") or []
            if folder_ids:
                items = [x for x in items if x["folder_id"] in set(map(str, folder_ids))]
            if not items:
                raise unificar.UnifyError("No encontré playlists que se hayan tragado una carpeta de Rekordbox.")
            analysis = self._analysis() or []
            by_id = {p["id"]: p for p in analysis}
            old_dirs = {x["pid"]: (by_id.get(x["pid"]) or {}).get("folder") for x in items}
            # 1) Rekordbox: la carpeta tal cual dentro de la de BrainOrder y fuera la global
            self._set_stage(15, 30)
            con = rekordbox_sync.connect_ro()
            try:
                rows = rb_arbol.sql_rows(con)
            finally:
                con.close()
            nested = {}
            for x in items:
                nested.update(rb_arbol.playlists(rows, x["folder_id"]))
            rbres = rekordbox_sync.lift_folders(self._cfg, [x["folder_id"] for x in items], [x["global_rid"] for x in items])
            rb_cambios.drop_ids([x["global_rid"] for x in items])
            # 2) BrainOrder: fuera la global (Spotify no se toca) y cada playlist de la carpeta con su música
            self._set_stage(30, 45)
            gone = {x["pid"] for x in items if x["pid"]}
            fc_gone = [e for e in FC.entries(self._cfg) if FC.entry_pid(e) in gone]
            if fc_gone:  # era una playlist de carpeta / importada (todavía sin Spotify): se quita la entrada
                keyf = (lambda e: (e.get("path"), e.get("program"), str(e.get("ref"))))
                drop = {keyf(e) for e in fc_gone}
                with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                    self._cfg["folder_playlists"] = [e for e in self._cfg.get("folder_playlists") or [] if keyf(e) not in drop]
                for e in fc_gone:
                    FC.forget(FC.entry_pid(e), FC.members(FC.entry_pid(e)))
                    if e.get("path"):
                        CN.mark(e["path"], known=True, dismissed=True)
            with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                self._cfg["deleted_playlists"] = sorted(set(self._cfg.get("deleted_playlists") or []) |
                                                        (gone - {FC.entry_pid(e) for e in fc_gone}))
            dropped = 0
            for j in cola_spotify.load():  # lo que faltaba pasarle a Spotify de la global ya no hace falta
                if j.get("pid") in gone or j.get("local_pid") in gone or \
                        (j.get("kind") == "import" and j.get("name") in {x["name"] for x in items}):
                    cola_spotify.remove(j["id"])
                    dropped += 1
            entries = list(self._cfg.get("folder_playlists") or [])
            known = {(e.get("program"), str(e.get("ref"))) for e in entries}
            imported = {k for k in self._imported_dj_keys()} if hasattr(self, "_imported_dj_keys") else set()
            added = []
            done = CN.load()["dj_done"]
            same = {p["name"] for p in analysis if (self._cfg.get("playlist_origin") or {}).get(p["id"]) == "rekordbox"}
            for rid, v in nested.items():
                if ("rekordbox", rid) in known or CN.dj_key("rekordbox", rid) in imported or \
                        (CN.dj_key("rekordbox", rid) in done and v["name"] in same):
                    continue  # ya está en BrainOrder (la pasaste de Rekordbox a BrainOrder o Spotify): esa es
                entries.append({"program": "rekordbox", "ref": rid, "name": v["name"]})
                CN.dj_mark("rekordbox", rid, done=True)
                added.append(v["name"])  # (dos con el mismo nombre en subcarpetas distintas: las dos)
            self._cfg["folder_playlists"] = entries
            po = self._cfg.setdefault("playlist_origin", {})
            for e in entries:
                if e.get("program") == "rekordbox":
                    po.setdefault(FC.entry_pid(e), "rekordbox")
            config.save(self._cfg)
            self._rb_tree_refresh()
            # 3) archivos: lo que estaba en la carpeta de la global va a la carpeta de su playlist
            self._set_stage(45, 85)
            self._progress("Leyendo tus playlists…")
            with self._state:
                # las playlists nuevas de la carpeta entran a BrainOrder con sus canciones (leídas de Rekordbox)
                new_pids = {FC.dj_pid("rekordbox", rid) for rid, v in nested.items() if v["name"] in set(added)}
                metas = [m for m in FC.list_playlists(self._cfg) if m["id"] in new_pids]
                fresh = [{**m, "analyzed_snapshot": m["snapshot"], "tracks": FC.tracks(self._cfg, m)} for m in metas]

                def put(data, fresh=fresh, gone=gone):
                    ids = {m["id"] for m in fresh}
                    data["playlists"] = [x for x in data["playlists"] if x["id"] not in ids and x["id"] not in
                                         {FC.entry_pid(e) for e in fc_gone}] + fresh
                if fresh or fc_gone:
                    self._update_sp(put)
                analysis = self._build_analysis(light=True)
            homes = {}
            for p in analysis:
                for r in p["tracks"]:
                    if r.get("source") and r.get("dest_dir"):
                        homes.setdefault(estructura._norm(r["source"]), r["dest_dir"])
            nopl = Path(self._cfg["dest_root"]) / self.NOPL_NAME
            ops, loose = [], 0
            for pid, d in old_dirs.items():
                if not d or not os.path.isdir(d):
                    continue
                for f in estructura.direct_files(d):
                    if f.suffix.lower() not in config.AUDIO_EXT:
                        continue
                    h = homes.get(estructura._norm(f))
                    if h and estructura._norm(h) == estructura._norm(d):
                        continue
                    if not h:
                        loose += 1
                    ops.append((str(f), h or str(nopl)))
            moved = {}
            if ops:
                res = organizador.relocate(ops, self._cfg, self._progress)
                moved = res.get("changes") or {}
                if moved:
                    self._dj_fix(moved)
                    op_id = historial.record("relocate", "Desarmar " + ", ".join(x["name"] for x in items),
                                             list(moved.items()))
                else:
                    op_id = None
            else:
                op_id = None
            with self._state:
                analysis = self._build_analysis(light=True)
                mirror = self._mirror_apply(analysis) if self._mirror_on() else None
                if mirror:
                    analysis = self._build_analysis(light=True)
                reportes.write_reports(analysis, self._cfg)
            self._set_stage(85, 100)
            for d in old_dirs.values():
                if d and os.path.isdir(d):
                    self._remove_if_empty(Path(d))
            return {"result": {"names": [x["name"] for x in items], "rekordbox": rbres, "added": added,
                               "moved": len(moved), "loose": loose, "queue_dropped": dropped, "op_id": op_id,
                               "mirror": mirror}, "analysis": analysis}
        return self._task(run, "absorbed", "Desarmar playlists globales", files=True)

    # ---------- carpetas de accesos directos (2.32.0) ----------
    def shortcut_roots(self):
        """Carpetas de música que en realidad son de accesos directos (como «Playlists rekordbox»)."""
        import accesos
        roots = [r for r in self._cfg.get("library_roots") or [] if r and os.path.isdir(r)]
        music = [self._cfg.get("dest_root")] + roots
        out = []
        for r in roots:
            try:
                sc = accesos.looks_like_shortcuts(r, music)
            except Exception as e:
                config.log(f"revisar accesos directos en {r}: {e!r}")
                sc = None
            if sc:
                out.append({"path": r, "name": Path(r).name, "links": len(sc["links"]), "broken": len(sc["broken"]),
                            "audio": len(sc["audio"]), "other": len(sc["other"]), "unknown": len(sc["aliases_unknown"])})
        return {"ok": True, "items": out}

    def shortcuts_remove(self, path):
        """Quita una carpeta de accesos directos sin perder nada (ver accesos.py)."""
        def run():
            res = self._shortcuts_clean(path)
            config.save(self._cfg)
            with self._state:
                analysis = self._build_analysis(light=True) if self._analysis() else None
            return {"result": res, "analysis": analysis}
        return self._task(run, "shortcuts", "Quitar accesos directos", files=True)

    # ---------- juntar toda tu música en tu carpeta de playlists (2.50.0) ----------
    def _gather_roots(self):
        """Tus «otras carpetas de música» que se pueden juntar (no descargas ni tu carpeta de playlists)."""
        dest, inbox = self._cfg.get("dest_root"), self._cfg.get("inbox")
        return [r for r in self._cfg.get("library_roots") or [] if r and os.path.isdir(r)
                and not estructura.inside(r, dest) and not (inbox and estructura.inside(r, inbox))]

    def _gather_plan(self, roots, analysis):
        import juntar
        from fuentes import carpetas as FC
        dest = self._cfg["dest_root"]
        keep = [e["path"] for e in FC.entries(self._cfg) if e.get("path")
                and any(estructura.inside(e["path"], r) for r in roots)]
        return juntar.plan(analysis, roots, dest, Path(dest) / self.NOPL_NAME, keep, plataforma.same_recording,
                           lambda n: biblioteca.norm(Path(n).stem)), keep

    def gather_info(self):
        """Para «Juntar todo en tu carpeta de playlists»: qué pasaría con cada una de tus otras carpetas."""
        def run():
            import accesos
            roots = self._gather_roots()
            if not roots:
                return {"items": []}
            analysis = self._analysis() or []
            self._progress("Revisando tus otras carpetas de música…", 0.2)
            pl, keep = self._gather_plan(roots, analysis)
            music = [self._cfg.get("dest_root")] + list(self._cfg.get("library_roots") or [])
            items = []
            for r in roots:
                n = pl["by_root"].get(str(r)) or {}
                try:
                    sc = accesos.scan(r, music)
                    links, broken = len(sc["links"]), len(sc["broken"])
                except Exception as e:
                    config.log(f"juntar: accesos de {r}: {e!r}")
                    links = broken = 0
                ex = [os.path.relpath(o[0], r) for o in pl["ops"] if estructura.inside(o[0], r)][:5]
                items.append({"path": r, "name": Path(r).name, **n, "links": links, "broken": broken,
                              "total": sum(n.get(k, 0) for k in ("home", "nopl", "dup")), "examples": ex,
                              "kept_playlists": [Path(k).name for k in keep if estructura.inside(k, r)]})
            return {"items": items, "dest": Path(self._cfg["dest_root"]).name, "nopl": self.NOPL_NAME,
                    "analyzed": bool(analysis)}
        return self._task(run, "gather_info", "Revisar otras carpetas")

    def gather_run(self, paths):
        """Junta en tu carpeta de playlists la música de las carpetas elegidas: cada canción a la carpeta de su
        playlist (o a _Sin Playlist), la misma grabación repetida a _duplicados, Rekordbox y tus programas
        apuntando al archivo nuevo (sin perder cues) y, si la carpeta queda sin música, sus accesos directos a la
        Papelera y fuera de tus carpetas de música. Todo queda en Historial."""
        def run():
            roots = [r for r in self._gather_roots() if str(Path(r)) in {str(Path(p)) for p in paths or []}]
            if not roots:
                raise unificar.UnifyError("Elige al menos una carpeta.")
            with self._state:
                self._set_stage(0, 25)
                analysis = self._analysis()
                if not analysis:
                    analysis = self._build_analysis(light=True) or []
            pl, keep = self._gather_plan(roots, analysis)
            ops = pl["ops"]
            self._name_ask(pl["conflicts"])
            res = {"moved": 0, "home": 0, "nopl": 0, "dup": 0, "ask": len(pl["conflicts"]), "skipped": [], "folders": []}
            for n in pl["by_root"].values():
                for k in ("home", "nopl", "dup"):
                    res[k] += n.get(k, 0)
            if ops:
                rb = unificar.rb_paths(self._progress) or set()
                if any(o[0] in rb for o in ops) and rekordbox_sync.rekordbox_running():
                    raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo para juntar tu música "
                                                        "(hay que corregir las rutas de esas canciones allá).")
                self._dj_precheck()
                self._set_stage(25, 75)
                self._progress(f"Juntando {len(ops)} canción(es) en «{Path(self._cfg['dest_root']).name}»…", 0)
                for o in ops:
                    Path(o[1]).mkdir(parents=True, exist_ok=True)
                mv = organizador.relocate(ops, self._cfg, self._progress)
                ch = mv.get("changes") or {}
                dup_of = {ch[a]: b for a, b in pl["dup_of"].items() if a in ch}
                if ch:
                    self._dj_fix(ch)
                    res["op_id"] = historial.record("relocate", f"Juntar en «{Path(self._cfg['dest_root']).name}»: "
                                                    + ", ".join(Path(r).name for r in roots), list(ch.items()),
                                                    {"dup_of": dup_of} if dup_of else None)
                    pinned = set(self._cfg.get("pinned_paths") or [])
                    if pinned & set(ch):
                        self._cfg["pinned_paths"] = sorted((pinned - set(ch)) | {ch[p] for p in pinned & set(ch)})
                res["moved"], res["skipped"] = len(ch), mv.get("skipped") or []
            # accesos directos y la carpeta: lo de «Quitar accesos directos»
            self._set_stage(75, 90)
            for r in roots:
                try:
                    sc = self._shortcuts_clean(r)
                    res["folders"].append({"name": Path(r).name, "removed": bool(sc.get("root_removed")),
                                           "links": sc.get("links", 0), "broken": sc.get("broken", 0),
                                           "left": sc.get("audio_left", 0), "kept": sc.get("kept_playlists") or []})
                except Exception as e:
                    config.log(f"juntar: accesos de {r}: {e!r}")
                    res["folders"].append({"name": Path(r).name, "error": str(e)})
                if os.path.isdir(r):
                    self._remove_if_empty(Path(r))
            config.save(self._cfg)
            self._set_stage(90, 100)
            with self._state:
                analysis = self._build_analysis(light=True)
            config.log(f"Juntar en la carpeta de playlists: {res}")
            return {"result": res, "analysis": analysis}
        return self._task(run, "gather", "Juntar tu música", files=True)

    def _shortcuts_clean(self, path):
        """Lo de shortcuts_remove (con _files tomado): accesos directos -> archivo real en tus programas y a la
        Papelera; música real -> _Sin Playlist; carpeta fuera de tus carpetas de música si queda sin música."""
        import accesos
        from fuentes import carpetas as FC
        root = str(Path(path))
        if root not in [str(Path(r)) for r in self._cfg.get("library_roots") or []]:
            raise unificar.UnifyError("Esa carpeta no está en tus carpetas de música.")
        music = [self._cfg.get("dest_root")] + list(self._cfg.get("library_roots") or [])
        self._progress("Revisando los accesos directos…", 0.05)
        sc = accesos.scan(root, music)
        # playlists que importaste DESDE esa carpeta: su carpeta se deja (si no, desaparecerían)
        keep_dirs = [e["path"] for e in FC.entries(self._cfg) if e.get("path") and estructura.inside(e["path"], root)]
        kept = lambda p: any(estructura.inside(p, d) for d in keep_dirs)
        links = {k: v for k, v in sc["links"].items() if not kept(k)}
        audio = [a for a in sc["audio"] if not kept(a)]
        res = {"links": len(links), "broken": len(sc["broken"]), "kept_playlists": [Path(d).name for d in keep_dirs]}
        # 1) Rekordbox y tus otros programas: al archivo real
        rb = unificar.rb_paths(self._progress) or set()
        rb_links = [k for k in links if k in rb]
        if (rb_links or audio) and rekordbox_sync.rekordbox_running():
            raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo para que sus canciones dejen de "
                                                "apuntar a los accesos directos antes de quitarlos.")
        self._dj_precheck()
        if rb_links:
            self._progress("Corrigiendo Rekordbox…", 0.3)
            rekordbox_sync.backup()
            pc = {k: links[k] for k in rb_links if links[k] not in rb}
            dup = {k: links[k] for k in rb_links if links[k] in rb}
            res["rekordbox"] = unificar._rb_apply(pc, dup)
        if links:
            self._dj_fix(links)
        # 2) música real que estaba ahí -> _Sin Playlist (nunca se borra)
        if audio:
            self._progress("Mudando la música que no era acceso directo…", 0.5)
            nopl = Path(self._cfg["dest_root"]) / self.NOPL_NAME
            nopl.mkdir(parents=True, exist_ok=True)
            mv = organizador.relocate([(a, str(nopl)) for a in audio], self._cfg, self._progress)
            ch = mv.get("changes") or {}
            if ch:
                self._dj_fix(ch)
                res["op_id"] = historial.record("relocate", f"Música de «{Path(root).name}» a {self.NOPL_NAME}",
                                                list(ch.items()))
            res["audio_moved"] = len(ch)
            res["audio_left"] = len(audio) - len(ch)
        # 3) a la Papelera y fuera de tus carpetas de música
        self._progress("Mandando los accesos directos a la Papelera…", 0.8)
        left_audio = res.get("audio_left", 0)
        if not keep_dirs and not left_audio:
            res["trash"] = accesos.to_trash([root])
            with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                self._cfg["library_roots"] = [r for r in self._cfg.get("library_roots") or [] if str(Path(r)) != root]
            res["root_removed"] = True
        else:
            res["trash"] = accesos.to_trash([k for k in list(links) + sc["broken"] if not kept(k)])
        return res

    # ---------- carpeta de playlists renombrada / carpetas como en Rekordbox (2.31.0) ----------
    def _pl_folder_names(self, root):
        """Nombres de las carpetas (de primer nivel) de tus playlists dentro de root, según el último análisis."""
        an = self._an if self._an is not None else _read_json(CACHE_ANALYSIS, None)
        names = set()
        for p in an or []:
            f = p.get("folder")
            if f and estructura.inside(f, root) and estructura._norm(f) != estructura._norm(root):
                rel = os.path.relpath(f, root)
                names.add(rel.split(os.sep)[0])
        for e in self._cfg.get("folder_playlists") or []:
            f = e.get("path")
            if f and estructura.inside(f, root) and estructura._norm(f) != estructura._norm(root):
                names.add(os.path.relpath(f, root).split(os.sep)[0])
        return names

    def _root_check(self):
        """¿La carpeta de playlists ya no está porque le cambiaste el nombre? Se reconoce y se adopta sola."""
        old = self._cfg.get("dest_root")
        if not old:
            return None
        if not os.path.isdir(old):
            new = estructura.find_renamed(old, self._pl_folder_names(old))
            return self._root_migrate(old, str(new)) if new else None
        # ya pusiste el nombre nuevo en Ajustes, pero lo guardado sigue apuntando a la carpeta vieja
        # (por eso todo salía como «nuevo»): se busca esa carpeta vieja y se corrigen las rutas
        an = self._an if self._an is not None else _read_json(CACHE_ANALYSIS, None)
        count = {}
        for f in [p.get("folder") for p in an or []] + [e.get("path") for e in self._cfg.get("folder_playlists") or []]:
            if not f or estructura.inside(f, old):
                continue
            par = str(Path(f).parent)
            if not os.path.isdir(par) and Path(par).parent == Path(old).parent:
                count[par] = count.get(par, 0) + 1
        for par in sorted(count, key=count.get, reverse=True)[:3]:
            if count[par] >= 3 and estructura.same_folders(self._pl_folder_names(par), old):
                return self._root_migrate(par, old)
        return None

    def _root_migrate(self, old, new):
        """La carpeta de playlists pasó de old a new (le cambiaste el nombre): todas las rutas guardadas se
        corrigen (no aparece nada como «nuevo» ni «perdido») y las de tus programas de DJ quedan pendientes
        hasta que estén cerrados (_root_repoint)."""
        from fuentes import carpetas as FC
        old, new = str(Path(old)), str(Path(new))
        if estructura._norm(old) == estructura._norm(new):
            return None
        prefixes = {old: new}
        exact = {}
        for e in self._cfg.get("folder_playlists") or []:
            p = e.get("path")
            if p and estructura.inside(p, old):
                exact[FC.pid_for(p)] = FC.pid_for(estructura._swap(p, old, new, False))
        new_cfg = estructura.rewrite(self._cfg, prefixes, exact)
        new_cfg["dest_root"] = new
        new_cfg["root_repoint"] = [x for x in self._cfg.get("root_repoint") or []] + [[old, new]]
        self._cfg.clear()
        self._cfg.update(new_cfg)
        config.save(self._cfg)
        changed = estructura.rewrite_support(prefixes, exact)
        # lo que estaba en memoria se vuelve a leer de los archivos ya corregidos
        self._an = None
        biblioteca.load_durations(config.SUPPORT_DIR / "durations.json")
        import armonia
        armonia.load(config.SUPPORT_DIR / "armonia.json")
        import etiquetas
        etiquetas.load(config.SUPPORT_DIR / "etiquetas.json")
        import buscar_datos
        buscar_datos.load(config.SUPPORT_DIR / "busqueda_datos.json")
        with _SEARCH_LOCK:
            _SEARCH["data"] = None
        config.log(f"Carpeta de playlists renombrada: {old} -> {new} (rutas corregidas en {len(changed)} archivo(s) de datos)")
        res = {"old": old, "new": new, "old_name": Path(old).name, "new_name": Path(new).name}
        self._root_note = res
        return res

    def _root_repoint(self, have_lock=False):
        """Rutas de las canciones en Rekordbox y tus otros programas tras renombrar la carpeta de playlists.
        Solo con los programas cerrados (antes se respalda Rekordbox)."""
        todo = [x for x in self._cfg.get("root_repoint") or [] if x and len(x) == 2]
        if not todo:
            return None
        rb_on = destinos.DESTINATIONS["rekordbox"].enabled(self._cfg) or \
            destinos.DESTINATIONS["rekordbox"].available(self._cfg)
        if rb_on and rekordbox_sync.rekordbox_running():
            return {"waiting": "Rekordbox"}
        for k in destinos.enabled_keys(self._cfg):
            if k != "rekordbox" and destinos.DESTINATIONS[k].running():
                return {"waiting": destinos.DESTINATIONS[k].LABEL}
        if not have_lock and not self._files.acquire(blocking=False):
            return {"waiting": "otra tarea"}
        out = {"rekordbox": 0, "dj": {}, "warnings": []}
        try:
            for old, new in todo:
                changes = estructura.file_map(old, new)
                rb = (unificar.rb_paths() or set()) if rb_on else set()
                rbc = {k: v for k, v in changes.items() if k in rb}
                if rbc:
                    rekordbox_sync.backup()
                    st = unificar._rb_apply(rbc, {})
                    out["rekordbox"] += (st or {}).get("paths", 0) + (st or {}).get("repointed", 0)
                d, w = self._dj_fix(changes)
                out["dj"].update({k: v for k, v in d.items()})
                out["warnings"] += w
            self._cfg["root_repoint"] = []
            config.save(self._cfg)
            config.log(f"Rutas corregidas en tus programas tras renombrar la carpeta de playlists: {out}")
        finally:
            if not have_lock:
                self._files.release()
        return out

    def root_info(self):
        """Para la ventana: si se detectó que renombraste la carpeta de playlists y si falta corregir rutas."""
        note = getattr(self, "_root_note", None)
        self._root_note = None
        return {"ok": True, "renamed": note, "pending": bool(self._cfg.get("root_repoint")),
                "dest_root": self._cfg.get("dest_root")}

    def _rb_tree_refresh(self, state=None):
        """Ruta de subcarpetas de cada playlist en Rekordbox (cfg rb_tree). -> True si cambió."""
        import rb_cambios
        tree = {}
        if self._mirror_on() and destinos.DESTINATIONS["rekordbox"].enabled(self._cfg):
            if state is None:
                try:
                    state = rb_cambios.read_state(self._cfg)
                except Exception as e:
                    config.log(f"árbol de Rekordbox: {e!r}")
                    return False
            if state is None or (not state and rb_cambios.FOUND.get("name") is None):
                return False  # sin librería o sin encontrar la carpeta: no se decide nada
            from fuentes import carpetas as FC
            refs = {str(e["ref"]): FC.entry_pid(e) for e in FC.entries(self._cfg) if e.get("program") == "rekordbox"}
            tree = estructura.trails(state, rb_cambios.load_baseline(), self._analysis() or [], refs)
            if self._groups_on():
                # grupos como carpetas: lo que moviste de subcarpeta en Rekordbox cambia el grupo aquí
                present = estructura.present(state, rb_cambios.load_baseline(), refs)
                g, pend, ch = grupos.follow_rekordbox(self._cfg.get("pl_groups") or {}, tree, present,
                                                      self._cfg.get("grp_moves") or {}, self._groups_default())
                if g != (self._cfg.get("pl_groups") or {}) or pend != (self._cfg.get("grp_moves") or {}):
                    self._cfg["pl_groups"], self._cfg["grp_moves"] = g, pend
                    config.save(self._cfg)
                    if ch:
                        config.log(f"Grupos tomados de Rekordbox: {len(ch)} playlist(s)")
                        self._grp_changed = True
        if tree != (self._cfg.get("rb_tree") or {}):
            self._cfg["rb_tree"] = tree
            config.save(self._cfg)
            return True
        return False

    def _mirror_folders(self, loaded):
        """Carpeta hogar de cada playlist: la ruta de subcarpetas que tiene en Rekordbox."""
        tree = self._tree([p["id"] for p in loaded] + (self._group_pids() if self._groups_on() else []))
        if not tree:
            return loaded
        dest = Path(self._cfg["dest_root"])
        mine = [p for p in reglas.ordered_playlists(loaded, reglas.get(self._cfg)) if p.get("folder") or p["id"] in tree]
        folders = biblioteca.own_folders(mine, lambda p: estructura.parent_for(dest, tree[p["id"]]))
        return [{**p, "folder": folders[p["id"]]} if p["id"] in tree and not p.get("folder") else p for p in loaded]

    def _mirror_stale(self, analysis):
        from fuentes import carpetas as FC
        tree = self._tree()
        dest = Path(self._cfg["dest_root"])
        dir_pids = {FC.entry_pid(e) for e in FC.entries(self._cfg) if e.get("path")}
        for a in analysis or []:
            if a["id"] in dir_pids:
                continue  # su carpeta es la suya (se muda con _mirror_apply)
            t = tree.get(a["id"])
            want = estructura.parent_for(dest, t or [])
            f = a.get("folder")
            if f and estructura.inside(f, dest) and estructura._norm(Path(f).parent) != estructura._norm(want):
                return True
        return False

    def _mirror_plan(self, analysis, progress=None):
        from fuentes import carpetas as FC
        dest = Path(self._cfg["dest_root"])
        tree = self._tree()
        dir_entries = [e for e in FC.entries(self._cfg) if e.get("path")]
        dir_pids = {FC.entry_pid(e) for e in dir_entries}
        tick = _ticker(progress, "Revisando qué hay que mudar", len(analysis or []))
        moves, settled = estructura.plan(analysis, {**self._cfg, "rb_tree": tree}, dir_pids, biblioteca.resolve_folder,
                                         self._cfg.get("pinned_paths") or [], tick=tick,
                                         skip=[c["src"] for c in mismo_nombre.alive(self._cfg)])
        tick2 = _ticker(progress, "Revisando tus playlists de carpeta en el disco", len(dir_entries))
        others = {estructura._norm(a["folder"]) for a in analysis or [] if a.get("folder")} | \
            {estructura._norm(e["path"]) for e in dir_entries}
        for i, e in enumerate(dir_entries, 1):
            tick2(i, force=i == len(dir_entries))
            pid, src = FC.entry_pid(e), e["path"]
            trail = tree.get(pid)
            if not trail or not estructura.inside(src, dest) or not os.path.isdir(src):
                continue
            to = estructura.parent_for(dest, trail) / Path(src).name
            if estructura._norm(to) == estructura._norm(src) or estructura.inside(to, src):
                continue
            files = []
            for d, ds, fs in os.walk(src):
                ds[:] = [x for x in ds if not x.startswith(".") and estructura._norm(Path(d) / x) not in others]
                files += [str(Path(d) / f) for f in fs if not f.startswith(".") and f not in estructura.JUNK]
            if files:
                moves.append({"pid": pid, "name": e.get("name") or Path(src).name, "from": src, "to": str(to),
                              "files": sorted(files), "entry": e})
        return moves, settled

    def rb_mirror_info(self):
        """Cuántas playlists hay que mudar para que tu carpeta quede como Rekordbox."""
        try:
            self._rb_tree_refresh()
            analysis = self._analysis() or []
            moves, _ = self._mirror_plan(analysis)
            stale = self._mirror_stale(analysis)
            return {"ok": True, "on": bool(self._cfg.get("rb_mirror", True)), "groups": self._groups_on(),
                    "count": len(moves), "files": sum(len(m["files"]) for m in moves), "stale": stale,
                    "nested": len(self._cfg.get("rb_tree") or {}),
                    "items": [{"name": m["name"], "from": m["from"], "to": m["to"], "files": len(m["files"])}
                              for m in moves[:40]]}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def rb_mirror_set(self, on=True):
        self._cfg["rb_mirror"] = bool(on)
        config.save(self._cfg)
        return {"ok": True, "on": bool(on)}

    MIRROR_BIG = 50  # mudar más archivos que esto siempre pide tu visto bueno

    def _mirror_apply(self, analysis, limit=None):
        """Muda las playlists a su carpeta como en Rekordbox. Llamar con _files tomado (Organizar o la tarea
        de abajo). Solo se mueven archivos que están directamente en la carpeta vieja (sus subcarpetas son
        otras playlists); nunca se pisa nada: si en la nueva ya hay un archivo con ese nombre, se deja.
        limit: si hay que mudar más archivos que eso no se mueve nada -> {"held": cuántos}."""
        from fuentes import carpetas as FC
        import carpetas_nuevas as CN
        self._progress("Revisando qué hay que mudar…")
        moves, settled = self._mirror_plan(analysis, self._progress)
        dirs = dict(self._cfg.get("pl_dirs") or {})
        dirs.update(settled)
        if not moves:
            self._progress("Todo ya está en su carpeta como en Rekordbox.")
            if dirs != (self._cfg.get("pl_dirs") or {}):
                self._cfg["pl_dirs"] = dirs
                config.save(self._cfg)
            return None
        total = sum(len(m["files"]) for m in moves)
        if limit is not None and total > limit:
            config.log(f"Mudanza de {total} archivo(s) sin hacer: espera tu visto bueno")
            return {"held": total, "playlists": len(moves), "moved": 0, "skipped": [], "dups": 0,
                    "names": [m["name"] for m in moves][:10]}
        ops = []
        self._progress(f"Preparando la mudanza de {len(moves)} playlist(s)…")
        for m in moves:
            Path(m["to"]).mkdir(parents=True, exist_ok=True)
            CN.mark(m["to"], known=True)
            for f in m["files"]:
                rel = os.path.relpath(str(Path(f).parent), m["from"]) if m.get("entry") else "."
                ops.append((f, str(Path(m["to"]) / rel) if rel != "." else m["to"]))
        self._dj_precheck()
        ops, dup_ch, dup_of = self._dups_out(ops)  # mismo nombre en el destino = repetida -> _duplicados
        res = organizador.relocate(ops, self._cfg, self._progress)  # Rekordbox abierto -> error, no se mueve nada
        changes = res.get("changes") or {}
        op_id = None
        if changes:
            self._dj_fix(changes)
        changes = {**changes, **dup_ch}
        if changes:
            op_id = historial.record("relocate", "Carpetas como en Rekordbox", list(changes.items()),
                                     {"dup_of": {dup_ch[a]: k for a, k in dup_of.items() if a in dup_ch}} if dup_ch else None)
            pinned = set(self._cfg.get("pinned_paths") or [])
            if pinned & set(changes):
                self._cfg["pinned_paths"] = sorted((pinned - set(changes)) | {changes[p] for p in pinned & set(changes)})
        skipped_dirs = {estructura._norm(Path(o[0]).parent) for o in ops if o[0] not in changes}
        for m in moves:
            ok = estructura._norm(m["from"]) not in skipped_dirs and len(m.get("froms") or [m["from"]]) == 1
            if m.get("entry") and ok:
                # playlist de carpeta: ahora vive en la carpeta nueva (su id cambia con la ruta)
                e = m["entry"]
                new_e = {**e, "path": m["to"]}
                old_pid, new_pid = FC.entry_pid(e), FC.entry_pid(new_e)
                fixed = estructura.rewrite(self._cfg, {m["from"]: m["to"]}, {old_pid: new_pid})
                self._cfg.clear()
                self._cfg.update(fixed)
                estructura.rewrite_support({m["from"]: m["to"]}, {old_pid: new_pid})
                dirs.pop(old_pid, None)
                dirs[new_pid] = m["to"]
            elif ok and m.get("own"):
                # (solo si era la carpeta de ESTA playlist: hasta la 2.60.1 también pasaba al mudar unas canciones que
                # estaban en la carpeta de OTRA, y los vínculos de esa otra quedaban apuntando a esta)
                # carpeta vinculada a Spotify u otras rutas guardadas de esa carpeta (solo ella, no sus subcarpetas)
                fixed = estructura.rewrite(self._cfg, {m["from"]: m["to"]}, None, direct_only=True)
                self._cfg.clear()
                self._cfg.update(fixed)
                dirs[m["pid"]] = m["to"]
            elif not m.get("entry") and m.get("pid"):
                dirs[m["pid"]] = m["to"]
            src = Path(m["from"])
            for fr in m.get("froms") or []:
                if Path(fr).is_dir() and fr != m["from"]:
                    self._remove_if_empty(Path(fr))
            if src.is_dir():
                self._remove_if_empty(src)
            # subcarpetas que quedaron vacías (la sacaste de «Techno / Hard» en Rekordbox): fuera también
            dest, up = Path(self._cfg["dest_root"]), src.parent
            while not src.exists() and up.is_dir() and estructura.inside(up, dest) and \
                    estructura._norm(up) != estructura._norm(dest):
                self._remove_if_empty(up)
                if up.exists():
                    break
                src, up = up, up.parent
        self._cfg["pl_dirs"] = dirs
        config.save(self._cfg)
        self._an = None  # las rutas cambiaron: el análisis se rehace
        try:
            cleaned = self._clean_empty_dirs()
        except Exception as e:
            config.log(f"carpetas vacías: {e!r}")
            cleaned = 0
        self._color_groups()
        out = {"playlists": len(moves), "moved": res.get("moved", 0), "skipped": res.get("skipped") or [],
               "dups": len(dup_ch), "cleaned": cleaned, "op_id": op_id, "names": [m["name"] for m in moves][:10]}
        config.log(f"Carpetas como en Rekordbox: {out['moved']} archivo(s) de {out['playlists']} playlist(s)")
        return out

    def _color_groups(self):
        """Mac: carpetas de grupo en verde y «Organizar» en morado (etiquetas de Finder)."""
        if not self._groups_on():
            return 0
        try:
            import colores
            return colores.color_groups(self._cfg["dest_root"], self._tree(), self._groups_default())
        except Exception as e:
            config.log(f"colores de carpetas: {e!r}")
            return 0

    def _clean_empty_dirs(self, dry=False):
        """Tu carpeta de playlists sin carpetas sueltas: se borran las que quedaron vacías (o solo con basura del
        sistema o accesos directos ROTOS) después de mudar playlists a la carpeta de su grupo. Nunca las carpetas
        «_…» (_duplicados, _Sin Playlist, _Informes…), ni las de playlists de carpeta, ni la principal.
        -> cuántas se borraron"""
        from fuentes import carpetas as FC
        root = Path(self._cfg.get("dest_root") or "")
        if not root.is_dir():
            return 0
        keep = {estructura._norm(e["path"]) for e in FC.entries(self._cfg) if e.get("path")}
        junk = {".DS_Store", "Thumbs.db", "desktop.ini", ".localized", "Icon\r", reportes.TXT_NAME}
        n, empty = 0, set()
        for d, ds, fs in os.walk(root, topdown=False):
            p = Path(d)
            if p == root:
                continue
            rel = p.relative_to(root).parts
            if rel[0].startswith("_") or estructura._norm(p) in keep:
                continue
            try:
                names = os.listdir(p)
            except OSError:
                continue
            gone = []
            ok = True
            for nm in names:
                q = p / nm
                if str(q) in empty:
                    continue  # subcarpeta que también se va (en la simulación)
                if os.path.islink(q) and not os.path.exists(q):
                    gone.append(q)  # acceso directo roto
                elif nm in junk or nm.startswith("._") or (q.is_file() and orden.is_list_file(nm) and orden.is_ours(q)):
                    gone.append(q)
                else:
                    ok = False
                    break
            if not ok:
                continue
            if dry:
                empty.add(str(p))
                n += 1
                continue
            try:
                for q in gone:
                    q.unlink()
                p.rmdir()
                n += 1
            except OSError as e:
                config.log(f"no pude quitar la carpeta vacía {p}: {e!r}")
        if n and not dry:
            config.log(f"Carpetas vacías quitadas de tu carpeta de playlists: {n}")
        return n

    def _dups_out(self, ops):
        """Si en la carpeta destino ya hay un archivo con ese nombre y es la misma grabación: la que llega va a _duplicados/<carpeta> y en Rekordbox y tus programas se une a la
        que se queda (sus cues pasan si la otra no tiene). Antes quedaba «saltada» para siempre y «Acomodar ya»
        no se iba. Si dura distinto no se toca ninguna y se pregunta (mismo_nombre). -> (ops que siguen, {origen: ruta en _duplicados}, {origen: la que se queda})"""
        keep, dup_ch, dup_of, planned, ask = [], {}, {}, set(), []
        tick = _ticker(self._progress, "Buscando repetidas por nombre", len(ops))
        for i, op in enumerate(ops, 1):
            tick(i, force=i == len(ops))
            src, dest = op[0], op[1]
            target = Path(dest) / Path(src).name
            if not os.path.isfile(src) or not target.exists() or plataforma.same_file(src, target):
                keep.append(op)
                continue
            if not plataforma.same_recording(src, target):
                ask.append((src, str(target)))
                continue
            dup_of[src] = str(target)
        self._name_ask(ask)
        if not dup_of:
            return keep, {}, {}
        rb_dup = {}
        if destinos.DESTINATIONS["rekordbox"].available(self._cfg):
            rb = unificar.rb_paths(self._progress) or set()
            rb_dup = {a: k for a, k in dup_of.items() if a in rb}
            if rb_dup and rekordbox_sync.rekordbox_running():
                # no se puede unir en Rekordbox ahora: esas se quedan donde están (otra vez la próxima)
                keep += [op for op in ops if op[0] in rb_dup]
                dup_of = {a: k for a, k in dup_of.items() if a not in rb_dup}
                rb_dup = {}
        if rb_dup:
            self._progress(f"Uniendo {len(rb_dup)} repetida(s) en Rekordbox…")
            rekordbox_sync.backup()
            unificar._rb_apply({}, rb_dup, None, self._progress)
        if dup_of:
            self._dj_fix({}, dup_of)
        dup_ch = self._to_dups(dup_of, planned)
        return keep, dup_ch, dup_of

    def _to_dups(self, dup_of, planned=None):
        """Lleva esas repetidas a _duplicados/<carpeta de la que se queda>. -> {origen: ruta en _duplicados}"""
        dupdir, dup_ch = Path(self._cfg["dest_root"]) / "_duplicados", {}
        planned = set() if planned is None else planned
        for src, kept in dup_of.items():
            to = Path(dupdir) / Path(kept).parent.name
            to.mkdir(parents=True, exist_ok=True)
            dst = plataforma.free_name(to / Path(src).name)
            while str(dst) in planned:
                dst = plataforma.free_name(Path(str(dst)).with_name("_" + Path(str(dst)).name))
            planned.add(str(dst))
            try:
                plataforma.safe_move(src, str(dst))
                dup_ch[src] = str(dst)
            except OSError as e:
                config.log(f"repetida a _duplicados {src}: {e!r}")
        if dup_ch:
            config.log(f"Repetidas por nombre a _duplicados: {len(dup_ch)}")
        return dup_ch

    # ---------- mismo nombre, otra duración: tú decides (2.61.0) ----------
    def _name_ask(self, pairs):
        if pairs:
            with config.CFG_LOCK:
                self._cfg["name_conflicts"] = mismo_nombre.merged(self._cfg, pairs)
            config.save(self._cfg)
            config.log(f"Mismo nombre y otra duración: {len(pairs)} por decidir")

    def _mark_waiting(self, analysis):
        """Descargas que se parecen a una que ya tienes y duran distinto: no cuentan como «por organizar», esperan que
        decidas."""
        try:
            have = {(plataforma.path_key(c["src"]), plataforma.path_key(c["other"])) for c in mismo_nombre.alive(self._cfg)}
            self._name_ask([(s, o) for s, o in mismo_nombre.mark(analysis, self._cfg["inbox"])
                            if (plataforma.path_key(s), plataforma.path_key(o)) not in have])
        except Exception as e:
            config.log(f"descargas que esperan decisión: {e!r}")

    def name_conflicts(self):
        """Los que esperan tu decisión, con la duración de cada uno."""
        try:
            return {"ok": True, "items": [{"src": mismo_nombre.info(c["src"]), "other": mismo_nombre.info(c["other"]),
                                           "name": Path(c["src"]).name} for c in mismo_nombre.alive(self._cfg)]}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def name_resolve(self, items):
        """items [{"src", "do"}] con do: "both" (se quedan las dos, la que llega con su duración en el nombre),
        "other" (se queda la que ya está) o "src" (se queda la que llega). La que sale va a _duplicados; en tus
        programas de DJ se une a la que se queda, con sus cues. Todo queda en Historial."""
        want = {plataforma.path_key(i.get("src") or ""): i.get("do") for i in items or []}

        def run():
            todo = [(c, want[plataforma.path_key(c["src"])]) for c in mismo_nombre.alive(self._cfg)
                    if want.get(plataforma.path_key(c["src"])) in ("both", "other", "src")]
            if not todo:
                raise unificar.UnifyError("Esas canciones ya no están en espera.")
            out = {"both": 0, "other": 0, "src": 0, "errors": []}
            rb = set()
            if destinos.DESTINATIONS["rekordbox"].available(self._cfg):
                rb = unificar.rb_paths(self._progress) or set()
                if rekordbox_sync.rekordbox_running() and any(c["src"] in rb or c["other"] in rb for c, _ in todo):
                    raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo para resolver estas canciones.")
            self._dj_precheck()
            for c, do in todo:
                src, other = c["src"], c["other"]
                try:
                    dest, name = os.path.dirname(other), None
                    if do == "both":
                        name = mismo_nombre.both_name(src, dest)
                    else:
                        lose, stay = (src, other) if do == "other" else (other, src)
                        if lose in rb:
                            rekordbox_sync.backup()
                            unificar._rb_apply({}, {lose: stay}, None, self._progress)
                        self._dj_fix({}, {lose: stay})
                        ch = self._to_dups({lose: stay})
                        if lose not in ch:
                            raise unificar.UnifyError("no se pudo mover a _duplicados")
                        historial.record("relocate", f"Mismo nombre: apartar «{Path(lose).name}»", list(ch.items()),
                                         {"dup_of": {ch[lose]: stay}})
                    if do != "other":
                        r = self._relocate_ops([(src, dest, name)], f"Mismo nombre: ubicar «{Path(src).name}»")
                        if not r.get("moved"):
                            raise unificar.UnifyError((r.get("skipped") or [{}])[0].get("why") or "no se pudo mover")
                    out[do] += 1
                except Exception as e:
                    config.log(f"mismo nombre {src}: {e!r}")
                    out["errors"].append(f"{Path(src).name}: {e}")
            self._cfg["name_conflicts"] = mismo_nombre.alive(self._cfg)
            config.save(self._cfg)
            with self._state:
                analysis = self._build_analysis(light=True)
            self._inbox_sig = None
            return {"result": out, "analysis": analysis}
        return self._task(run, "name_resolve", "Mismo nombre", files=True)

    # ---------- revisión de la configuración (2.61.0) ----------
    def config_review(self):
        import revision
        try:
            return {"ok": True, "tips": revision.tips(self._cfg, self._analysis() or [])}
        except Exception as e:
            config.log(traceback.format_exc())
            return {"ok": False, "error": str(e)}

    def config_review_apply(self, chosen):
        def run():
            import revision
            with config.CFG_LOCK:
                done = revision.apply(self._cfg, self._analysis() or [], chosen)
            config.save(self._cfg)
            config.log(f"Revisión de la configuración: {done}")
            with self._state:
                analysis = self._build_analysis(light=True)
            return {"done": done, "analysis": analysis, "rules": reglas.get(self._cfg)}
        return self._task(run, "config_review", "Revisión de la configuración")

    def _links_check(self, analysis):
        if self._cfg.get("spotify_links"):
            try:
                self._repair_links(analysis)
            except Exception as e:
                config.log(f"carpetas vinculadas: {e!r}")

    def _repair_links(self, analysis):
        """Carpetas vinculadas a Spotify que quedaron apuntando a la carpeta de OTRA playlist (por la mudanza de antes
        de 2.61.0): vuelven a la suya. Lo que hay ahora en ella cuenta como conocido: no pregunta por nada."""
        from fuentes import carpetas as FC
        import carpetas_nuevas as CN
        by = {a["id"]: a for a in analysis or [] if a.get("folder") and not a.get("pending") and not a.get("list_only")}
        owner = {}
        for a in by.values():
            owner.setdefault(CN._key(a["folder"]), set()).add(a["id"])
        links, fixed = {}, []
        for k, ln in (self._cfg.get("spotify_links") or {}).items():
            a, own = by.get(ln.get("pid")), owner.get(CN._key(ln.get("path") or ""))
            if a and ((own and a["id"] not in own) or (not own and not os.path.isdir(ln["path"]))):
                # si su carpeta todavía no existe, no se pregunta nada hasta que exista
                files = {CN._key(f) for f in FC.audio_files(a["folder"])} if os.path.isdir(a["folder"]) else set()
                ln = {**ln, "path": a["folder"], "files": sorted(files)}
                k = CN._key(a["folder"])
                fixed.append(ln["name"])
            links.setdefault(k, ln)
        if fixed:
            with config.CFG_LOCK:
                self._cfg["spotify_links"] = links
            config.save(self._cfg)
            config.log(f"Carpetas vinculadas a Spotify corregidas: {', '.join(fixed)}")
        return fixed

    def rb_mirror_run(self):
        """Botón «Ordenar mis carpetas como Rekordbox» (Rekordbox cerrado)."""
        def run():
            with self._state:
                self._set_stage(0, 20)
                self._progress("Leyendo tus subcarpetas de Rekordbox…")
                self._rb_tree_refresh()
                analysis = self._analysis() or []
                if self._mirror_stale(analysis):
                    analysis = self._build_analysis(light=True)
                self._set_stage(20, 80)
                res = self._mirror_apply(analysis)
                self._set_stage(80, 100)
                analysis = self._build_analysis(light=True) if res else analysis
            return {"result": res, "analysis": analysis}
        return self._task(run, "rb_mirror", "Carpetas como en Rekordbox", files=True)

    # ---------- Rekordbox manda: lo que haces en sus playlists pasa a BrainOrder ----------
    RB_BIG = 20  # quitar más de esto (y más de la mitad de la playlist) de una vez se pregunta antes

    def _rb_master(self):
        return bool(self._cfg.get("rb_master", True))

    def rb_master_set(self, on=True):
        """Qué orden manda (se guarda y se mantiene): Rekordbox (True) o la plataforma de cada playlist."""
        self._cfg["rb_master"] = bool(on)
        self._cfg["order_chosen"] = True  # ya lo decidiste: no se vuelve a preguntar
        config.save(self._cfg)
        analysis = None
        try:
            if self._analysis():
                analysis = self._build_analysis(light=True, quiet=True)  # BrainOrder ya muestra ese orden
                reportes.write_reports(analysis, self._cfg)            # y las listas de cada carpeta
        except Exception as e:
            config.log(f"cambiar el orden que manda: {e!r}")
        return {"ok": True, "rb_master": bool(on), "analysis": analysis}

    def _rb_log(self, lines):
        if not lines:
            return
        import time as _t
        log = list(self._cfg.get("rb_auto_log") or [])
        log = [{"t": int(_t.time()), "msg": m} for m in lines] + log
        self._cfg["rb_auto_log"] = log[:40]
        config.save(self._cfg)

    def _rb_auto(self):
        """Rekordbox manda: las canciones que agregaste o quitaste en las playlists de la carpeta de BrainOrder
        en Rekordbox pasan a BrainOrder (y a Spotify) solas. Nunca se borra música: si una canción sale de una
        playlist de carpeta, su archivo se muda (a la playlist donde la pusiste o a «_Sin Playlist») cuando
        Rekordbox esté cerrado. Lo que no se puede pasar (otra plataforma) se queda como está en Rekordbox.
        -> {"done": [textos], "asked": [textos], "moves": n} o None si no había nada."""
        if not self._rb_master():
            return None
        lock = getattr(self, "_rb_auto_lock", None)
        if lock is None:
            lock = self._rb_auto_lock = threading.Lock()
        if not lock.acquire(blocking=False):
            return None
        try:
            res = self._rb_auto_run()
            try:
                reo = self._rb_reorders()
            except Exception as e:
                config.log(f"orden de Rekordbox: {e!r}")
                reo = None
            if reo:
                res = res or {"done": [], "asked": [], "moves": 0}
                res["done"] = list(res.get("done") or []) + reo
            return res
        finally:
            lock.release()

    def _rb_reorders(self):
        """Cambiaste el ORDEN de una playlist en Rekordbox (sin agregar ni quitar): pasa a BrainOrder, a la lista
        del disco y a Spotify. -> [textos] o None"""
        import rb_cambios
        state = rb_cambios.read_state(self._cfg)
        base = rb_cambios.load_baseline()
        rids, pids = [], {}
        for rid, cur in (state or {}).items():
            b = base.get(rid)
            if not b or not b.get("pid"):
                continue
            old = [rekordbox_sync._k(x) for x in b.get("paths") or []]
            new = [rekordbox_sync._k(x) for x in cur.get("paths") or []]
            if old != new and sorted(old) == sorted(new):
                rids.append(rid)
                pids[b["pid"]] = cur["name"]
        if not rids:
            return None
        rb_cambios.accept(state, rids)
        analysis = self._build_analysis(light=True, quiet=True)
        orden.write_lists(analysis, "Rekordbox", only=set(pids))
        sent = self._order_push(set(pids), analysis)
        out = []
        for pid, name in pids.items():
            st = sent.get(pid)
            out.append(f"«{name}»: orden nuevo de Rekordbox" + (" (también en Spotify)" if st == "ok" else
                                                                 " (Spotify: en Pendientes)" if st == "queued" else ""))
        return out

    def _order_push(self, pids=None, analysis=None):
        """Manda Rekordbox: tus playlists de Spotify quedan en el mismo orden (solo las que difieren; nunca se
        agrega ni se quita nada). -> {pid: "ok"|"queued"|"error"}"""
        out = {}
        if not self._rb_master() or not self._spotify_on():
            return out
        sp_cache = {x["id"]: x for x in self._load_sp()["playlists"]}
        for pl in analysis or self._analysis() or []:
            pid = pl["id"]
            if (pids is not None and pid not in pids) or pl.get("order") != "rekordbox" or pid == "liked" \
                    or (pl.get("source") or "spotify") != "spotify" or self._is_foreign(pid):
                continue
            cur = sp_cache.get(pid) or {}
            now = [t.get("id") for t in cur.get("tracks") or []]
            ids = orden.wanted_ids(pl)
            if cur.get("shared") or any(not self._SP_ID.fullmatch(str(i or "")) for i in now):
                continue
            if not now or not ids or orden.merge_order(now, ids) == now:
                continue
            try:
                r = self._spotify_do({"kind": "reorder", "pid": pid, "name": pl["name"], "ids": ids})
                out[pid] = r.get("state", "ok")
            except Exception as e:
                config.log(f"orden en Spotify de «{pl['name']}»: {e!r}")
                out[pid] = "error"
        return out

    def _rb_auto_run(self):
        import rb_cambios
        from fuentes import carpetas as FC
        changes, state = self._rb_changes()
        todo = [c for c in changes if c["type"] in ("added", "removed") and c.get("pid")]
        if not todo or state is None:
            return None
        analysis = self._analysis() or []
        by_id = {p["id"]: p for p in analysis}
        per = {}
        for c in todo:
            d = per.setdefault(c["pid"], {"name": c["name"], "rb": set(), "added": [], "removed": []})
            d["rb"].add(c["rb_id"])
            d[c["type"]] += [x for x in c["paths"] if x not in d[c["type"]]]
        added_to = {}  # archivo -> carpeta de una playlist a la que lo agregaste (para mudarlo ahí)
        for pid, d in per.items():
            fold = (by_id.get(pid) or {}).get("folder")
            for f in d["added"]:
                if fold:
                    added_to.setdefault(f, fold)
        done, asked, accepted, moves = [], [], set(), []
        sp = None
        for pid, d in per.items():
            pl = by_id.get(pid) or {}
            name = pl.get("name") or d["name"]
            src = pl.get("source") or fuentes.source_of(pid)
            total = len(pl.get("tracks") or []) or 1
            if len(d["removed"]) >= self.RB_BIG and len(d["removed"]) > total / 2:
                asked.append(f"«{name}»: quitaste {len(d['removed'])} canciones de una vez: revísalo en «Cambios en Rekordbox»")
                continue
            add, rem = d["added"], set(d["removed"])
            try:
                if src == "spotify" and not self._is_foreign(pid) and pid != "liked":
                    uris = sorted({"spotify:track:" + r["id"] for r in pl.get("tracks") or []
                                   if r.get("source") in rem and self._SP_ID.fullmatch(r.get("id") or "")})
                    local_gone = [r["id"] for r in pl.get("tracks") or [] if r.get("source") in rem
                                  and self._loose(r.get("id"))]
                    if uris:
                        res = self._spotify_do({"kind": "remove", "pid": pid, "name": name, "uris": uris})
                        if res["state"] == "queued":
                            self._sp_drop(pid, uris)
                    if local_gone:  # aún esperaban para entrar a Spotify: ya no van
                        import cola_spotify
                        cola_spotify.drop_pending(pid, rem, local_gone)
                        gone_ids = set(local_gone)

                        def put(data, pid=pid, gone_ids=gone_ids):
                            cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                            if cur is not None and cur.get("tracks") is not None:
                                cur["tracks"] = [t for t in cur["tracks"] if t.get("id") not in gone_ids]
                                cur["total"] = len(cur["tracks"])
                        self._update_sp(put)
                    if add:
                        local = [FC.track_for(f) for f in add]
                        job = {"kind": "merge_add", "pid": pid, "name": name, "uris": [], "paths": list(add),
                               "queries": [], "local_tracks": local, "local_ids": [t["id"] for t in local]}
                        res = self._spotify_do(job)
                        if res["state"] == "queued":
                            self._sp_put_local(pid, local)
                    # el archivo también: si estaba en la carpeta de esta playlist, se muda a la playlist donde lo
                    # pusiste (o a otra que lo tenga, o a _Sin Playlist) cuando cierres Rekordbox
                    here = plataforma.path_key(os.path.normpath(pl.get("folder") or ""))
                    for f in rem if pl.get("folder") else ():
                        if plataforma.path_key(os.path.dirname(os.path.normpath(f))) == here and os.path.exists(f):
                            moves.append({"src": f, "dest": added_to.get(f) or self._rb_home_for(f, pid, analysis),
                                          "from": name})
                    parts = ([f"+{len(add)}"] if add else []) + ([f"−{len(rem)}"] if rem else [])
                    done.append(f"«{name}» ({' '.join(parts)}): pasado a Spotify" +
                                (" (Spotify en pausa: se hace solo después)" if spotify_api.paused_until() else ""))
                elif pid == "liked":
                    sp = sp or self._sp()
                    if not (sp.connected and sp.can_write) or spotify_api.paused_until():
                        asked.append(f"«{name}»: Spotify no está disponible ahora; lo intento después")
                        continue
                    if rem:
                        uris = sorted({"spotify:track:" + r["id"] for r in pl.get("tracks") or []
                                       if r.get("source") in rem and self._SP_ID.fullmatch(r.get("id") or "")})
                        if uris:
                            sp.remove_from_library(uris)
                            self._sp_drop(pid, uris)
                    if add:
                        cache, uris = {}, []
                        for f in add:
                            r = self._spotify_uri_for(f, analysis, sp, cache)
                            if r:
                                uris.append(r["uri"])
                        if uris:
                            sp.save_to_library(uris)
                    done.append(f"«{name}»: pasado a tus Me gusta de Spotify")
                elif src == FC.KEY and pl.get("folder") and \
                        any(FC.entry_pid(e) == pid and e.get("path") for e in FC.entries(self._cfg)):
                    if add:
                        FC.remember(pid, add)
                    if rem:
                        FC.forget(pid, rem)
                        here = plataforma.path_key(os.path.normpath(pl["folder"]))
                        for f in rem:
                            if plataforma.path_key(os.path.dirname(os.path.normpath(f))).startswith(here) and os.path.exists(f):
                                dest = added_to.get(f) or self._rb_home_for(f, pid, analysis)
                                moves.append({"src": f, "dest": dest, "from": name})
                    done.append(f"«{name}»: {('+' + str(len(add)) + ' ') if add else ''}{('−' + str(len(rem))) if rem else ''}".strip()
                                + " en BrainOrder")
                elif src == FC.KEY and any(FC.entry_pid(e) == pid and e.get("program") == "rekordbox"
                                           for e in FC.entries(self._cfg)):
                    done.append(f"«{name}»: al día (BrainOrder la lee directo de Rekordbox)")
                else:
                    label = "otra plataforma" if src not in ("spotify", FC.KEY) else (
                        "una playlist de Spotify que no es tuya" if src == "spotify" else "su programa de origen")
                    done.append(f"«{name}»: se queda como está en Rekordbox (no se puede pasar a {label})")
                accepted |= d["rb"]
            except SpotifyPaused:
                asked.append(f"«{name}»: Spotify está en pausa; lo intento después")
            except SpotifyError as e:
                asked.append(f"«{name}»: {e}")
        if accepted:
            rb_cambios.accept(state, sorted(accepted))
        if moves:
            cur = [m for m in self._cfg.get("rb_moves") or [] if m["src"] not in {x["src"] for x in moves}]
            self._cfg["rb_moves"] = cur + moves
            config.save(self._cfg)
        self._rb_log(done)
        if accepted:
            try:
                self._build_analysis(light=True)
            except Exception as e:
                config.log(f"Rekordbox manda: no pude actualizar el análisis: {e!r}")
        out = {"done": done, "asked": asked, "moves": len(self._cfg.get("rb_moves") or [])}
        config.log(f"Rekordbox manda: {out}")
        return out

    def _rb_home_for(self, f, from_pid, analysis):
        """Carpeta para un archivo que sacaste de una playlist de carpeta: la de otra playlist que lo tenga o
        «_Sin Playlist» (nunca se borra)."""
        # en TU orden de prioridad, el mismo que usa Organizar (antes: la primera de la lista; el archivo iba a
        # parar a una carpeta y después Organizar lo mandaba a otra: pasaba por carpetas que no eran su hogar)
        rules = reglas.get(self._cfg)
        cands = [p for p in analysis if p["id"] != from_pid and p.get("folder") and not reglas.ignored(rules, p["id"])
                 and not reglas.list_only(rules, p)
                 and any(r.get("source") == f for r in p.get("tracks") or [])]
        for p in reglas.ordered_playlists(cands, rules):
            return p["folder"]
        dirs = self._noplaylist_dirs()
        if dirs:
            return dirs[0]
        return str(Path(self._cfg["dest_root"]) / self.NOPL_NAME)

    def _sp_put_local(self, pid, local):
        """Spotify en pausa: las canciones que agregaste en Rekordbox se ven ya en la playlist (como las de una
        fusión pendiente), así Organizar no las saca de Rekordbox mientras esperan."""
        def put(data):
            cur = next((x for x in data["playlists"] if x["id"] == pid), None)
            if cur is None or cur.get("tracks") is None:
                return
            have = {t.get("id") for t in cur["tracks"]}
            cur["tracks"] = cur["tracks"] + [t for t in local if t["id"] not in have]
            cur["total"] = len(cur["tracks"])
        self._update_sp(put)

    def _rb_run_moves(self, interactive=False):
        """Muda los archivos que sacaste de playlists de carpeta en Rekordbox (necesita Rekordbox cerrado)."""
        todo = [m for m in self._cfg.get("rb_moves") or [] if os.path.exists(m["src"])]
        if not todo:
            if self._cfg.get("rb_moves"):
                self._cfg["rb_moves"] = []
                config.save(self._cfg)
            return None
        if rekordbox_sync.rekordbox_running():
            if interactive:
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto: ciérralo para mudar esos archivos.")
            return None
        for m in todo:
            Path(m["dest"]).mkdir(parents=True, exist_ok=True)
        res = self._relocate_ops([(m["src"], m["dest"]) for m in todo],
                                 f"Rekordbox manda: {len(todo)} canción(es) que sacaste de una playlist")
        self._cfg["rb_moves"] = []
        config.save(self._cfg)
        self._rb_log([f"{res['moved']} archivo(s) mudado(s) a su nueva carpeta (Historial: se puede deshacer)"])
        self._build_analysis(light=True)
        return res

    def rb_moves_run(self):
        def run():
            res = self._rb_run_moves(interactive=True) or {"moved": 0, "skipped": []}
            return {**res, "analysis": self._analysis()}
        return self._task(run, "rb_moves", "Mudar canciones")

    def _rb_pending_pids(self):
        try:
            changes, _ = self._rb_changes()
        except Exception as e:
            config.log(f"No pude revisar cambios de Rekordbox: {e!r}")
            return []
        revert = set(self._cfg.get("rb_revert") or [])
        return sorted({c["pid"] for c in changes if c.get("pid")} - revert)

    def _watch_rekordbox(self):
        """Cada 15 s mira si cambió la librería de Rekordbox; si hay cambios tuyos en la carpeta de BrainOrder, avisa."""
        import time
        import rb_cambios
        last_mtime, last_ids = None, None
        while True:
            time.sleep(15)
            try:
                # cada trabajo del vigilante TOMA el turno de archivos (antes solo miraba si estaba libre: una
                # tarea que empezara justo en ese instante escribía Rekordbox al mismo tiempo)
                rr = None
                if self._files.acquire(blocking=False):
                    try:
                        # le cambiaste el nombre a la carpeta de playlists mientras BrainOrder estaba abierto
                        rr = self._root_check()
                    finally:
                        self._files.release()
                    if rr and self._window:
                        self._window.evaluate_js(f"window.onRootRenamed && onRootRenamed({json.dumps(rr)})")
                if self._cfg.get("root_repoint") and not self._files.locked():
                    try:
                        rp = self._root_repoint()
                        if rp and not rp.get("waiting") and self._window:
                            payload = json.dumps({"done": [f"🔗 Rutas corregidas en Rekordbox tras renombrar tu carpeta "
                                                           f"({rp.get('rekordbox', 0)} canciones)"], "asked": [], "moves": 0})
                            self._window.evaluate_js(f"window.onRbAuto && onRbAuto({payload})")
                    except Exception as e:
                        config.log(f"corregir rutas tras renombrar la carpeta: {e!r}")
                if self._cfg.get("rb_adopt") and not rekordbox_sync.rekordbox_running() and \
                        self._files.acquire(blocking=False):
                    # cerraste Rekordbox: las playlists que agregaste pasan a la carpeta de BrainOrder
                    try:
                        try:
                            ad = self._rb_adopt_run()
                        finally:
                            self._files.release()
                        if ad and ad.get("messages") and self._window:
                            payload = json.dumps({"done": ["📥 " + m for m in ad["messages"]], "asked": [], "moves": 0})
                            self._window.evaluate_js(f"window.onRbAuto && onRbAuto({payload})")
                    except Exception as e:
                        config.log(f"mover playlists a la carpeta de BrainOrder: {e!r}")
                if self._cfg.get("grp_moves") and not rekordbox_sync.rekordbox_running() and \
                        self._files.acquire(blocking=False):
                    # cerraste Rekordbox: las playlists cuyo grupo cambiaste pasan a la carpeta del grupo (allá y en el disco)
                    try:
                        gr = self._grp_apply_locked(limit=self.MIRROR_BIG)
                        rbr, disk = gr.get("rekordbox") or {}, gr.get("disk") or {}
                        msg = []
                        if rbr.get("moved"):
                            msg.append(f"🏷 {rbr['moved']} playlist(s) en la carpeta de su grupo en Rekordbox")
                        if disk.get("moved"):
                            msg.append(f"📂 {disk['moved']} archivo(s) mudado(s) a la carpeta de su grupo")
                        if disk.get("held"):
                            msg.append(f"📂 Hay {disk['held']} archivo(s) por mudar: revísalo en Grupos → Acomodar ya")
                        if msg and self._window:
                            self._window.evaluate_js(f"window.onRbAuto && onRbAuto({json.dumps({'done': msg, 'asked': [], 'moves': 0})})")
                            self._window.evaluate_js(f"window.onGroups && onGroups({json.dumps(self._cfg.get('pl_groups') or {})})")
                    except Exception as e:
                        config.log(f"grupos como carpetas al cerrar Rekordbox: {e!r}")
                    finally:
                        self._files.release()
                if self._cfg.get("rb_moves") and not rekordbox_sync.rekordbox_running() and \
                        self._files.acquire(blocking=False):
                    # cerraste Rekordbox: se mudan los archivos que sacaste de playlists de carpeta
                    try:
                        try:
                            mv = self._rb_run_moves()
                        finally:
                            self._files.release()
                        if mv and self._window:
                            payload = json.dumps({"done": [f"📁 {mv['moved']} archivo(s) mudado(s) a su carpeta nueva"],
                                                  "asked": [], "moves": 0})
                            self._window.evaluate_js(f"window.onRbAuto && onRbAuto({payload})")
                    except Exception as e:
                        config.log(f"Rekordbox manda: no pude mudar archivos: {e!r}")
                mt = rb_cambios.db_mtime()
                if mt is None or mt == last_mtime or self._files.locked():
                    continue
                last_mtime = mt
                if self._groups_on():
                    # moviste una playlist de subcarpeta en Rekordbox: su grupo cambia aquí
                    try:
                        self._grp_changed = False
                        self._rb_tree_refresh()
                        if self._grp_changed and self._window:
                            self._window.evaluate_js(f"window.onGroups && onGroups({json.dumps(self._cfg.get('pl_groups') or {})})")
                    except Exception as e:
                        config.log(f"grupos desde Rekordbox: {e!r}")
                if self._rb_master():
                    res = self._rb_auto()
                    if res and (res["done"] or res["asked"]) and self._window:
                        self._window.evaluate_js(f"window.onRbAuto && onRbAuto({json.dumps(res)})")
                changes, _ = self._rb_changes()
                ids = sorted(c["id"] for c in changes)
                if ids and ids != last_ids and self._window:
                    payload = json.dumps({"count": len(changes), "names": sorted({c["name"] for c in changes})[:5]})
                    self._window.evaluate_js(f"window.onRbChanges && onRbChanges({payload})")
                last_ids = ids
            except Exception as e:
                config.log(f"vigilante de Rekordbox: {e!r}")

    def _spotify_uri_for(self, path, analysis, sp, cache):
        """Archivo local -> spotify:track:… (de tus playlists, por ISRC o buscando artista + título)."""
        import re as _re
        if path in cache:
            return cache[path]
        known = _search_cache_get(path)
        if known is not False:  # ya se buscó antes (no se gasta otra consulta)
            cache[path] = known
            return known
        for pl in analysis:
            if pl.get("source", "spotify") != "spotify":
                continue
            for r in pl["tracks"]:
                if r.get("source") == path and _re.fullmatch(r"[A-Za-z0-9]{22}", r.get("id", "")):
                    cache[path] = ({"uri": f"spotify:track:{r['id']}", "name": r["name"],
                                    "artists": r["artists"], "how": "de tus playlists"})
                    return cache[path]
        isrc = None
        try:
            import mutagen
            mf = mutagen.File(path)
            t = mf.tags if mf is not None else None
            if t is not None:
                if hasattr(t, "getall"):
                    f = t.getall("TSRC")
                    isrc = str(f[0].text[0]) if f else None
                else:
                    v = t.get("isrc") or t.get("ISRC") or t.get("----:com.apple.iTunes:ISRC")
                    isrc = (bytes(v[0]).decode() if v and not isinstance(v[0], str) else (v[0] if v else None))
        except Exception:
            isrc = None
        artist, title = biblioteca.parse_file(Path(path))
        hit, how = None, None
        try:
            if isrc:
                res = sp.search_track(isrc=isrc.strip())
                hit, how = (res[0], "por ISRC") if res else (None, None)
            if not hit and title:
                core, ex = biblioteca.core_title(title), biblioteca.extras(title)
                dur = biblioteca.duration(path)
                for t in sp.search_track(artist=artist, title=biblioteca.core_title(title) if not artist else title):
                    if biblioteca.core_title(t["name"]) != core or biblioteca.version_diff(ex, biblioteca.extras(t["name"])):
                        continue
                    if artist and not biblioteca.artist_ok(t["artists"], biblioteca.norm(artist)):
                        continue
                    if dur and t.get("duration_ms") and not biblioteca.same_length(dur, t["duration_ms"] / 1000):
                        continue
                    hit, how = t, "buscando artista y título"
                    break
        except SpotifyPaused:
            raise  # Spotify en pausa NO es «no está en Spotify»: el pendiente se reintenta después
        except SpotifyError as e:
            config.log(f"búsqueda en Spotify falló para {path}: {e}")
            return None  # error puntual: no se guarda como «no encontrada»
        cache[path] = ({"uri": f"spotify:track:{hit['id']}", "name": hit["name"], "artists": hit["artists"], "how": how,
                        "duration_ms": hit.get("duration_ms") or 0, "album": hit.get("album", ""), "isrc": hit.get("isrc", "")}
                       if hit else None)
        _search_cache_put(path, cache[path])
        return cache[path]

    def rb_check(self):
        """Cambios hechos en Rekordbox que todavía no decidiste qué hacer."""
        auto = None
        try:
            if self._rb_master() and not self._files.locked():
                auto = self._rb_auto()  # lo que se puede pasar solo, se pasa ya
        except Exception as e:
            config.log(f"Rekordbox manda: {e!r}")
        try:
            changes, state = self._rb_changes()
        except Exception as e:
            return {"ok": False, "error": f"No pude leer Rekordbox: {e}"}
        self._rb_state = state
        analysis = self._analysis() or []
        by_id = {p["id"]: p for p in analysis}
        for c in changes:
            pl = by_id.get(c.get("pid")) or {}
            c["source"] = pl.get("source") or (fuentes.source_of(c["pid"]) if c.get("pid") else None)
            c["files"] = [Path(p).name for p in c.get("paths") or []][:200]
        sp = self._sp()
        return {"ok": True, "changes": changes, "spotify": {"connected": sp.connected, "can_write": sp.can_write},
                "rekordbox_running": rekordbox_sync.rekordbox_running(), "keep": self._cfg.get("rb_keep") or [],
                "master": self._rb_master(), "auto": auto, "log": (self._cfg.get("rb_auto_log") or [])[:15],
                "moves": [{**m, "file": Path(m["src"]).name} for m in self._cfg.get("rb_moves") or []],
                "adopt": list(self._cfg.get("rb_adopt") or []),
                "analysis": self._analysis() if auto and auto.get("done") else None}

    def rb_apply(self, decisions):
        """decisions: {id del cambio: "spotify" | "keep" | "revert"}."""
        decisions = decisions or {}

        def run():
            import rb_cambios
            changes, state = self._rb_changes()
            todo = [c for c in changes if decisions.get(c["id"])]
            if not todo:
                return {"done": [], "errors": [], "unresolved": []}
            sp = self._sp()
            analysis = self._analysis() or []
            by_id = {p["id"]: p for p in analysis}
            need_sp = [c for c in todo if decisions[c["id"]] == "spotify"]
            if need_sp and not sp.can_write:
                raise SpotifyError("Para pasar cambios a Spotify reconecta Spotify (Conectar) y acepta el permiso de editar playlists.")
            done, errors, unresolved, accepted, new_pid, refresh, revert = [], [], [], set(), {}, set(), set()
            keep = set(self._cfg.get("rb_keep") or [])
            cache = {}
            for n, c in enumerate(todo, 1):
                d = decisions[c["id"]]
                self._progress(f"{c['name']}: {c['type']}", n / len(todo))
                pid = c.get("pid") or new_pid.get(c["rb_id"])
                try:
                    if d == "keep":
                        if pid:
                            keep.add(pid)
                        accepted.add(c["rb_id"])
                        done.append(f"«{c['name']}»: se queda como está en Rekordbox")
                    elif d == "revert":
                        if pid:
                            revert.add(pid)
                            keep.discard(pid)
                    elif d == "spotify":
                        is_liked = pid == "liked"
                        if c["type"] == "created":
                            uris = []
                            for p in c["paths"]:
                                r = self._spotify_uri_for(p, analysis, sp, cache)
                                (uris.append(r["uri"]) if r else unresolved.append({"playlist": c["name"], "file": Path(p).name}))
                            created = sp.create_playlist(c["name"])
                            new_pid[c["rb_id"]] = created["id"]
                            if uris:
                                sp.add_items(created["id"], uris)
                            refresh.add(created["id"])
                            done.append(f"«{c['name']}»: creada en Spotify con {len(uris)} canciones")
                        elif not pid or (by_id.get(pid) or {}).get("source", "spotify") != "spotify" or \
                                fuentes.source_of(pid) != "spotify":
                            errors.append(f"«{c['name']}» no viene de Spotify: el cambio se queda solo en Rekordbox")
                            if pid:
                                keep.add(pid)
                        elif c["type"] == "added":
                            uris = []
                            for p in c["paths"]:
                                r = self._spotify_uri_for(p, analysis, sp, cache)
                                (uris.append(r["uri"]) if r else unresolved.append({"playlist": c["name"], "file": Path(p).name}))
                            if uris:
                                sp.save_to_library(uris) if is_liked else sp.add_items(pid, uris)
                            refresh.add(pid)
                            done.append(f"«{c['name']}»: {len(uris)} canción(es) agregada(s) en Spotify")
                        elif c["type"] == "removed":
                            gone = set(c["paths"])
                            uris = sorted({f"spotify:track:{r['id']}" for r in (by_id.get(pid) or {}).get("tracks", [])
                                           if r.get("source") in gone and r.get("id")})
                            if uris:
                                sp.remove_from_library(uris) if is_liked else sp.remove_items(pid, uris)
                            refresh.add(pid)
                            done.append(f"«{c['name']}»: {len(uris)} canción(es) quitada(s) en Spotify")
                        elif c["type"] == "renamed" and not is_liked:
                            sp.rename_playlist(pid, c["name"])
                            refresh.add(pid)
                            done.append(f"«{c.get('old_name')}» ahora se llama «{c['name']}» en Spotify")
                        elif c["type"] == "deleted" and not is_liked:
                            sp.remove_from_library([f"spotify:playlist:{pid}"])
                            done.append(f"«{c['name']}»: quitada de tu biblioteca de Spotify")
                        accepted.add(c["rb_id"])
                except SpotifyError as e:
                    errors.append(f"«{c['name']}»: {e}")
            self._cfg["rb_keep"] = sorted(keep)
            config.save(self._cfg)
            rb_cambios.accept(state, [rid for rid in accepted], {**{rid: p for rid, p in new_pid.items()}})
            # volver a como está en la plataforma: se reescribe la playlist en Rekordbox ya mismo
            if revert:
                if rekordbox_sync.rekordbox_running():
                    with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
                        self._cfg["rb_revert"] = sorted(set(self._cfg.get("rb_revert") or []) | revert)
                    config.save(self._cfg)
                    errors.append("Rekordbox está abierto: ciérralo y dale Organizar para devolver esas playlists a como están en la plataforma.")
                else:
                    target = [p for p in analysis if p["id"] in revert]
                    alive, refs = self._rb_link_maps()
                    st = rekordbox_sync.sync(target, {**self._cfg, "rb_keep": [], "_rb_alive": alive, "_rb_refs": refs},
                                             self._progress)
                    rb_cambios.merge_baseline(st.pop("baseline", None))
                    done.append(f"{len(target)} playlist(s) devuelta(s) en Rekordbox a como están en la plataforma")
            # traer de Spotify lo que cambió para que BrainOrder quede al día
            for pid in refresh:
                try:
                    meta = {"id": pid, "name": next((c["name"] for c in todo if c.get("pid") == pid or
                                                     new_pid.get(c["rb_id"]) == pid), pid), "source": "spotify"}
                    tracks = self._read_tracks(dict(meta))

                    def put(data, pid=pid, tracks=tracks, meta=meta):
                        cur = next((p for p in data["playlists"] if p["id"] == pid), None)
                        if cur is None:
                            cur = dict(meta)
                            data["playlists"].append(cur)
                        cur["tracks"] = tracks
                    self._update_sp(put)
                except Exception as e:
                    config.log(f"No pude releer {pid} de Spotify: {e!r}")
            analysis2 = self._build_analysis(light=True) if refresh else None
            return {"done": done, "errors": errors, "unresolved": unresolved, "analysis": analysis2,
                    "keep": self._cfg.get("rb_keep")}
        return self._task(run, "rb_apply", "Cambios de Rekordbox")

    # ---------- canciones sin analizar en Mixed In Key ----------
    def _mik_app(self):
        return plataforma.mik_app(self._cfg.get("mik_path"))

    def mik_choose(self):
        """No se encontró Mixed In Key (o quieres otro): eliges su programa a mano y queda guardado."""
        import webview
        mode = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        if plataforma.IS_WIN:
            start, types = os.environ.get("ProgramFiles", r"C:\Program Files"), ("Programa (*.exe)",)
        else:
            start, types = "/Applications", ()
        try:
            res = self._window.create_file_dialog(mode, directory=start, file_types=types)
        except Exception as e:
            config.log(f"Elegir Mixed In Key: {e!r}")
            return {"ok": False, "error": "No pude abrir el selector."}
        if not res:
            return {"ok": False, "cancel": True}
        path = res[0] if isinstance(res, (list, tuple)) else str(res)
        if not (path.lower().endswith((".exe", ".app")) and os.path.exists(path)):
            return {"ok": False, "error": "Elige el programa de Mixed In Key (" + ("el .exe" if plataforma.IS_WIN else "la app") + ")."}
        self._cfg["mik_path"] = path
        config.save(self._cfg)
        return self.mik_info()

    MIK_WAIT = 600  # segundos que se le dan a Mixed In Key (más 20 s por canción mandada en la misma tanda)

    @staticmethod
    def _mik_stamp(p):
        try:
            st = os.stat(p)
            return f"{st.st_size}:{int(st.st_mtime)}"
        except OSError:
            return None

    def _mik_stuck(self):
        """Canciones que mandaste a Mixed In Key y cuyo archivo sigue igual después de un rato: Mixed In Key no escribió
        nada en él (no la analizó, o la reconoció de su colección). No van a salir solas de la lista: se ponen aparte.
        Si el archivo cambia, vuelve a contar como las demás. -> [ruta]"""
        import time
        now = time.time()
        return [p for p, v in (self._cfg.get("mik_sent") or {}).items()
                if now - v.get("t", 0) >= v.get("wait", self.MIK_WAIT) and self._mik_stamp(p) == v.get("s")]

    def _mik_note_sent(self, paths):
        import time
        now, wait = int(time.time()), self.MIK_WAIT + 20 * len(paths)
        with config.CFG_LOCK:
            old = {p: v for p, v in (self._cfg.get("mik_sent") or {}).items() if self._mik_stamp(p) == v.get("s")}
            # otra vez la misma sin cambios: ya se sabe que no la marca, sigue aparte mientras lo intenta
            self._cfg["mik_sent"] = {**{p: {"t": now, "wait": wait, "s": self._mik_stamp(p)} for p in paths}, **old}
        config.save(self._cfg)

    def mik_info(self):
        stuck = self._mik_stuck()
        app = self._mik_app()
        return {"ok": True, "app": app, "name": Path(app).stem if app else None,
                "watching": len(set(getattr(self, "_mik_watch", {}) or {}) - set(stuck)), "stuck": stuck}

    def mik_hide(self, paths, hide=True):
        """Ocultar (o volver a mostrar) canciones en «Sin Mixed In Key». No toca los archivos."""
        cur = list(self._cfg.get("mik_hidden") or [])
        paths = [p for p in dict.fromkeys(paths or []) if p]
        if hide:
            cur += [p for p in paths if p not in cur]
        else:
            drop = set(paths)
            cur = [p for p in cur if p not in drop]
        self._cfg["mik_hidden"] = cur
        config.save(self._cfg)
        return {"ok": True, "hidden": cur}

    def _mik_twins(self):
        """Canciones sin datos de Mixed In Key cuya copia analizada quedó apartada en _duplicados
        (Unificar repetidos de antes conservaba la otra). -> [(archivo sin analizar, copia analizada)]"""
        import armonia
        rows = {}
        for pl in self._analysis() or []:
            for r in pl.get("tracks") or []:
                src = r.get("source")
                if src and not r.get("mik") and os.path.isfile(src):
                    rows[src] = r
        if not rows:
            return []
        roots = [Path(self._cfg["dest_root"]) / "_duplicados", Path(self._cfg["inbox"]) / "_duplicados"]
        roots += [Path(r) / "_duplicados" for r in self._cfg.get("library_roots") or []]
        biblioteca.configure(self._cfg)

        def key(p):
            a, t = biblioteca.parse_file(Path(p))
            f = biblioteca.LocalFile(Path(p), a, t)
            return (f.artist_n.split(" and ")[0].split(",")[0].strip(), f.core, f.extras) if f.core else None
        twins, seen = {}, set()
        for root in roots:
            if not root.is_dir() or str(root) in seen:
                continue
            seen.add(str(root))
            for p in biblioteca.walk_audio(root):
                k = key(p)
                if k and k[0] not in biblioteca.UNKNOWN_ARTISTS and armonia.info(p).get("mik"):
                    twins.setdefault(k, []).append(p)
        out = []
        for src in rows:
            k = key(src)
            if not k or k not in twins:
                continue
            d = biblioteca.duration(src)
            ext = Path(src).suffix.lower()
            cands = [t for t in twins[k] if Path(t).suffix.lower() == ext and biblioteca.same_length(d, biblioteca.duration(t))]
            if cands:
                best = max(cands, key=lambda t: (bool(armonia.info(t).get("cues")), os.path.getsize(t)))
                out.append((src, best))
        return out

    def mik_recover(self, apply=False):
        """Pone la copia ya analizada con Mixed In Key en el lugar de la que no lo está (mismo nombre y
        carpeta, así tus programas de DJ no cambian) y aparta la otra en _duplicados. Se puede deshacer."""
        def run():
            self._progress("Buscando copias ya analizadas con Mixed In Key…")
            pairs = self._mik_twins()
            if not apply:
                return {"count": len(pairs), "pairs": [{"file": a, "copy": b} for a, b in pairs[:300]]}
            if not pairs:
                return {"count": 0, "done": 0}
            import unificar
            from plataforma import safe_move
            dest = Path(self._cfg["dest_root"])
            moves, done, errors = [], 0, []
            if not self._files.acquire(timeout=600):
                raise unificar.UnifyError("Hay otra tarea moviendo archivos. Vuelve a intentar en un momento.")
            try:
                for n, (cur, twin) in enumerate(pairs, 1):
                    self._progress(f"Recuperando {n}/{len(pairs)}: {Path(cur).name}", n / len(pairs))
                    try:
                        rel = Path(cur).parent.relative_to(dest)
                    except ValueError:
                        rel = Path(Path(cur).parent.name)
                    park = unificar._unique(dest / "_duplicados" / rel / Path(cur).name)
                    park.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        safe_move(cur, str(park))
                        try:
                            safe_move(twin, cur)
                        except Exception:
                            safe_move(str(park), cur)  # nunca queda el lugar vacío
                            raise
                        moves += [(cur, str(park)), (twin, cur)]
                        done += 1
                    except Exception as e:
                        errors.append(f"{Path(cur).name}: {e}")
                        config.log(f"recuperar copia analizada {cur}: {e!r}")
                op = historial.record("relocate", f"Recuperar {done} copia(s) analizada(s) con Mixed In Key", moves)
            finally:
                self._files.release()
            analysis = self._build_analysis(light=True)
            return {"count": len(pairs), "done": done, "errors": errors, "op_id": op, "analysis": analysis}
        return self._task(run, "mik_recover", "Recuperar copias analizadas")

    def mik_send(self, paths):
        """Manda esas canciones a Mixed In Key para que las analice. Después BrainOrder nota solo cuáles
        ya quedaron analizadas (Mixed In Key escribe la key y la energía en el archivo)."""
        paths = [p for p in dict.fromkeys(paths or []) if p and os.path.isfile(p)]
        if not paths:
            return {"ok": False, "error": "No hay archivos para mandar."}
        app = self._mik_app()
        if not app:
            return {"ok": False, "no_app": True, "error": "No encontré Mixed In Key instalado. Toca «Buscar Mixed In Key…» y elige su programa."}
        try:
            n = plataforma.open_with_mik(paths, app)
        except Exception as e:
            config.log(f"Mixed In Key: {e!r}")
            return {"ok": False, "error": f"No pude abrir Mixed In Key: {e}"}
        self._mik_watch_start(paths)
        self._mik_note_sent(paths)
        return {"ok": True, "sent": n, "app": Path(app).stem}

    def mik_reveal(self, paths):
        """Sin Mixed In Key instalado (o si prefieres arrastrarlas): las muestra en Finder."""
        paths = [p for p in paths or [] if os.path.isfile(p)]
        if not paths:
            return {"ok": False, "error": "No hay archivos."}
        dirs = list(dict.fromkeys(str(Path(p).parent) for p in paths))
        for p in [next(x for x in paths if str(Path(x).parent) == d) for d in dirs[:5]]:
            plataforma.reveal(p)  # una ventana por carpeta (máx. 5): arrastra los archivos a Mixed In Key
        return {"ok": True, "folders": len(dirs)}

    def _mik_watch_start(self, paths):
        """Vigila las canciones mandadas: cuando Mixed In Key las cambia, se actualiza el análisis."""
        import armonia
        import time
        w = getattr(self, "_mik_watch", None)
        if w is None:
            w = self._mik_watch = {}
        for p in paths:
            try:
                w[p] = os.stat(p).st_mtime
            except OSError:
                pass
        if getattr(self, "_mik_thread", None) and self._mik_thread.is_alive():
            return

        def loop():
            idle = 0
            while self._mik_watch and idle < 720:  # hasta ~2 h sin novedades
                time.sleep(10)
                changed = []
                for p, m in list(self._mik_watch.items()):
                    try:
                        if os.stat(p).st_mtime != m:
                            changed.append(p)
                    except OSError:
                        self._mik_watch.pop(p, None)
                if not changed:
                    idle += 1
                    continue
                idle = 0
                time.sleep(4)  # que termine de escribir
                done = [p for p in changed if armonia.info(p).get("mik")]
                for p in changed:
                    try:
                        self._mik_watch[p] = os.stat(p).st_mtime
                    except OSError:
                        pass
                for p in done:
                    self._mik_watch.pop(p, None)
                if not done:
                    continue
                try:
                    if self._state.acquire(timeout=30):
                        try:
                            self._build_analysis(light=True, quiet=True)
                        finally:
                            self._state.release()
                    if self._window:
                        self._window.evaluate_js(f"window.onMikAnalyzed && onMikAnalyzed({json.dumps({'done': len(done), 'left': len(self._mik_watch)})})")
                except Exception as e:
                    config.log(f"vigilar Mixed In Key: {e!r}")
            self._mik_watch = {}
        import threading as _th
        self._mik_thread = _th.Thread(target=loop, daemon=True, name="mik-watch")
        self._mik_thread.start()

    def mik_refresh(self):
        """Volver a mirar qué canciones ya analizó Mixed In Key."""
        return self._task(lambda: {"analysis": self._build_analysis(light=True)}, "mik_refresh", "Revisar Mixed In Key")

    # ---------- Mixed In Key -> programas de DJ ----------
    def _mik_targets(self, only=None):
        keys = [k for k in mik_dj.PROGRAMS if destinos.DESTINATIONS[k].enabled(self._cfg)]
        return [k for k in keys if not only or k in only]

    def mik_dj(self, apply=False, only=None):
        """Ver (apply=False, sin cerrar nada) o pasar ya key, energía y hot cues de MIK a cada programa activo."""
        def run():
            out = {}
            keys = self._mik_targets(only)
            for j, k in enumerate(keys):
                m = destinos.DESTINATIONS[k]
                self._sub_stage(j / len(keys), (j + 1) / len(keys))
                try:
                    res = mik_dj.run(self._cfg, k, apply=bool(apply), progress=self._progress)
                    sm = mik_dj.summary(res["changes"])
                    sm.update(label=m.LABEL, backup=res.get("backup"), serato_no_cues=res.get("serato_no_cues", 0))
                    out[k] = sm
                except Exception as e:
                    out[k] = {"label": m.LABEL, "error": str(e)}
            n = sum(v.get("count", 0) for v in out.values())
            self._progress(f"{n} cambios {'aplicados' if apply else 'pendientes'} de Mixed In Key.", 1)
            return {"programs": out, "applied": bool(apply), "none": not keys}
        return self._task(run, "mik_dj", "Mixed In Key → programas de DJ", files=bool(apply))

    def _watch_mik(self):
        """Cada 5 min: a cada programa de DJ cerrado le pasa lo nuevo de MIK (con respaldo)."""
        import time
        time.sleep(60)
        while True:
            try:
                if self._cfg.get("rb_mik_auto", True) and not self._running:
                    done = {}
                    for k in self._mik_targets():
                        m = destinos.DESTINATIONS[k]
                        try:
                            # mirar no necesita turno (solo lee); escribir sí, y solo con el programa cerrado
                            if m.running() or not mik_dj.run(self._cfg, k, apply=False)["changes"]:
                                continue
                            if not self._files.acquire(blocking=False):
                                break  # hay otra tarea moviendo archivos: se reintenta en 5 min
                            try:
                                if m.running() or self._running:
                                    continue
                                # Rekordbox: como mucho un respaldo por hora en el automático (cada uno pesa ~200 MB)
                                bk = not (k == "rekordbox" and rekordbox_sync.recent_backup(60))
                                res = mik_dj.run(self._cfg, k, apply=True, backup=bk)
                            finally:
                                self._files.release()
                            sm = mik_dj.summary(res["changes"])
                            if sm["count"]:
                                done[k] = {"label": m.LABEL, "count": sm["count"], "cues": sm["cues"],
                                           "backup": res.get("backup")}
                        except Exception as e:
                            config.log(f"MIK -> {m.LABEL} automático: {e!r}")
                    if done and self._window:
                        self._window.evaluate_js(f"window.onMikDj && onMikDj({json.dumps(done)})")
            except Exception as e:
                config.log(f"MIK automático: {e!r}")
            time.sleep(300)

    def rb_unkeep(self, pid):
        """Vuelve a sincronizar esa playlist desde su plataforma (deja de mandar Rekordbox)."""
        with config.CFG_LOCK:  # leer-cambiar-escribir sin que otro hilo se meta en medio
            self._cfg["rb_keep"] = [p for p in self._cfg.get("rb_keep") or [] if p != pid]
        config.save(self._cfg)
        return {"ok": True, "keep": self._cfg["rb_keep"]}

    # ---------- canciones perdidas en Rekordbox ----------
    def _rb_moves(self):
        """Todo lo que BrainOrder movió (Historial), para seguir a cada archivo hasta donde está hoy."""
        import rb_perdidas
        moves = {}
        for op in sorted(historial.all_ops(), key=lambda o: o.get("time") or ""):
            pairs = op.get("moves") or []
            if op.get("undone"):
                pairs = [(b, a) for a, b in reversed(pairs)]  # se deshizo: volvieron a su lugar
            for a, b in pairs:
                moves[rb_perdidas._key(a)] = rb_perdidas._key(b)
        return moves

    def _rb_kept(self):
        """{archivo apartado en _duplicados: la copia que se quedó} según lo que anotaron Organizar y Unificar."""
        import rb_perdidas
        out = {}
        for op in sorted(historial.all_ops(), key=lambda o: o.get("time") or ""):
            if op.get("undone"):
                continue
            for loc, keeper in (op.get("dup_of") or {}).items():
                out[rb_perdidas._key(loc)] = keeper
        return out

    def _rb_lost_roots(self, tracks_paths=()):
        """Dónde buscar las canciones: tus carpetas de Ajustes y las carpetas donde vive tu colección."""
        roots = [self._cfg.get("dest_root"), self._cfg.get("inbox")] + list(self._cfg.get("library_roots") or [])
        home = Path.home()
        tops = set()
        for p in tracks_paths:
            q = Path(plataforma.native(p))
            try:
                rel = q.relative_to(home)
                if len(rel.parts) >= 3:
                    tops.add(str(home / rel.parts[0] / rel.parts[1]))
            except ValueError:
                parts = q.parts
                if len(parts) >= 4 and parts[1] == "Volumes":
                    tops.add(str(Path(*parts[:4])))
        roots += sorted(tops)
        out = []
        for r in sorted({plataforma.path_key(os.path.abspath(r)) for r in roots if r and os.path.isdir(r)}, key=len):
            if not any(r.startswith(x.rstrip(os.sep) + os.sep) for x in out):
                out.append(r)
        return out

    def _rb_lost_scan(self, with_disk=True):
        import rb_perdidas
        path = rekordbox_sync.RB_DIR / "master.db"
        if not path.exists():
            raise rekordbox_sync.RekordboxError("No encontré la librería de Rekordbox en este computador.")

        def run(con):
            disk = None
            if with_disk:
                tracks, _ = rb_perdidas.read_tracks(con)
                roots = self._rb_lost_roots([t["path"] for t in tracks if t.get("path")])
                self._progress("Buscando tus canciones en el disco…")
                disk = rb_perdidas.disk_index(roots)
            self._progress("Comparando con tu colección de Rekordbox…")
            return rb_perdidas.scan(con, disk=disk, moves=self._rb_moves(), duration=biblioteca.duration,
                                    kept=self._rb_kept())
        try:
            con = rekordbox_sync.connect_ro()
        except Exception as e:
            config.log(f"Perdidas: lectura directa falló ({e!r}); uso una copia")
            con = None
        if con is not None:
            try:
                return run(con)
            finally:
                con.close()
        import shutil
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="brainorder-lost-"))
        try:
            for suf in ("", "-wal", "-shm"):
                f = path.with_name("master.db" + suf)
                if f.exists():
                    shutil.copy2(f, tmp / ("master.db" + suf))
            con = rekordbox_sync.connect_ro(tmp / "master.db")
            try:
                return run(con)
            finally:
                con.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def rb_lost(self):
        """Canciones perdidas en Rekordbox (y las que apuntan a _duplicados) y dónde está cada una ahora."""
        def run():
            import rb_perdidas
            self._progress("Buscando canciones perdidas en Rekordbox…")
            res = self._rb_lost_scan()
            try:
                res["rescue"] = self._rescue_scan()
            except Exception as e:
                config.log(f"rescate de _duplicados: {e!r}")
                res["rescue"] = []
            res["summary"] = rb_perdidas.summary(res["items"])
            res["in_playlists"] = sum(1 for x in res["items"] if x["pids"])
            res["rekordbox_running"] = rekordbox_sync.rekordbox_running()
            biblioteca.save_durations()
            self._progress("Listo.", 1)
            return res
        return self._task(run, "rb_lost", "Revisar perdidas en Rekordbox")

    # ---------- USB para tocar ----------
    def _usb_vol(self, root):
        """La memoria tiene que seguir conectada y ser una de las que se ofrecen (nunca otra carpeta del disco)."""
        import usb
        v = next((v for v in usb.volumes(self._usb_skip()) if v["root"] == root), None)
        if v is None:
            raise usb.UsbError("Esa USB ya no está conectada.")
        if not v["ok"]:
            raise usb.UsbError(v["warn"])
        return v

    def _usb_skip(self):
        return [self._cfg.get("dest_root"), str(config.SUPPORT_DIR), str(rekordbox_sync.RB_DIR)]

    def _usb_lib(self):
        import usb
        folder = self._cfg.get("rekordbox_folder") or "BrainOrder"
        return self._rb_read(lambda con: usb.read_library(con, folder, skip=(self.GRID_NAME,)), tag="usb")

    def _usb_plan(self, root, sel, lib=None):
        import usb
        import usb_ajustes as AJ
        o, src = self._usb_opts(), AJ.source()
        extra = {"src": src if o["settings"] else None,
                 "logo": o["logo"] + AJ.logo_key(src) if o["logo"] and src["image"] else ""}
        return usb.plan(lib or self._usb_lib(), root, self._cfg.get("dest_root"), rekordbox_sync.RB_DIR / "share",
                        sel, progress=self._progress, extra=extra)

    def _usb_opts(self):
        import usb_ajustes as AJ
        o = self._cfg.get("usb_opts") or {}
        return {"settings": bool(o.get("settings", True)), "logo": o.get("logo") if o.get("logo") in AJ.MODES else ""}

    def usb_extras(self, opts=None):
        """Ajustes del equipo y tu imagen, como los tienes en Rekordbox. opts: cambia lo que se pasa a la USB."""
        import usb_ajustes as AJ
        try:
            if opts:
                with config.CFG_LOCK:
                    self._cfg["usb_opts"] = {**self._usb_opts(), **{k: opts[k] for k in ("settings", "logo") if k in opts}}
                    self._cfg["usb_opts"] = self._usb_opts()
                    config.save(self._cfg)
            src = AJ.source()
            return {"ok": True, "opts": self._usb_opts(), "found": bool(src["files"]), "table": AJ.table(src),
                    "bad": src["bad"], "image": AJ.preview(src), "own": src["own"]}
        except Exception as e:
            config.log(f"usb_extras: {e!r}")
            return {"ok": False, "error": "No pude leer los ajustes de Rekordbox."}

    @staticmethod
    def _usb_view(pl, lib):
        name = lambda c: " - ".join(x for x in (lib["tracks"][c]["artist"], lib["tracks"][c]["title"]) if x)  # noqa: E731
        out = {k: len(pl[k]) for k in ("items", "copy", "move", "anlz", "edited", "gone", "only_usb", "missing", "alien")}
        out.update({k: pl[k] for k in ("add", "free", "plain", "known", "when", "lists", "changes", "broken", "sets")})
        out["fits"] = pl["add"] + 50 * 1024 * 1024 <= pl["free"]
        out["size"] = sum(x["s"] for x in pl["items"].values())
        out["alien_names"] = pl["alien"][:30]
        out["missing_names"] = [name(c) for c in pl["missing"][:50]]
        out["big"] = [name(c) for c in pl["big"][:20]]
        return out

    def usb_list(self):
        """Memorias conectadas (solo mira) y lo que recuerda BrainOrder de cada una."""
        import usb
        try:
            vols = usb.volumes(self._usb_skip())
            for v in vols:
                man = usb.load(v["root"]) if v["ok"] else None
                v.update(id=(man or {}).get("id"), when=(man or {}).get("when"))
                saved = (self._cfg.get("usb") or {}).get(v["id"] or "") or {}
                v["sel"] = saved.get("sel")
            return {"ok": True, "vols": vols}
        except Exception as e:
            config.log(f"usb_list: {e!r}")
            return {"ok": False, "error": "No pude revisar las memorias conectadas."}

    def usb_tree(self):
        """Tus carpetas y playlists de Rekordbox, en su orden, para elegir qué va."""
        def run():
            lib = self._usb_lib()
            return {"nodes": [{"id": n["id"], "parent": n["parent"], "name": n["name"], "folder": n["folder"],
                               "depth": len(n["trail"]), "n": len(lib["entries"].get(n["id"], []))} for n in lib["nodes"]]}
        return self._task(run, "usb_tree", "Leer playlists para la USB")

    def usb_plan(self, root, sel=None):
        """Qué cambiaría en la USB. No escribe nada."""
        def run():
            self._usb_vol(root)
            lib = self._usb_lib()
            return {"plan": self._usb_view(self._usb_plan(root, sel, lib), lib)}
        return self._task(run, "usb_plan", "Revisar la USB")

    def usb_sync(self, root, sel=None, replace=False, use_rb=False, use_set=False):
        """Pasa a la USB lo elegido: música, playlists, grillas, cues, carátulas y ajustes del equipo."""
        import usb
        import usb_ajustes as AJ

        def run():
            v = self._usb_vol(root)
            if rekordbox_sync.rekordbox_running():
                raise usb.UsbError("Rekordbox está abierto. Ciérralo para que no escriba en la USB al mismo tiempo.")
            self._usb_stop = False
            lib = self._usb_lib()
            opts, src = self._usb_opts(), AJ.source()
            mine = AJ.logo(src, opts["logo"])
            if opts["logo"] and src["image"] and not mine:
                raise usb.UsbError("No pude preparar tu imagen para las carátulas. Elige «No» en «Tu imagen como carátula» "
                                   "y vuelve a intentar.")
            pl = self._usb_plan(root, sel, lib)
            res = usb.run(lib, pl, root, rekordbox_sync.RB_DIR / "share", self._cfg.get("rekordbox_folder") or "BrainOrder",
                          v["name"], replace=bool(replace), use_rb=bool(use_rb), progress=self._progress,
                          stop=lambda: self._usb_stop, settings=src if opts["settings"] else None, use_set=bool(use_set),
                          logo=mine)
            with config.CFG_LOCK:
                mem = dict(self._cfg.get("usb") or {})
                mem[res["id"]] = {"name": v["name"], "sel": sel}
                self._cfg["usb"] = mem
                config.save(self._cfg)
            return {"result": res}
        return self._task(run, "usb_sync", "Pasar música a la USB", files=True)

    def usb_stop(self):
        self._usb_stop = True
        return {"ok": True}

    def usb_eject(self, root):
        import usb

        def run():
            with self._reg:
                if "usb_sync" in self._running:
                    raise usb.UsbError("Todavía estoy pasando música. Espera a que termine o dale Parar.")
            self._usb_vol(root)
            usb.eject(root)
            return {}
        return self._task(run, "usb_eject", "Expulsar la USB")

    # ---------- grillas dudosas en Rekordbox ----------
    _GRID_FILE = config.SUPPORT_DIR / "grillas.json"  # mediciones del audio: {id: {"sig", "m"}}
    GRID_NAME = "BrainOrder · Grillas por revisar"
    GRID_MAX = 250  # canciones a medir por vuelta (cada una tarda ~1-2 s)

    def _rb_read(self, fn, tag="grillas"):
        """Corre fn(con) sobre master.db en solo lectura (o sobre una copia si la lectura directa falla)."""
        path = rekordbox_sync.RB_DIR / "master.db"
        if not path.exists():
            raise rekordbox_sync.RekordboxError("No encontré la librería de Rekordbox en este computador.")
        try:
            con = rekordbox_sync.connect_ro()
        except Exception as e:
            config.log(f"{tag}: lectura directa falló ({e!r}); uso una copia")
            con = None
        if con is not None:
            try:
                return fn(con)
            finally:
                con.close()
        import shutil
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="brainorder-rb-"))
        try:
            for suf in ("", "-wal", "-shm"):
                f = path.with_name("master.db" + suf)
                if f.exists():
                    shutil.copy2(f, tmp / ("master.db" + suf))
            con = rekordbox_sync.connect_ro(tmp / "master.db")
            try:
                return fn(con)
            finally:
                con.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _grid_cache(self):
        try:
            data = json.loads(self._GRID_FILE.read_text("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _grid_cache_save(self, data):
        try:
            tmp = self._GRID_FILE.with_name("." + self._GRID_FILE.name + ".tmp")
            tmp.write_text(json.dumps(data), "utf-8")
            os.replace(tmp, self._GRID_FILE)
        except OSError as e:
            config.log(f"grillas: no pude guardar las mediciones: {e!r}")

    def _grid_tracks(self):
        import grillas
        return self._rb_read(lambda con: grillas.read_collection(con, rekordbox_sync.RB_DIR / "share"))

    def _grid_data(self, tracks=None):
        import armonia
        import grillas
        if tracks is None:
            self._progress("Leyendo las grillas de Rekordbox…", 0.02)
            tracks = self._grid_tracks()
        oks = self._cfg.get("grid_ok") or {}
        cache = self._grid_cache()
        calib = grillas.calibration([(os.path.splitext(t["path"])[1].lower(), cache[t["id"]]["m"])
                                     for t in tracks if t["id"] in cache and cache[t["id"]].get("sig") == t["sig"]])
        items, hidden, measured, n = [], 0, 0, len(tracks)
        for i, t in enumerate(tracks):
            if i % 250 == 0:
                self._progress(f"Revisando grillas {i}/{n}…", 0.05 + 0.9 * i / max(1, n))
            try:
                mik = armonia.info(plataforma.native(t["path"])).get("bpm")
            except Exception:
                mik = None
            why = grillas.check(t, mik)
            c = cache.get(t["id"])
            audio = None
            if c and c.get("sig") == t["sig"]:
                measured += 1
                m = c.get("m") or {}
                aw = grillas.audio_reasons(m, os.path.splitext(t["path"])[1].lower(), calib)
                why += aw
                audio = "err" if m.get("err") else "unclear" if m.get("unclear") else "issue" if aw else "ok"
            if not why:
                continue
            if oks.get(t["id"]) == t["sig"]:
                hidden += 1
                continue
            it = grillas.item(t, why, mik)
            it["audio"] = audio
            items.append(it)
        try:
            armonia.save()
        except Exception:
            pass
        items.sort(key=lambda x: (-x["sev"], x["artist"].lower(), x["title"].lower()))
        dec = grillas.decoder()
        with_grid = sum(1 for t in tracks if t["grid"])
        return {"items": items, "total": n, "hidden": hidden, "measured": measured,
                "to_measure": max(0, with_grid - measured),
                "summary": grillas.summary(items), "calib": calib, "decoder": dec[0] if dec else None,
                "rekordbox_running": rekordbox_sync.rekordbox_running(), "playlist": self.GRID_NAME}

    def grid_scan(self):
        """Grillas dudosas: canciones de Rekordbox cuyo BPM o grilla probablemente están mal (solo lee)."""
        def run():
            res = self._grid_data()
            self._progress("Listo.", 1)
            return res
        return self._task(run, "grid_scan", "Revisar grillas de Rekordbox")

    def grid_audio(self, ids=None, every=False):
        """Mide en el audio dónde caen los kicks respecto a la grilla (de a GRID_MAX por vuelta).
        ids: esas canciones; every=True: toda la colección que aún no está medida."""
        want = [str(i) for i in dict.fromkeys(ids or [])]

        def run():
            import grillas
            dec = grillas.decoder()
            if dec is None:
                raise rekordbox_sync.RekordboxError(
                    "Para medir el audio necesito ffmpeg y no lo encontré en este computador "
                    "(en Mac no hace falta: se usa el del sistema).")
            self._progress("Leyendo las grillas de Rekordbox…", 0.01)
            tracks = self._grid_tracks()
            by = {t["id"]: t for t in tracks}
            cache = self._grid_cache()
            pool = [t["id"] for t in tracks] if every else want
            todo = [by[i] for i in pool if i in by and by[i]["grid"]
                    and (cache.get(i) or {}).get("sig") != by[i]["sig"]]
            left = max(0, len(todo) - self.GRID_MAX)
            todo = todo[:self.GRID_MAX]
            for k, t in enumerate(todo, 1):
                self._progress(f"Midiendo {k}/{len(todo)}: {t['artist']} – {t['title']}"[:140], 0.9 * k / max(1, len(todo)))
                m = grillas.measure(plataforma.native(t["path"]), t["grid"], dec)
                cache[t["id"]] = {"sig": t["sig"], "m": m}
                if k % 20 == 0:
                    self._grid_cache_save(cache)
            self._grid_cache_save(cache)
            res = self._grid_data(tracks)
            res.update(just_measured=len(todo), left=left)
            self._progress("Listo.", 1)
            return res
        return self._task(run, "grid_audio", "Medir grillas en el audio")

    def grid_ok(self, marks, ok=True):
        """«Está bien»: oculta esas canciones (marks = [{id, sig}]) mientras su grilla no cambie."""
        cur = dict(self._cfg.get("grid_ok") or {})
        for x in marks or []:
            if not isinstance(x, dict) or not x.get("id"):
                continue
            if ok:
                cur[str(x["id"])] = x.get("sig") or ""
            else:
                cur.pop(str(x["id"]), None)
        self._cfg["grid_ok"] = cur
        config.save(self._cfg)
        return {"ok": True, "hidden": len(cur)}

    def grid_show_hidden(self):
        """Vuelve a mostrar todas las que marcaste como «Está bien»."""
        self._cfg["grid_ok"] = {}
        config.save(self._cfg)
        return {"ok": True}

    def grid_playlist(self, ids):
        """Playlist «BrainOrder · Grillas por revisar» en Rekordbox con esas canciones (reemplaza la anterior).
        Solo arma la playlist: no toca las canciones, sus grillas ni sus cues."""
        ids = [str(i) for i in dict.fromkeys(ids or [])]

        def run():
            if not ids:
                return {"added": 0}
            try:
                from pyrekordbox import MasterDatabase as Rekordbox6Database
            except ImportError:
                from pyrekordbox import Rekordbox6Database
            if rekordbox_sync.rekordbox_running():
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo y vuelve a intentarlo.")
            self._progress("Respaldando la librería de Rekordbox…", 0.1)
            bk = rekordbox_sync.backup()
            db = Rekordbox6Database(path=rekordbox_sync.RB_DIR / "master.db")
            added = 0
            try:
                pl = rekordbox_sync._find_child(db, "root", self.GRID_NAME, 0)
                if pl is None:
                    pl = db.create_playlist(self.GRID_NAME)
                else:
                    for song in list(pl.Songs):
                        db.remove_from_playlist(pl, song)
                for k, i in enumerate(ids, 1):
                    if k % 100 == 0:
                        self._progress(f"Rekordbox: {k}/{len(ids)}", 0.2 + 0.7 * k / len(ids))
                    c = db.get_content(ID=i)
                    if c is not None:
                        db.add_to_playlist(pl, c)
                        added += 1
                db.commit()
            except Exception as e:
                try:
                    db.rollback()
                except Exception:
                    pass
                config.log(f"grillas: playlist en Rekordbox: {e!r}")
                raise rekordbox_sync.RekordboxError(f"No pude crear la playlist en Rekordbox (no se guardó nada): {e}")
            finally:
                try:
                    db.close()
                except Exception:
                    pass
            config.log(f"Grillas por revisar: {added} canciones en Rekordbox (respaldo {bk.name})")
            self._progress("Listo.", 1)
            return {"added": added, "backup": bk.name, "name": self.GRID_NAME}
        return self._task(run, "grid_playlist", "Playlist de grillas en Rekordbox", files=True)

    # ---------- cues corridos: ponerlos sobre la grilla (solo base de datos) ----------
    def _rb_db_open(self):
        try:
            from pyrekordbox import MasterDatabase as DB
        except ImportError:
            from pyrekordbox import Rekordbox6Database as DB
        return DB(path=rekordbox_sync.RB_DIR / "master.db")

    def cue_fix(self, ids):
        """ids: canciones con los cues corridos igual respecto a la grilla («cues» en Grillas dudosas). Con Rekordbox
        cerrado y respaldo: cada cue corrido queda justo sobre su tiempo y los demás se corren lo mismo
        (cues_fix.plan). Solo djmdCue + contentCue; la grilla no se toca. Se puede deshacer (cue_fix_undo)."""
        from datetime import datetime
        import cues_fix
        import grillas
        import mik_dj
        import mik_rekordbox
        import pyrekordbox.masterdb.models as M
        want = [str(i) for i in dict.fromkeys(ids or [])]

        def run():
            if rekordbox_sync.rekordbox_running():
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo y dale otra vez al botón.")
            share = rekordbox_sync.RB_DIR / "share"
            db = self._rb_db_open()
            undo, done, skipped, moved = [], 0, [], 0
            try:
                for k, cid in enumerate(want, 1):
                    if k % 200 == 0:
                        self._progress(f"Revisando cues {k}/{len(want)}…", 0.05 + 0.6 * k / len(want))
                    content = db.get_content(ID=cid)
                    if content is None:
                        skipped.append({"id": cid, "why": "no está en la colección"})
                        continue
                    grid = grillas.read_grid(share, content.AnalysisDataPath) if content.AnalysisDataPath else []
                    rows = [c for c in db.query(M.DjmdCue).filter(M.DjmdCue.ContentID == content.ID).all()
                            if not (c.rb_local_deleted or 0)]
                    med, ch = cues_fix.plan(grid, [(c.ID, c.InMsec, c.OutMsec) for c in rows])
                    if not ch:
                        skipped.append({"id": cid, "why": "los cues no están corridos igual"})
                        continue
                    byid = {c.ID: c for c in rows}
                    path = content.FolderPath or ""
                    flac = path.lower().endswith(".flac")
                    upd, ok = [], True
                    for qid, a, b in ch:
                        c = byid[qid]
                        old = {"id": c.ID, "InMsec": c.InMsec, "InFrame": c.InFrame, "OutMsec": c.OutMsec,
                               "OutFrame": c.OutFrame, "InPointSeekInfo": c.InPointSeekInfo,
                               "OutPointSeekInfo": c.OutPointSeekInfo}
                        new = {"InMsec": a, "InFrame": a * 150 // 1000}
                        if b is not None and b != c.OutMsec:
                            new.update({"OutMsec": b, "OutFrame": b * 150 // 1000})
                        if flac and c.InPointSeekInfo:
                            seek = mik_dj.flac_seek_info(path, a)
                            if not seek:
                                ok = False
                                break
                            new["InPointSeekInfo"] = seek
                        upd.append((c, old, new))
                    if not ok:
                        skipped.append({"id": cid, "why": "FLAC: no pude ubicar el cue"})
                        continue
                    now = datetime.now()
                    for c, old, new in upd:
                        for key, val in new.items():
                            setattr(c, key, val)
                        c.updated_at = now
                        undo.append({"content": cid, **old})
                    mik_rekordbox.rebuild_content_cue(db, content)
                    done += 1
                    moved += len(upd)
                if not done:
                    db.rollback()
                    return {"done": 0, "cues": 0, "skipped": skipped}
                self._progress("Respaldando la librería de Rekordbox…", 0.7)
                bk = rekordbox_sync.backup()
                stamp = time.strftime("%Y%m%d-%H%M%S")
                bdir = Path(config.SUPPORT_DIR) / "respaldos" / f"cues-{stamp}"
                n = 1
                while bdir.exists():
                    n += 1
                    bdir = Path(config.SUPPORT_DIR) / "respaldos" / f"cues-{stamp}-{n}"
                bdir.mkdir(parents=True)
                (bdir / "manifest.json").write_text(json.dumps({"db_backup": bk.name, "at": time.time(),
                                                                "cues": undo}, ensure_ascii=False), "utf-8")
                self._progress("Guardando en Rekordbox…", 0.85)
                db.commit()
            except rekordbox_sync.RekordboxError:
                raise
            except Exception as e:
                try:
                    db.rollback()
                except Exception:
                    pass
                raise rekordbox_sync.RekordboxError(f"No pude mover los cues (no se guardó nada): {e}")
            finally:
                try:
                    db.close()
                except Exception:
                    pass
            self._cfg["cue_fix_last"] = {"dir": str(bdir), "n": done, "cues": moved, "at": time.time()}
            config.save(self._cfg)
            config.log(f"Cues sobre la grilla: {done} canciones, {moved} cues; respaldo {bdir}")
            self._progress("Listo.", 1)
            return {"done": done, "cues": moved, "skipped": skipped, "backup": str(bdir)}
        return self._task(run, "cue_fix", "Poner los cues sobre la grilla")

    def cue_fix_state(self):
        last = self._cfg.get("cue_fix_last")
        if last and not (Path(last.get("dir", "")) / "manifest.json").exists():
            last = None
        return {"ok": True, "last": last}

    def cue_fix_undo(self):
        from datetime import datetime
        import mik_rekordbox
        import pyrekordbox.masterdb.models as M
        last = self._cfg.get("cue_fix_last") or {}
        bdir = Path(last.get("dir") or "")

        def run():
            mf = bdir / "manifest.json"
            if not mf.exists():
                raise rekordbox_sync.RekordboxError("No encuentro el respaldo de la última corrección de cues.")
            if rekordbox_sync.rekordbox_running():
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo y dale otra vez.")
            m = json.loads(mf.read_text("utf-8"))
            rekordbox_sync.backup()
            db = self._rb_db_open()
            try:
                touched = set()
                now = datetime.now()
                for o in m["cues"]:
                    c = db.query(M.DjmdCue).filter(M.DjmdCue.ID == o["id"]).first()
                    if c is None:
                        continue
                    for key in ("InMsec", "InFrame", "OutMsec", "OutFrame", "InPointSeekInfo", "OutPointSeekInfo"):
                        setattr(c, key, o[key])
                    c.updated_at = now
                    touched.add(o["content"])
                for cid in touched:
                    content = db.get_content(ID=cid)
                    if content is not None:
                        mik_rekordbox.rebuild_content_cue(db, content)
                db.commit()
            except Exception as e:
                try:
                    db.rollback()
                except Exception:
                    pass
                raise rekordbox_sync.RekordboxError(f"No pude deshacer (no se cambió nada): {e}")
            finally:
                try:
                    db.close()
                except Exception:
                    pass
            self._cfg["cue_fix_last"] = None
            config.save(self._cfg)
            config.log(f"Cues sobre la grilla: deshecho ({len(touched)} canciones) desde {bdir}")
            return {"undone": len(touched)}
        return self._task(run, "cue_fix", "Deshacer los cues")

    # ---------- corregir BPM al doble DIRECTO en Rekordbox (un botón, sin importar nada) ----------
    def bpm_fix(self, items):
        """items: ids (BPM al doble) o [{id, f}] con f = 0.5 (al doble -> ÷2) o 2 (a la mitad -> ×2).
        Con Rekordbox cerrado: respalda master.db y los ANLZ, corrige la grilla en el .DAT (PQTZ) y el .EXT (PQT2),
        y en master.db el BPM y el md5/tamaño de esos archivos. También arregla las que ya tienen la grilla bien
        pero la columna BPM al doble o a la mitad. Se puede deshacer (bpm_fix_undo)."""
        import anlz_bpm
        import grillas
        fac = {}
        for it in items or []:
            if isinstance(it, dict):
                try:
                    f = float(it.get("f") or 0)
                except (TypeError, ValueError):
                    continue
                if it.get("id") and f in (0.5, 2.0):
                    fac[str(it["id"])] = 0.5 if f == 0.5 else 2
            elif it:
                fac[str(it)] = 0.5
        want = list(fac)

        def run():
            if rekordbox_sync.rekordbox_running():
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo y dale otra vez al botón.")
            share = rekordbox_sync.RB_DIR / "share"
            self._progress("Leyendo tu colección de Rekordbox…", 0.03)

            def q(con):
                rows = con.execute("""SELECT ID, AnalysisDataPath, BPM FROM djmdContent
                    WHERE COALESCE(rb_local_deleted, 0) = 0 AND AnalysisDataPath IS NOT NULL""").fetchall()
                return {str(i): (a, int(b or 0)) for i, a, b in rows}
            info = self._rb_read(q, "bpm")
            plan, skipped = [], []
            for i in want:
                if i not in info:
                    skipped.append({"id": i, "why": "no está en la colección"})
                    continue
                anlz, bpm = info[i]
                dat = share / str(anlz).replace("\\", "/").strip("/")
                ext = dat.with_suffix(".EXT")
                try:
                    d0 = dat.read_bytes()
                    e0 = ext.read_bytes() if ext.exists() else None
                    d1, e1, new_bpm, n = anlz_bpm.fix(d0, e0, fac[i])
                except (OSError, anlz_bpm.AnlzError) as e:
                    skipped.append({"id": i, "why": str(e)})
                    continue
                plan.append({"id": i, "anlz": anlz, "dat": dat, "ext": ext if e1 is not None else None,
                             "d0": d0, "e0": e0, "d1": d1, "e1": e1, "bpm0": bpm, "bpm1": int(round(new_bpm * 100))})
            # las que ya tienen la grilla bien pero la columna BPM al doble (p. ej. la canción de la prueba)
            col = []
            for t in self._grid_tracks():
                gb = grillas.grid_bpm(t["grid"]) if t["grid"] else 0
                if gb and t["id"] not in fac and t["db_bpm"] and (abs(t["db_bpm"] - 2 * gb) < 0.6
                                                                  or abs(t["db_bpm"] - gb / 2) < 0.3):
                    col.append({"id": t["id"], "bpm1": int(round(gb * 100)), "bpm0": int(round(t["db_bpm"] * 100))})
            if not plan and not col:
                return {"done": 0, "col": 0, "skipped": skipped}
            self._progress("Respaldando la librería de Rekordbox…", 0.15)
            bk = rekordbox_sync.backup()
            stamp = time.strftime("%Y%m%d-%H%M%S")
            bdir = Path(config.SUPPORT_DIR) / "respaldos" / f"bpm-{stamp}"
            k = 1
            while bdir.exists():  # nunca encima de un respaldo anterior
                k += 1
                bdir = Path(config.SUPPORT_DIR) / "respaldos" / f"bpm-{stamp}-{k}"
            for p in plan:  # respaldo de los ANLZ antes de tocar nada
                rel = str(p["anlz"]).replace("\\", "/").strip("/")
                dst = bdir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(p["d0"])
                if p["ext"] is not None:
                    dst.with_suffix(".EXT").write_bytes(p["e0"])
            manifest = {"db_backup": bk.name, "at": time.time(),
                        "items": [{"id": p["id"], "anlz": p["anlz"], "ext": p["ext"] is not None, "f": fac[p["id"]],
                                   "bpm0": p["bpm0"], "bpm1": p["bpm1"]} for p in plan],
                        "col": col}
            bdir.mkdir(parents=True, exist_ok=True)
            (bdir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
            written = []
            try:
                for k, p in enumerate(plan, 1):
                    if k % 50 == 0:
                        self._progress(f"Corrigiendo grillas {k}/{len(plan)}…", 0.2 + 0.5 * k / len(plan))
                    for path, data in ((p["dat"], p["d1"]), (p["ext"], p["e1"])):
                        if path is None:
                            continue
                        tmp = path.with_name(path.name + ".brainorder.tmp")
                        tmp.write_bytes(data)
                        os.replace(tmp, path)
                        written.append((path, p["d0"] if path == p["dat"] else p["e0"]))
                self._progress("Guardando el BPM en Rekordbox…", 0.75)
                self._bpm_db_write([(p["id"], p["bpm1"]) for p in plan] + [(c["id"], c["bpm1"]) for c in col],
                                   [(p["anlz"], p["d1"], p["e1"]) for p in plan])
            except Exception as e:
                for path, old in written:  # sin cambios a medias: los ANLZ vuelven a como estaban
                    try:
                        path.write_bytes(old)
                    except OSError:
                        pass
                config.log(f"BPM directo: falló y se deshizo: {e!r}")
                raise rekordbox_sync.RekordboxError(f"No pude corregir el BPM (no quedó nada cambiado): {e}")
            self._cfg["bpm_fix_last"] = {"dir": str(bdir), "n": len(plan), "col": len(col), "at": time.time()}
            config.save(self._cfg)
            nh = sum(1 for p in plan if fac[p["id"]] == 2)
            config.log(f"BPM directo: {len(plan) - nh} grillas ÷2, {nh} ×2 + {len(col)} columnas BPM; respaldo {bdir}")
            self._progress("Listo.", 1)
            return {"done": len(plan), "halved": len(plan) - nh, "doubled": nh, "col": len(col), "skipped": skipped,
                    "backup": str(bdir)}
        return self._task(run, "bpm_fix", "Corregir BPM al doble / a la mitad en Rekordbox")

    def _bpm_db_write(self, bpms, files):
        """bpms [(id, BPM×100)]; files [(AnalysisDataPath, bytes .DAT, bytes .EXT o None)] -> master.db."""
        import hashlib
        try:
            from pyrekordbox import MasterDatabase as DB
        except ImportError:
            from pyrekordbox import Rekordbox6Database as DB
        from sqlalchemy import text
        db = DB(path=rekordbox_sync.RB_DIR / "master.db")
        try:
            for cid, bpm in bpms:
                c = db.get_content(ID=cid)
                if c is not None:
                    c.BPM = int(bpm)
            for anlz, d, e in files:
                base = "/" + str(anlz).replace("\\", "/").strip("/")
                for path, data in ((base, d), (base[:-4] + ".EXT", e)):
                    if data is None:
                        continue
                    db.session.execute(text("UPDATE contentFile SET Hash = :h, Size = :s WHERE Path = :p"),
                                       {"h": hashlib.md5(data).hexdigest(), "s": len(data), "p": path})
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            raise
        finally:
            try:
                db.close()
            except Exception:
                pass

    def bpm_fix_state(self):
        last = self._cfg.get("bpm_fix_last")
        if last and not (Path(last.get("dir", "")) / "manifest.json").exists():
            last = None
        return {"ok": True, "last": last}

    def bpm_fix_undo(self):
        """Deja como estaban las canciones de la última corrección directa (grillas, BPM y md5)."""
        last = self._cfg.get("bpm_fix_last") or {}
        bdir = Path(last.get("dir") or "")

        def run():
            mf = bdir / "manifest.json"
            if not mf.exists():
                raise rekordbox_sync.RekordboxError("No encuentro el respaldo de la última corrección.")
            if rekordbox_sync.rekordbox_running():
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo y dale otra vez.")
            m = json.loads(mf.read_text("utf-8"))
            share = rekordbox_sync.RB_DIR / "share"
            rekordbox_sync.backup()
            files = []
            for it in m["items"]:
                rel = str(it["anlz"]).replace("\\", "/").strip("/")
                d = (bdir / rel).read_bytes()
                e = (bdir / rel).with_suffix(".EXT").read_bytes() if it.get("ext") else None
                dst = share / rel
                dst.write_bytes(d)
                if e is not None:
                    dst.with_suffix(".EXT").write_bytes(e)
                files.append((it["anlz"], d, e))
            self._bpm_db_write([(it["id"], it["bpm0"]) for it in m["items"]] +
                               [(c["id"], c["bpm0"]) for c in m.get("col", [])], files)
            self._cfg["bpm_fix_last"] = None
            config.save(self._cfg)
            config.log(f"BPM directo: deshecho ({len(m['items'])} canciones) desde {bdir}")
            return {"undone": len(m["items"])}
        return self._task(run, "bpm_fix", "Deshacer la corrección de BPM")

    # ---------- corregir BPM al doble / a la mitad (XML que importa Rekordbox) ----------
    def bpm_xml_build(self, items):
        """items [{id, f}] (f = 0.5 si el BPM está al doble, 2 si está a la mitad). Un botón:
        lee esas canciones de tu colección (solo lectura), arma «BrainOrder · BPM corregido.xml» con el BPM y la
        grilla corregidos (y sus cues, tags, key… como están) y, si Rekordbox está cerrado, lo deja elegido como
        «rekordbox xml» en sus preferencias. Falta solo «Importar a la colección» dentro de Rekordbox (es Rekordbox
        quien reescribe su propio análisis; desde fuera no se puede escribir la grilla sin riesgo)."""
        import bpm_xml
        factors = {}
        for it in items or []:
            try:
                f = float(it.get("f") or 0)
            except (TypeError, ValueError):
                continue
            if it.get("id") and f in (0.5, 2.0):
                factors[str(it["id"])] = 0.5 if f == 0.5 else 2

        def run():
            if not factors:
                return {"done": 0, "skipped": []}
            self._progress("Leyendo tu colección de Rekordbox…", 0.1)
            share = rekordbox_sync.RB_DIR / "share"
            tracks = self._rb_read(lambda con: bpm_xml.db_tracks(con, share, list(factors)), "bpm")
            self._progress("Armando el XML con las grillas corregidas…", 0.6)
            out = Path(config.SUPPORT_DIR) / bpm_xml.OUT_NAME
            res = bpm_xml.build_from_db(tracks, factors, out)
            res["skipped"] = [{"path": p, "why": w} for p, w in res["skipped"]]
            res["missing"] = len(factors) - res["done"] - len(res["skipped"])
            res["rekordbox_running"] = rekordbox_sync.rekordbox_running()
            res["pref"] = []
            if not res["rekordbox_running"]:
                try:
                    res["pref"] = bpm_xml.set_xml_pref(out, bpm_xml.settings_files())
                except Exception as e:
                    config.log(f"BPM corregido: no pude poner el XML en las preferencias de Rekordbox: {e!r}")
            self._cfg["bpm_xml_last"] = {"out": res["out"], "done": res["done"], "at": time.time()}
            config.save(self._cfg)
            config.log(f"BPM corregido: XML con {res['done']} canciones en {res['out']}; "
                       f"preferencia de Rekordbox {'puesta' if res['pref'] else 'NO puesta'}; "
                       f"{len(res['skipped'])} saltadas")
            self._progress("Listo.", 1)
            return res
        return self._task(run, "bpm_xml", "Corregir BPM al doble / a la mitad")

    def _rb_track_paths(self):
        try:
            con = rekordbox_sync.connect_ro()
            try:
                import rb_perdidas
                tracks, _ = rb_perdidas.read_tracks(con)
            finally:
                con.close()
        except Exception:
            tracks = []
        return [t["path"] for t in tracks if t.get("path")]

    def _rescue_scan(self, rb_paths=None):
        import rescate
        if rb_paths is None:
            rb_paths = self._rb_track_paths()
        roots = self._rb_lost_roots(rb_paths)
        self._progress("Buscando canciones que solo están en _duplicados…")
        names = [p["name"] for p in self._analysis() or []]
        return rescate.scan(roots, self._cfg["dest_root"], historial.all_ops(), biblioteca.duration, names)

    # ---------- vaciar _duplicados ----------
    def _dup_clean_scan(self):
        """Todo lo que hay en tus carpetas _duplicados, separado en:
          ok   -> tiene otra copia en tu música y ningún programa de DJ lo usa: se puede mandar a la Papelera
          only -> es la ÚNICA copia (va a «Recuperar», nunca a la Papelera)
          used -> Rekordbox / Traktor / Serato / Engine lo usan desde _duplicados (repáralo antes en «Perdidas»)"""
        import rescate
        import dj_playlists as DJ
        rb_paths = self._rb_track_paths()
        roots = self._rb_lost_roots(rb_paths)
        self._progress("Revisando tus carpetas _duplicados…", 0.1)
        _, inside, _ = rescate._walk(roots)
        if not inside:
            return {"items": [], "ok": 0, "only": 0, "used": 0, "bytes": 0}
        only = {plataforma.path_key(x["path"]) for x in self._rescue_scan(rb_paths)}
        self._progress("Mirando si tus programas de DJ usan alguna…", 0.7)
        used = {}
        for p in rb_paths:
            used.setdefault(plataforma.path_key(plataforma.native(p)), "Rekordbox")
        for prog in DJ.enabled_programs(self._cfg):
            if prog == "rekordbox":
                continue
            for v in (DJ.read(self._cfg, prog) or {}).values():
                for p in v.get("paths") or []:
                    used.setdefault(plataforma.path_key(p), DJ.LABELS.get(prog, prog))
        items = []
        for f in inside:
            k = plataforma.path_key(f["path"])
            state = "only" if k in only else "used" if k in used else "ok"
            items.append({"path": f["path"], "size": f["size"], "state": state, **({"by": used[k]} if state == "used" else {})})
        items.sort(key=lambda x: ({"ok": 0, "used": 1, "only": 2}[x["state"]], x["path"].lower()))
        cnt = {k: sum(1 for x in items if x["state"] == k) for k in ("ok", "only", "used")}
        return {"items": items, **cnt, "bytes": sum(x["size"] for x in items if x["state"] == "ok")}

    def dup_clean_scan(self):
        """Qué se puede mandar a la Papelera de tus carpetas _duplicados (solo lee)."""
        def run():
            res = self._dup_clean_scan()
            self._progress("Listo.", 1)
            return res
        return self._task(run, "dup_clean_scan", "Revisar _duplicados")

    def dup_clean(self, paths):
        """Manda a la Papelera las que tienen otra copia y nadie usa (se vuelve a comprobar justo antes).
        Nunca la única copia ni lo que usa un programa de DJ. Se puede recuperar desde la Papelera."""
        want = {plataforma.path_key(p) for p in paths or []}

        def run():
            import accesos
            import rescate
            scan = self._dup_clean_scan()
            todo = [x["path"] for x in scan["items"] if x["state"] == "ok" and plataforma.path_key(x["path"]) in want]
            skipped = sum(1 for x in scan["items"] if x["state"] != "ok" and plataforma.path_key(x["path"]) in want)
            self._progress(f"Mandando {len(todo)} a la Papelera…", 0.85)
            done, errors, freed = [], [], 0
            for p in todo:
                try:
                    size = os.path.getsize(p)
                    if accesos.to_trash([p], label=None):
                        done.append(p)
                        freed += size
                except Exception as e:
                    errors.append({"file": os.path.basename(p), "why": str(e)})
            # subcarpetas de _duplicados que quedaron vacías (no la carpeta _duplicados)
            for d in sorted({os.path.dirname(p) for p in done}, key=len, reverse=True):
                while rescate.DUP in Path(d).parts and Path(d).name != rescate.DUP:
                    try:
                        if any(not n.startswith(".") for n in os.listdir(d)):
                            break
                        for n in os.listdir(d):
                            os.remove(os.path.join(d, n))  # .DS_Store
                        os.rmdir(d)
                    except OSError:
                        break
                    d = os.path.dirname(d)
            config.log(f"Vaciar _duplicados: {len(done)} a la Papelera ({freed / 1e9:.2f} GB), "
                       f"{skipped} no se tocaron, {len(errors)} errores")
            self._progress("Listo.", 1)
            return {"trashed": len(done), "bytes": freed, "skipped": skipped, "errors": errors[:20]}
        return self._task(run, "dup_clean", "Vaciar _duplicados", files=True)

    def dup_rescue(self, paths):
        """Devuelve a su lugar las canciones que solo estaban en _duplicados (con Historial y Rekordbox)."""
        paths = set(paths or [])

        def run():
            todo = [x for x in self._rescue_scan() if x["path"] in paths]
            if not todo:
                return {"moved": 0, "skipped": []}
            ops = [(x["path"], str(Path(x["dest"]).parent), Path(x["dest"]).name) for x in todo]
            res = self._relocate_ops(ops, f"Recuperar {len(ops)} canción(es) de _duplicados")
            biblioteca.save_durations()
            analysis = self._build_analysis(light=True)
            return {"moved": res["moved"], "skipped": res["skipped"], "op_id": res.get("op_id"), "analysis": analysis}
        return self._task(run, "dup_rescue", "Recuperar de _duplicados")  # _relocate_ops toma el turno de archivos

    # ---------- buscar en la papelera ----------
    def _trash_matches(self, source="trash"):
        import papelera
        if source == "outside":
            self._progress("Revisando Descargas, Escritorio y otras carpetas de tu música…")
            trash = papelera.list_audio_dirs(papelera.outside_dirs(self._cfg))
        else:
            self._progress("Revisando la papelera…")
            trash = papelera.list_audio()
        lost = []
        if (rekordbox_sync.RB_DIR / "master.db").exists():
            try:
                lost = [x for x in self._rb_lost_scan(with_disk=False)["items"] if x["state"] == "lost"]
            except Exception as e:
                config.log(f"papelera: no pude leer Rekordbox: {e!r}")
        missing, seen = [], set()
        for pl in self._analysis() or []:
            if pl.get("pending") or pl.get("ignored"):
                continue
            for r in pl.get("tracks") or []:
                if r.get("status") != "missing" or not r.get("dest_dir"):
                    continue
                if r["id"] in seen:
                    next(m for m in missing if m["id"] == r["id"])["playlists"].append(pl["name"])
                    continue
                seen.add(r["id"])
                missing.append({**r, "playlists": [pl["name"]]})
        self._progress("Comparando con lo que te falta…")
        found = papelera.match(trash, lost, missing, biblioteca.duration)
        biblioteca.save_durations()
        return trash, found

    def trash_scan(self):
        """¿Hay en la papelera canciones perdidas en Rekordbox o que te faltan en tus playlists?"""
        def run():
            import papelera
            try:
                trash, found = self._trash_matches()
            except papelera.TrashError as e:
                return {"denied": True, "error_msg": str(e), "found": [], "total": 0}
            self._progress("Listo.", 1)
            return {"found": found, "total": len(trash)}
        return self._task(run, "trash_scan", "Buscar en la papelera")

    def _noplaylist_auto(self):
        """Carpetas «sin playlist» que se detectan solas (como «_Sin Playlist» dentro de tus carpetas de música)."""
        import re as _re
        out = []
        for root in [self._cfg.get("dest_root")] + list(self._cfg.get("library_roots") or []):
            try:
                for d in Path(root).iterdir():
                    if d.is_dir() and _re.sub(r"[^a-z]", "", d.name.lower()) in ("sinplaylist", "sinplaylists", "noplaylist"):
                        out.append(str(d))
            except (OSError, TypeError):
                pass
        return out

    NOPL_NAME = "_Sin Playlist"  # nombre de la carpeta de canciones sin playlist cuando la elige BrainOrder

    def _noplaylist_names(self):
        """Si no elegiste carpeta: la de canciones sin playlist se llama «_Sin Playlist». La que se detecta con otro
        nombre (p. ej. «_SIn Playlist») se renombra (rutas de tus programas de DJ corregidas y en el Historial); si no
        hay ninguna, se crea en tu carpeta de playlists. -> {renamed: [(antes, después)], pending: motivo o None}"""
        out = {"renamed": [], "pending": None}
        if self._cfg.get("noplaylist_dirs"):
            return out
        found = self._noplaylist_auto()
        if not found:
            root = Path(self._cfg.get("dest_root") or "")
            if root.is_dir():
                try:
                    (root / self.NOPL_NAME).mkdir(exist_ok=True)
                except OSError as e:
                    config.log(f"crear {self.NOPL_NAME}: {e!r}")
            return out
        todo = [Path(d) for d in found if Path(d).name != self.NOPL_NAME]
        if not todo:
            return out
        try:
            self._dj_precheck()
        except Exception as e:
            out["pending"] = str(e)
            return out
        for old in todo:
            new = old.parent / self.NOPL_NAME
            label = f"Renombrar «{old.name}» a «{self.NOPL_NAME}»"
            try:
                if new.exists() and not plataforma.same_file(old, new):
                    # ya hay otra «_Sin Playlist» al lado: lo de esta pasa a esa (nunca se pisa nada)
                    if self._move_folder(old, new, label):
                        out["renamed"].append((str(old), str(new)))
                    continue
                files = self._folder_files(old)
                if not self._files.acquire(timeout=600):
                    out["pending"] = "Hay otra tarea moviendo archivos. Vuelve a revisar en un momento."
                    return out
                try:
                    tmp = old.with_name(old.name + ".renombrando-brainorder")
                    os.rename(old, tmp)  # en dos pasos: así también cambia si solo cambian mayúsculas
                    try:
                        os.rename(tmp, new)
                    except OSError:
                        os.rename(tmp, old)
                        raise
                finally:
                    self._files.release()
                changes = {str(f): str(new / f.relative_to(old)) for f in files}
                if changes:
                    self._dj_fix(changes)
                    historial.record("relocate", label, list(changes.items()))
                    pinned = set(self._cfg.get("pinned_paths") or [])
                    if pinned & set(changes):
                        self._cfg["pinned_paths"] = sorted((pinned - set(changes)) | {changes[p] for p in pinned & set(changes)})
                        config.save(self._cfg)
                out["renamed"].append((str(old), str(new)))
            except OSError as e:
                config.log(f"{label}: {e!r}")
                out["pending"] = f"No pude renombrar «{old.name}»: {e}"
        return out

    def _noplaylist_dirs(self):
        """Carpetas de donde «Sin playlist» lee las canciones que no son de ninguna playlist: las que elegiste
        (Ajustes: noplaylist_dirs) o, si no elegiste, las que se detectan solas."""
        mine = self._cfg.get("noplaylist_dirs")
        if mine:
            return [d for d in mine if os.path.isdir(d)]
        return self._noplaylist_auto()

    def _check_noplaylist_dir(self, folder):
        """Una carpeta sirve para leer canciones sin playlist si existe y no es (ni contiene) una de tus carpetas
        de música entera ni la de descargas (ya se lee aparte), ni es _duplicados ni la carpeta de una playlist."""
        try:
            f = Path(folder).expanduser()
            if not f.is_absolute() or not f.is_dir():
                raise ValueError
            f = f.resolve()
        except (OSError, ValueError, TypeError):
            raise unificar.UnifyError("Esa carpeta no existe. Elige otra.")
        bad = "Esa carpeta no sirve para «Sin playlist»"
        if f == Path.home().resolve() or f.parent == f:
            raise unificar.UnifyError(f"{bad}: es demasiado grande. Elige la carpeta donde guardas las que no tienen playlist.")
        if "_duplicados" in f.parts:
            raise unificar.UnifyError(f"{bad}: es de _duplicados (ahí van las repetidas; usa «Recuperar» en Perdidas).")
        inbox = self._cfg.get("inbox")
        for d in [self._cfg.get("dest_root"), inbox] + list(self._cfg.get("library_roots") or []):
            if not d:
                continue
            try:
                r = Path(d).resolve()
            except OSError:
                continue
            if d == inbox and (f == r or r in f.parents):
                raise unificar.UnifyError(f"{bad}: es tu carpeta de descargas, y esa ya se revisa siempre.")
            if f == r or f in r.parents:
                raise unificar.UnifyError(f"{bad}: es una de tus carpetas de música entera (o la contiene). Elige la carpeta de adentro donde están las que no tienen playlist.")
        for p in self._analysis() or []:
            pf = p.get("folder")
            try:
                if pf and Path(pf).resolve() == f:
                    raise unificar.UnifyError(f"{bad}: es la carpeta de la playlist «{p['name']}».")
            except OSError:
                pass
        return str(f)

    def noplaylist_dirs_set(self, dirs=None):
        """Eliges de qué carpetas lee «Sin playlist». dirs vacío o None = volver a detectarla sola."""
        try:
            clean = []
            for d in dirs or []:
                c = self._check_noplaylist_dir(d)
                if plataforma.path_key(c) not in {plataforma.path_key(x) for x in clean}:
                    clean.append(c)
        except unificar.UnifyError as e:
            return {"ok": False, "error": str(e)}
        if clean:
            self._cfg["noplaylist_dirs"] = clean
        else:
            self._cfg.pop("noplaylist_dirs", None)
        config.save(self._cfg)
        return {"ok": True, "dirs": self._noplaylist_dirs(), "auto": not clean, "detected": self._noplaylist_auto()}

    def _noplaylist_scan(self):
        """Canciones que no son de ninguna playlist: descargas sueltas y las de «_SIn Playlist».
        Cada una con una playlist sugerida (donde más aparece ese artista)."""
        import collections
        names = self._noplaylist_names()
        if names["renamed"]:
            self._build_analysis(light=True)
        analysis = self._analysis() or []
        used = {plataforma.path_key(r["source"]) for pl in analysis for r in pl.get("tracks") or [] if r.get("source")}
        ib = self.inbox_status() if hasattr(self, "inbox_status") else {}
        inbox_files = list(ib.get("loose") or [])
        inbox = Path(self._cfg["inbox"])
        for g in ib.get("groups") or []:
            inbox_files += [str(p) for p in (inbox / g["name"]).rglob("*")
                            if p.is_file() and p.suffix.lower() in biblioteca.AUDIO_EXT]
        rows = [{"path": f, "where": "descargas"} for f in inbox_files]
        for d in self._noplaylist_dirs():
            for f in biblioteca.walk_audio(d):
                if plataforma.path_key(f) not in used and "_duplicados" not in Path(f).parts:
                    rows.append({"path": f, "where": Path(d).name})
        # sugerencia: la playlist donde más canciones tienes de ese artista
        by_artist = collections.defaultdict(collections.Counter)
        for pl in analysis:
            if pl.get("pending") or pl.get("ignored") or pl.get("liked"):
                continue
            for r in pl.get("tracks") or []:
                for a in (r.get("artists") or [])[:1]:
                    by_artist[biblioteca.norm(a)][pl["id"]] += 1
        for r in rows:
            a, t = biblioteca.parse_file(Path(r["path"]))
            r["artist"], r["title"] = a, t
            c = by_artist.get(biblioteca.norm(a)) if a else None
            r["suggest"] = c.most_common(1)[0][0] if c else None
        pls = sorted(({"id": p["id"], "name": p["name"], "source": p.get("source") or fuentes.source_of(p["id"]),
                       "folder": p.get("folder")}
                      for p in analysis if not p.get("pending") and not p.get("ignored") and p["id"] != "liked"),
                     key=lambda x: x["name"].lower())
        sp = self._sp()
        self._progress("Listo.", 1)
        return {"rows": rows, "playlists": pls, "dest_root": self._cfg.get("dest_root"),
                "dirs": self._noplaylist_dirs(), "auto": not self._cfg.get("noplaylist_dirs"),
                "renamed": names["renamed"], "rename_pending": names["pending"], "nopl_name": self.NOPL_NAME,
                "analysis": analysis if names["renamed"] else None,
                "detected": self._noplaylist_auto(), "inbox": self._cfg.get("inbox"),
                "spotify": {"connected": sp.connected, "can_write": sp.can_write, "paused": spotify_api.paused_until()}}

    def noplaylist(self):
        return self._task(self._noplaylist_scan, "noplaylist", "Canciones sin playlist")

    def _new_playlist_name(self, name, analysis):
        """Nombre válido para una playlist nueva. -> (nombre, pid si ya tienes una que se llama así)"""
        import re as _re
        name = " ".join(str(name or "").split())
        if not name:
            raise unificar.UnifyError("Escribe el nombre de la playlist nueva.")
        if len(name) > 100:
            raise unificar.UnifyError("El nombre de la playlist es muy largo (máximo 100 letras).")
        flat = _re.sub(r"[^a-z]", "", name.lower())
        if flat in ("sinplaylist", "sinplaylists", "noplaylist", "duplicados", "recuperadas") or not config.safe_name(name).strip(" ._"):
            raise unificar.UnifyError(f"«{name}» no sirve como nombre de playlist. Usa otro.")
        same = next((p for p in analysis if p["name"].strip().lower() == name.lower() and not p.get("pending")
                     and p["id"] != "liked"), None)
        return name, (same["id"] if same else None)

    def _new_playlist_folder(self, folder, analysis):
        """Carpeta que elegiste para una playlist nueva. No puede ser tu carpeta de playlists entera (ni una que la
        contenga), la de descargas, _SIn Playlist, _duplicados ni la carpeta de otra playlist."""
        try:
            f = Path(folder).expanduser()
            if not f.is_absolute():
                raise ValueError
            f = f.resolve()
        except (OSError, ValueError, TypeError):
            raise unificar.UnifyError("Esa carpeta no es válida. Elige otra.")
        if f.exists() and not f.is_dir():
            raise unificar.UnifyError("Eso es un archivo, no una carpeta. Elige otra.")
        bad = "Esa carpeta no sirve para una playlist"
        special = [self._cfg.get("dest_root"), self._cfg.get("inbox")] + list(self._cfg.get("library_roots") or [])
        for d in special:
            if not d:
                continue
            try:
                r = Path(d).resolve()
            except OSError:
                continue
            if f == r or f in r.parents:
                raise unificar.UnifyError(f"{bad}: es {'tu carpeta de descargas' if d == self._cfg.get('inbox') else 'una de tus carpetas de música entera'} (o la contiene). Elige o crea una carpeta adentro.")
            if d == self._cfg.get("inbox") and r in f.parents:
                raise unificar.UnifyError(f"{bad}: está dentro de tu carpeta de descargas.")
        if f == Path.home().resolve() or f.parent == f or "_duplicados" in f.parts:
            raise unificar.UnifyError(f"{bad}. Elige o crea una carpeta para ella.")
        for d in self._noplaylist_dirs():
            r = Path(d).resolve()
            if f == r or r in f.parents:
                raise unificar.UnifyError(f"{bad}: es la de canciones sin playlist.")
        for p in analysis:
            try:
                pf = p.get("folder") or self._pl_ctx(p["id"], analysis)[3]
            except Exception:
                pf = p.get("folder")
            if pf and plataforma.path_key(str(Path(pf).resolve())) == plataforma.path_key(str(f)):
                raise unificar.UnifyError(f"Esa carpeta ya es de la playlist «{p['name']}»: elígela en la lista en vez de crear una nueva.")
        return f

    def assign_downloads(self, items, new=None):
        """Descargas que no son de ninguna playlist: las llevas a la que elijas.
        items: [{src, pid}] o [{src, new: «nombre», spotify: bool, folder: carpeta}] para una playlist que se crea
        aquí mismo (folder: dónde quedan sus canciones; sin folder, <carpeta de playlists>/<nombre>)
        (spotify: también en Spotify; si está en pausa, queda pendiente). new: {spotify} = valor por defecto.
        Cada archivo va a la carpeta de esa playlist y la canción se agrega a la playlist:
        en Spotify (o a la cola si está en pausa: mientras tanto ya se ve en BrainOrder), en una playlist de
        carpeta queda como suya. Queda en el Historial."""
        new = new or {}

        def run():
            import carpetas_nuevas as CN
            import cola_spotify
            from fuentes import carpetas as FC
            analysis = self._analysis() or []
            allowed = [Path(self._cfg["inbox"]).resolve()] + [Path(d).resolve() for d in self._noplaylist_dirs()]
            by_pid, by_new, new_names, new_sp, new_dirs = {}, {}, {}, set(), {}
            for it in items or []:
                src, pid = it.get("src"), it.get("pid")
                try:
                    rs = Path(src).resolve() if src else None
                    ok_src = bool(rs) and rs.is_file() and any(a in rs.parents for a in allowed)
                except OSError:
                    ok_src = False
                if not ok_src:
                    continue
                if not pid and it.get("new"):
                    name, same = self._new_playlist_name(it["new"], analysis)
                    if same:  # ya tienes una que se llama así: va a esa (nunca dos con el mismo nombre)
                        pid = same
                    else:
                        key = name.lower()
                        if key not in new_names and it.get("folder"):
                            new_dirs[key] = self._new_playlist_folder(it["folder"], analysis)
                        new_names.setdefault(key, name)
                        by_new.setdefault(key, []).append(src)
                        if it.get("spotify", new.get("spotify")):
                            new_sp.add(key)
                        continue
                if pid:
                    by_pid.setdefault(pid, []).append(src)
            if not by_pid and not by_new:
                return {"moved": 0, "playlists": []}
            created = {}
            if by_new:
                if new_sp & set(by_new):
                    sp = self._sp()
                    if not sp.connected:
                        raise SpotifyError("Spotify no está conectado. Conéctalo o crea la playlist solo en BrainOrder.")
                    if not sp.can_write:
                        raise SpotifyError("Para crear playlists en Spotify reconecta Spotify (Conectar) y acepta el permiso de editar playlists.")
                root = Path(self._cfg["dest_root"])
                for key, name in new_names.items():
                    folder = new_dirs.get(key) or root / config.safe_name(name)
                    folder.mkdir(parents=True, exist_ok=True)
                    created[key] = folder
            ops, ctx = [], {}
            for key, srcs in by_new.items():
                ops += [(s_, str(created[key])) for s_ in srcs]
            for pid, srcs in by_pid.items():
                pl, src_kind, entry, folder = self._pl_ctx(pid, analysis)
                folder = folder or pl.get("folder")
                if not folder:
                    raise unificar.UnifyError(f"«{pl['name']}» no tiene carpeta.")
                ctx[pid] = (pl, src_kind, entry, folder)
                ops += [(s_, folder) for s_ in srcs]
            res = self._relocate_ops(ops, f"Llevar {len(ops)} canción(es) a sus playlists")
            changes = res.get("changes") or {}
            out, new_pids = [], []
            for key, srcs in by_new.items():
                name, folder = new_names[key], created[key]
                moved = [changes[s_] for s_ in srcs if s_ in changes]
                if not moved and not FC.audio_files(folder):
                    try:
                        folder.rmdir()  # no se movió nada: no queda una carpeta vacía
                    except OSError:
                        pass
                    continue
                self._progress(f"Creando la playlist «{name}»…", 0.6)
                entry = {"name": name, "path": str(folder)}
                note, want_sp = None, key in new_sp
                try:
                    r = self._import_playlist(name, FC.audio_files(folder), {"spotify": want_sp},
                                              entry, FC.pid_for(folder))
                except Exception as e:
                    if isinstance(e, SpotifyPaused) or not want_sp:
                        raise
                    # los archivos ya están en su carpeta: la playlist queda igual, solo en BrainOrder
                    config.log(f"playlist nueva «{name}» en Spotify: {e!r}")
                    note = ("no encontré en Spotify ninguna de sus canciones" if "ninguna canción" in str(e)
                            else str(e) if isinstance(e, SpotifyError) else "no se pudo crear en Spotify")
                    r = self._import_playlist(name, FC.audio_files(folder), {}, entry, FC.pid_for(folder))
                CN.mark(folder, known=True, imported=True)  # no aparece en «Playlists nuevas»
                rr = r.get("result") or {}
                info = {"name": name, "count": len(moved), "created": True}
                if note:
                    info["spotify_error"] = note
                if rr.get("spotify"):
                    info.update(spotify="ok", added=rr["spotify"].get("found", 0),
                                unresolved=len(rr["spotify"].get("unresolved") or []))
                elif rr.get("queued"):
                    info["spotify"] = "queued"
                out.append(info)
                new_pids.append(r.get("pid"))
            for pid, srcs in by_pid.items():
                pl, src_kind, entry, folder = ctx[pid]
                moved = [changes[s_] for s_ in srcs if s_ in changes]
                if not moved:
                    continue
                info = {"name": pl["name"], "count": len(moved)}
                if src_kind == "spotify" and pid != "liked" and not self._is_foreign(pid):
                    local = [FC.track_for(m) for m in moved]
                    job = {"kind": "merge_add", "pid": pid, "name": pl["name"], "uris": [], "paths": moved, "queries": [],
                           "local_tracks": [], "local_ids": [t["id"] for t in local]}
                    r = self._spotify_do(job)
                    info["spotify"] = r.get("state")
                    if r.get("state") == "queued":
                        def put(data, pid=pid, local=local):  # mientras tanto se ve en BrainOrder con su archivo
                            cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                            if cur is not None and cur.get("tracks") is not None:
                                have = {t.get("id") for t in cur["tracks"]}
                                cur["tracks"] = cur["tracks"] + [t for t in local if t["id"] not in have]
                        self._update_sp(put)
                    else:
                        info["added"] = r.get("added", 0)
                        info["unresolved"] = r.get("unresolved", 0)
                elif src_kind == "carpetas":
                    FC.remember(pid, moved)
                    meta = next((m for m in FC.list_playlists(self._cfg) if m["id"] == pid), None)
                    if meta:
                        tracks = FC.tracks(self._cfg, meta)

                        def put(data, pid=pid, meta=meta, tracks=tracks):
                            cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                            if cur is not None:
                                cur.update(meta, tracks=tracks, analyzed_snapshot=meta["snapshot"])
                        self._update_sp(put)
                else:
                    info["platform_note"] = fuentes.SOURCES[src_kind].LABEL if src_kind in fuentes.SOURCES else src_kind
                out.append(info)
            analysis = self._build_analysis(light=True)
            return {"moved": len(changes), "skipped": res.get("skipped") or [], "playlists": out,
                    "op_id": res.get("op_id"), "analysis": analysis, "queue": len(cola_spotify.load()),
                    "new_pids": new_pids}
        return self._task(run, "assign_downloads", "Llevar descargas a una playlist")

    # ---------- sugerencias: playlists por género / energía / BPM (reglas de cada usuario) ----------
    def _library_songs(self, scope="todo", analysis=None):
        """Canciones de tu música para sugerir playlists: las de tus playlists (con su archivo) y las sin playlist.
        scope «sin_playlist»: solo las que no son de ninguna. -> [{path, artist, title, genre, energy, bpm}]"""
        import armonia
        import etiquetas
        analysis = analysis if analysis is not None else (self._analysis() or [])
        paths = []
        if scope != "sin_playlist":
            for pl in analysis:
                if pl.get("pending") or pl.get("ignored"):
                    continue
                for r in pl.get("tracks") or []:
                    if r.get("source") and r.get("status") in (None, "ok", "elsewhere"):
                        paths.append(r["source"])
        used = {plataforma.path_key(p) for p in paths} if scope != "sin_playlist" else \
            {plataforma.path_key(r["source"]) for pl in analysis for r in pl.get("tracks") or [] if r.get("source")}
        for d in self._noplaylist_dirs():
            for f in biblioteca.walk_audio(d):
                if plataforma.path_key(f) not in used and "_duplicados" not in Path(f).parts:
                    paths.append(f)
        try:
            inbox = Path(self._cfg["inbox"])
            for f in biblioteca.walk_audio(inbox):
                if plataforma.path_key(f) not in used and "_duplicados" not in Path(f).parts:
                    paths.append(f)
        except (OSError, KeyError):
            pass
        seen, out = set(), []
        paths = [p for p in paths if not (plataforma.path_key(p) in seen or seen.add(plataforma.path_key(p)))]
        for n, p in enumerate(paths, 1):
            if n % 200 == 0:
                self._progress(f"Leyendo género y energía: {n}/{len(paths)}…", n / max(1, len(paths)))
            if not os.path.isfile(p):
                continue
            t = etiquetas.read(p)
            h = armonia.info(p)
            a, ti = t.get("artist") or "", t.get("title") or ""
            if not a or etiquetas.bad_artist(a) or not ti:
                fa, ft = biblioteca.parse_file(Path(p))
                a, ti = (a if a and not etiquetas.bad_artist(a) else fa), (ti or ft)
            g = t.get("genre") or ""
            if sugerencias.norm(g) in ("other", "otros", "otro", "unknown", "desconocido", "genre", "misc", "varios"):
                g = ""
            out.append({"path": p, "artist": a, "title": ti, "genre": g, "energy": h.get("energy"),
                        "bpm": h.get("bpm")})
        etiquetas.save()
        armonia.save()
        return out

    def suggest_rules(self):
        return {"ok": True, "rules": sugerencias.get(self._cfg), "defaults": sugerencias.DEFAULTS, "modes": sugerencias.MODES}

    def suggest_rules_save(self, rules, reset=False):
        """Guarda tus criterios (cada usuario los suyos). reset: volver a los de fábrica."""
        if reset:
            self._cfg.pop("suggest_rules", None)
            config.save(self._cfg)
            return {"ok": True, "rules": sugerencias.get(self._cfg)}
        r, errs = sugerencias.clean({**sugerencias.get(self._cfg), **(rules or {})})
        if errs:
            return {"ok": False, "error": " ".join(errs[:4]), "errors": errs}
        self._cfg["suggest_rules"] = r
        config.save(self._cfg)
        return {"ok": True, "rules": r}

    def suggest(self):
        """Playlists sugeridas según tus criterios (Sugerencias)."""
        def run():
            rules = sugerencias.get(self._cfg)
            analysis = self._analysis() or []
            self._progress("Revisando tu música…", 0)
            songs = self._library_songs(rules["scope"], analysis)
            pls = [{"id": p["id"], "name": p["name"],
                    "paths": {r.get("source") for r in p.get("tracks") or [] if r.get("source")}}
                   for p in analysis if not p.get("pending") and p["id"] != "liked"]
            res = sugerencias.suggest(songs, rules, pls)
            for x in res["suggestions"]:  # para la pantalla basta una muestra de las canciones
                x["songs_total"] = len(x["songs"])
                x["songs"] = x["songs"][:400]
            sp = self._sp()
            self._progress("Listo.", 1)
            return {**res, "rules": rules, "modes": sugerencias.MODES,
                    "spotify": {"connected": sp.connected, "can_write": sp.can_write, "paused": spotify_api.paused_until()}}
        return self._task(run, "suggest", "Sugerencias para organizar")

    def _low_priority(self, pids, analysis):
        """Playlists nuevas de sugerencias: al final de la prioridad, así no le quitan la carpeta a ninguna
        canción que ya tiene su playlist (solo se llevan las que no son de ninguna)."""
        rules = dict(self._cfg.get("rules") or {})
        order = list(rules.get("playlist_order") or [])
        if not order:
            order = [p["id"] for p in reglas.ordered_playlists([p for p in analysis if p["id"] not in pids],
                                                                reglas.get(self._cfg))]
        rules["playlist_order"] = [x for x in order if x not in pids] + [p for p in pids if p]
        self._cfg["rules"] = rules
        config.save(self._cfg)

    def suggest_create(self, items):
        """Crea las playlists sugeridas que elegiste, SIN mover tus archivos: cada canción se queda donde está
        (la playlist la usa desde ahí, como en Rekordbox). items: [{name, paths, spotify}]. Si ya tienes una
        playlist con ese nombre, se le suman las que le faltan."""
        def run():
            import carpetas_nuevas as CN
            import cola_spotify
            from fuentes import carpetas as FC
            analysis = self._analysis() or []
            want_any_sp = any(it.get("spotify") for it in items or [])
            if want_any_sp:
                sp = self._sp()
                if not sp.connected:
                    raise SpotifyError("Spotify no está conectado. Conéctalo o crea las playlists solo en BrainOrder.")
                if not sp.can_write:
                    raise SpotifyError("Para crear playlists en Spotify reconecta Spotify (Conectar) y acepta el permiso de editar playlists.")
            out, new_pids = [], []
            items_ok = [it for it in items or [] if it.get("name") and it.get("paths")]
            for k, it in enumerate(items_ok):
                self._set_stage(k * 90 // max(1, len(items_ok)), (k + 1) * 90 // max(1, len(items_ok)))
                paths = [p for p in dict.fromkeys(it["paths"]) if os.path.isfile(p)]
                if not paths:
                    continue
                name, same = self._new_playlist_name(it["name"], analysis)
                want_sp = bool(it.get("spotify"))
                if same:  # ya existe: se le suma lo que falta
                    pl, src_kind, entry, folder = self._pl_ctx(same, analysis)
                    have = {r.get("source") for r in pl.get("tracks") or []}
                    add = [p for p in paths if p not in have]
                    info = {"name": pl["name"], "count": len(add), "added_to": True}
                    if not add:
                        out.append(info)
                        continue
                    if src_kind == "spotify" and same != "liked" and not self._is_foreign(same):
                        local = [FC.track_for(m) for m in add]
                        r = self._spotify_do({"kind": "merge_add", "pid": same, "name": pl["name"], "uris": [], "paths": add,
                                              "queries": [], "local_tracks": [], "local_ids": [t["id"] for t in local]})
                        info["spotify"] = r.get("state")
                        if r.get("state") == "queued":
                            def put(data, pid=same, local=local):
                                cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                                if cur is not None and cur.get("tracks") is not None:
                                    hv = {t.get("id") for t in cur["tracks"]}
                                    cur["tracks"] = cur["tracks"] + [t for t in local if t["id"] not in hv]
                            self._update_sp(put)
                        else:
                            info["unresolved"] = r.get("unresolved", 0)
                    elif src_kind == "carpetas":
                        FC.remember(same, add)
                        meta = next((m for m in FC.list_playlists(self._cfg) if m["id"] == same), None)
                        if meta:
                            tracks = FC.tracks(self._cfg, meta)

                            def put(data, pid=same, meta=meta, tracks=tracks):
                                cur = next((x for x in data["playlists"] if x["id"] == pid), None)
                                if cur is not None:
                                    cur.update(meta, tracks=tracks, analyzed_snapshot=meta["snapshot"])
                            self._update_sp(put)
                    else:
                        info["platform_note"] = fuentes.SOURCES[src_kind].LABEL if src_kind in fuentes.SOURCES else src_kind
                    out.append(info)
                    continue
                root = Path(self._cfg["dest_root"])
                folder, n = root / config.safe_name(name), 2
                while folder.exists() and any(folder.iterdir()):
                    folder, n = root / f"{config.safe_name(name)} ({n})", n + 1  # nunca se mezcla con una carpeta que ya tiene cosas
                folder.mkdir(parents=True, exist_ok=True)
                pid = FC.pid_for(folder)
                FC.remember(pid, paths)  # la playlist usa cada canción desde donde está
                entry = {"name": name, "path": str(folder)}
                self._progress(f"Creando «{name}» ({len(paths)} canciones)…", 0.2)
                note = None
                try:
                    r = self._import_playlist(name, paths, {"spotify": want_sp}, entry, pid)
                except Exception as e:
                    if isinstance(e, SpotifyPaused) or not want_sp:
                        raise
                    config.log(f"sugerencia «{name}» en Spotify: {e!r}")
                    note = ("no encontré en Spotify ninguna de sus canciones" if "ninguna canción" in str(e)
                            else str(e) if isinstance(e, SpotifyError) else "no se pudo crear en Spotify")
                    r = self._import_playlist(name, paths, {}, entry, pid)
                CN.mark(folder, known=True, imported=True)
                rr = r.get("result") or {}
                info = {"name": name, "count": len(paths), "created": True}
                if note:
                    info["spotify_error"] = note
                if rr.get("spotify"):
                    info.update(spotify="ok", unresolved=len(rr["spotify"].get("unresolved") or []))
                elif rr.get("queued"):
                    info["spotify"] = "queued"
                out.append(info)
                new_pids.append(r.get("pid"))
                analysis = self._analysis() or analysis
            if new_pids:
                self._low_priority(new_pids, analysis)
            self._set_stage(90, 100)
            analysis = self._build_analysis(light=True)
            self._progress("Listo.", 1)
            return {"playlists": out, "analysis": analysis, "queue": len(cola_spotify.load()), "new_pids": new_pids}
        return self._task(run, "suggest_create", "Crear playlists sugeridas")

    # ---------- datos incompletos: artista desconocido, sin título, nombre sin «Artista - Título», sin género ----------
    def _all_music_files(self):
        roots = [self._cfg.get("dest_root"), self._cfg.get("inbox")] + list(self._cfg.get("library_roots") or []) + \
            self._noplaylist_dirs()
        ex = reglas.Excluder(reglas.get(self._cfg))
        seen, out = set(), []
        for r in roots:
            if not r or not os.path.isdir(r):
                continue
            for f in biblioteca.walk_audio(r, ex):
                if "_duplicados" in Path(f).parts or os.path.islink(f):
                    continue
                k = plataforma.path_key(os.path.realpath(f))
                if k in seen:
                    continue
                seen.add(k)
                out.append(f)
        return out

    def meta_scan(self):
        """Canciones con datos incompletos y cómo completarlas (Datos incompletos)."""
        def run():
            import etiquetas
            analysis = self._analysis() or []
            hint = {}
            for pl in analysis:  # la canción de Spotify con la que BrainOrder ya cruzó cada archivo
                if (pl.get("source") or "spotify") != "spotify":
                    continue
                for r in pl.get("tracks") or []:
                    if r.get("source") and re.fullmatch(r"[A-Za-z0-9]{22}", str(r.get("id") or "")) and r.get("artists"):
                        hint.setdefault(r["source"], {"artists": r["artists"], "name": r.get("name") or ""})
            self._progress("Buscando tu música…", 0)
            files = self._all_music_files()
            rows, counts = [], {"artista": 0, "título": 0, "nombre": 0, "género": 0}
            genres = {}
            for n, p in enumerate(files, 1):
                if n % 200 == 0:
                    self._progress(f"Revisando etiquetas: {n}/{len(files)}…", n / max(1, len(files)))
                t = etiquetas.read(p)
                g = re.sub(r"\s+", " ", str((t or {}).get("genre") or "")).strip()
                if g:  # géneros que ya usas, para sugerirlos mientras escribes
                    genres.setdefault(g.casefold(), [g, 0])[1] += 1
                c = etiquetas.check(p, t, hint.get(p))
                if not c:
                    continue
                for k in c["problems"]:
                    counts[k] = counts.get(k, 0) + 1
                rows.append({"path": p, "name": Path(p).name, "cur": t, **c})
            etiquetas.save()
            self._progress("Listo.", 1)
            gl = sorted(genres.values(), key=lambda x: (-x[1], x[0].casefold()))[:400]
            return {"rows": rows, "counts": counts, "total": len(files), "genres": [g for g, _ in gl],
                    "spotify": {"connected": self._sp().connected, "paused": spotify_api.paused_until()}}
        return self._task(run, "meta_scan", "Datos incompletos")

    def meta_search(self, path, query=""):
        """Busca cómo se llama de verdad una canción para elegir: Deezer y Apple Music (gratis) y, si está
        conectado y sin pausa, también Spotify. -> {hits: [{artist, title, title_keep, album, genre, secs, close,
        source}], query, secs}"""
        import buscar_datos
        import etiquetas
        tags = etiquetas.read(path) if path and os.path.isfile(path) else {}
        q = re.sub(r"\s+", " ", str(query or "")).strip() or buscar_datos.query_for(path, tags)
        r = buscar_datos.lookup(path, tags, query=q)
        buscar_datos.save()
        hits = [{k: c.get(k) for k in ("artist", "title", "title_keep", "album", "genre", "secs", "close", "source", "sure")}
                for c in r.get("cands") or []]
        secs = r.get("secs")
        note = None
        sp = self._sp()
        if sp.connected and not spotify_api.paused_until():
            try:
                file_title = buscar_datos._file_title(path, tags) if tags else ""
                for h in sp.search_track(title=q)[:5]:
                    hs = round((h.get("duration_ms") or 0) / 1000)
                    hits.append({"artist": ", ".join(h["artists"]), "title": h["name"],
                                 "title_keep": buscar_datos.keep_version(file_title, h["name"]),
                                 "album": h.get("album") or "", "genre": "", "secs": hs, "source": "Spotify",
                                 "close": bool(secs and hs and abs(secs - hs) <= buscar_datos.TOL)})
            except SpotifyPaused:
                note = "Spotify está en pausa: solo resultados de Deezer y Apple Music."
            except SpotifyError as e:
                note = f"Spotify: {e}"
        elif not sp.connected:
            note = "Spotify no está conectado: resultados de Deezer y Apple Music."
        hits.sort(key=lambda h: (bool(h.get("close")), bool(h.get("sure"))), reverse=True)
        if not hits and r.get("error"):
            return {"ok": False, "error": "No pude buscar en internet: " + r["error"]}
        return {"ok": True, "hits": hits[:10], "query": q, "secs": secs, "note": note}

    def meta_lookup(self, paths):
        """Busca en internet (Deezer y Apple Music, gratis y sin gastar consultas de Spotify) el artista, el
        título y el género de las canciones elegidas. Se compara con la duración de tu archivo: si dura igual y
        se parece, la propuesta es «segura»; si no, quedan «posibles» para que elijas tú.
        -> {results: {ruta: {best, cands, query, secs}}, sure, maybe, none}"""
        def run():
            import buscar_datos
            import etiquetas
            todo = [p for p in dict.fromkeys(paths or []) if p and os.path.isfile(p)]
            out, sure, maybe, none, errors = {}, 0, 0, 0, []
            self._meta_stop = False
            for n, p in enumerate(todo, 1):
                if self._meta_stop:  # «Parar»: lo ya encontrado se queda
                    break
                self._progress(f"Buscando en internet {n}/{len(todo)}: {Path(p).name}", (n - 1) / max(1, len(todo)))
                r = buscar_datos.lookup(p, etiquetas.read(p))
                if r.get("error") and not r.get("cands"):
                    errors.append(r["error"])
                    if len(errors) >= 5 and not sure and not maybe:
                        raise unificar.UnifyError("No pude buscar en internet: " + errors[0] + ". Revisa tu conexión.")
                out[p] = {k: r.get(k) for k in ("best", "cands", "query", "secs")}
                if r.get("best"):
                    sure += 1
                elif r.get("cands"):
                    maybe += 1
                else:
                    none += 1
                if n % 25 == 0:
                    buscar_datos.save()
            buscar_datos.save()
            self._progress("Listo.", 1)
            return {"results": out, "sure": sure, "maybe": maybe, "none": none,
                    "errors": sorted(set(errors))[:3], "stopped": self._meta_stop}
        return self._task(run, "meta_lookup", "Buscar datos en internet")

    def meta_lookup_stop(self):
        self._meta_stop = True
        return {"ok": True}

    def meta_fix(self, items):
        """Completa los datos de las canciones elegidas: escribe artista / título / género en el archivo y, si lo
        pides, le pone de nombre «Artista - Título» (así BrainOrder la reconoce). Las rutas se corrigen en tus
        programas de DJ y todo queda en el Historial (Deshacer devuelve nombre y etiquetas).
        items: [{path, artist, title, genre, rename}] — solo se escribe lo que viene."""
        def run():
            import etiquetas
            roots = [Path(d).resolve() for d in [self._cfg.get("dest_root"), self._cfg.get("inbox")] +
                     list(self._cfg.get("library_roots") or []) + self._noplaylist_dirs() if d]
            todo = []
            for it in items or []:
                p = it.get("path")
                try:
                    rp = Path(p).resolve()
                    ok = rp.is_file() and any(r in rp.parents for r in roots)
                except (OSError, TypeError):
                    ok = False
                if not ok:
                    continue
                vals = {k: re.sub(r"\s+", " ", str(it[k])).strip()[:200] for k in ("artist", "title", "genre")
                        if k in it and it[k] is not None}
                if "artist" in vals and etiquetas.bad_artist(vals["artist"]) and vals["artist"]:
                    raise unificar.UnifyError(f"«{vals['artist']}» no sirve como artista ({Path(p).name}).")
                todo.append((p, vals, bool(it.get("rename"))))
            if not todo:
                return {"fixed": 0, "renamed": 0}
            # 1) nombres de archivo (con todo lo de siempre: programas de DJ, Rekordbox, Historial)
            ren = []
            for p, vals, rename in todo:
                if not rename:
                    continue
                cur = etiquetas.read(p)
                a = vals.get("artist", cur.get("artist") or "")
                t = vals.get("title", cur.get("title") or "")
                if not a or not t or etiquetas.bad_artist(a):
                    continue
                new = etiquetas.safe_filename(a, t, Path(p).suffix)
                if new != Path(p).name:
                    ren.append((p, str(Path(p).parent), new))
            res = self._relocate_ops(ren, f"Completar datos de {len(todo)} canción(es)") if ren else {"changes": {}}
            changes = res.get("changes") or {}
            # 2) etiquetas
            self._progress("Escribiendo los datos en los archivos…", 0.8)
            tag_undo, errors = [], []
            for p, vals, _ in todo:
                q = changes.get(p, p)
                if not vals:
                    continue
                cur = etiquetas.read(q)
                vals = {k: v for k, v in vals.items() if (cur.get(k) or "") != v}
                if not vals:
                    continue
                try:
                    old = etiquetas.write(q, vals)
                    tag_undo.append((q, old))
                except Exception as e:
                    errors.append(f"{Path(q).name}: {e}")
                    config.log(f"etiquetas {q}: {e!r}")
            etiquetas.save()
            op_id = res.get("op_id")
            if op_id:
                historial.add_tags(op_id, tag_undo)
            elif tag_undo:
                op_id = historial.record_tags(f"Completar datos de {len(tag_undo)} canción(es)", tag_undo)
            analysis = None
            if any(p.get("tracks") is not None for p in self._load_sp()["playlists"]):
                analysis = self._build_analysis(light=True)
            self._progress("Listo.", 1)
            return {"fixed": len(tag_undo), "renamed": len(changes), "skipped": res.get("skipped") or [],
                    "errors": errors, "op_id": op_id, "analysis": analysis}
        return self._task(run, "meta_fix", "Completar datos de canciones")

    def outside_scan(self):
        """¿Descargaste canciones que te faltan en una carpeta que BrainOrder no revisa?"""
        def run():
            trash, found = self._trash_matches("outside")
            by = {}
            for x in found:
                d = str(Path(x["trash"]).parent)
                by[d] = by.get(d, 0) + 1
            self._progress("Listo.", 1)
            return {"found": found, "total": len(trash), "folders": sorted(by.items(), key=lambda kv: -kv[1]),
                    "inbox": self._cfg.get("inbox")}
        return self._task(run, "outside_scan", "Buscar en otras carpetas")

    def trash_restore(self, paths, source="trash"):
        """Saca de la papelera las elegidas y las pone donde van (la perdida de Rekordbox vuelve a su ruta:
        conserva cues y playlists sin tocar la librería). Queda en el Historial."""
        paths = set(paths or [])

        def run():
            import papelera
            import rb_cambios
            try:
                _, found = self._trash_matches(source)
            except papelera.TrashError as e:
                raise unificar.UnifyError(str(e))
            todo = [x for x in found if x["trash"] in paths]
            if not todo:
                return {"moved": 0, "skipped": []}
            ops, wanted = [], {}
            for x in todo:
                dst = Path(x["target"])
                if os.path.lexists(dst):
                    dst = plataforma.free_name(dst)
                ops.append((x["trash"], str(dst.parent), dst.name))
                wanted[x["trash"]] = (x, str(dst))
            if not self._files.acquire(timeout=600):
                raise unificar.UnifyError("Hay otra tarea moviendo archivos. Vuelve a intentar en un momento.")
            try:
                res = organizador.relocate(ops, self._cfg, self._progress)
                changes = res.get("changes") or {}
                where = "la papelera" if source == "trash" else "otras carpetas"
                op = historial.record("relocate", f"Recuperar {len(changes)} canción(es) de {where}",
                                      list(changes.items())) if changes else None
            finally:
                self._files.release()
            # perdidas de Rekordbox que no pudieron volver a su ruta exacta (había otro archivo): se reconectan
            relink = {wanted[t][0]["target"]: new for t, new in changes.items()
                      if wanted[t][0]["kind"] == "rb" and plataforma.path_key(new) != plataforma.path_key(wanted[t][0]["target"])}
            rb_note = None
            if relink:
                if rekordbox_sync.rekordbox_running():
                    rb_note = "Rekordbox está abierto: ciérralo y repara en «Perdidas en Rekordbox» (las encontrará solas)."
                else:
                    try:
                        rekordbox_sync.backup()
                        unificar._rb_apply(relink, {})
                        rb_cambios.follow(moved=relink)
                    except Exception as e:
                        rb_note = f"Rekordbox: {e}"
            analysis = self._build_analysis(light=True)
            return {"moved": len(changes), "skipped": res.get("skipped") or [], "op_id": op, "rb_note": rb_note,
                    "analysis": analysis}
        return self._task(run, "trash_restore", "Recuperar de la papelera" if source == "trash" else "Traer de otras carpetas")

    def rb_lost_replace(self, ids, remove_ids=None, merge_versions=None):
        """Repara las perdidas elegidas (reconectar al archivo o unir con su copia) y, si lo pides, saca de la
        colección las que no tienen copia en ninguna parte. merge_versions: «Otra versión» que decidiste unir
        con la versión que ya está en tu colección (no se hace sola). Rekordbox cerrado, con respaldo y Deshacer."""
        mv = {str(i) for i in merge_versions or []}
        ids = {str(i) for i in ids or []} | mv
        remove_ids = {str(i) for i in remove_ids or []}

        def run():
            import rb_cambios
            import rb_coleccion
            import rb_perdidas
            if not ids and not remove_ids:
                return {"stats": {"relinked": 0, "merged": 0, "removed": 0, "skipped": 0}}
            if rekordbox_sync.rekordbox_running():
                raise rekordbox_sync.RekordboxError("Rekordbox está abierto. Ciérralo para reparar las perdidas.")
            self._progress("Revisando otra vez la colección…")
            scan = self._rb_lost_scan()["items"]
            items = []
            for x in scan:
                if x["id"] not in ids:
                    continue
                if not x.get("action") and x["kind"] == "version" and x["id"] in mv and (x.get("copy") or {}).get("in_collection"):
                    x = {**x, "action": "merge"}  # tú decidiste que es la misma canción
                if x.get("action"):
                    items.append(x)
            # solo se saca de la colección lo que de verdad no está en ninguna parte (no las de _duplicados)
            remove = [x["id"] for x in scan if x["id"] in remove_ids and x["state"] == "lost" and not x.get("action")]
            if not items and not remove:
                return {"stats": {"relinked": 0, "merged": 0, "removed": 0, "skipped": 0}}
            try:
                from pyrekordbox import MasterDatabase as DB
            except ImportError:  # pragma: no cover
                from pyrekordbox import Rekordbox6Database as DB
            self._progress("Respaldando la librería de Rekordbox…")
            bk = rekordbox_sync.backup().name
            db = DB(path=rekordbox_sync.RB_DIR / "master.db")
            try:
                stats, undo, anlz, moved = rb_perdidas.apply(db, items, remove, self._progress)
                db.commit()
            except Exception as e:
                try:
                    db.rollback()
                except Exception:
                    pass
                config.log(f"Perdidas: {e!r}")
                raise rekordbox_sync.RekordboxError(f"No pude reparar las perdidas (no se guardó nada; respaldo {bk}): {e}")
            finally:
                try:
                    db.close()
                except Exception:
                    pass
            rb_coleccion.write_anlz(anlz)
            if moved:
                rb_cambios.follow(moved=moved)  # que no salga como cambio hecho a mano en Rekordbox
            stats["backup"] = bk
            rb_perdidas.log_result(stats, bk)
            n = stats["relinked"] + stats["merged"] + stats["removed"]
            sample = [Path(x["path"]).name for x in items[:3]] or [f"{len(remove)} sin copia"]
            op = historial.record_rb("rb_lost", f"Reparar {n} canción(es) perdida(s) en Rekordbox", undo, sample,
                                     {"backup": bk, "v": 2})
            self._progress("Listo.", 1)
            return {"stats": stats, "op_id": op}
        return self._task(run, "rb_lost_replace", "Reparar perdidas en Rekordbox", files=True)

    # ---------- utilidades de UI ----------
    def reveal(self, path):
        plataforma.reveal(path)
        return {"ok": True}

    def open_url(self, url):
        plataforma.open_url(url)
        return {"ok": True}

    def open_deemix(self, url):
        """Abre el link en deemix (a su cola si ya está abierto)."""
        r = plataforma.open_deemix(url or "")
        config.log(f"deemix: {r.get('how') or r.get('error')} · {url}")
        return r

    def copy_text(self, text):
        """Copia texto al portapapeles (Mac y Windows)."""
        ok = plataforma.copy_text(text or "")
        return {"ok": ok, "error": None if ok else "No pude copiar al portapapeles."}

    # ---------- actualizaciones ----------
    def check_updates(self):
        """Se llama al abrir la app: si hay versión nueva la descarga para el próximo inicio."""
        try:
            return actualizador.check_and_download()
        except Exception as e:
            config.log(f"check_updates: {e!r}")
            return {"status": "error"}

    def restart(self):
        """Cierra y vuelve a abrir BrainOrder (así se instala la actualización descargada)."""
        arr = config.SUPPORT_DIR / "arranque.py"
        bundle = os.environ.get("BRAINORDER_BUNDLE")
        if self._busy_with_files():
            return {"ok": False, "error": "BrainOrder está moviendo archivos o escribiendo en un programa de DJ. "
                                          "Espera a que termine y vuelve a tocar Reiniciar."}
        try:
            if plataforma.IS_MAC and bundle and Path(bundle).exists():
                # la ruta va como argumento ($1), nunca dentro del texto del comando
                subprocess.Popen(["/bin/sh", "-c", 'sleep 1; exec open -n "$1"', "sh", bundle])
            elif arr.exists():
                kw = {}
                if plataforma.IS_WIN:
                    kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
                subprocess.Popen([sys.executable, str(arr)], **kw)
            else:
                return {"ok": False, "error": "No encuentro el arranque instalado. Ábrela de nuevo a mano."}
        except Exception as e:
            return {"ok": False, "error": f"No pude reiniciar: {e}"}
        threading.Timer(0.3, lambda: os._exit(0)).start()
        return {"ok": True}

    def _busy_with_files(self):
        """¿Hay una tarea (tuya o del vigilante) moviendo archivos o escribiendo en un programa de DJ?"""
        if self._files.acquire(blocking=False):
            self._files.release()
            return False
        return True

    def export_excel(self):
        """Genera un Excel con las canciones que faltan (nombre, artista, Spotify, Deezer)."""
        try:
            import excel
        except ImportError:
            return {"ok": False, "error": "Falta un componente para Excel. Vuelve a abrir «Instalar BrainOrder» y listo."}
        from datetime import datetime
        analysis = self._analysis()
        if not analysis:
            return {"ok": False, "error": "Primero dale a Analizar."}
        name = f"BrainOrder faltantes {datetime.now():%Y-%m-%d}.xlsx"
        default_dir = self._cfg["inbox"] if Path(self._cfg["inbox"]).exists() else str(Path.home() / "Music")
        path = None
        try:
            import webview
            kind = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
            res = self._window.create_file_dialog(kind, directory=default_dir, save_filename=name)
            if not res:
                return {"ok": False, "cancelled": True}
            path = res[0] if isinstance(res, (list, tuple)) else str(res)
        except Exception as e:
            config.log(f"Diálogo de guardar falló ({e}); se guarda en descargas")
            path = str(Path(default_dir) / name)
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        hidden = set(self._cfg.get("stats_hidden") or [])  # las que ocultaste de tus estadísticas no cuentan
        analysis = [p for p in analysis if p["id"] not in hidden]
        try:
            n = excel.build(analysis, path)
        except Exception as e:
            config.log(traceback.format_exc())
            return {"ok": False, "error": f"No pude crear el Excel: {e}"}
        plataforma.open_path(path)
        return {"ok": True, "path": path, "count": n}


    # ---------- informes por playlist ----------
    def _reports_dir(self):
        d = Path(self._cfg["dest_root"]) / "_Informes"
        try:
            d.mkdir(parents=True, exist_ok=True)
            return str(d)
        except Exception:
            return str(Path.home() / "Music")

    def export_playlist_excel(self, index):
        """Informe Excel de UNA playlist (todas sus canciones con estado y links)."""
        try:
            import excel
        except ImportError:
            return {"ok": False, "error": "Falta un componente para Excel. Vuelve a abrir «Instalar BrainOrder»."}
        from datetime import datetime
        analysis = self._analysis() or []
        try:
            pl = analysis[int(index)]
        except Exception:
            return {"ok": False, "error": "No encontré esa playlist. Vuelve a Analizar."}
        name = f"{config.safe_name(pl['name'])} {datetime.now():%Y-%m-%d}.xlsx"
        default_dir = self._reports_dir()
        try:
            import webview
            kind = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
            res = self._window.create_file_dialog(kind, directory=default_dir, save_filename=name)
            if not res:
                return {"ok": False, "cancelled": True}
            path = res[0] if isinstance(res, (list, tuple)) else str(res)
        except Exception as e:
            config.log(f"Diálogo de guardar falló ({e}); se guarda en _Informes")
            path = str(Path(default_dir) / name)
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            info = excel.build_playlist(pl, path)
        except Exception as e:
            config.log(traceback.format_exc())
            return {"ok": False, "error": f"No pude crear el Excel: {e}"}
        plataforma.open_path(path)
        return {"ok": True, "path": path, **info}

    def export_all_playlists_excel(self):
        """Un Excel por cada playlist, todos en la carpeta que elijas."""
        try:
            import excel
        except ImportError:
            return {"ok": False, "error": "Falta un componente para Excel. Vuelve a abrir «Instalar BrainOrder»."}
        from datetime import datetime
        analysis = self._analysis() or []
        if not analysis:
            return {"ok": False, "error": "Primero dale a Analizar."}
        folder = self.pick_folder(self._reports_dir())
        if not folder:
            return {"ok": False, "cancelled": True}
        stamp = f"{datetime.now():%Y-%m-%d}"
        analysis = [p for p in analysis if p.get("tracks")]

        def run():
            done, errors = 0, []
            for i, pl in enumerate(analysis, 1):
                self._progress(f"Informe {i}/{len(analysis)}: {pl['name']}", i / len(analysis))
                try:
                    excel.build_playlist(pl, str(Path(folder) / f"{config.safe_name(pl['name'])} {stamp}.xlsx"))
                    done += 1
                except Exception as e:
                    errors.append(f"{pl['name']}: {e}")
                    config.log(f"Informe de {pl['name']} falló: {e}")
            plataforma.open_path(folder)
            return {"path": folder, "count": done, "errors": errors}
        return self._task(run, "export_all", "Informes Excel")


    # ---------- unificar repetidos ----------
    def unify_plan(self):
        """Revisa la carpeta espejo y propone qué unificar (no mueve nada)."""
        def run():
            analysis = self._analysis()
            pl = unificar.plan(self._cfg, analysis, self._progress)
            self._unify_plan = pl
            self._progress("Revisión lista. Nada se ha movido todavía.", 1)
            return {"plan": pl, "rekordbox_running": rekordbox_sync.rekordbox_running()}
        return self._task(run, "unify_plan", "Revisar repetidos")

    # ---------- duplicados físicos en toda la biblioteca ----------
    def dup_scan(self):
        def run():
            import duplicados
            analysis = self._analysis()
            self._set_stage(0, 15)
            rb = unificar.rb_index(self._progress) or {}
            self._set_stage(15, 100)
            res = duplicados.scan(self._cfg, analysis, rb, self._progress)
            self._dup_scan = res
            return {"scan": res, "rekordbox_running": rekordbox_sync.rekordbox_running()}
        return self._task(run, "dup_scan", "Buscar duplicados")

    def dup_apply(self, choices):
        """choices: {grupo: {keep, remove: [rutas]}}. Aparta en _duplicados (con Historial) y corrige programas de DJ."""
        return self._dup_apply(choices, getattr(self, "_dup_scan", None))

    def _dup_apply(self, choices, scan):
        def run():
            import duplicados
            if not scan:
                raise unificar.UnifyError("Primero dale a Buscar duplicados.")
            plan = duplicados.to_unify_plan(scan, choices or {})
            if not plan["dups"]:
                raise unificar.UnifyError("No marcaste ningún archivo para apartar.")
            self._dj_precheck()
            with self._state:
                res = unificar.apply(plan, self._cfg, [], [g["id"] for g in plan["dups"]], False, self._progress)
                moved_map = res.pop("moved_map", {})
                repoint = res.pop("repoint", {})
                res["dj"], res["dj_warnings"] = self._dj_fix(moved_map, repoint)
                res["op_id"] = historial.record("unify", "Apartar duplicados", list(moved_map.items()),
                                                {"dup_of": {moved_map[a]: k for a, k in repoint.items() if a in moved_map}})
                analysis = None
                if any(p.get("tracks") is not None for p in self._load_sp()["playlists"]):
                    self._progress("Actualizando el análisis…")
                    analysis = self._build_analysis(light=True)
            done = {gid for gid in (choices or {})}
            scan["groups"] = [g for g in scan["groups"] if g["id"] not in done]
            self._progress("Duplicados apartados.", 1)
            return {"result": res, "analysis": analysis, "scan": scan}
        return self._task(run, "dup_apply", "Apartar duplicados", files=True)

    def unify_apply(self, merge_ids, dup_ids, remove_empty):
        def run():
            pl = getattr(self, "_unify_plan", None)
            if not pl:
                raise unificar.UnifyError("Primero dale a Revisar.")
            self._dj_precheck()
            with self._state:
                res = unificar.apply(pl, self._cfg, merge_ids or [], dup_ids or [], bool(remove_empty), self._progress)
                moved_map = res.pop("moved_map", {})
                repoint = res.pop("repoint", {})
                res["dj"], res["dj_warnings"] = self._dj_fix(moved_map, repoint)
                res["op_id"] = historial.record("unify", "Unificar repetidos", list(moved_map.items()),
                                                {"dup_of": {moved_map[a]: k for a, k in repoint.items() if a in moved_map}})
                self._unify_plan = None
                analysis = None
                if any(p.get("tracks") is not None for p in self._load_sp()["playlists"]):
                    self._progress("Actualizando el análisis…")
                    analysis = self._build_analysis(light=True)
                    reportes.write_reports(analysis, self._cfg)
            self._progress("Unificación terminada.", 1)
            return {"result": res, "analysis": analysis}
        return self._task(run, "unify_apply", "Unificar repetidos", files=True)

def movil_text(o, names):
    """Un cambio del celular en palabras."""
    song = f"«{o['name']}»" if isinstance(o.get("name"), str) and o["name"] else "Una canción"
    a, b = names.get(o.get("from"), "una playlist"), names.get(o.get("to"), "una playlist")
    if o["k"] == "grp":
        return f"«{a}» pasó al grupo «{o['to']}»" if o.get("to") else f"«{a}» quedó sin grupo"
    if o["k"] == "dup":
        return f"{song[:140]}: quedó una sola copia"
    return {"cls": f"{song[:140]} entró a «{b}»", "mv": f"{song[:140]} pasó de «{a}» a «{b}»",
            "rm": f"{song[:140]} salió de «{a}»", "ord": f"{song[:140]}: nuevo puesto en «{a}»"}[o["k"]]


def _front(api):
    """Lo que la ventana puede llamar: los métodos públicos de Api, cada uno envuelto para que un error
    inesperado vuelva como {ok: False, error} (y quede en el registro) en vez de dejar a la ventana
    esperando una respuesta que nunca llega. Por dentro BrainOrder sigue usando Api directamente."""
    import functools
    import inspect

    def wrap(name, fn):
        @functools.wraps(fn)
        def call(_self, *a, **k):
            try:
                return fn(*a, **k)
            except Exception as e:
                config.log(f"{name}: error inesperado\n{traceback.format_exc()}")
                return {"ok": False, "error": _os_error_text(e) if isinstance(e, OSError) else f"Error inesperado: {e}"}
        try:  # la ventana ve los mismos parámetros que el método original
            sig = inspect.signature(fn)
            call.__signature__ = sig.replace(parameters=[inspect.Parameter("self", inspect.Parameter.POSITIONAL_OR_KEYWORD),
                                                         *sig.parameters.values()])
        except (TypeError, ValueError):
            pass
        return call

    body = {}
    for name in dir(type(api)):
        if name.startswith("_"):
            continue
        fn = getattr(api, name)
        if callable(fn):
            body[name] = wrap(name, fn)
    return type("BrainOrderApi", (), body)()


def _alert(msg):
    """Aviso del sistema antes de que exista la ventana."""
    try:
        if plataforma.IS_WIN:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, msg, "BrainOrder", 0x40)
        elif plataforma.IS_MAC:
            subprocess.run(["osascript", "-e", "on run argv", "-e",
                            'display dialog (item 1 of argv) with title "BrainOrder" buttons {"OK"} default button 1',
                            "-e", "end run", msg], timeout=120, capture_output=True)
        else:
            print(msg)
    except Exception:
        pass


def _only_one():
    """Una sola BrainOrder abierta a la vez. Al reiniciar, la anterior tarda un momento en cerrarse: se espera."""
    import instancia
    lock = config.SUPPORT_DIR / "brainorder.lock"
    for _ in range(40):
        if instancia.acquire(lock):
            return True
        time.sleep(0.25)
    return False


def _guard_close(api, win):
    """Cerrar la ventana a mitad de un movimiento de archivos dejaría cosas a medias: se pide esperar.
    Si insistes tres veces seguidas se cierra igual (por si una tarea se quedó colgada)."""
    tries = {"n": 0, "t": 0.0}

    def closing():
        if not api._busy_with_files():
            return True
        now = time.time()
        tries["n"] = tries["n"] + 1 if now - tries["t"] < 15 else 1
        tries["t"] = now
        if tries["n"] >= 3:
            config.log("cierre forzado con una tarea de archivos en curso")
            return True
        msg = ("BrainOrder está moviendo archivos o escribiendo en un programa de DJ. Espera a que termine "
               "para cerrar (así nada queda a medias).")

        def tell():
            try:
                win.evaluate_js(f"window.toast && toast({json.dumps(msg)}, true)")
            except Exception:
                pass
        threading.Thread(target=tell, daemon=True).start()
        return False
    try:
        win.events.closing += closing
    except Exception as e:
        config.log(f"no pude vigilar el cierre de la ventana: {e!r}")


def main():
    # En Windows (pythonw) no hay consola: los errores van al log
    if sys.stdout is None or sys.stderr is None:
        try:
            config.SUPPORT_DIR.mkdir(parents=True, exist_ok=True)
            f = open(config.LOG_FILE, "a", encoding="utf-8", buffering=1)
            sys.stdout = sys.stdout or f
            sys.stderr = sys.stderr or f
        except Exception:
            pass
    if not _only_one():
        config.log("ya hay otra BrainOrder abierta: esta no se abre")
        _alert("BrainOrder ya está abierta. Búscala en la barra de tareas o en el Dock.")
        return
    import webview
    plataforma.refresh_launcher(config.log)  # el lanzador de BrainOrder.app también se actualiza
    icon = HERE / "icon.png"
    plataforma.mac_branding("BrainOrder", icon)  # «BrainOrder» junto a la manzana, no «Python»
    api = Api()
    config.log(f"{config.CREDIT} · {config.COPYRIGHT}")
    win = webview.create_window(f"BrainOrder · by {config.AUTHOR}", str(HERE / "ui.html"), js_api=_front(api),
                                width=1280, height=820, min_size=(900, 600),
                                background_color="#1c1e22")
    api._window = win
    _guard_close(api, win)
    import inspect
    kw = {}
    try:
        # Windows exige un .ico (con un .png la ventana se cae al abrir); en Mac el ícono ya lo pone mac_branding
        win_icon = HERE / "icon.ico" if plataforma.IS_WIN else icon
        if win_icon.exists() and "icon" in inspect.signature(webview.start).parameters:
            kw["icon"] = str(win_icon)
    except (TypeError, ValueError):
        pass
    webview.start(**kw)
    # la ventana ya se cerró: si quedó algo moviendo archivos (vigilante), se le deja terminar
    if api._files.acquire(timeout=120):
        api._files.release()


if __name__ == "__main__":
    main()
