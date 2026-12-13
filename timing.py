"""
每月 15～25 日的執行時機、財報完整度與通知判斷（純函式，run_monthly.py 與 verify_bot.py 共用）

  15、16 日（觀察日之前）：用當天最新收盤「暫定」計算本月訊號；17 日（休市順延）起用觀察日收盤「確認」
  財報：每次執行都重抓「法定期限已過、但資料裡還沒有」的財報，直到 60 檔都抓到（最晚 25 日）
  通知：本月出現「還沒通知過」的買點個股時，發一則通知列出本月所有買點（新出現的標 🆕；先前通知過、現在不符合的另列）
  完成：觀察日已確認，且財報全部抓到（或已到 25 日）→ 寫入 processed，本月不再執行
"""
from datetime import date

FIRST_DAY, LAST_DAY = 15, 25
# 單季財報法定期限：季末月份 → (期限月, 期限日, 隔年)
DEADLINE = {3: (5, 15, 0), 6: (8, 14, 0), 9: (11, 14, 0), 12: (3, 31, 1)}


def expected_quarter(day):
    """法定期限 ≤ day 的最近一季，回傳季末日期字串 YYYY-MM-DD。"""
    best = None
    for y in (day.year - 2, day.year - 1, day.year):
        for qm, (dm, dd, nxt) in DEADLINE.items():
            if date(y + nxt, dm, dd) <= day:
                q = date(y, qm, 30 if qm in (6, 9) else 31)
                best = q if best is None or q > best else best
    return best.isoformat()


def latest_eps_quarter(fin_records):
    """資料中最新的單季 EPS 季末日期（沒有則 None）。"""
    ds = [x["date"] for x in fin_records if x.get("type") == "EPS"]
    return max(ds) if ds else None


def fin_missing(fin_by_id, day):
    """還沒有「應已公布季度」財報的個股代號清單。fin_by_id＝{代號: 財報紀錄}。"""
    exp = expected_quarter(day)
    return sorted(sid for sid, recs in fin_by_id.items() if (latest_eps_quarter(recs) or "") < exp)


def provisional_patch(sd, pd):
    """觀察日之前：讓 strategy_data 的觀察日收盤在「本月還沒有 17 日以後的收盤」時，以本月最新一個交易日暫代。
    只影響最新一個月；歷史月份不變。回傳還原函式。"""
    orig = sd.observation_close

    def prov(px_adj, day=sd.OBS_DAY):
        s = orig(px_adj, day)
        p = pd.DataFrame(px_adj)[["date", "close"]]
        p = p[p["close"] > 0]
        p["date"] = pd.to_datetime(p["date"])
        last = p["date"].max()
        if len(s) == 0 or last.to_period("M") > s.index[-1].to_period("M"):
            s.loc[last] = float(p.loc[p["date"] == last, "close"].iloc[0])
        return s.sort_index()
    sd.observation_close = prov
    return lambda: setattr(sd, "observation_close", orig)


def decide(cur, month, events, final, run_date):
    """依本月已通知清單決定是否通知。
    cur＝state["cur"]（本月執行紀錄；不是本月就重設）；events＝本次的買點；final＝觀察日已確認。
    回傳 (要不要通知, 新的個股代號, 已不符合的個股代號, 更新後的 cur)。"""
    if not cur or cur.get("month") != month:
        cur = {"month": month, "notified": {}, "full": False, "final_full": False}
    notified = dict(cur.get("notified", {}))
    ids = [e["id"] for e in events]
    new = [i for i in ids if i not in notified]
    dropped = [i for i in notified if i not in ids]
    if new:
        for i in new:
            notified[i] = run_date
    cur = {**cur, "notified": notified, "final": bool(final), "last": run_date}
    return bool(new), new, dropped, cur


def done(final, missing, day_of_month):
    """本月是否完成：觀察日已確認，且財報都抓到（或已到最後一天）。"""
    return bool(final) and (not missing or day_of_month >= LAST_DAY)
