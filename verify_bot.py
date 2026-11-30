"""
signal-bot 的獨立驗證（不呼叫 trades.js 的交易邏輯，自己重算）

  B1 精簡後的資料（data/）產生的 trades_data 與分析專案的 output/trades_data.json 相同（股票池與觀察月重疊部分）
  B2 最新觀察月的買賣事件與持有清單：用 Python 獨立狀態機（策略 C 買進、營收衰退＋連2跌逾10% 賣出，
     營收年增率由 data/ 原始月營收重算）重算，與 detect.js 輸出相同；並對每一個月重算全部交易
  B3 增量更新：把每檔資料刪掉最後一段、再用「重疊區間的完整資料」合併，結果與原檔完全相同（不呼叫 API）
  B4 通知連結：#代號-C-rev3dn 的三個部分都存在於頁面資料（個股、買進策略、賣出規則），頁面有解析網址的程式
  B5 排程設定：每月 17～25 日執行、具備 Pages 與 contents 寫入權限、失敗時發通知
  B6 通知樣板：純文字、內文沒有網址與 Markdown 符號、底部按鈕每檔一個開到自己的買賣點圖（ntfy 上限 3 個：
     超過 3 檔為前 2 檔＋「全部 N 檔」）、點通知開「本期訊號」頁（每檔一個連結）、賣出附原因、無事件不發

用法：python verify_bot.py（先執行 python run_monthly.py --offline --dry-run --force）
"""
import json
import re
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).parent
OUT, DATA = HERE / "output", HERE / "data"
TD = json.loads((OUT / "trades_data.json").read_text(encoding="utf-8"))
oks = []


def check(name, ok, detail=""):
    oks.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  — {detail}" if detail else ""))


# B1
ref_p = HERE.parent / "output" / "trades_data.json"
bad1 = []
if ref_p.exists():
    ref = {s["id"]: s for s in json.loads(ref_p.read_text(encoding="utf-8"))["stocks"]}
    for s in TD["stocks"]:
        r = ref.get(s["id"])
        if not r:
            continue
        n = min(len(s["rows"]), len(r["rows"]))
        if s["rows"][:n] != r["rows"][:n] or s["start"] != r["start"]:
            bad1.append(s["id"])
check("B1 部署版資料產生的月資料與分析專案相同", ref_p.exists() and not bad1, "; ".join(bad1[:5]) or f"{len(TD['stocks'])} 檔")


# B2 獨立狀態機
def rev_bad(sid, rows):
    raw = json.loads((DATA / f"{sid}_revenue.json").read_text(encoding="utf-8"))
    rev = {x["revenue_year"] * 12 + x["revenue_month"] - 1: x["revenue"] for x in raw if x["revenue"] > 0}

    def r3(k):
        if any(k - j not in rev or k - j - 12 not in rev for j in range(3)):
            return None
        return sum(rev[k - j] for j in range(3)) / sum(rev[k - j - 12] for j in range(3)) - 1
    out = []
    for r in rows:
        k = int(r["m"][:4]) * 12 + int(r["m"][5:7]) - 1
        v = [r3(k - 1 - j) for j in range(4)]
        out.append(all(x is not None and x < -0.05 for x in v))
    return out


def pdir(rows, i):
    if i - 3 < 0:
        return None
    c = rows[i]["close"] / rows[i - 3]["close"] - 1
    return "U" if c > 0.05 else "D" if c < -0.05 else "F"


latest = max(s["rows"][-1]["m"] for s in TD["stocks"])
mine = {"events": [], "holding": []}
for s in TD["stocks"]:
    rows, st = s["rows"], s["start"]
    rb = rev_bad(s["id"], rows)
    pos, act = None, None
    for i in range(st, len(rows)):
        act = None
        h, pp, pc = rows[i]["trendHist"], pdir(rows, i - 3), pdir(rows, i)
        dd = (rows[i]["yoyS"] or "")[:2] == "DD"
        if pos is not None:
            c = [rows[i - q]["close"] for q in range(3)] if i >= 2 else None
            if c and rb[i] and c[0] < c[1] < c[2] and c[0] / c[2] - 1 < -0.10:
                pos, act = None, "sell"
        elif h[0] in ("U", "M") and not dd and pp in ("D", "F") and pc == "D":
            pos, act = i, "buy"
    if rows[-1]["m"] == latest:
        if act:
            mine["events"].append((s["id"], act, rows[-1]["d"], rows[-1]["close"]))
        if pos is not None:
            mine["holding"].append(s["id"])
det = json.loads(subprocess.run(["node", str(HERE / "detect.js"), str(OUT / "trades_data.json")],
                                capture_output=True, text=True, encoding="utf-8", check=True).stdout)
