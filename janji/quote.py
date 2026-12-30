"""Deterministic quote, cut list and board layout. No model is involved here.

All money is integer rupiah. Every number that ends up in a quote is computed
from the verified job spec and the workshop price book, so the same input
always gives the same quote.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PRICEBOOK = ROOT / "data" / "pricebook.json"

# Part templates. Sizes are in cm and derived from the item's outer size
# (L = length, W = width/depth, H = height). Each part: name, qty, length, width, thickness.
# Labour hours are per unit of the item.

def _table_parts(L, W, H, t=3.0):
    return [
        ("Top board", 1, L, W, t),
        ("Leg", 4, H - t, 7.0, 7.0),
        ("Long apron", 2, L - 20, 8.0, 2.5),
        ("Short apron", 2, W - 20, 8.0, 2.5),
    ], 14.0

def _chair_parts(L, W, H, t=2.5):
    seat_h = min(45.0, H * 0.5) if H else 45.0
    return [
        ("Seat", 1, W, W, t),
        ("Front leg", 2, seat_h - t, 4.5, 4.5),
        ("Back leg / post", 2, H - t, 4.5, 4.5),
        ("Side rail", 2, W - 9, 6.0, 2.2),
        ("Front/back rail", 2, W - 9, 6.0, 2.2),
        ("Back slat", 3, W - 9, 5.0, 1.8),
    ], 6.0

def _cabinet_parts(L, W, H, t=2.0, doors=None):
    n_doors = int(doors) if doors else (2 if L > 80 else 1)
    return [
        ("Side panel", 2, H, W, t),
        ("Top / bottom", 2, L - 2 * t, W, t),
        ("Shelf", max(1, int(H // 40) - 1), L - 2 * t, W - 2, t),
        ("Back panel", 1, H - 2, L - 2, 0.9),
        ("Door", n_doors, H - 4, (L - 4) / n_doors, t),
        ("Plinth", 2, L - 6, 8.0, t),
    ], 14.0 + 2.5 * n_doors

def _shelf_parts(L, W, H, t=2.0):
    n = max(2, int(H // 35) + 1)
    return [
        ("Side panel", 2, H, W, t),
        ("Shelf", n, L - 2 * t, W, t),
        ("Back rail", 2, L - 2 * t, 6.0, t),
    ], 8.0

def _bed_parts(L, W, H, t=3.0):
    return [
        ("Side rail", 2, L + 10, 20.0, t),
        ("Headboard panel", 1, W + 10, H, t),
        ("Footboard panel", 1, W + 10, 40.0, t),
        ("Head post", 2, H + 10, 8.0, 8.0),
        ("Foot post", 2, 50.0, 8.0, 8.0),
        ("Slat", max(8, int(L // 12)), W + 4, 8.0, 2.0),
        ("Centre beam", 1, L, 8.0, 4.0),
    ], 20.0

def _bench_parts(L, W, H, t=3.0):
    return [
        ("Seat board", 1, L, W, t),
        ("Leg", 4, H - t, 6.0, 6.0),
        ("Long stretcher", 2, L - 16, 6.0, 2.5),
    ], 6.0

def _desk_parts(L, W, H, t=2.5):
    parts, _ = _table_parts(L, W, H, t)
    parts = list(parts) + [("Drawer front", 2, (L - 30) / 2, 14.0, 2.0)]
    return parts, 16.0

def _kitchen_parts(L, W, H, t=1.8):
    modules = max(1, round(L / 60))
    mw = L / modules
    parts = [
        ("Carcass side", modules + 1, H - 10, W, t),
        ("Carcass bottom", modules, mw - 2 * t, W, t),
        ("Top rail", modules * 2, mw - 2 * t, 10.0, t),
        ("Shelf", modules, mw - 2 * t, W - 5, t),
        ("Door", modules, H - 14, mw - 0.6, t),
        ("Back panel", modules, H - 12, mw, 0.6),
        ("Plinth", 1, L, 10.0, t),
        ("Worktop", 1, L, W + 2, 3.0),
    ]
    return parts, 10.0 + 6.0 * modules

def _nightstand_parts(L, W, H, t=1.8):
    return [
        ("Side panel", 2, H, W, t),
        ("Top", 1, L, W, t),
        ("Bottom / shelf", 2, L - 2 * t, W - 1, t),
        ("Drawer front", 1, L - 4, 14.0, t),
        ("Drawer box side", 2, W - 6, 12.0, 1.2),
        ("Back panel", 1, H - 2, L - 2, 0.6),
    ], 7.0

def _tv_parts(L, W, H, t=2.0):
    doors = 2 if L <= 120 else 3
    return [
        ("Side panel", 2, H, W, t),
        ("Top / bottom", 2, L, W, t),
        ("Divider", doors - 1, H - 2 * t, W - 2, t),
        ("Door / flap", doors, H - 6, (L - 6) / doors, t),
        ("Back panel", 1, H - 2, L - 2, 0.6),
        ("Plinth", 2, L - 6, 6.0, t),
    ], 12.0

def _generic_parts(L, W, H, t=2.5):
    return [("Panel", 1, L, W, t)], 6.0

TEMPLATES = {
    "table": _table_parts,
    "dining table": _table_parts,
    "coffee table": _table_parts,
    "chair": _chair_parts,
    "cabinet": _cabinet_parts,
    "wardrobe": _cabinet_parts,
    "shelf": _shelf_parts,
    "bookshelf": _shelf_parts,
    "bed": _bed_parts,
    "bench": _bench_parts,
    "desk": _desk_parts,
    "kitchen": _kitchen_parts,
    "nightstand": _nightstand_parts,
    "tv": _tv_parts,
}

DEFAULT_SIZES = {  # L, W, H in cm when the customer gave no size
    "table": (160, 80, 75), "chair": (45, 45, 90), "cabinet": (120, 45, 180),
    "wardrobe": (150, 60, 200), "shelf": (90, 30, 180), "bed": (200, 160, 100),
    "bench": (120, 35, 45), "desk": (120, 60, 75), "kitchen": (240, 60, 85),
    "nightstand": (50, 40, 55), "tv": (160, 40, 50),
}

ITEM_WORDS = {
    "meja makan": "table", "meja kopi": "table", "meja": "table", "table": "table",
    "kursi": "chair", "chair": "chair",
    "lemari pakaian": "wardrobe", "lemari baju": "wardrobe", "wardrobe": "wardrobe",
    "lemari": "cabinet", "cabinet": "cabinet", "bufet": "cabinet",
    "rak buku": "shelf", "rak": "shelf", "shelf": "shelf",
    "tempat tidur": "bed", "ranjang": "bed", "dipan": "bed", "bed": "bed",
    "bangku": "bench", "bench": "bench",
    "meja kerja": "desk", "desk": "desk",
}


def normalize_item(name: str) -> str:
    from .extract import item_kind  # same vocabulary as the reader (typos, Javanese, English)
    k = item_kind(name or "")
    if k:
        return k
    n = (name or "").lower().strip()
    for word in sorted(ITEM_WORDS, key=len, reverse=True):
        if word in n:
            return ITEM_WORDS[word]
    return "generic"


FINISH_FACTORS = [  # (words, factor, label)
    (("tanpa finishing", "mentahan", "unfinished", "raw"), 0.0, "no finishing"),
    (("duco",), 1.5, "duco paint"),
    (("politur", "plitur"), 1.25, "French polish"),
    (("melamin",), 1.0, "melamine"),
]


def finish_factor(finish: str | None) -> tuple[float, str]:
    f = (finish or "").lower()
    for words, factor, label in FINISH_FACTORS:
        if any(w in f for w in words):
            return factor, label
    return 1.0, "standard finish"


def load_pricebook(path: Path | str | None = None) -> dict:
    p = Path(path) if path else DEFAULT_PRICEBOOK
    return json.loads(p.read_text())


def _round_rp(x: float, step: int = 1000) -> int:
    return int(math.ceil(x / step) * step)


def cut_list(item: dict) -> dict:
    kind = normalize_item(item.get("type", ""))
    dims = item.get("dimensions_cm") or {}
    base = DEFAULT_SIZES.get(kind, (100, 50, 75))
    assumed = []
    L = dims.get("length")
    W = dims.get("width")
    H = dims.get("height")
    if not L:
        L = base[0]; assumed.append("length")
    if not W:
        W = base[1]; assumed.append("width")
    if not H:
        H = base[2]; assumed.append("height")
    if kind == "bed" and W > L:  # customers write beds as width x length ("180x200")
        L, W = W, L
    fn = TEMPLATES.get(kind, _generic_parts)
    if kind in ("cabinet", "wardrobe") and item.get("doors"):
        raw, hours = fn(float(L), float(W), float(H), doors=item["doors"])
    else:
        raw, hours = fn(float(L), float(W), float(H))
    parts = []
    for name, qty, pl, pw, pt in raw:
        qty = int(qty)
        if qty <= 0 or pl <= 0 or pw <= 0:
            continue
        parts.append({
            "part": name, "qty": qty,
            "length_cm": round(pl, 1), "width_cm": round(pw, 1), "thickness_cm": round(pt, 1),
            "volume_m3": round(qty * pl * pw * pt / 1e6, 5),
        })
    qty_items = int(item.get("quantity") or 1)
    return {
        "kind": kind,
        "outer_cm": {"length": L, "width": W, "height": H},
        "assumed_dimensions": assumed,
        "quantity": qty_items,
        "parts": parts,
        "labor_hours_each": hours,
        "net_volume_m3_each": round(sum(p["volume_m3"] for p in parts), 5),
    }


def board_layout(parts: list[dict], quantity: int, board: dict) -> dict:
    """Shelf packing of every piece onto boards of one stock size.

    Pieces longer than the board are split across boards only in the count of
    board-lengths they need (reported as 'long pieces'). Pieces wider than the
    board are ripped from several boards side by side (e.g. a table top).
    """
    BL = float(board["length_cm"])
    BW = float(board["width_cm"])
    pieces = []
    for p in parts:
        for _ in range(p["qty"] * quantity):
            length = p["length_cm"]
            strips = max(1, math.ceil(p["width_cm"] / BW - 1e-9))
            segments = max(1, math.ceil(p["length_cm"] / BL - 1e-9))
            for _s in range(strips):
                for _g in range(segments):
                    pieces.append({"part": p["part"], "length": min(length, BL) if segments == 1 else BL})
    pieces.sort(key=lambda x: -x["length"])
    boards: list[dict] = []
    kerf = 0.4
    for pc in pieces:
        placed = False
        for b in boards:
            if b["used"] + pc["length"] + kerf <= BL + 1e-9:
                b["pieces"].append(pc)
                b["used"] += pc["length"] + kerf
                placed = True
                break
        if not placed:
            boards.append({"pieces": [pc], "used": pc["length"]})
    total_len = len(boards) * BL
    used = sum(pc["length"] for pc in pieces)
    return {
        "board_cm": {"length": BL, "width": BW},
        "boards_needed": len(boards),
        "utilization_pct": round(100 * used / total_len, 1) if total_len else 0,
        "boards": [[{"part": pc["part"], "length_cm": round(pc["length"], 1)} for pc in b["pieces"]] for b in boards],
    }


def surface_m2(parts: list[dict]) -> float:
    s = 0.0
    for p in parts:
        l, w, t = p["length_cm"], p["width_cm"], p["thickness_cm"]
        s += p["qty"] * 2 * (l * w + l * t + w * t) / 1e4
    return s


def quote_job(job: dict, pb: dict, fx: dict | None = None) -> dict:
    """Price a whole job (one or more items)."""
    lines = []
    totals = {"wood": 0, "labor": 0, "finish": 0}
    warnings = []
    for item in job.get("items", []):
        cl = cut_list(item)
        wood_key = (item.get("wood") or "").lower().strip()
        wood = pb["woods"].get(wood_key)
        if wood is None:
            wood_key = "jati"
            wood = pb["woods"]["jati"]
            warnings.append(f"Wood not stated for {item.get('type', 'item')}; priced as jati (teak).")
        q = cl["quantity"]
        gross_m3 = cl["net_volume_m3_each"] * q * (1 + pb["waste_pct"] / 100)
        wood_cost = gross_m3 * wood["price_per_m3"]
        labor = cl["labor_hours_each"] * q * pb["labor_hour_rate"]
        ff, flabel = finish_factor(item.get("finish"))
        finish = surface_m2(cl["parts"]) * q * pb["finish_per_m2"] * ff
        layout = board_layout(cl["parts"], q, pb["board"])
        if cl["assumed_dimensions"]:
            warnings.append(
                f"{item.get('type', 'item')}: {', '.join(cl['assumed_dimensions'])} not given; standard size used.")
        lines.append({
            "item": item.get("type", "item"),
            "kind": cl["kind"],
            "quantity": q,
            "wood": wood_key,
            "wood_label": wood["label"],
            "outer_cm": cl["outer_cm"],
            "assumed_dimensions": cl["assumed_dimensions"],
            "cut_list": cl["parts"],
            "net_volume_m3": round(cl["net_volume_m3_each"] * q, 5),
            "gross_volume_m3": round(gross_m3, 5),
            "wood_cost": _round_rp(wood_cost),
            "labor_hours": cl["labor_hours_each"] * q,
            "labor_cost": _round_rp(labor),
            "finish_cost": _round_rp(finish),
            "finish_label": flabel,
            "finish": item.get("finish"),
            "doors": item.get("doors"),
            "boards": layout,
        })
        totals["wood"] += _round_rp(wood_cost)
        totals["labor"] += _round_rp(labor)
        totals["finish"] += _round_rp(finish)
    delivery = pb["delivery_flat"] if job.get("delivery", True) else 0
    subtotal = totals["wood"] + totals["labor"] + totals["finish"] + delivery
    margin = subtotal * pb["margin_pct"] / 100
    total = _round_rp(subtotal + margin, 10000)
    budget = job.get("budget_idr")
    foreign = job.get("budget") if (job.get("budget") or {}).get("currency", "IDR") != "IDR" else None
    fx_out = None
    if fx and fx.get("rate"):
        fx_out = dict(fx)
        fx_out["total"] = round(total * fx["rate"], 2)
        fx_out["deposit"] = round(_round_rp(total * pb["deposit_pct"] / 100, 10000) * fx["rate"], 2)
    if foreign and not budget and fx and fx.get("rate") and fx.get("currency") == foreign["currency"]:
        budget = _round_rp(foreign["amount"] / fx["rate"])
    budget_note = None
    if budget:
        cur = f" ({foreign['currency']} {foreign['amount']:,.0f} at the ECB rate of {fx['date']})" if foreign and fx_out else ""
        if total <= budget:
            budget_note = f"Within the customer's budget of Rp {budget:,.0f}{cur}.".replace(",", ".")
        else:
            over = total - budget
            budget_note = f"Rp {over:,.0f} over the customer's budget of Rp {budget:,.0f}{cur}.".replace(",", ".")
    elif foreign:
        warnings.append(f"Budget is in {foreign['currency']}; no exchange rate was available, so it was not compared.")
    return {
        "currency": "IDR",
        "lines": lines,
        "materials": totals["wood"],
        "labor": totals["labor"],
        "finish": totals["finish"],
        "delivery": delivery,
        "subtotal": subtotal,
        "margin": _round_rp(margin),
        "total": total,
        "deposit": _round_rp(total * pb["deposit_pct"] / 100, 10000),
        "deposit_pct": pb["deposit_pct"],
        "valid_days": pb["quote_valid_days"],
        "budget_idr": budget,
        "budget_note": budget_note,
        "fx": fx_out,
        "warnings": warnings,
    }


def rupiah(n: float) -> str:
    return "Rp " + f"{int(round(n)):,}".replace(",", ".")
