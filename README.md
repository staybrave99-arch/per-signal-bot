# 轉折買賣訊號通知

每月觀察日（17 日，休市順延）後，偵測 60 檔個股（原 17 檔＋0050 成分股）在
**買進策略 C ＋ 賣出「營收衰退＋連2跌逾10%」** 下的實際買賣動作，用 ntfy 通知，並更新 GitHub Pages 上的買賣點圖。

- 策略 C 買進：EPS 趨勢非下降（且最近兩季單季 EPS 不是都低於去年同季），股價前一期跌或持平、本期（近 3 個月）跌逾 5%
- 賣出：近 3 個月營收年增率連續 4 個月低於 −5%，且觀察日收盤連 2 個月下跌、合計跌逾 10%
- 交易狀態從 2016-12 起依規則推算；通知只針對最新觀察月的實際買進／賣出
- 為什麼選這個組合、每個指標怎麼計算：見 [STRATEGY.md](STRATEGY.md)

## 運作方式

| 項目 | 位置 |
|---|---|
| 排程 | GitHub Actions，每月 17～25 日 21:30（台灣時間），每月只處理一次 |
| 個股原始資料 | 私有 repo（checkout 到 `data/`），每月增量更新後存回 |
| 買賣點圖 | GitHub Pages（`#代號-C-rev3dn` 直接開到該檔） |
| 通知 | ntfy（有事件才通知；執行失敗也會通知） |

## 設定

Secrets：`NTFY_TOPIC`、`DATA_DEPLOY_KEY`（私有資料 repo 的寫入用 deploy key）、`FINMIND_TOKEN`（建議）
Variables：`PAGES_URL`、`DATA_REPO`

## 本機

```
python sync_core.py                               # 從分析專案同步核心程式（trades.js 等）
python run_monthly.py --offline --dry-run --force # 用既有資料試算，不發通知
python verify_bot.py                              # 獨立驗證
```

核心程式（`trades.js`、`trades_template.html`、`strategy_data.py`、`per_deviation.py`、`trade_chart.py`、`universe.py`）
由分析專案同步而來，請勿直接修改。
