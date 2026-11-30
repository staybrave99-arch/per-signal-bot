"""
個股「月收盤價 vs. N 倍本益比基準價」偏離度分析

  近4季EPS (TTM EPS) = 最近已公布的 4 個單季 EPS 合計
  基準價             = 基準PER(預設30) × 近4季EPS
  偏離度 %           = (月收盤價 / 基準價 − 1) × 100   （等同 實際PER/30 − 1）

為避免「偷看未來」，每個月底只使用當時「法定期限前已公布」的財報：
  Q1 → 5/15、Q2 → 8/14、Q3 → 11/14、Q4(年報) → 隔年 3/31

用法：python per_deviation.py [股票代號] [基準PER] [年數]
"""
import json
import sys
from pathlib import Path

import pandas as pd
import requests
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import FuncFormatter

API = "https://api.finmindtrade.com/api/v4/data"
BASE = Path(__file__).parent
DATA = BASE / "data"
OUT = BASE / "output"

# 財報法定公布期限（月, 日, 是否為隔年）
DEADLINE = {3: (5, 15, 0), 6: (8, 14, 0), 9: (11, 14, 0), 12: (3, 31, 1)}


def fetch(dataset: str, stock: str, start: str) -> list[dict]:
    r = requests.get(API, params={"dataset": dataset, "data_id": stock, "start_date": start}, timeout=60)
    r.raise_for_status()
    js = r.json()
    if js.get("msg") != "success":
        raise RuntimeError(f"{dataset}: {js.get('msg')}")
    return js["data"]


def load_raw(stock: str, start_year: int) -> tuple[list[dict], list[dict]]:
    """下載並存檔原始資料（驗證程式會讀同一份原始檔）。"""
    DATA.mkdir(exist_ok=True)
    fin = fetch("TaiwanStockFinancialStatements", stock, f"{start_year - 2}-01-01")
    px = fetch("TaiwanStockPrice", stock, f"{start_year - 1}-01-01")
    (DATA / f"{stock}_financial.json").write_text(json.dumps(fin, ensure_ascii=False), encoding="utf-8")
    (DATA / f"{stock}_price.json").write_text(json.dumps(px, ensure_ascii=False), encoding="utf-8")
    return fin, px


def available_date(q_end: pd.Timestamp) -> pd.Timestamp:
    m, d, nxt = DEADLINE[q_end.month]
    return pd.Timestamp(q_end.year + nxt, m, d)


def ttm_eps_table(fin: list[dict]) -> pd.DataFrame:
    eps = pd.DataFrame([x for x in fin if x["type"] == "EPS"])[["date", "value"]]
    eps["date"] = pd.to_datetime(eps["date"])
    eps = eps.drop_duplicates("date").sort_values("date").set_index("date")["value"]
    # 檢查季度連續，避免缺季時把不相鄰的 4 季加總
    qidx = eps.index.to_period("Q")
    consecutive = pd.Series(qidx.asi8, index=eps.index).diff(3) == 3
    ttm = eps.rolling(4).sum().where(consecutive)
    t = pd.DataFrame({"eps_q": eps, "ttm_eps": ttm})
    t["available"] = [available_date(d) for d in t.index]
    return t.dropna(subset=["ttm_eps"])


def monthly_close(px: list[dict]) -> pd.Series:
    p = pd.DataFrame(px)[["date", "close"]]
    p["date"] = pd.to_datetime(p["date"])
    p = p[p["close"] > 0].set_index("date")["close"].sort_index()
    last = p.groupby(p.index.to_period("M")).tail(1)  # 每月最後一個交易日
    return last


def build(stock: str, base_per: float, years: int) -> pd.DataFrame:
    today = pd.Timestamp.today().normalize()
    start_year = today.year - years
    fin, px = load_raw(stock, start_year)
    ttm = ttm_eps_table(fin)
    mc = monthly_close(px)

    month_end = mc.index.to_period("M").to_timestamp(how="end").normalize()
    rows = []
    for trade_day, close, me in zip(mc.index, mc.values, month_end):
        known = ttm[ttm["available"] <= me]
        if known.empty:
            continue
        q = known.index[-1]
        rows.append({
            "月份": me.strftime("%Y-%m"),
            "收盤日": trade_day.date(),
            "收盤價": close,
            "採用財報季": f"{q.year}Q{(q.month - 1) // 3 + 1}",
            "近4季EPS": round(known["ttm_eps"].iloc[-1], 2),
        })
    df = pd.DataFrame(rows)
    df["基準價"] = base_per * df["近4季EPS"]
    df["實際PER"] = df["收盤價"] / df["近4季EPS"]
    df["偏離度%"] = (df["收盤價"] / df["基準價"] - 1) * 100
    # 近4季EPS ≤ 0 時本益比無意義
    df.loc[df["近4季EPS"] <= 0, ["實際PER", "偏離度%"]] = float("nan")

    # 取最近 N 年（N×12 個月）
    df = df.tail(years * 12).reset_index(drop=True)
    return df


