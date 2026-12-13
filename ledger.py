"""
B4 訊號累計帳本（2026-12 起）

  state.json 的 "ledger"＝{ "YYYY-MM": {"updated": 資料日期, "buys": [{id, name, date, close, first, k}]} }
  每月處理時寫入該月的訊號（同月重跑會覆蓋同一月），之後不再改寫，保留「當時通知的內容」。
  兩種買法：every＝訊號成立的每個月都買；first＝只買連續訊號的第一個月（first＝True）
  每次投入 AMT 元，以觀察日收盤成交、買了不賣；市值用含息報酬指數（股利再投入），不含手續費與稅。
"""
LEDGER_START = "2026-12"
MODES = {"every": "每月都買", "first": "只買第一個月"}


def record(ledger, res):
    """把本期訊號寫進帳本（回傳新的 dict；早於 LEDGER_START 的月份不記）。"""
    out = dict(ledger or {})
    if res["month"] >= LEDGER_START:
        out[res["month"]] = {"updated": res["updated"], "buys": [
            {k: e[k] for k in ("id", "name", "date", "close", "first", "k")} for e in res["events"]]}
    return out


def _tr_at(trs, months, m):
    """該檔在 m 月（或之前最近一個有資料的月份）的含息指數。"""
    best = None
    for x in months:
        if x <= m:
            best = x
        else:
            break
    return trs[best] if best else None


def stats(ledger, td, amt, mode):
    """回傳 {months, cost[], value[], total{cost, value, n}, hold[{id, name, n, cost, value, last}]}；帳本為空時 None。"""
    if not ledger:
        return None
    rows = {s["id"]: s for s in td["stocks"]}
    trs = {sid: {r["m"]: r["tr"] for r in s["rows"]} for sid, s in rows.items()}
    ms_of = {sid: sorted(v) for sid, v in trs.items()}
    latest = max(s["rows"][-1]["m"] for s in td["stocks"])
    m0 = min(ledger)
    months = sorted({r["m"] for s in td["stocks"] for r in s["rows"] if m0 <= r["m"] <= latest})
    buys = [(m, b) for m, e in sorted(ledger.items()) for b in e["buys"] if mode == "every" or b["first"]]
    cost, value = [], []
    for t in months:
        got = [(m, b) for m, b in buys if m <= t]
        cost.append(amt * len(got))
        value.append(sum(amt * _tr_at(trs[b["id"]], ms_of[b["id"]], t) / trs[b["id"]][m] for m, b in got))
    hold = {}
    for m, b in buys:
        h = hold.setdefault(b["id"], {"id": b["id"], "name": b["name"], "n": 0, "cost": 0, "value": 0.0, "last": m})
        h["n"] += 1
        h["cost"] += amt
        h["value"] += amt * _tr_at(trs[b["id"]], ms_of[b["id"]], latest) / trs[b["id"]][m]
        h["last"] = max(h["last"], m)
    return {"months": months, "cost": cost, "value": value, "total": {"cost": cost[-1] if cost else 0, "value": value[-1] if value else 0.0, "n": len(buys)},
            "hold": sorted(hold.values(), key=lambda h: -h["value"])}
