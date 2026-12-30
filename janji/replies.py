"""Reply drafts and the morning brief. Built from checked facts only."""
from __future__ import annotations

import datetime as dt

from .quote import rupiah

ITEM_EN = {"meja makan": "dining table", "meja": "table", "kursi": "chair", "lemari": "cabinet",
           "lemari pakaian": "wardrobe", "rak": "shelf", "rak buku": "bookshelf", "tempat tidur": "bed",
           "bangku": "bench", "meja kerja": "desk", "meja tamu": "coffee table", "meja bundar": "round table",
           "meja rias": "dressing table", "rak tv": "TV cabinet", "nakas": "nightstand", "kitchen set": "kitchen set",
           "bufet": "sideboard"}
WOOD_ID = {"jati": "jati", "mahoni": "mahoni", "mindi": "mindi", "sonokeling": "sonokeling", "pinus": "pinus",
           "kamper": "kamper", "meranti": "meranti", "trembesi": "trembesi"}


def _money(amount: float, cur: str) -> str:
    if cur == "JPY":
        return f"JPY {amount:,.0f}"
    return f"{cur} {amount:,.0f}"

MONTH_ID = ["", "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus",
            "September", "Oktober", "November", "Desember"]


def tanggal(iso: str | None, lang="id") -> str:
    if not iso:
        return ""
    d = dt.date.fromisoformat(iso)
    if lang == "id":
        return f"{d.day} {MONTH_ID[d.month]} {d.year}"
    return d.strftime("%-d %B %Y")


def _size(line) -> str:
    o = line["outer_cm"]
    def f(x):
        return str(int(x)) if float(x).is_integer() else str(x)
    return f"{f(o['length'])}×{f(o['width'])}×{f(o['height'])} cm"


def draft_reply(job: dict, quote: dict, workshop="Bengkel Kayu", lang="id") -> str:
    name = job.get("customer")
    lines = quote["lines"]
    if lang == "id":
        out = [f"Halo{' ' + name if name else ''}, terima kasih sudah menghubungi {workshop}."]
        if lines:
            out.append("Berikut penawaran untuk pesanan Bapak/Ibu:")
            for ln in lines:
                wood = f" kayu {WOOD_ID.get(ln['wood'], ln['wood'])}" if ln.get("wood") else ""
                extra = f", {ln['doors']} pintu" if ln.get("doors") else ""
                fin = f", finishing {ln['finish']}" if ln.get("finish") else ""
                out.append(f"• {ln['quantity']} {ln['item']}{wood}, ukuran {_size(ln)}{extra}{fin}")
            out.append(f"Total: {rupiah(quote['total'])} (sudah termasuk bahan, pengerjaan, finishing"
                       + (" dan pengiriman" if quote["delivery"] else "") + ").")
            out.append(f"Uang muka {quote['deposit_pct']}%: {rupiah(quote['deposit'])}. "
                       f"Penawaran berlaku {quote['valid_days']} hari.")
        if job.get("deadline"):
            out.append(f"Target selesai yang Bapak/Ibu minta: {tanggal(job['deadline'])}. Kami kabari apakah jadwalnya memungkinkan.")
        if quote.get("budget_note") and quote.get("budget_idr") and quote["total"] > quote["budget_idr"]:
            out.append("Kalau perlu menyesuaikan anggaran, kami bisa menawarkan pilihan kayu atau ukuran lain.")
        missing = [ln["item"] for ln in lines if ln["assumed_dimensions"]]
        if missing:
            out.append("Boleh kami konfirmasi ukuran pastinya? Ada ukuran yang belum disebutkan, jadi kami pakai ukuran standar dulu.")
        out.append("Apakah penawaran ini cocok?")
        return "\n".join(out)
    out = [f"Hello{' ' + name if name else ''}, thank you for contacting {workshop}."]
    if lines:
        out.append("Here is our quote for your order:")
        for ln in lines:
            item = ITEM_EN.get(ln["item"].lower(), ln["item"])
            extra = f", {ln['doors']} doors" if ln.get("doors") else ""
            fin = f", {ln['finish']} finish" if ln.get("finish") else ""
            out.append(f"• {ln['quantity']} × {item}, {ln['wood_label']}, {_size(ln)}{extra}{fin}")
        fx = quote.get("fx")
        approx = f" ≈ {_money(fx['total'], fx['currency'])} at the ECB rate of {fx['date']}" if fx else ""
        out.append(f"Total: {rupiah(quote['total'])}{approx} (materials, labour, finishing"
                   + (" and delivery within Java" if quote["delivery"] else "") + " included).")
        out.append(f"Deposit {quote['deposit_pct']}%: {rupiah(quote['deposit'])}. "
                   f"This quote is valid for {quote['valid_days']} days.")
    if job.get("deadline"):
        out.append(f"Your requested date: {tanggal(job['deadline'], 'en')}. We will confirm whether the schedule works.")
    if any(ln["assumed_dimensions"] for ln in lines):
        out.append("Could you confirm the exact sizes? Some were not mentioned, so we used standard sizes for now.")
    out.append("Does this quote work for you?")
    return "\n".join(out)


