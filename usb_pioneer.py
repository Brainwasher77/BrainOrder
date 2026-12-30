"""Formatos que leen los equipos Pioneer DJ / AlphaTheta en una USB: export.pdb (Device Library) y ANLZ.

Escrito en Python puro a partir de la documentación de Deep Symmetry (crate-digger) y portado de cdj-export
(https://github.com/faboweb/cdj-export), que se usa bajo licencia MIT:

  Copyright (c) 2026 Fabian Weber. Permission is hereby granted, free of charge, to any person obtaining a copy
  of this software and associated documentation files (the "Software"), to deal in the Software without
  restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute,
  sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do
  so, subject to the following conditions: The above copyright notice and this permission notice shall be
  included in all copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT
  WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
  FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE
  LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
  FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

No son formatos oficiales. Este módulo solo convierte bytes: no toca el disco.
"""
import struct
from collections import defaultdict

PAGE, HEAP, MAX_ROWS = 4096, 0x28, 255
TRACKS, GENRES, ARTISTS, ALBUMS, LABELS, KEYS, COLORS, TREE, ENTRIES = range(9)
HIST_LISTS, HIST_ENTRIES, ARTWORK, COLUMNS = 11, 12, 13, 16
FILE_TYPES = {"mp3": 1, "m4a": 4, "mp4": 4, "aac": 4, "flac": 5, "wav": 11, "aif": 12, "aiff": 12}


class PdbError(Exception):
    pass


# ---------------------------------------------------------------- export.pdb: escribir
def dstr(s):
    s = str(s or "")
    if s.isascii():
        b = s.encode("ascii")
        if len(b) <= 126:
            return bytes([((len(b) + 1) << 1) | 1]) + b
        kind = 0x40
    else:
        b, kind = s.encode("utf-16-le", "replace"), 0x90
    return struct.pack("<BHB", kind, len(b) + 4, 0) + b


def _track(t):
    g = t.get
    r = bytearray(0x5E + 42)
    for o, v in ((0, 0x24), (0x18, 0xFA80), (0x1A, 0x05E7), (0x4E, g("plays", 0)), (0x50, g("year", 0)),
                 (0x52, g("depth", 0)), (0x54, g("length", 0)), (0x56, 0x29), (0x5A, g("type", 0)), (0x5C, 3)):
        struct.pack_into("<H", r, o, max(0, min(0xFFFF, int(v or 0))))
    for o, v in ((4, 0x000C0700), (8, g("rate", 0)), (0x10, g("size", 0)), (0x1C, g("artwork", 0)),
                 (0x20, g("key", 0)), (0x28, g("label", 0)), (0x30, g("bitrate", 0)), (0x38, g("bpm", 0)),
                 (0x3C, g("genre", 0)), (0x40, g("album", 0)), (0x44, g("artist", 0)), (0x48, t["id"])):
        struct.pack_into("<I", r, o, max(0, min(0xFFFFFFFF, int(v or 0))))
    r[0x58] = max(0, min(8, int(g("color") or 0)))
    r[0x59] = max(0, min(5, int(g("rating") or 0)))
    strings = ["", "", "3", "3", "", "", "", "ON", "", "", g("added"), g("released"), "", "", g("anlz"),
               g("analyzed"), g("comment"), g("title"), "", g("file"), g("path")]
    for i, s in enumerate(strings):
        struct.pack_into("<H", r, 0x5E + i * 2, len(r))
        r += dstr(s)
    return bytes(r)


def _id_name(x):
    return struct.pack("<I", x[0]) + dstr(x[1])


_COLUMNS = [(1, 0x80, "GENRE"), (2, 0x81, "ARTIST"), (3, 0x82, "ALBUM"), (4, 0x83, "TRACK"), (5, 0x85, "BPM"),
            (6, 0x86, "RATING"), (7, 0x87, "YEAR"), (8, 0x88, "REMIXER"), (9, 0x89, "LABEL"),
            (10, 0x8A, "ORIGINAL ARTIST"), (11, 0x8B, "KEY"), (12, 0x8D, "CUE"), (13, 0x8E, "COLOR"),
            (14, 0x92, "TIME"), (15, 0x93, "BITRATE"), (16, 0x94, "FILE NAME"), (17, 0x84, "PLAYLIST"),
            (18, 0x98, "HOT CUE BANK"), (19, 0x95, "HISTORY"), (20, 0x91, "SEARCH"), (21, 0x96, "COMMENTS"),
            (22, 0x8C, "DATE ADDED"), (23, 0x97, "DJ PLAY COUNT"), (24, 0x90, "FOLDER"), (25, 0xA1, "DEFAULT"),
            (26, 0xA2, "ALPHABET"), (27, 0xAA, "MATCHING")]
