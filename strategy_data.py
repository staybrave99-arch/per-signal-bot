"""
產生「買點策略驗證」互動頁的資料與 HTML

  月資料：每月觀察日（17 日，遇休市順延到下一個交易日）的收盤價、含息報酬指數、當時已公布的近4季EPS 與前一季近4季EPS
  財報可用：法定期限（Q1 5/15、Q2 8/14、Q3 11/14、年報 3/31）不晚於觀察日即視為已公布；年報因此在 4 月觀察日才採用
  輸出：output/{stock}_strategy_data.json、output/{stock}_策略驗證.html（單檔，可直接用瀏覽器開）

用法：python strategy_data.py [股票代號] [基準PER] [顯示年數] [--cache 使用已下載的資料]
"""
import json
import sys
from pathlib import Path

import pandas as pd

from per_deviation import DATA, OUT, available_date, fetch, load_raw, monthly_close, ttm_eps_table

BASE = Path(__file__).parent
NAMES = {"6285": "啟碁", "1303": "南亞", "1101": "台泥", "2330": "台積電", "2105": "正新", "2912": "統一超", "4107": "邦特",
         "2408": "南亞科", "4763": "材料-KY", "6231": "系微", "8299": "群聯", "0050": "元大台灣50",
         "2308": "台達電", "3023": "信邦", "2454": "聯發科", "3443": "創意", "3491": "昇達科", "2727": "王品"}
from universe import T50_ALL  # noqa: E402
NAMES.update(T50_ALL)


def total_return_index(px: list[dict], events: list[dict]) -> pd.Series:
    """日含息報酬指數：除權息日、分割（面額變更）日乘回 事件前收盤 / 參考價。px 為未還原股價。"""
    p = pd.DataFrame(px)[["date", "close"]]
    p = p[p["close"] > 0]
    p["date"] = pd.to_datetime(p["date"])
    p = p.set_index("date")["close"].sort_index()
    adj = pd.Series(1.0, index=p.index)
    for d in events:
        # 事件日若休市（例如颱風假），套用在之後第一個交易日
        later = adj.index[adj.index >= pd.Timestamp(d["date"])]
        if len(later) and d["after_price"] > 0:
            adj[later[0]] *= d["before_price"] / d["after_price"]
    ret = p / p.shift(1) * adj
    ret.iloc[0] = 1.0
    return ret.cumprod()


def load_revenue(stock: str, cache: bool) -> dict:
    """月營收 {(年, 月): 營收}。cache 模式下有檔案就用檔案，沒有才下載。"""
    f = DATA / f"{stock}_revenue.json"
    if cache and f.exists():
        raw = json.loads(f.read_text(encoding="utf-8"))
    else:
        try:
            raw = fetch("TaiwanStockMonthRevenue", stock, "2013-01-01")
        except Exception:
            raw = []
        f.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return {(x["revenue_year"], x["revenue_month"]): x["revenue"] for x in raw if x["revenue"] > 0}


