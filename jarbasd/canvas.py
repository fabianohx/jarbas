"""O índice de um artefato com vários quadros: o mesmo canvas.json do Claude Design, só com o que o Jarbas mostra.

{"title", "launch": {"view": "canvas"|"focused", "file", "page"}, "pages": [{"id", "name"}],
 "boards": [{"id", "file", "x", "y", "w", "h", "title", "page", "expand", "interactive"}],  # na ordem de "order"
 "notes": [{"id", "x", "y", "text", "maxW", "maxH", "page"}]}                                    # só títulos (title1)

Vem de sessão: cada campo é conferido, chave desconhecida some, número fora do limite vira o limite.
"""
import re

W, H = 800, 600  # padrão do Claude quando o quadro não diz
SIDE = (40, 8000)
XY = 1_000_000
GAP = 80
MAX_BOARDS = 64
ID = re.compile(r"[A-Za-z0-9_-]{1,40}")
_CTRL = re.compile(r"[\x00-\x1f\x7f  ]")


def _line(v, limit):
    return " ".join(_CTRL.sub(" ", str(v or "")).split())[:limit]


def _num(v, lo, hi, default):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    return max(lo, min(hi, round(float(v), 1)))


def is_board(path):
    p = path.lower()
    return p.endswith((".html", ".htm")) and not p.endswith(".dc.html")


def normalize(raw, files, titles=None):
    """raw: o canvas.json lido (ou None); files: os caminhos publicados; titles: caminho → <title> do HTML.

    Sem canvas.json (ou sem quadros nele): cada .html da pasta vira um quadro 1280x800, em linha, em ordem alfabética."""
    raw = raw if isinstance(raw, dict) else {}
    titles = titles or {}
    boards_in = raw.get("boards") if isinstance(raw.get("boards"), dict) else {}
    pages = []
    for p in raw.get("pages") if isinstance(raw.get("pages"), list) else []:
        if isinstance(p, dict) and ID.fullmatch(str(p.get("id") or "")) and len(pages) < 40:
            pages.append({"id": p["id"], "name": _line(p.get("name"), 60) or p["id"]})
    page_ids = {p["id"] for p in pages}
    order = [f for f in raw.get("order") or [] if isinstance(f, str) and f in boards_in]
    order += sorted(f for f in boards_in if f not in order)
    boards = []
    for f in order:
        b = boards_in[f] if isinstance(boards_in[f], dict) else {}
        if f not in files or not is_board(f) or len(boards) >= MAX_BOARDS:
            continue
        page = b.get("page") if b.get("page") in page_ids else None
        boards.append({"id": f, "file": f, "x": _num(b.get("x"), -XY, XY, 0), "y": _num(b.get("y"), -XY, XY, 0),
                       "w": _num(b.get("w"), *SIDE, W), "h": _num(b.get("h"), *SIDE, H),
                       "title": _line(b.get("title"), 120) or titles.get(f) or f.rsplit("/", 1)[-1].rsplit(".", 1)[0],
                       "page": page, "expand": "fill" if b.get("expand") == "fill" else None,
                       "interactive": b.get("is_interactive") is True})
    if not boards:  # pasta sem índice: os .html em linha
        x = 0
        for f in sorted(f for f in files if is_board(f) and "/" not in f)[:MAX_BOARDS]:
            boards.append({"id": f, "file": f, "x": x, "y": 0, "w": 1280, "h": 800, "title": titles.get(f) or f.rsplit(".", 1)[0],
                           "page": None, "expand": None, "interactive": False})
            x += 1280 + GAP
    notes = []
    for nid, n in (raw.get("notes") or {}).items() if isinstance(raw.get("notes"), dict) else []:
        if not isinstance(n, dict) or n.get("kind") != "title1" or not ID.fullmatch(str(nid)) or len(notes) >= 100:
            continue  # stickies e formas são do editor do Claude; aqui só os títulos de grupo
        text = _line(n.get("text"), 200)
        if text:
            notes.append({"id": nid, "x": _num(n.get("x"), -XY, XY, 0), "y": _num(n.get("y"), -XY, XY, 0), "text": text,
                          "maxW": _num(n.get("maxW"), 40, 40000, None), "maxH": _num(n.get("maxH"), 20, 4000, None),
                          "page": n.get("page") if n.get("page") in page_ids else None})
    launch = raw.get("launch") if isinstance(raw.get("launch"), dict) else {}
    files_ok = {b["file"] for b in boards}
    out_launch = {"view": "focused" if launch.get("view") == "focused" and launch.get("file") in files_ok else "canvas"}
    if out_launch["view"] == "focused":
        out_launch["file"] = launch["file"]
    if launch.get("page") in page_ids:
        out_launch["page"] = launch["page"]
    return {"title": _line(raw.get("title"), 120), "launch": out_launch, "pages": pages, "boards": boards, "notes": notes}


def legacy():
    """Um artefato de um .html só (o formato de antes): o mesmo arquivo em Desktop e em Mobile, lado a lado."""
    return {"title": "", "launch": {"view": "canvas"}, "pages": [], "notes": [], "legacy": True,
            "boards": [{"id": "desktop", "file": "index.html", "x": 0, "y": 0, "w": 1280, "h": 800, "title": "Desktop · 1280",
                        "page": None, "expand": "fill", "interactive": False},
                       {"id": "mobile", "file": "index.html", "x": 1280 + GAP, "y": 0, "w": 390, "h": 844, "title": "Mobile · 390",
                        "page": None, "expand": "fill", "interactive": False}]}


def main_file(canvas):
    """O quadro que representa o artefato (print do card, "deveria ficar assim"): o do launch ou o primeiro."""
    files = [b["file"] for b in canvas.get("boards") or []]
    f = (canvas.get("launch") or {}).get("file")
    return f if f in files else (files[0] if files else None)