def morning_brief(jobs: list[dict], today: dt.date) -> dict:
    """What the maker should do today, computed from the ledger."""
    actions = []
    money_open = 0
    for j in jobs:
        st = j["status"]
        if st in ("delivered", "paid", "lost"):
            continue
        cust = j.get("customer") or f"Job #{j.get('num') or j['id']}"
        total = j["quote"].get("total", 0)
        created = dt.date.fromisoformat(j["created_at"][:10])
        age = (today - created).days
        dl = dt.date.fromisoformat(j["deadline"]) if j.get("deadline") else None
        if st == "draft":
            actions.append({"job_id": j["id"], "num": j.get("num") or j["id"], "priority": 2, "customer": cust,
                            "action": "Review the draft quote and send the reply",
                            "why": f"read {age} day(s) ago, not sent yet"})
        elif st == "quoted":
            money_open += total
            fu = dt.date.fromisoformat(j["follow_up"]) if j.get("follow_up") else created + dt.timedelta(days=2)
            valid_until = created + dt.timedelta(days=j["quote"].get("valid_days", 7))
            if today >= fu:
                actions.append({"job_id": j["id"], "num": j.get("num") or j["id"], "priority": 1 if today > valid_until else 2, "customer": cust,
                                "action": "Follow up: the quote has had no answer",
                                "why": f"quoted {age} day(s) ago; valid until {valid_until.isoformat()}"})
        elif st in ("approved", "in_progress"):
            money_open += total
            if st == "approved":
                actions.append({"job_id": j["id"], "num": j.get("num") or j["id"], "priority": 2, "customer": cust,
                                "action": "Collect the deposit and start cutting",
                                "why": f"deposit {rupiah(j['quote'].get('deposit', 0))}"})
        if dl and st in ("approved", "in_progress", "quoted", "draft"):
            left = (dl - today).days
            if left < 0:
                actions.append({"job_id": j["id"], "num": j.get("num") or j["id"], "priority": 0, "customer": cust,
                                "action": "Deadline has passed", "why": f"was due {dl.isoformat()}"})
            elif left <= 7:
                actions.append({"job_id": j["id"], "num": j.get("num") or j["id"], "priority": 1, "customer": cust,
                                "action": f"Deadline in {left} day(s)", "why": f"due {dl.isoformat()}"})
    actions.sort(key=lambda a: (a["priority"], a["job_id"]))
    open_jobs = [j for j in jobs if j["status"] not in ("delivered", "paid", "lost")]
    return {
        "day": today.isoformat(),
        "open_jobs": len(open_jobs),
        "value_in_play": money_open,
        "actions": actions,
        "summary": (f"{len(actions)} thing(s) to do today across {len(open_jobs)} open job(s)."
                    if actions else "Nothing urgent today. The bench is clear."),
    }