_T17 = [(1, 1, 0x163, 0), (5, 6, 0x105, 0), (6, 7, 0x163, 0), (7, 8, 0x163, 0), (8, 9, 0x163, 0), (9, 10, 0x163, 0),
        (10, 11, 0x163, 0), (13, 15, 0x163, 0), (14, 19, 0x104, 0), (15, 20, 0x106, 0), (16, 21, 0x163, 0),
        (18, 23, 0x163, 0), (2, 2, 2, 1), (3, 3, 3, 2), (4, 4, 1, 3), (11, 12, 0x63, 4), (17, 5, 0x63, 5),
        (19, 22, 0x63, 6), (20, 18, 0x63, 7), (27, 26, 0x263, 8), (24, 17, 0x63, 9), (22, 27, 0x63, 10)]
_T18 = [(1, 6, 1, 0), (0x15, 7, 1, 0), (0x0E, 8, 1, 0), (8, 9, 1, 0), (9, 10, 1, 0), (10, 11, 1, 0),
        (0x0F, 0x0D, 1, 0), (0x0D, 0x0F, 1, 0), (0x17, 0x10, 1, 0), (0x16, 0x11, 1, 0), (0x19, 0, 0x100, 0),
        (0x1A, 1, 0x200, 0), (2, 2, 0x300, 0), (3, 3, 0x400, 0), (5, 4, 0x500, 0), (6, 5, 0x600, 0),
        (0x0B, 0x0C, 0x700, 0)]
_COLORS = ["Pink", "Red", "Orange", "Yellow", "Green", "Aqua", "Blue", "Purple"]


def _column(c):
    b = ("\ufffa" + c[2] + "\ufffb").encode("utf-16-le")
    return struct.pack("<HHBHB", c[0], c[1], 0x90, len(b) + 4, 0) + b


def _rows(e, table):
    if table == TRACKS:
        return [_track(t) for t in e["tracks"]]
    if table in (GENRES, LABELS, ARTWORK):
        return [_id_name(x) for x in e.get({GENRES: "genres", LABELS: "labels", ARTWORK: "artwork"}[table], [])]
    if table == ARTISTS:
        return [struct.pack("<HHIBB", 0x60, 0, i, 3, 10) + dstr(n) for i, n in e.get("artists", [])]
    if table == ALBUMS:
        return [struct.pack("<HHIIIIBB", 0x80, 0, 0, a, i, 0, 3, 22) + dstr(n) for i, n, a in e.get("albums", [])]
    if table == KEYS:
        return [struct.pack("<II", i, i) + dstr(n) for i, n in e.get("keys", [])]
    if table == COLORS:
        return [struct.pack("<IBHB", 0, i, i, 0) + dstr(n) for i, n in enumerate(_COLORS, 1)]
    if table == TREE:
        return [struct.pack("<IIIII", n["parent"], 0, n["order"], n["id"], int(n["folder"])) + dstr(n["name"])
                for n in e["nodes"]]
    if table == ENTRIES:
        return [struct.pack("<III", i, t, pl) for pl, ts in e["entries"] for i, t in enumerate(ts, 1)]
    if table == COLUMNS:
        return [_column(c) for c in _COLUMNS]
    if table in (17, 18):
        return [struct.pack("<4H", *q) for q in (_T17 if table == 17 else _T18)]
    if table == 19 and e.get("date"):  # cuándo se escribió y cuántas canciones lleva
        return [struct.pack("<HHII", 0x280, 0, len(e["tracks"]), 0) + dstr(e["date"]) + b"\x19\x1e" + dstr("1000") + dstr("")]
    return []


