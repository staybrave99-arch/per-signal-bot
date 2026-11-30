"""
每月觀察日後：增量更新 60 檔資料 → 產生買賣點圖 → 偵測「策略 C ＋ 營收衰退＋連2跌逾10%」的實際買賣動作 → ntfy 通知

  觀察日＝每月 17 日（休市順延到下一個交易日）；本程式在 17～25 日每天執行一次，
  先用 0050 股價確認本月觀察日已經有收盤資料，且 state.json 記錄本月尚未處理，才更新資料。
  原始資料存在私有 repo（checkout 到 data/；只留計算用得到的欄位、一筆一行），每次只抓最後日期之後的資料（往前重疊一段以接收更正），
  合併後由 GitHub Actions commit 回私有 repo；新加入的個股才會從頭抓。財報只在法定期限所在月份（4、5、8、11 月）更新。
  交易狀態從 2016-12 起依規則推算（與分析專案相同），只對最新觀察月的「實際買進／賣出」發通知。
  網頁輸出到 site/index.html（由 GitHub Actions 發布到 GitHub Pages）。

環境變數：
  NTFY_TOPIC     ntfy topic（必填，除非 --dry-run）
  NTFY_SERVER    預設 https://ntfy.sh
  FINMIND_TOKEN  FinMind token（建議；沒有時遇到流量限制會暫停等待）
  PAGES_URL      買賣點圖網址，例 https://<帳號>.github.io/<repo>/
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
    return f"{pages_url}#{sid}-C-rev3dn" if pages_url != "/" else ""


def build_summary(res, pages_url):
    """本期摘要通知：標題、Markdown 內文（每檔名稱可點，直接開到該檔買賣點圖；內文不顯示網址、不另做按鈕）。沒有事件回傳 None。"""
    buys = [e for e in res["events"] if e["action"] == "buy"]
    sells = [e for e in res["events"] if e["action"] == "sell"]
    if not buys and not sells:
        return None
    def item(e):
        name = f"{e['name']} {e['id']}"
        u = link(pages_url, e["id"])
        s = f"- [{name}]({u})" if u else f"- {name}"
        s += f"　收盤 {e['close']}"
        if e["action"] == "sell" and e["reason"]:
            s += f"　（{e['reason']}）"
        return s
    lines = [f"**資料日期**：{res['updated']}（{res['month']} 觀察日收盤）",
             "**策略**：C 買進 ＋ 營收衰退＋連2跌逾10% 賣出", "",
             f"**🟢 買進 {len(buys)} 檔**"] + ([item(e) for e in buys] or ["- 無"]) + [
             "", f"**🔴 賣出 {len(sells)} 檔**"] + ([item(e) for e in sells] or ["- 無"]) + [
             "", f"目前依策略持有中 {len(res['holding'])} 檔（從 2016-12 起依規則推算，不是你的實際持股）"]
    title = f"{res['month']} 轉折訊號：買進 {len(buys)} 檔、賣出 {len(sells)} 檔"
    return title, chr(10).join(lines), []


def notify(title, body, actions=(), tags=()):
    """用 JSON 發布（支援 Markdown 與多個按鈕；中文不需編碼標頭）。"""
    if not NTFY_TOPIC:
        raise RuntimeError("未設定 NTFY_TOPIC")
    msg = {"topic": NTFY_TOPIC, "title": title, "message": body, "markdown": True, "tags": list(tags), "actions": list(actions)}
    r = requests.post(NTFY_SERVER, json=msg, timeout=30)
    r.raise_for_status()


def main():
    force, dry, offline = "--force" in sys.argv, "--dry-run" in sys.argv, "--offline" in sys.argv
    today = datetime.now(TW)
    month = today.strftime("%Y-%m")
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if state.get("processed") == month and not force:
        print(f"{month} 已處理過，略過"); return
    if not offline:
        if today.day < OBS_DAY and not force:
            print("還沒到觀察日"); return
        obs = observation_day(today)
        if not obs and not force:
            print(f"{month} 觀察日還沒有收盤資料，明天再試"); return
        print(f"本月觀察日 {obs}；開始抓資料", flush=True)

    sys.path.insert(0, str(HERE))
    from universe import ALL                       # noqa: E402
    import strategy_data as sd                     # noqa: E402
    import trade_chart                             # noqa: E402
    DATA.mkdir(exist_ok=True); OUT.mkdir(exist_ok=True); SITE.mkdir(exist_ok=True)
    if not offline:
        for k, sid in enumerate(ALL, 1):
            n = {name: update(sid, name, ds, start) for name, ds, start in JOBS
                 if name != "financial" or today.month in FIN_MONTHS or force or not (DATA / f"{sid}_{name}.json").exists()}
            print(f"  [{k}/{len(ALL)}] {sid} 更新 " + "、".join(f"{a} {b}" for a, b in n.items() if b), flush=True)
    for sid in ALL:
        d = sd.build(sid, 10, cache=True)
        d["start"] = next((i for i, r in enumerate(d["rows"]) if r["m"] >= START_M), 0)
        (OUT / f"{sid}_strategy_data.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    sys.argv = [sys.argv[0]]
    trade_chart.main()
    (SITE / "index.html").write_bytes((OUT / "轉折買賣點.html").read_bytes())

    res = json.loads(subprocess.run(["node", str(HERE / "detect.js"), str(OUT / "trades_data.json")],
                                    capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    print(f"最新觀察月 {res['month']}（資料至 {res['updated']}）：事件 {len(res['events'])} 個，持有中 {len(res['holding'])} 檔")
    for e in res["events"]:
        print(f"  {'買進' if e['action'] == 'buy' else '賣出'} {e['id']} {e['name']} {e['date']} {e['close']}  {link(PAGES_URL, e['id'])}")
    msg = build_summary(res, PAGES_URL)
    if msg and not dry:
        notify(*msg, tags=["chart_with_upwards_trend"])
    if not dry and res["month"] == month:
        STATE.write_text(json.dumps({"processed": month, "updated": res["updated"], "events": res["events"],
                                     "holding": res["holding"]}, ensure_ascii=False, indent=1), encoding="utf-8")
    elif not dry:
        print(f"最新觀察月 {res['month']} 不是本月 {month}，不寫 state（明天再試）")
    (SITE / "events.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
