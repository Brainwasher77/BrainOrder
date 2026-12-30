"""Playlists que creas en Spotify mientras tanto: BrainOrder las encuentra sola y te avisa qué falta por descargar.

Cada cierto rato se pide a Spotify SOLO la lista de tus playlists (unas pocas consultas) y se compara con las que ya
se conocen. De las nuevas se leen las canciones, se cruzan con tu música y sale el aviso. No cuentan como nuevas:
    las que ya estaban la primera vez        las que creó BrainOrder (ya están en su lista)
    las que eliminaste desde BrainOrder      las playlists de otros (van en su sección, sin aviso)
Una playlist vacía espera: se avisa cuando ya tenga canciones.

Estado en SUPPORT/spotify_nuevas.json:
    known    ids que ya se conocen (o None: todavía no se ha tomado la primera foto)
    waiting  ids nuevas que siguen vacías (se avisan cuando tengan canciones)
    news     [{id, name, at}] las avisadas que todavía no marcaste como vistas (la más reciente primero)
"""
import json
import subprocess
import threading
import time

import config
import plataforma

EVERY = (15, 30, 60, 180)      # minutos entre una revisión y otra
DEFAULTS = {"on": True, "every": 30, "system": True}
MAX_ROUND = 8                  # playlists que se leen por vuelta; las demás, en la siguiente (cuida la cuota)
MAX_NEWS = 50
_LOCK = threading.RLock()


def _file():
    return config.SUPPORT_DIR / "spotify_nuevas.json"


def options(cfg):
    o = {**DEFAULTS, **(cfg.get("spotify_watch") or {})}
    return {"on": bool(o["on"]), "every": o["every"] if o["every"] in EVERY else DEFAULTS["every"],
            "system": bool(o["system"])}


def load():
    try:
        d = json.loads(_file().read_text("utf-8"))
        known = d.get("known")
        return {"known": set(known) if isinstance(known, list) else None, "waiting": set(d.get("waiting") or []),
                "news": [x for x in d.get("news") or [] if isinstance(x, dict) and x.get("id")][:MAX_NEWS]}
    except (OSError, ValueError, AttributeError, TypeError):
        return {"known": None, "waiting": set(), "news": []}


def save(st):
    config.write_atomic(_file(), json.dumps(
        {"known": None if st["known"] is None else sorted(st["known"]), "waiting": sorted(st["waiting"]),
         "news": st["news"][:MAX_NEWS]}, ensure_ascii=False))


def find(metas, cached_ids, deleted=()):
    """Compara la lista de Spotify con lo conocido. -> [meta] nuevas que ya tienen canciones.
    La primera vez lo conocido es lo que BrainOrder ya tenía en su lista; si no tenía nada, todo lo de hoy.
    Si no coincide ninguna (conectaste otra cuenta de Spotify), también se empieza de cero sin avisar de todo."""
    ids = {m["id"] for m in metas}
    if not ids:
        return []
    cached, deleted = set(cached_ids), set(deleted)
    with _LOCK:
        st = load()
        before = (st["known"], st["waiting"])
        waiting = st["waiting"] & ids
        if st["known"] is None:
            known = cached or ids
        elif st["known"] and not ids & (st["known"] | waiting | cached):
            known, waiting = st["known"] | ids, set()
        else:
            known = st["known"]
        known = known | (cached - waiting) | deleted
        new = [m for m in metas if m["id"] not in known]
        waiting = {m["id"] for m in new if m.get("total") == 0}
        if (known, waiting) != before:
            st["known"], st["waiting"] = known, waiting
            save(st)
        return [m for m in new if m["id"] not in waiting]


def add(items):
    """Marca como conocidas las que se acaban de avisar y las deja en la lista de novedades."""
    with _LOCK:
        st = load()
        ids = {x["id"] for x in items}
        st["known"] = (st["known"] or set()) | ids
        st["waiting"] -= ids
        now = int(time.time())
        st["news"] = [{"id": x["id"], "name": x["name"], "at": now} for x in items] + \
                     [x for x in st["news"] if x["id"] not in ids]
        save(st)


def retry(ids):
    """No se pudieron leer: siguen esperando, para avisar cuando se puedan leer."""
    with _LOCK:
        st = load()
        st["waiting"] |= set(ids)
        save(st)


def seen(pid=None):
    """Quita una playlist de las novedades (o todas)."""
    with _LOCK:
        st = load()
        st["news"] = [x for x in st["news"] if pid and x["id"] != pid]
        save(st)


# ---------------------------------------------------------------- notificación del sistema
_PS = r"""
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
[void]$t.Item(0).AppendChild($x.CreateTextNode($env:BO_TITLE))
[void]$t.Item(1).AppendChild($x.CreateTextNode($env:BO_TEXT))
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def notify(title, text):
    """Aviso del sistema (se ve aunque BrainOrder esté detrás de otra ventana). Los textos van aparte del programa:
    el nombre de una playlist nunca se interpreta como código. -> True si se pudo mostrar."""
    title, text = str(title)[:120], str(text)[:240]
    try:
        if plataforma.IS_MAC:
            r = subprocess.run(["osascript", "-e", "on run argv", "-e",
                                "display notification (item 2 of argv) with title (item 1 of argv)",
                                "-e", "end run", title, text], timeout=15, capture_output=True)
        elif plataforma.IS_WIN:
            import os
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS], timeout=20,
                               capture_output=True, env={**os.environ, "BO_TITLE": title, "BO_TEXT": text},
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            return False
        if r.returncode:
            config.log(f"notificación del sistema: {(r.stderr or b'').decode('utf-8', 'replace')[:200]}")
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError) as e:
        config.log(f"notificación del sistema: {e!r}")
        return False