def rev3_yoy(rev: dict, y: int, m: int) -> float | None:
    """以 (y, m) 為最後一個月的近 3 個月營收合計，相對去年同期的年增率。"""
    cur, prev = 0.0, 0.0
    for k in range(3):
        idx = y * 12 + (m - 1) - k
        a, b = (idx // 12, idx % 12 + 1), (idx // 12 - 1, idx % 12 + 1)
        if a not in rev or b not in rev:
            return None
        cur += rev[a]
        prev += rev[b]
    return cur / prev - 1


def fetch_splits(stock: str, start: str) -> list[dict]:
    """股票分割／面額變更（例：4763 材料-KY 2025-06-30 面額 10 元→1 元，1 拆 10）。"""
    try:
        return fetch("TaiwanStockSplitPrice", stock, start)
    except Exception:
        return []


def split_adjust(px: list[dict], fin: list[dict], splits: list[dict]) -> tuple[list[dict], list[dict]]:
    """把分割前的股價與 EPS 換算成分割後的基準。
    股價：分割生效日（含休市順延後第一個交易日）以前的價格 ÷ 比例。
    EPS：財報法定公布期限早於分割日者，視為舊股基準 ÷ 比例（之後公布的財報已是新股基準）。"""
    px = [dict(x) for x in px]
    fin = [dict(x) for x in fin]
    for s in splits:
        if s["after_price"] <= 0:
            continue
        ratio = s["before_price"] / s["after_price"]
        days = sorted(x["date"] for x in px if x["date"] >= s["date"])
        if not days:
            continue
        eff = days[0]
        for x in px:
            if x["date"] < eff:
                for k in ("open", "max", "min", "close"):
                    if k in x and x[k]:
                        x[k] = x[k] / ratio
        for x in fin:
            if x["type"] == "EPS" and available_date(pd.Timestamp(x["date"])) < pd.Timestamp(s["date"]):
                x["value"] = x["value"] / ratio
    return px, fin


def eps_trend(known: pd.DataFrame) -> tuple[int | None, str | None, str | None]:
    """EPS 趨勢：最近 4 季的單季年增（= 相鄰兩季近4季EPS 的差）中，≥3 季為正→上升、≥3 季為負→下降、其餘不明。
    另回傳各季年增方向字串（最新一季在前）：U 高於去年同季、D 低於、0 持平。"""
    if len(known) < 5:
        return None, None, None
    last = known.iloc[-5:]
    qs = last.index.to_period("Q")
    if any((qs[k + 1] - qs[k]).n != 1 for k in range(4)):
        return None, None, None
    t = last["ttm_eps"].to_list()
    diffs = [t[k + 1] - t[k] for k in range(4)]
    up = sum(x > 1e-9 for x in diffs)
    down = sum(x < -1e-9 for x in diffs)
    signs = "".join("U" if x > 1e-9 else "D" if x < -1e-9 else "0" for x in reversed(diffs))
    return int(up), "U" if up >= 3 else "D" if down >= 3 else "M", signs


OBS_DAY = 17   # 每月觀察日


def observation_close(px_adj: list[dict], day: int = OBS_DAY) -> pd.Series:
    """每月觀察日收盤：當月 day 日；休市則用之後第一個交易日（仍在同一個月才算，否則該月略過）。"""
    p = pd.DataFrame(px_adj)[["date", "close"]]
    p = p[p["close"] > 0]
    p["date"] = pd.to_datetime(p["date"])
    p = p.set_index("date")["close"].sort_index()
    out = {}
    for per in p.index.to_period("M").unique():
        target = per.to_timestamp() + pd.Timedelta(days=day - 1)
        later = p.index[(p.index >= target) & (p.index.to_period("M") == per)]
        if len(later):
            out[later[0]] = p[later[0]]
    return pd.Series(out).sort_index()


def build(stock: str, years: int, cache: bool = False) -> dict:
    """cache=True：使用 data/ 下已下載的原始資料，不重新抓取（重現先前結果用）。"""
    today = pd.Timestamp.today().normalize()
    cached = lambda name: json.loads((DATA / f"{stock}_{name}.json").read_text(encoding="utf-8"))
    if cache:
        fin, px, divs = cached("financial"), cached("price"), cached("dividend")
        splits = cached("split") if (DATA / f"{stock}_split.json").exists() else []
        today = pd.Timestamp(max(x["date"] for x in px))
    else:
        fin, px = load_raw(stock, today.year - years)
        divs = fetch("TaiwanStockDividendResult", stock, f"{today.year - years - 1}-01-01")
        (DATA / f"{stock}_dividend.json").write_text(json.dumps(divs, ensure_ascii=False), encoding="utf-8")
        splits = fetch_splits(stock, f"{today.year - years - 1}-01-01")
        (DATA / f"{stock}_split.json").write_text(json.dumps(splits, ensure_ascii=False), encoding="utf-8")

    px_adj, fin_adj = split_adjust(px, fin, splits)
    rev = load_revenue(stock, cache)
    ttm = ttm_eps_table(fin_adj)
    mc = observation_close(px_adj)
    tri = total_return_index(px, divs + splits)   # 用未還原股價 + 分割事件，與還原股價等價

    rows = []
    for day, close in mc.items():
        me = day.to_period("M").to_timestamp(how="end").normalize()
        # 法定期限不晚於觀察日的財報才可用（Q1~Q3 期限在 17 日前；年報 3/31 → 4 月才採用）
        known = ttm[ttm["available"] <= day]
        if len(known) < 2:
            continue
        q = known.index[-1]
        up, trend, signs = eps_trend(known)
        # 最近 4 份財報各自的 EPS 趨勢（0＝最新財報、1＝前一份…），供「連續幾份財報」確認使用
        hist = [eps_trend(known.iloc[:len(known) - j])[1] if len(known) - j >= 5 else None for j in range(4)]
        rows.append({
            "m": me.strftime("%Y-%m"),
            "d": day.strftime("%Y-%m-%d"),
            "close": float(close),
            "tr": round(float(tri[day]), 8),
            "eps": round(float(known["ttm_eps"].iloc[-1]), 4),
            "epsPrev": round(float(known["ttm_eps"].iloc[-2]), 4),
            "q": f"{q.year}Q{(q.month - 1) // 3 + 1}",
            "yoyUp": up,        # 最近 4 季中，單季EPS 高於去年同季的季數
            "trend": trend,     # U 上升（≥3 季成長）、D 下降（≥3 季衰退）、M 不明、None 資料不足
            "trendHist": hist,  # [最新財報, 前一份, 前兩份, 前三份] 的 EPS 趨勢
            "yoyS": signs,      # 最近 4 季各季單季EPS 與去年同季比較（最新在前）：U 高、D 低、0 持平
            # 月營收：觀察日（17 日）時上個月營收已公布（法定 10 日前）。rev3＝以上個月、上 2、上 3、上 4 個月為最後一月的近 3 月營收年增率
            "revM": (day - pd.DateOffset(months=1)).strftime("%Y-%m"),
            "rev3": [None if v is None else round(v, 6) for v in (
                rev3_yoy(rev, (day - pd.DateOffset(months=k)).year, (day - pd.DateOffset(months=k)).month) for k in range(1, 5))],
        })
    start = max(0, len(rows) - years * 12)
    return {
        "stock": stock, "name": NAMES.get(stock, ""), "start": start,
        "updated": rows[-1]["d"], "rows": rows,
        "dividends": [{"date": d["date"], "cash": d["stock_and_cache_dividend"],
                       "before": d["before_price"], "after": d["after_price"]} for d in divs],
        "splits": [{"date": s["date"], "type": s["type"], "ratio": s["before_price"] / s["after_price"]} for s in splits],
    }


def main():
    cache = "--cache" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--cache"]
    stock = args[0] if len(args) > 0 else "6285"
    mult = float(args[1]) if len(args) > 1 else 30.0
    years = int(args[2]) if len(args) > 2 else 10

    data = build(stock, years, cache)
    data["mult"] = mult
    OUT.mkdir(exist_ok=True)
    (OUT / f"{stock}_strategy_data.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    tpl = (BASE / "strategy_template.html").read_text(encoding="utf-8")
    js = (BASE / "strategy.js").read_text(encoding="utf-8")
    html = (tpl.replace("/*__STRATEGY__*/", js)
               .replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False))
               .replace("__TITLE__", f"{data['name']} {stock} 買點驗證"))
    out = OUT / f"{stock}_策略驗證.html"
    out.write_text(html, encoding="utf-8")
    r = data["rows"]
    print(f"月資料 {len(r)} 列（顯示起點 {r[data['start']]['m']}，回看可用 {r[0]['m']} 起），更新至 {data['updated']}")
    print(f"輸出：{out}")


if __name__ == "__main__":
    main()
