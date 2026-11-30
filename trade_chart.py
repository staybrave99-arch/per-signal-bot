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
