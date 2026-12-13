# B4 買進訊號通知

每月 15～25 日每天晚上檢查 60 檔個股（原 17 檔＋0050 成分股）的 **B4 買點**：17 日（觀察日，休市順延）之前以當天收盤暫定、之後以觀察日收盤確認；
財報一抓到就重新檢查。本月出現還沒通知過的買點個股時，用 ntfy 通知本月所有買點（新增的標 🆕），並更新 GitHub Pages 上的買點個股走勢圖。

- **用法**：出現 B4 訊號就投入固定金額、買了不賣（訊號定額累積）。沒有賣出訊號。
- **B4 訊號**：近 4 個月股價跌超過 8%、再之前 4 個月跌超過 8% 或持平（±8% 內），最新兩份財報 EPS 趨勢都不是下降，
  且最近兩季單季 EPS 沒有都低於去年同季。
- **兩種買法**：每月都買（訊號成立的每個月都買）／只買第一個月（連續訊號只買第一個月）。通知標明「第一個月」或「持續第 N 個月」。
- **帳本**：2026-12 起每月觀察日確認的訊號寫進 `state.json` 的 `ledger`（只記錄，通知與網頁都不顯示；之後要統計時可用 `ledger.py`）。
- **財報**：每次執行都重抓「法定期限已過但還沒有」的財報，直到全部抓到；觀察日已確認且財報齊全（或到 25 日）後本月結束。
- 為什麼選這個做法、每個指標怎麼計算：見 [STRATEGY.md](STRATEGY.md)

## 運作方式

| 項目 | 位置 |
|---|---|
| 排程 | GitHub Actions，每月 15～25 日 21:30（台灣時間）；本月完成後當天就結束 |
| 個股原始資料 | 私有 repo（checkout 到 `data/`），每月增量更新後存回 |
| 網頁 | GitHub Pages：本月買點個股走勢圖（`#代號` 直接開到該檔） |
| 通知 | ntfy（出現新的買點個股才通知；執行失敗也會通知） |

## 設定

Secrets：`NTFY_TOPIC`、`DATA_DEPLOY_KEY`（私有資料 repo 的寫入用 deploy key）、`FINMIND_TOKEN`（建議）
Variables：`PAGES_URL`、`DATA_REPO`

## 本機

```
python sync_core.py                               # 從分析專案同步核心程式（buys.js、accum.js 等）
python run_monthly.py --offline --dry-run --force # 用既有資料試算，不發通知
python verify_bot.py                              # 獨立驗證
python preview_notice.py TOPIC                    # 發一則樣板預覽通知
```

核心程式（`trades.js`、`buys.js`、`accum.js`、`strategy_data.py`、`per_deviation.py`、`trade_chart.py`、`universe.py` 等）
由分析專案同步而來，請勿直接修改。