def _index_size(n):
    return (n // 16) * 0x24 + (4 + 2 * (n % 16) if n % 16 else 0)


def _pack(table, rows):
    pages, heap, offs = [], bytearray(), []
    for row in rows:
        row = bytearray(row) + b"\0" * (-len(row) % 4)
        if HEAP + len(row) + _index_size(1) > PAGE:
            raise PdbError(f"un dato es demasiado largo para la USB (tabla {table}, {len(row)} bytes)")
        if len(offs) >= MAX_ROWS or HEAP + len(heap) + len(row) + _index_size(len(offs) + 1) > PAGE:
            pages.append((bytes(heap), offs))
            heap, offs = bytearray(), []
        if table in (TRACKS, ARTISTS, ALBUMS):
            struct.pack_into("<H", row, 2, len(offs) * 0x20)
        offs.append(len(heap))
        heap += row
    if offs:
        pages.append((bytes(heap), offs))
    return pages


def _data_page(index, table, nxt, heap, offs):
    p, n = bytearray(PAGE), len(offs)
    struct.pack_into("<IIII", p, 4, index, table, nxt, 1)
    p[0x18:0x1B] = ((n & 0x1FFF) | (n << 13)).to_bytes(3, "little")
    p[0x1B] = 0x24
    struct.pack_into("<HHH", p, 0x1C, PAGE - HEAP - len(heap) - _index_size(n), len(heap), n)
    p[HEAP:HEAP + len(heap)] = heap
    for g in range(0, n, 16):
        part, base = offs[g:g + 16], PAGE - (g // 16) * 0x24
        mask = (1 << len(part)) - 1
        struct.pack_into("<HH", p, base - 4, mask, mask)
        for i, o in enumerate(part):
            struct.pack_into("<H", p, base - 6 - 2 * i, o)
    return bytes(p)


def _index_page(index, table, nxt, first):
    p = bytearray(PAGE)
    struct.pack_into("<IIII", p, 4, index, table, nxt, 1)
    p[0x1B] = 0x64
    struct.pack_into("<HHH", p, 0x20, 0x1FFF, 0x1FFF, 0x03EC)
    struct.pack_into("<III", p, 0x28, index, 0x03FFFFFF if first is None else first, 0x03FFFFFF)
    struct.pack_into("<HH", p, 0x38, 0, 0x1FFF)
    p[0x3C:0x3C + 0x3EC * 4] = struct.pack("<I", 0x1FFFFFF8) * 0x3EC
    return bytes(p)


def write_pdb(e):
    """e: {tracks, artists [(id, nombre)], albums [(id, nombre, artista)], genres, labels, keys, artwork,
    nodes [{id, parent, order, folder, name}], entries [(playlist, [pistas en orden])]} -> bytes."""
    pages, ptrs = [b""], []
    for table in range(20):
        packed, index = _pack(table, _rows(e, table)), len(pages)
        cand = index + 1 + len(packed)
        pages.append(_index_page(index, table, index + 1 if packed else cand, index + 1 if packed else None))
        for i, (heap, offs) in enumerate(packed):
            pages.append(_data_page(index + 1 + i, table, index + 2 + i, heap, offs))
        pages.append(bytes(PAGE))
        ptrs.append((table, cand, index, cand - 1))
    h = bytearray(PAGE)
    struct.pack_into("<IIIII", h, 4, PAGE, 20, len(pages), 5, 1)
    for i, x in enumerate(ptrs):
        struct.pack_into("<IIII", h, 0x1C + i * 16, *x)
    pages[0] = bytes(h)
    return b"".join(pages)


# ---------------------------------------------------------------- export.pdb: leer lo que ya hay en la USB
def _str(b, p):
    k = b[p]
    if k & 1:
        return b[p + 1:p + (k >> 1)].decode("ascii", "replace")
    n = struct.unpack_from("<H", b, p + 1)[0]
    return b[p + 4:p + max(4, n)].decode("utf-16-le" if k == 0x90 else "ascii", "replace")


def _offsets(b, table):
    n = struct.unpack_from("<I", b, 8)[0]
    if n > 200:
        raise PdbError("export.pdb dañado")
    ptr = next((struct.unpack_from("<IIII", b, 0x1C + i * 16) for i in range(n)
                if struct.unpack_from("<I", b, 0x1C + i * 16)[0] == table), None)
    if not ptr:
        return
    page, last, seen = ptr[2], ptr[3], set()
    while True:
        base = page * PAGE
        if page in seen or base + PAGE > len(b):
            raise PdbError("export.pdb dañado")
        seen.add(page)
        if not b[base + 0x1B] & 0x40:
            small = int.from_bytes(b[base + 0x18:base + 0x1B], "little") & 0x1FFF
            large = struct.unpack_from("<H", b, base + 0x22)[0]
            rows = large if small < large != 0x1FFF else small
            for i in range(rows):
                gb = base + PAGE - (i // 16) * 0x24
                if struct.unpack_from("<H", b, gb - 4)[0] >> (i % 16) & 1:
                    yield base + HEAP + struct.unpack_from("<H", b, gb - 6 - 2 * (i % 16))[0]
        if page == last:
            return
        page = struct.unpack_from("<I", b, base + 12)[0]


def read_pdb(b):
    """-> {tracks {id: {path, title}}, nodes, entries {playlist: [ids]}, history [(nombre, [ids])]}"""
    if len(b) < PAGE or len(b) % PAGE or struct.unpack_from("<I", b, 4)[0] != PAGE:
        raise PdbError("export.pdb dañado")
    u = lambda o: struct.unpack_from("<I", b, o)[0]  # noqa: E731
    try:
        out = {"tracks": {}, "nodes": [], "entries": {}, "history": []}
        for r in _offsets(b, TRACKS):
            s = lambda i: _str(b, r + struct.unpack_from("<H", b, r + 0x5E + i * 2)[0])  # noqa: E731,B023
            out["tracks"][u(r + 0x48)] = {"path": s(20), "title": s(17), "anlz": s(14)}
        for r in _offsets(b, TREE):
            out["nodes"].append({"parent": u(r), "order": u(r + 8), "id": u(r + 12), "folder": bool(u(r + 16)),
                                 "name": _str(b, r + 20)})
        ent = defaultdict(list)
        for r in _offsets(b, ENTRIES):
            ent[u(r + 8)].append((u(r), u(r + 4)))
        out["entries"] = {k: [t for _, t in sorted(v)] for k, v in ent.items()}
        names, hist = {u(r): _str(b, r + 4) for r in _offsets(b, HIST_LISTS)}, defaultdict(list)
        for r in _offsets(b, HIST_ENTRIES):
            hist[u(r + 4)].append((u(r + 8), u(r)))
        out["history"] = [(names[k], [t for _, t in sorted(hist[k])]) for k in sorted(names) if hist.get(k)]
        return out
    except (struct.error, IndexError):
        raise PdbError("export.pdb dañado") from None


# ---------------------------------------------------------------- ANLZ (grilla, ondas, cues)
_MASK = bytes.fromhex("CBE1EEFAE5EEADEEE9D2E9EBE1E9F3E8E9F4E1")


def tags(raw):
    if not raw or len(raw) < 12 or raw[:4] != b"PMAI":
        return []
    out, i = [], struct.unpack_from(">I", raw, 4)[0]
    while i + 12 <= len(raw):
        n = struct.unpack_from(">I", raw, i + 8)[0]
        if n < 12 or i + n > len(raw):
            break
        out.append((raw[i:i + 4], raw[i:i + n]))
        i += n
    return out


def _file(parts):
    body = b"".join(parts)
    return b"PMAI" + struct.pack(">II", 28, 28 + len(body)) + bytes.fromhex("00000001000100000001000000000000") + body


def _tag(cc, head, body):
    return cc + struct.pack(">II", 12 + len(head), 12 + len(head) + len(body)) + head + body


def _u16(s):
    return (str(s or "") + "\0").encode("utf-16-be", "replace")


def _ppth(path):
    p = _u16(path)
    return _tag(b"PPTH", struct.pack(">I", len(p)), p)


def _pcob(cues, hot):
    body = b""
    for i, c in enumerate(cues):
        loop = c.get("end") is not None
        body += b"PCPT" + struct.pack(
            ">IIIIIHHBBHII", 28, 56, c["hot"], 4 if loop else 1, 0x00010000,
            0xFFFF if hot or i == 0 else i - 1, 0xFFFF if hot or i + 1 == len(cues) else i + 1,
            2 if loop else 1, 0, 0x03E8, c["ms"], c["end"] if loop else 0xFFFFFFFF) + bytes(16)
    # con 0xFFFFFFFF en una lista de memory cues no vacía Rekordbox rechaza todo el .DAT
    return _tag(b"PCOB", struct.pack(">IHHI", int(hot), 0, len(cues), 0xFFFFFFFF if hot or not cues else len(cues) - 1),
                body)


def _pco2(cues, hot):
    """Entradas como las de Rekordbox: 48 bytes + comentario (nada si está vacío) + 40 al final."""
    # comprobado contra una USB de Rekordbox; sin esos bytes un lector se corre desde el segundo cue
    body = b""
    for c in cues:
        com, loop, col = _u16(c["comment"]) if c.get("comment") else b"", c.get("end") is not None, c.get("color", 0) if c["hot"] else 0
        body += b"PCP2" + struct.pack(">IIIBBHIIBB6xHHI", 16, 88 + len(com), c["hot"], 2 if loop else 1, 0, 0x03E8, c["ms"],
                                      c["end"] if loop else 0xFFFFFFFF, 0, 1, 0, 0, len(com)) + com + bytes([col, 0, 0, 0]) + bytes(40)
    return _tag(b"PCO2", struct.pack(">IHH", int(hot), len(cues), 0), body)


def _pssi(t):
    """Las frases van enmascaradas en la USB (en el computador no)."""
    if len(t) < 20 or not 1 <= struct.unpack_from(">H", t, 18)[0] <= 3:
        return t
    n = struct.unpack_from(">H", t, 16)[0] & 0xFF
    return t[:18] + bytes(b ^ ((_MASK[i % 19] + n) & 0xFF) for i, b in enumerate(t[18:]))


def _rebuild(src, path, lists, need=()):
    out, placed, have = [_ppth(path)], False, set()
    for cc, t in tags(src):
        have.add(cc)
        if cc == b"PPTH":
            continue
        if cc in (b"PCOB", b"PCO2"):
            if lists is None:
                out.append(t)
            elif not placed:
                out += lists
                placed = True
            continue
        out.append(_pssi(t) if cc == b"PSSI" else t)
    out[1:1] = [t for cc, t in need if cc not in have]
    if lists and not placed:
        out += lists
    return _file(out)


def build_anlz(path, cues, dat=None, ext=None, two=None):
    """Análisis de Rekordbox -> el de la USB: misma grilla, ondas y frases, con la ruta de la USB y tus cues.
    cues: [{hot 0-8, ms, end o None, comment, color}]. -> {"DAT": bytes, "EXT": bytes[, "2EX": bytes]}"""
    hot = sorted((c for c in cues if c["hot"]), key=lambda c: c["hot"])
    mem = sorted((c for c in cues if not c["hot"]), key=lambda c: c["ms"])
    cob, co2 = [_pcob(hot, True), _pcob(mem, False)], [_pco2(hot, True), _pco2(mem, False)]
    need = [(b"PVBR", _tag(b"PVBR", bytes(4), bytes(1604))),
            (b"PQTZ", _tag(b"PQTZ", struct.pack(">III", 0, 0x00080000, 0), b""))]
    out = {"DAT": _rebuild(dat, path, cob, need), "EXT": _rebuild(ext, path, cob + co2)}
    if tags(two):
        out["2EX"] = _rebuild(two, path, None)
    return out


def anlz_dir(path):
    """Carpeta donde el equipo BUSCA el análisis: la calcula de la ruta de la canción y no mira la que dice la lista.
    Comprobado con 3.888 canciones exportadas por Rekordbox y con lo que escribió un XDJ-XZ."""
    b, h = path.encode("utf-16-le", "replace"), 0
    for i in range(0, len(b), 2):
        c = b[i] | b[i + 1] << 8
        h = (((h * 0x5BC9 + c) & 0xFFFFFFFF) * 0x93B5 + c) & 0xFFFFFFFF
    h %= 200003
    top = sum((h >> s & 1) << k for k, s in enumerate((0, 2, 6, 7, 9, 13, 16)))
    return f"PIONEER/USBANLZ/P{top:03X}/{h:08X}"


def has_cues(raw):
    return any(cc == b"PCOB" and t[18:20] != b"\0\0" for cc, t in tags(raw))


def repath(raw, path):
    """Cambia solo la ruta (la canción cambió de carpeta) y deja lo demás como lo dejó el equipo."""
    return _file([_ppth(path)] + [t for cc, t in tags(raw) if cc != b"PPTH"])


def marks(raw):
    """Lo que se puede editar en el equipo (cues y grilla), para saber si cambió."""
    return b"".join(t for cc, t in tags(raw) if cc in (b"PCOB", b"PCO2", b"PQTZ"))
