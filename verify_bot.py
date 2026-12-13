"""
signal-bot 的獨立驗證（不呼叫 buys.js／accum.js 的訊號邏輯，自己重算）

  B1 精簡後的資料（data/）產生的 trades_data 與分析專案的 output/trades_data.json 相同（股票池與觀察月重疊部分）
  B2 B4 訊號：用 Python 獨立重算最新觀察月有訊號的個股、收盤價、第一個月／連續月數，與 detect_b4.js 相同；
     最近 72 個月的訊號月份也相同；並與分析專案「B4 訊號定額累積」的訊號月份（accum_results.json）一致
  B3 增量更新：把每檔資料刪掉最後一段、再用「重疊區間的完整資料」合併，結果與原檔完全相同（不呼叫 API）
  B4 帳本：以歷史月份模擬（2025-12 起逐月寫入），Python 獨立重算兩種買法每月的累計投入與市值、各檔持股，與 ledger.stats 相同；
     早於起始月不記、同月重跑覆蓋
  B5 排程設定：每月 15～25 日執行、具備 Pages 與 contents 寫入權限、失敗時發通知
  B6 通知樣板：純文字、內文沒有網址與 Markdown 符號、列出本月所有買點（收盤、第一個月／持續第 N 個月；新增的標 🆕 並排最前）、
     暫定／確認、先前通知但目前不符合、財報未齊、沒有累計段落（通知只列買點）、底部按鈕開到網頁 #代號（超過 3 檔為前 2 檔＋「全部 N 檔」）、無買點不發
  B7 網頁（Chrome）：每檔一張卡片（id＝代號）、本月買點標記、#代號 框起該檔、EPS（新／前）、暫定標示、先前通知但不符合、沒有累計段落
  B8 時機（timing.py）：法定期限對應的應公布季度、缺財報偵測、觀察日前以最新收盤暫定（歷史月份不變）、
     跨日通知只在出現新個股時發（並列出不再符合者）、完成條件（觀察日確認且財報齊全，或已到 25 日）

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


# B2 B4 訊號（獨立）
def pdir(rows, i, n=4, th=8):
    if i - n < 0:
        return None
    c = rows[i]["close"] / rows[i - n]["close"] - 1
    return "U" if c > th / 100 else "D" if c < -th / 100 else "F"


def b4(rows, i):
    if i < 0:
        return False
    h = rows[i]["trendHist"]
    if not all(h[j] in ("U", "M") for j in range(2)) or (rows[i].get("yoyS") or "")[:2] == "DD":
        return False
    return pdir(rows, i - 4) in ("D", "F") and pdir(rows, i) == "D"


latest = max(s["rows"][-1]["m"] for s in TD["stocks"])
mine, msig = [], {}
for s in TD["stocks"]:
    rows, E = s["rows"], len(s["rows"]) - 1
    msig[s["id"]] = [rows[i]["m"] for i in range(max(0, E - 71), E + 1) if b4(rows, i)]
    if rows[E]["m"] == latest and b4(rows, E):
        k = 1
        while b4(rows, E - k):
            k += 1
        mine.append((s["id"], rows[E]["d"], rows[E]["close"], k == 1, k))
det = json.loads(subprocess.run(["node", str(HERE / "detect_b4.js"), str(OUT / "trades_data.json")],
                                capture_output=True, text=True, encoding="utf-8", check=True).stdout)
theirs = [(e["id"], e["date"], e["close"], e["first"], e["k"]) for e in det["events"]]
ar = HERE.parent / "output" / "accum_results.json"
same_ana, n_ana = True, 0
if ar.exists():        # 分析專案的訊號是月資料索引（自回測起點），換成月份後，在兩邊都有資料的最近 72 個月內比較
    A = json.loads(ar.read_text(encoding="utf-8"))
    AR = {s["id"]: s["rows"] for s in json.loads((HERE.parent / "output" / "trades_data.json").read_text(encoding="utf-8"))["stocks"]}
    for s in TD["stocks"]:
        arows = AR.get(s["id"])
        if not arows:
            continue
        lo, hi = s["rows"][max(0, len(s["rows"]) - 72)]["m"], min(s["rows"][-1]["m"], arows[-1]["m"])
        ana = {arows[i]["m"] for i in A["sig"][s["id"]] if lo <= arows[i]["m"] <= hi}
        mine_m = {m for m in msig[s["id"]] if m <= hi}
        same_ana &= ana == mine_m
        n_ana += len(ana)
check("B2 最新觀察月的 B4 訊號（個股、收盤、第一個月／連續月數）與近 72 個月訊號由 Python 獨立重算一致；與分析專案訊號一致",
      mine == theirs and det["month"] == latest and msig == det["sig"] and same_ana, f"{latest}：{[(x[0], x[2], x[4]) for x in mine]}；與分析專案比對 {n_ana} 個訊號月" if ar.exists() else "（找不到分析專案結果，未比對）")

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

# B4 帳本（以 2025-12 起的歷史月份模擬）
import ledger as lg   # noqa: E402
sim = {}
for s in TD["stocks"]:
    rows = s["rows"]
    for i, r in enumerate(rows):
        if r["m"] >= "2025-12" and b4(rows, i):
            k = 1
            while b4(rows, i - k):
                k += 1
            sim.setdefault(r["m"], {"updated": r["d"], "events": []})["events"].append({"id": s["id"], "name": s["name"], "date": r["d"], "close": r["close"], "first": k == 1, "k": k})
old_start = lg.LEDGER_START
lg.LEDGER_START = "2025-12"
led = {}
for m in sorted(sim):
    led = lg.record(led, {"month": m, "updated": sim[m]["updated"], "events": sim[m]["events"]})
led2 = lg.record(led, {"month": max(sim), "updated": "x", "events": sim[max(sim)]["events"]})          # 同月重跑覆蓋
early = lg.record({}, {"month": "2025-11", "updated": "x", "events": sim[min(sim)]["events"]})        # 早於起始月不記
lg.LEDGER_START = old_start
AMT = det["amt"]
trm = {s["id"]: {r["m"]: r["tr"] for r in s["rows"]} for s in TD["stocks"]}
months = sorted({r["m"] for s in TD["stocks"] for r in s["rows"] if r["m"] >= "2025-12"})
bad4 = []
for mode in ("every", "first"):
    st = lg.stats(led, TD, AMT, mode)
    buys = [(m, e) for m in sorted(sim) for e in sim[m]["events"] if mode == "every" or e["first"]]
    for k, t in enumerate(months):
        c = AMT * sum(1 for m, _ in buys if m <= t)
        v = 0.0
        for m, e in buys:
            if m <= t:
                tt = max(x for x in trm[e["id"]] if x <= t)
                v += AMT * trm[e["id"]][tt] / trm[e["id"]][m]
        if st["months"][k] != t or st["cost"][k] != c or abs(st["value"][k] - v) > 1e-6:
            bad4.append((mode, t))
    hold = {}
    for m, e in buys:
        hold[e["id"]] = hold.get(e["id"], 0) + AMT * trm[e["id"]][max(trm[e["id"]])] / trm[e["id"]][m]
    if {h["id"]: round(h["value"], 6) for h in st["hold"]} != {i: round(v, 6) for i, v in hold.items()} or st["total"]["n"] != len(buys):
        bad4.append((mode, "hold"))
ok4 = not bad4 and early == {} and led2[max(sim)]["updated"] == "x" and len(led2) == len(led)
check("B4 帳本：兩種買法每月累計投入與市值、各檔持股由 Python 獨立重算一致；早於起始月不記、同月重跑覆蓋", ok4,
      f"模擬 {min(sim)}～{max(sim)}、{sum(len(x['events']) for x in sim.values())} 筆；不一致 {bad4[:3]}")

# B5
wf = (HERE / ".github" / "workflows" / "monthly.yml").read_text(encoding="utf-8")
ok5 = re.search(r'cron: "30 13 15-25 \* \*"', wf) and "pages: write" in wf and "contents: write" in wf and "if: failure()" in wf
check("B5 排程每月 15～25 日、具 Pages／contents 權限、失敗通知", bool(ok5))

# B6 通知樣板（純文字＋底部按鈕）
U = "https://example.github.io/x/"
def ev(i, first=True):
    return {"id": str(9000 + i), "name": f"測{i}", "date": det["updated"], "close": 100 + i, "first": first, "k": 1 if first else i + 1}
st_all = {m: lg.stats(led, TD, AMT, m) for m in lg.MODES}
bad6 = []
for n_ev in (1, 3, 4, 6):
    for final in (True, False):
        smp = {**det, "events": [ev(i, i % 2 == 0) for i in range(n_ev)]}
        new = [smp["events"][-1]["id"]]                       # 最後一檔是新出現的 → 應排到最前面
        drop = [("8888", "測退")] if n_ev > 3 else []
        title, body, click, acts = rm.build_summary(smp, U, st_all, new, drop, final, ["1"] if not final else [])
        order = [smp["events"][-1]] + smp["events"][:-1]
        want = [f"{U}#{e['id']}" for e in order] if n_ev <= 3 else [f"{U}#{e['id']}" for e in order[:2]] + [U]
        lines_ok = all(f"{e['name']} {e['id']}　收盤 {e['close']}　（{'第一個月' if e['first'] else '持續第 %d 個月' % e['k']}）" + (" 🆕" if e["id"] in new else "") in body for e in smp["events"])
        pos_ok = body.index(order[0]["name"] + " ") < min(body.index(e["name"] + " ") for e in order[1:]) if n_ev > 1 else True
        if not ("http" not in body and "**" not in body and "](" not in body and lines_ok and pos_ok and det["updated"] in body
                and f"本月買點 {n_ev} 檔（新增 1 檔）" in body and "累計" not in body and "投入" not in body
                and (("暫定" in body and "財報尚未齊全 1 檔" in body and "（暫定）" in title) if not final else ("暫定" not in body and "暫定" not in title))
                and (("先前通知、目前不符合：測退 8888" in body) if drop else "不符合" not in body)
                and title == f"{det['month']} 買進訊號{'' if final else '（暫定）'}：{n_ev} 檔，新增 1 檔" and click == U and [a["url"] for a in acts] == want and len(acts) <= 3
                and all(a["action"] == "view" for a in acts)):
            bad6.append((n_ev, final))
t0, b0, _, _ = rm.build_summary({**det, "events": [ev(0)]}, U, None)
ok6 = not bad6 and rm.build_summary({**det, "events": []}, U, st_all) is None and "累計" not in b0 and "🆕" not in b0
check("B6 通知：純文字無網址、列出本月所有買點（新增的標 🆕、排最前）、暫定／確認、先前通知但不符合、財報未齊、沒有累計段落、按鈕開到 #代號、無買點不發", ok6,
      f"不符 {bad6}" if bad6 else "測 1、3、4、6 檔 × 暫定／確認")

# B7 網頁
import site_page   # noqa: E402
ok7, info7 = False, ""
try:
    from playwright.sync_api import sync_playwright
    res7 = []
    with sync_playwright() as pw:
        br = pw.chromium.launch(channel="chrome", headless=True)
        for final in (True, False):
            notified = {e["id"]: det["updated"] for e in det["events"]}
            drop = [("2330", "台積電")]
            tmp = OUT / "_b7.html"
            tmp.write_text(site_page.build(det, TD, notified, drop, final), encoding="utf-8")
            pg = br.new_page(viewport={"width": 420, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            hid = det["events"][-1]["id"] if det["events"] else ""
            pg.goto(tmp.as_uri() + "#" + hid)
            pg.wait_for_timeout(300)
            cards = pg.evaluate("() => [...document.querySelectorAll('#cards article')].map(a => a.id)")
            nows = pg.locator("#cards path.now").count()
            hit = pg.evaluate("() => [...document.querySelectorAll('.card.hit')].map(a => a.id)")
            txt = pg.inner_text("body")
            prov = pg.locator("#title .prov").count()
            res7.append(cards == [e["id"] for e in det["events"]] and nows == len(det["events"]) and (not hid or hit == [hid]) and not errs
                        and "累計" not in txt and "EPS（新／前）" in txt and "台積電 2330" in txt and prov == (0 if final else 1))
            pg.close()
        br.close()
    ok7 = all(res7)
    info7 = f"確認／暫定 {res7}；卡片 {[e['id'] for e in det['events']]}"
except ImportError:
    info7 = "沒有 playwright：只做靜態檢查"
    page = site_page.build(det, TD, {}, [], True)
    ok7 = all(e["id"] in page for e in det["events"]) and "累計" not in page
check("B7 網頁：每檔一張卡片與本月買點標記、#代號 框起該檔、EPS（新／前）、暫定標示、先前通知但不符合、沒有累計段落", ok7, info7)

# B8 時機與通知規則（timing.py）
import timing as tm   # noqa: E402
from datetime import date as _d
eq = {_d(2026, 5, 14): "2025-12-31", _d(2026, 5, 15): "2026-03-31", _d(2026, 8, 13): "2026-03-31", _d(2026, 8, 14): "2026-06-30",
      _d(2026, 11, 13): "2026-06-30", _d(2026, 11, 14): "2026-09-30", _d(2026, 12, 15): "2026-09-30", _d(2027, 3, 30): "2026-09-30", _d(2027, 3, 31): "2026-12-31"}
ok_eq = all(tm.expected_quarter(k) == v for k, v in eq.items())
fins = {f.stem.split("_")[0]: json.loads(f.read_text(encoding="utf-8")) for f in DATA.glob("*_financial.json")}
miss_now = tm.fin_missing(fins, _d(2026, 11, 17))
miss_fake = tm.fin_missing({"A": [{"date": "2026-06-30", "type": "EPS", "value": 1}], "B": [{"date": "2026-09-30", "type": "EPS", "value": 1}]}, _d(2026, 11, 15))
# 暫定收盤：把某檔價格截到 2026-11-14，暫定後最新月＝11-14 收盤，之前月份與原本相同
import pandas as pd   # noqa: E402
import strategy_data as sd   # noqa: E402
px = json.loads((DATA / "2330_price.json").read_text(encoding="utf-8"))
cut = [x for x in px if x["date"] <= "2026-11-14"]
base = sd.observation_close(cut)
restore = tm.provisional_patch(sd, pd)
prov = sd.observation_close(cut)
restore()
ok_prov = (prov.index[-1].strftime("%Y-%m-%d") == max(x["date"] for x in cut) and prov.iloc[-1] == [x for x in cut if x["date"] == max(y["date"] for y in cut)][0]["close"]
           and prov.iloc[:-1].equals(base) and sd.observation_close(cut).equals(base) and base.index[-1].strftime("%Y-%m") == "2026-10")
# 通知順序：15 日 {A,B} 通知、16 日不變不通知、17 日 {A,C} 通知新增 C 並列 B 不符合、18 日不變不通知、下個月重設
E = lambda *ids: [{"id": i} for i in ids]
seq, cur = [], None
for day, ids, fin in ((15, ("A", "B"), False), (16, ("A", "B"), False), (17, ("A", "C"), True), (18, ("A", "C"), True)):
    go, new, dropped, cur = tm.decide(cur, "2026-12", E(*ids), fin, f"2026-12-{day}")
    seq.append((go, new, dropped))
go_n, new_n, _, cur_n = tm.decide(cur, "2027-01", E("A"), False, "2027-01-15")
ok_seq = seq == [(True, ["A", "B"], []), (False, [], []), (True, ["C"], ["B"]), (False, [], ["B"])] and go_n and new_n == ["A"] and cur_n["month"] == "2027-01" \
    and cur["notified"] == {"A": "2026-12-15", "B": "2026-12-15", "C": "2026-12-17"}
ok_done = tm.done(True, [], 17) and not tm.done(False, [], 17) and not tm.done(True, ["x"], 20) and tm.done(True, ["x"], 25)
check("B8 時機：法定期限對應的應公布季度、缺財報偵測、觀察日前以最新收盤暫定（歷史月份不變）、跨日通知只在新增時發、完成條件",
      ok_eq and miss_fake == ["A"] and ok_prov and ok_seq and ok_done,
      f"季度 {ok_eq}；11/17 缺財報 {miss_now}；暫定 {ok_prov}；通知順序 {ok_seq}；完成 {ok_done}")
print(f"\n{sum(oks)}/{len(oks)} 項通過")
