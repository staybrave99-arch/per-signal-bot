"""
產生「轉折買賣點檢查」頁：把各檔 strategy_data 與每日資料合併嵌入 trades_template.html

  月資料：strategy_data.py 產生的 output/{stock}_strategy_data.json（買賣訊號用）
  日資料：還原收盤價（分割換算）與含息指數（與月資料同尺度），供回落停損逐日檢查
          以壓縮格式嵌入：{d0, dd:[與前一日相差天數], c:[還原收盤], tr:[含息指數]}

先執行各檔的 strategy_data.py；輸出 output/轉折買賣點.html
用法：python trade_chart.py [股票代號 ...]
"""
import json
import sys
from pathlib import Path

import pandas as pd

from strategy_data import split_adjust, total_return_index

sys.stdout.reconfigure(encoding="utf-8")
BASE = Path(__file__).parent
OUT, DATA = BASE / "output", BASE / "data"
from universe import ALL, GROUP_LABELS, ORIG17, T50  # noqa: E402
DEFAULT = ALL   # 原 17 檔 ＋ 0050 新增成分股
KEEP = ["m", "d", "close", "tr", "trend", "trendHist", "yoyUp", "yoyS", "q", "revM", "rev3"]


def daily_series(stock: str, from_day: str) -> dict:
    load = lambda name: json.loads((DATA / f"{stock}_{name}.json").read_text(encoding="utf-8"))
    px, divs = load("price"), load("dividend")
    splits = load("split") if (DATA / f"{stock}_split.json").exists() else []
    px_adj, _ = split_adjust(px, [], splits)
    tri = total_return_index(px, divs + splits)
    close = {x["date"]: x["close"] for x in px_adj if x["close"] > 0}
    days = [d for d in sorted(close) if d >= from_day]
    ts = pd.to_datetime(days)
    dd = [0] + [int((ts[k] - ts[k - 1]).days) for k in range(1, len(ts))]
    return {"d0": days[0], "dd": dd,
            "c": [round(close[d], 4) for d in days],
            "tr": [round(float(tri[pd.Timestamp(d)]), 8) for d in days]}


def main():
    stocks = sys.argv[1:] or DEFAULT
    data = {"stocks": [], "groups": [[GROUP_LABELS["orig"], [s for s in stocks if s in ORIG17]],
                                     [GROUP_LABELS["new6"], [s for s in stocks if s in T50]],
                                     ["其他", [s for s in stocks if s not in ORIG17 and s not in T50]]]}
    for st in stocks:
        d = json.loads((OUT / f"{st}_strategy_data.json").read_text(encoding="utf-8"))
        rows = [{k: r[k] for k in KEEP} for r in d["rows"]]
        data["stocks"].append({"id": st, "name": d["name"], "start": d["start"], "rows": rows,
                               "daily": daily_series(st, rows[d["start"]]["d"])})
        data["updated"] = d["updated"]
    # 0050 含息指數（各觀察日，供頁面計算「空手轉 0050」的績效比較與參數最佳化；沒有 0050 資料時略過）
    try:
        from scorecard import market_tr
        mkt = market_tr()
        days = sorted({r["d"] for s in data["stocks"] for r in s["rows"]})
        data["mkt"] = {d: round(float(mkt.asof(pd.Timestamp(d))), 8) for d in days}
        # 0050 觀察日收盤（分割已換算成分割後基準；股價圖右軸用）
        px50 = json.loads((DATA / "0050_price.json").read_text(encoding="utf-8"))
        sp50 = json.loads((DATA / "0050_split.json").read_text(encoding="utf-8"))
        adj50, _ = split_adjust(px50, [], sp50)
        s50 = pd.Series({pd.Timestamp(x["date"]): x["close"] for x in adj50 if x["close"] > 0}).sort_index()
        data["mktPx"] = {d: round(float(s50.asof(pd.Timestamp(d))), 4) for d in days}
    except (ImportError, FileNotFoundError):
        pass
    # 參數敏感度分析（combo_grid.py）兩段平均最佳的前 5 個「買進 × 賣出」組合，套用各自的最佳參數，當成頁面內建策略 T1～T5
    gp = OUT / "combo_grid_results.json"
    if gp.exists():
        g = json.loads(gp.read_text(encoding="utf-8"))
        sc = lambda m: (m[0] + m[1]) / 2
        ranked = sorted([c for c in g["combos"] if c["best"] is not None], key=lambda c: -sc(c["m"][c["best"]]))[:5]
        tt = {k: (v["t"], g["fixed"][v["t"]]["cmp"]) for k, v in g["blocks"].items()}
        data["top"] = [{"code": f"T{n}", "key": c["key"], "rule": c["rule"],
                        "spec": {"groups": [{"op": c["op"], "conds": [{"t": tt[part][0], "cmp": tt[part][1], **p} for part, p in zip(c["parts"], c["points"][c["best"]])]}],
                                 "rebuy": {"t": "none"}},
                        "full": c["m"][c["best"]][0], "part": c["m"][c["best"]][1]} for n, c in enumerate(ranked, 1)]
    js_data = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    html = ((BASE / "trades_template.html").read_text(encoding="utf-8")
            .replace("/*__TRADES__*/", (BASE / "trades.js").read_text(encoding="utf-8"))
            .replace("/*__DATA__*/null", js_data))
    out = OUT / "轉折買賣點.html"
    out.write_text(html, encoding="utf-8")
    (OUT / "trades_data.json").write_text(js_data, encoding="utf-8")
    print(f"輸出：{out}（{len(stocks)} 檔，頁面 {len(html.encode('utf-8')) / 1024:.0f} KB）")


if __name__ == "__main__":
    main()
