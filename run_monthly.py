"""
每月觀察日後：增量更新 60 檔資料 → 偵測 B4 買進訊號（C：4月±8%・EPS2份・排除近2季衰退）→ 寫入累計帳本 → 產生網頁 → ntfy 通知

  觀察日＝每月 17 日（休市順延到下一個交易日）；本程式在 15～25 日每天執行一次（時機與通知規則見 timing.py）：
  觀察日之前以當天收盤「暫定」、之後以觀察日收盤「確認」；每次都重抓「法定期限已過但還沒有」的財報，直到全部抓到；
  本月出現還沒通知過的買點個股時，通知本月所有買點。觀察日已確認且財報齊全（或已到 25 日）後，本月不再執行。
  原始資料存在私有 repo（checkout 到 data/；只留計算用得到的欄位、一筆一行），每次只抓最後日期之後的資料（往前重疊一段以接收更正），
  合併後由 GitHub Actions commit 回私有 repo；新加入的個股才會從頭抓。財報只在法定期限所在月份（4、5、8、11 月）更新。
  用法：出現 B4 訊號就投入固定金額、買了不賣（分析專案「B4 訊號定額累積」）；通知列出本月有訊號的個股與收盤價，
  標明「第一個月」或「持續第 N 個月」。2026-12 起觀察日確認的訊號寫進 state.json 的帳本（只記錄，通知與網頁只列買點）。
  網頁輸出到 site/index.html（由 GitHub Actions 發布到 GitHub Pages）：本月買點個股的走勢圖。

環境變數：
  NTFY_TOPIC     ntfy topic（必填，除非 --dry-run）
  NTFY_SERVER    預設 https://ntfy.sh
  FINMIND_TOKEN  FinMind token（建議；沒有時遇到流量限制會暫停等待）
  PAGES_URL      網頁網址，例 https://<帳號>.github.io/<repo>/
用法：python run_monthly.py [--force 不看 state、本月重跑] [--dry-run 不發通知、不寫 state] [--offline 不抓資料，只用 data/ 既有資料]
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).parent
DATA, OUT, SITE = HERE / "data", HERE / "output", HERE / "site"
STATE = HERE / "state.json"
API = "https://api.finmindtrade.com/api/v4/data"
START_M = "2016-12"            # 交易狀態起算月（與分析專案相同）
OBS_DAY = 17
TOKEN = os.environ.get("FINMIND_TOKEN", "")
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
PAGES_URL = os.environ.get("PAGES_URL", "").rstrip("/") + "/"
JOBS = [("financial", "TaiwanStockFinancialStatements", "2014-01-01"), ("price", "TaiwanStockPrice", "2015-01-01"),
        ("dividend", "TaiwanStockDividendResult", "2015-01-01"), ("split", "TaiwanStockSplitPrice", "2015-01-01"),
        ("revenue", "TaiwanStockMonthRevenue", "2013-01-01")]
TW = timezone(timedelta(hours=8))
FIN_MONTHS = {4, 5, 8, 11}   # 財報法定期限（3/31、5/15、8/14、11/14）所在月份才更新財報，其他月份不必抓
# 各資料集保留的欄位、合併用的鍵、增量抓取時往前重疊的天數（接收補登與更正）
KEEP = {"price": (["date", "close"], ("date",), 10),
        "financial": (["date", "type", "value"], ("date", "type"), 400),
        "dividend": (["date", "before_price", "after_price", "stock_and_cache_dividend"], ("date",), 400),
        "split": (["date", "type", "before_price", "after_price"], ("date",), 400),
        "revenue": (["date", "revenue_year", "revenue_month", "revenue"], ("revenue_year", "revenue_month"), 120)}


def slim(name, recs):
    cols = KEEP[name][0]
    if name == "financial":
        recs = [x for x in recs if x.get("type") == "EPS"]   # 計算只用到 EPS
    return [{c: x[c] for c in cols} for x in recs]


def canon(name, recs):
    """固定排序（日期、再依合併鍵），讓種子資料與增量更新的檔案格式一致。"""
    key = KEEP[name][1]
    return sorted(recs, key=lambda x: (x["date"],) + tuple(str(x[c]) for c in key))


def save(path, recs):
    """一筆一行的 JSON 陣列：每月只多幾行，git diff 很小。"""
    NL = chr(10)
    path.write_text("[" + NL + ("," + NL).join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in recs) + NL + "]" + NL, encoding="utf-8")


def update(sid, name, ds, start0):
    """增量更新一個資料檔，回傳新增／更新的筆數。"""
    f = DATA / f"{sid}_{name}.json"
    old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    _, key, overlap = KEEP[name]
    if old:
        last = max(x["date"] for x in old)
        start = (datetime.strptime(last, "%Y-%m-%d") - timedelta(days=overlap)).strftime("%Y-%m-%d")
    else:
        start = start0
    new = slim(name, fetch(ds, sid, start))
    k = lambda x: tuple(x[c] for c in key)
    merged = {k(x): x for x in old}
    changed = sum(1 for x in new if merged.get(k(x)) != x)
    merged.update({k(x): x for x in new})
    recs = canon(name, merged.values())
    if changed or not f.exists():
        save(f, recs)
    return changed


def fetch(ds, sid, start):
    params = {"dataset": ds, "data_id": sid, "start_date": start}
    headers = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}
    for attempt in range(30):
        try:
            r = requests.get(API, params=params, headers=headers, timeout=60)
            js = r.json()
        except Exception as e:   # 網路錯誤：稍後重試
            print(f"  {sid} {ds} 連線錯誤，30 秒後重試：{e}", flush=True)
            time.sleep(30)
            continue
        if js.get("msg") == "success":
            return js["data"]
        if r.status_code == 402 or "limit" in str(js.get("msg", "")).lower():
            print(f"  FinMind 流量限制（{js.get('msg')}），暫停 10 分鐘", flush=True)
            time.sleep(600)
            continue
        if ds == "TaiwanStockSplitPrice":   # 沒有分割資料的個股會回錯誤訊息
            return []
        raise RuntimeError(f"{sid} {ds}: {js.get('msg')}")
    raise RuntimeError(f"{sid} {ds}: 重試次數用完")


def observation_day(today):
    """本月觀察日：17 日（含）之後第一個有 0050 收盤的交易日；還沒有資料就回傳 None。"""
    first = today.replace(day=OBS_DAY).strftime("%Y-%m-%d")
    px = fetch("TaiwanStockPrice", "0050", first)
    days = sorted(x["date"] for x in px if x["date"][:7] == first[:7] and x["close"] > 0)
    return days[0] if days else None


def link(pages_url, sid):
    return f"{pages_url}#{sid}" if pages_url != "/" else ""


def build_summary(res, pages_url, stats=None, new=(), dropped=(), final=True, missing=()):
    """本月買點通知（純文字，內文不出現網址）。回傳 (標題, 內文, 點通知開啟的網址, 底部按鈕)；沒有買點回傳 None。
    列出本月「所有」買點（new 標 🆕）；dropped＝先前通知過、現在不符合的 [(代號, 名稱)]；final＝觀察日收盤已確認（否則為暫定）；
    missing＝財報還沒抓到的個股數量用。底部按鈕：每檔一個、開到網頁上該檔的走勢圖；ntfy 每則最多 3 個按鈕，
    超過 3 檔時前 2 檔＋「全部 N 檔」（開網頁）。stats 保留參數相容、不再顯示（通知只列買點）。"""
    evs = res["events"]
    if not evs:
        return None
    new = set(new)
    evs = sorted(evs, key=lambda e: e["id"] not in new)          # 新出現的排前面（按鈕也優先給新個股）
    run = lambda e: "第一個月" if e["first"] else "持續第 %d 個月" % e["k"]
    item = lambda e: f"- {e['name']} {e['id']}　收盤 {e['close']}　（{run(e)}）" + (" 🆕" if e["id"] in new else "")
    when = res["updated"] if final else f"{res['updated']}（暫定：以當天收盤試算，17 日觀察日收盤確認）"
    lines = [f"資料日期：{when}", "策略：B4 訊號定額累積（有訊號就買、買了不賣）", "",
             f"🟢 本月買點 {len(evs)} 檔" + (f"（新增 {len(new)} 檔）" if new else "")] + [item(e) for e in evs]
    if dropped:
        lines += ["", "⚪ 先前通知、目前不符合：" + "、".join(f"{n} {i}" for i, n in dropped)]
    if missing:
        lines += ["", f"財報尚未齊全 {len(missing)} 檔，抓到後會再檢查"]
    title = f"{res['month']} 買進訊號{'' if final else '（暫定）'}：{len(evs)} 檔" + (f"，新增 {len(new)} 檔" if new else "")
    if pages_url == "/":
        return title, chr(10).join(lines), None, []
    btn = lambda e: {"action": "view", "label": f"{e['name']} {e['id']}", "url": link(pages_url, e["id"])}
    acts = [btn(e) for e in evs] if len(evs) <= 3 else [btn(e) for e in evs[:2]] + [
        {"action": "view", "label": f"全部 {len(evs)} 檔", "url": pages_url}]
    return title, chr(10).join(lines), pages_url, acts


def notify(title, body, click=None, actions=(), tags=()):
    """用 JSON 發布（純文字；點通知開啟 click 網址；actions＝底部按鈕）。"""
    if not NTFY_TOPIC:
        raise RuntimeError("未設定 NTFY_TOPIC")
    msg = {"topic": NTFY_TOPIC, "title": title, "message": body, "tags": list(tags), "actions": list(actions)}
    if click:
        msg["click"] = click
    r = requests.post(NTFY_SERVER, json=msg, timeout=30)
    r.raise_for_status()


def main():
    force, dry, offline = "--force" in sys.argv, "--dry-run" in sys.argv, "--offline" in sys.argv
    today = datetime.now(TW)
    month = today.strftime("%Y-%m")
    sys.path.insert(0, str(HERE))
    import timing                                  # noqa: E402
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if state.get("processed") == month and not force:
        print(f"{month} 已處理過，略過"); return
    if today.day < timing.FIRST_DAY and not force and not offline:
        print(f"還沒到 {timing.FIRST_DAY} 日"); return
    cur = state.get("cur") if (state.get("cur") or {}).get("month") == month else {"month": month, "notified": {}, "full": False, "final_full": False}
    obs = None if offline else observation_day(today)
    final = bool(obs) or offline       # 離線試算視為已確認（用既有資料的最後一個觀察月）
    print("離線試算：用 data/ 既有資料" if offline else f"本月觀察日 {obs or '尚未到（以最新收盤暫定）'}", flush=True)

    from universe import ALL                       # noqa: E402
    import pandas as pd                            # noqa: E402
    import strategy_data as sd                     # noqa: E402
    import trade_chart                             # noqa: E402
    DATA.mkdir(exist_ok=True); OUT.mkdir(exist_ok=True); SITE.mkdir(exist_ok=True)
    fin = lambda sid: json.loads((DATA / f"{sid}_financial.json").read_text(encoding="utf-8")) if (DATA / f"{sid}_financial.json").exists() else []
    if not offline:
        miss0 = set(timing.fin_missing({sid: fin(sid) for sid in ALL}, today.date()))
        full = not cur.get("full") or (final and not cur.get("final_full"))   # 本月第一次、或觀察日確認的那次：全部資料都更新
        for k, sid in enumerate(ALL, 1):
            jobs = [(name, ds, start) for name, ds, start in JOBS if name == "price" or (full and name != "financial")
                    or (name == "financial" and (sid in miss0 or (full and not cur.get("full") and today.month in FIN_MONTHS) or force or not (DATA / f"{sid}_{name}.json").exists()))]
            n = {name: update(sid, name, ds, start) for name, ds, start in jobs}
            print(f"  [{k}/{len(ALL)}] {sid} 更新 " + "、".join(f"{a} {b}" for a, b in n.items() if b), flush=True)
        cur["full"] = True
        if final:
            cur["final_full"] = True
    missing = timing.fin_missing({sid: fin(sid) for sid in ALL}, today.date()) if not offline else []
    if missing:
        print(f"財報尚未公布（應已公布 {timing.expected_quarter(today.date())}）：{'、'.join(missing)}")
    restore = timing.provisional_patch(sd, pd) if not final else (lambda: None)
    try:
        for sid in ALL:
            d = sd.build(sid, 10, cache=True)
            d["start"] = next((i for i, r in enumerate(d["rows"]) if r["m"] >= START_M), 0)
            (OUT / f"{sid}_strategy_data.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    finally:
        restore()
    sys.argv = [sys.argv[0]]
    trade_chart.main()          # 產生 output/trades_data.json（月資料；轉折買賣點頁已不發布）
    import ledger as lg                            # noqa: E402
    import site_page                               # noqa: E402

    res = json.loads(subprocess.run(["node", str(HERE / "detect_b4.js"), str(OUT / "trades_data.json")],
                                    capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    td = json.loads((OUT / "trades_data.json").read_text(encoding="utf-8"))
    current = res["month"] == month
    print(f"最新觀察月 {res['month']}（資料至 {res['updated']}，{'確認' if final else '暫定'}）：B4 買點 {len(res['events'])} 檔")
    for e in res["events"]:
        print(f"  {e['id']} {e['name']} 收盤 {e['close']}　{'第一個月' if e['first'] else '持續第 %d 個月' % e['k']}  {link(PAGES_URL, e['id'])}")
    go, new, dropped, cur2 = timing.decide(cur, month if current else res["month"], res["events"], final, res["updated"])
    names = {s["id"]: s["name"] for s in td["stocks"]}
    dropped = [(i, names.get(i, "")) for i in dropped]
    led = lg.record(state.get("ledger", {}), res) if (current and final) else state.get("ledger", {})
    stats = {m: lg.stats(led, td, res["amt"], m) for m in lg.MODES} if led else None
    (SITE / "index.html").write_text(site_page.build(res, td, cur2["notified"], dropped, final), encoding="utf-8")
    (SITE / "events.json").write_text(json.dumps({**res, "final": final, "notified": cur2["notified"]}, ensure_ascii=False), encoding="utf-8")
    msg = build_summary(res, PAGES_URL, stats, new, dropped, final, missing)
    if dry:
        print("（試算，不發通知、不寫 state）新增：", new, "不符合：", dropped)
        return
    if not current:
        print(f"最新觀察月 {res['month']} 不是本月 {month}，不發通知、不寫 state（明天再試）")
        return
    if go and msg:
        notify(*msg, tags=["chart_with_upwards_trend"])
        print("已通知：新增", new)
    else:
        print("沒有新的買點個股，不通知")
    st = {**state, "cur": cur2, "ledger": led, "updated": res["updated"], "events": res["events"]}
    if timing.done(final, missing, today.day):
        st["processed"] = month
        print(f"{month} 完成（觀察日已確認{'、財報齊全' if not missing else '、已到 ' + str(timing.LAST_DAY) + ' 日'}）")
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