def plot(df: pd.DataFrame, stock: str, name: str, base_per: float, path: Path) -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "Microsoft YaHei", "sans-serif"]
    plt.rcParams["axes.unicode_minus"] = False

    INK, INK2, MUTED = "#0b0b0b", "#52514e", "#898781"
    GRID, AXIS, SURF = "#e1e0d9", "#c3c2b7", "#fcfcfb"
    LINE, UP, DOWN = "#2a78d6", "#e34948", "#2a78d6"

    x = pd.to_datetime(df["月份"])
    y = df["偏離度%"]

    fig, ax = plt.subplots(figsize=(13, 6.2), dpi=150)
    fig.patch.set_facecolor(SURF)
    ax.set_facecolor(SURF)

    ax.fill_between(x, y, 0, where=y >= 0, interpolate=True, color=UP, alpha=0.13, lw=0)
    ax.fill_between(x, y, 0, where=y < 0, interpolate=True, color=DOWN, alpha=0.13, lw=0)
    ax.axhline(0, color=INK2, lw=1.2, zorder=2)
    ax.plot(x, y, color=LINE, lw=2, zorder=3, solid_joinstyle="round")

    # 選擇性標註：最高、最低、最新
    def tag(i, text, dy):
        ax.scatter(x[i], y[i], s=40, color=LINE, edgecolor=SURF, linewidth=2, zorder=4)
        ax.annotate(text, (x[i], y[i]), xytext=(0, dy), textcoords="offset points",
                    ha="center", va="bottom" if dy > 0 else "top", fontsize=9.5, color=INK)

    imax, imin, ilast = y.idxmax(), y.idxmin(), y.last_valid_index()
    tag(imax, f"最高 {y[imax]:+.0f}%\n{df['月份'][imax]}  PER {df['實際PER'][imax]:.1f}", 8)
    tag(imin, f"最低 {y[imin]:+.0f}%\n{df['月份'][imin]}  PER {df['實際PER'][imin]:.1f}", -8)
    if ilast not in (imax, imin):
        tag(ilast, f"最新 {y[ilast]:+.0f}%\n{df['月份'][ilast]}  PER {df['實際PER'][ilast]:.1f}",
            8 if y[ilast] >= 0 else -8)

    ax.text(0.005, 0.97, f"高於 {base_per:g} 倍 PER 基準（偏貴）", transform=ax.transAxes,
            color=UP, fontsize=9.5, va="top")
    ax.text(0.005, 0.03, f"低於 {base_per:g} 倍 PER 基準（偏便宜）", transform=ax.transAxes,
            color=DOWN, fontsize=9.5, va="bottom")

    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:+.0f}%" if v else "0%"))
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=MUTED, labelsize=9.5, length=0)
    pad = (y.max() - y.min()) * 0.12
    ax.set_ylim(y.min() - pad, y.max() + pad)

    fig.suptitle(f"{stock} {name}：月收盤價相對 {base_per:g} 倍本益比基準的偏離度",
                 x=0.06, ha="left", fontsize=15, color=INK, fontweight="bold")
    ax.set_title(f"偏離度 = 月收盤價 ÷ ({base_per:g} × 近4季EPS合計) - 1　｜　"
                 f"{df['月份'].iloc[0]} ~ {df['月份'].iloc[-1]}，共 {len(df)} 個月　｜　"
                 f"財報以法定公布期限後才採用",
                 loc="left", fontsize=9.5, color=INK2, pad=10)
    fig.text(0.06, 0.015, "資料來源：FinMind（台灣證交所股價、公開資訊觀測站財報）；股價為未還原收盤價",
             fontsize=8.5, color=MUTED)
    fig.subplots_adjust(left=0.06, right=0.98, top=0.86, bottom=0.08)
    fig.savefig(path, facecolor=SURF)
    plt.close(fig)


def main():
    stock = sys.argv[1] if len(sys.argv) > 1 else "6285"
    base_per = float(sys.argv[2]) if len(sys.argv) > 2 else 30.0
    years = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    names = {"6285": "啟碁"}

    df = build(stock, base_per, years)
    OUT.mkdir(exist_ok=True)
    csv = OUT / f"{stock}_PER{base_per:g}_偏離度.csv"
    png = OUT / f"{stock}_PER{base_per:g}_偏離度.png"
    df.to_csv(csv, index=False, encoding="utf-8-sig")
    plot(df, stock, names.get(stock, ""), base_per, png)

    y = df["偏離度%"]
    print(f"期間 {df['月份'].iloc[0]} ~ {df['月份'].iloc[-1]}（{len(df)} 個月）")
    print(f"偏離度：平均 {y.mean():+.1f}%  中位數 {y.median():+.1f}%  最高 {y.max():+.1f}%  最低 {y.min():+.1f}%")
    print(f"高於基準月數 {(y > 0).sum()} / {y.notna().sum()}")
    print(df.tail(6).to_string(index=False))
    print(f"\n輸出：{png}\n      {csv}")


if __name__ == "__main__":
    main()
