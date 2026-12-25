"""Notificaciones: los avisos que salen en la esquina quedan guardados para leerlos después (los últimos 300).

Se guardan como texto (sin enlaces ni botones): los enlaces solo sirven mientras la app sigue abierta.
"""
import json

import config

MAX, MAX_TEXT = 300, 4000


def _file():
    return config.SUPPORT_DIR / "avisos.json"


def clean(items):
    """[{t: hora en ms, text, err, n: veces, seen}] con solo eso y con topes; lo que no sirva se salta."""
    out = []
    for x in items if isinstance(items, list) else []:
        if not isinstance(x, dict) or not str(x.get("text") or "").strip():
            continue
        try:
            t, n = int(x.get("t") or 0), int(x.get("n") or 1)
        except (TypeError, ValueError, OverflowError):
            continue
        out.append({"t": t, "text": str(x["text"]).strip()[:MAX_TEXT], "err": bool(x.get("err")),
                    "n": max(1, min(n, 9999)), "seen": bool(x.get("seen"))})
    return out[:MAX]


def load():
    try:
        return clean(json.loads(_file().read_text("utf-8")))
    except (OSError, ValueError):
        return []


def save(items):
    items = clean(items)
    config.write_atomic(_file(), json.dumps(items, ensure_ascii=False))
    return items