theirs = {"events": [(e["id"], e["action"], e["date"], e["close"]) for e in det["events"]], "holding": det["holding"]}
check("B2 最新觀察月的事件與持有清單由獨立狀態機重算一致", mine == theirs and det["month"] == latest,
      f"{latest}：事件 {mine['events']}，持有 {len(mine['holding'])} 檔")

# B3 增量合併
sys.path.insert(0, str(HERE))
import run_monthly as rm   # noqa: E402
bad3, n3 = [], 0
orig_fetch = rm.fetch
try:
    for f in sorted(DATA.glob("*_*.json"))[:120]:
        sid, name = f.stem.split("_", 1)
        full = json.loads(f.read_text(encoding="utf-8"))
        if len(full) < 3:
            continue
        ds = next(d for nm, d, _ in rm.JOBS if nm == name)
        tmp = rm.DATA
        cut = full[: max(1, len(full) - 5)]                     # 刪掉最後 5 筆
        last = max(x["date"] for x in cut)
        import datetime as _dt
        start = (_dt.datetime.strptime(last, "%Y-%m-%d") - _dt.timedelta(days=rm.KEEP[name][2])).strftime("%Y-%m-%d")
        rm.fetch = lambda d, s_, st, _full=full, _start=start: [x for x in _full if x["date"] >= _start] if d == ds else []
        test = HERE / "output" / "_b3"
        test.mkdir(exist_ok=True)
        rm.DATA = test
        rm.save(test / f.name, cut)
        rm.update(sid, name, ds, "2010-01-01")
        rm.DATA = tmp
        got = json.loads((test / f.name).read_text(encoding="utf-8"))
        n3 += 1
        if got != full:
            bad3.append(f.name)
finally:
    rm.fetch = orig_fetch
check("B3 增量更新：刪掉最後 5 筆後以重疊區間合併，結果與原檔完全相同", not bad3, f"{n3} 個檔；" + "; ".join(bad3[:3]))

# B4
html = (OUT / "轉折買賣點.html").read_text(encoding="utf-8")
tj = (HERE / "trades.js").read_text(encoding="utf-8")
ids = {s["id"] for s in TD["stocks"]}
ok4 = all(e["id"] in ids for e in det["events"]) and '"rev3dn"' in tj and "applyHash" in html and "hashchange" in html
check("B4 通知連結 #代號-C-rev3dn 可由頁面解析（個股、策略、賣出規則都存在）", ok4)

# B5
wf = (HERE / ".github" / "workflows" / "monthly.yml").read_text(encoding="utf-8")
ok5 = re.search(r'cron: "30 13 17-25 \* \*"', wf) and "pages: write" in wf and "contents: write" in wf and "if: failure()" in wf
check("B5 排程每月 17～25 日、具 Pages／contents 權限、失敗通知", bool(ok5))

# B6 通知樣板（純文字＋底部按鈕）與本期訊號頁
U = "https://example.github.io/x/"
def ev(i, a):
    return {"id": str(9000 + i), "name": f"測{i}", "action": a, "date": det["updated"], "close": 100 + i, "reason": f"原因{i}" if a == "sell" else ""}
bad6 = []
for n_ev in (1, 3, 4, 6):
    smp = {**det, "events": [ev(i, "buy" if i % 2 else "sell") for i in range(n_ev)]}
    title, body, click, acts = rm.build_summary(smp, U)
    order = sorted(smp["events"], key=lambda e: e["action"] != "buy")   # 內文與按鈕先列買進、再列賣出
    nb = sum(e["action"] == "buy" for e in order)
    want = [f"{U}#{e['id']}-C-rev3dn" for e in order] if n_ev <= 3 else [f"{U}#{e['id']}-C-rev3dn" for e in order[:2]] + [f"{U}signals.html"]
    page = rm.signals_page(smp)
    hrefs = re.findall(r'href="index\.html#([0-9A-Za-z]+)-C-rev3dn"', page)
    if not ("http" not in body and "**" not in body and "](" not in body and "持有中" not in body and "觀察日收盤" not in body
            and all(f"{e['name']} {e['id']}" in body for e in order) and all(e["reason"] in body for e in order if e["action"] == "sell")
            and f"資料日期：{det['updated']}" in body and title == f"{det['month']} 買賣訊號：買進 {nb} 檔、賣出 {len(order) - nb} 檔"
            and click == f"{U}signals.html" and [a["url"] for a in acts] == want and len(acts) <= 3
            and all(a["action"] == "view" for a in acts) and hrefs == [e["id"] for e in order]):
        bad6.append(n_ev)
ok6 = not bad6 and rm.build_summary({**det, "events": []}, U) is None
check("B6 通知：純文字無網址、底部按鈕每檔一個（超過 3 檔為前 2 檔＋全部）、點通知開本期訊號頁、賣出附原因、無事件不發", ok6,
      f"不符的事件數 {bad6}" if bad6 else "測 1、3、4、6 檔")
print(f"\n{sum(oks)}/{len(oks)} 項通過")
