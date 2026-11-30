"""
發一則「樣板預覽」通知到 ntfy，確認格式用（先執行 python run_monthly.py --offline --dry-run --force 產生 output/）。

用法：
  python preview_notice.py TOPIC            用最新觀察月的實際事件
  python preview_notice.py TOPIC --many     加上範例賣出事件，看超過 3 檔時的樣子（標示為範例）
"""
import json
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import run_monthly as rm   # noqa: E402

rm.NTFY_TOPIC = sys.argv[1]
pages = "https://staybrave99-arch.github.io/per-signal-bot/"
res = json.loads(subprocess.run(["node", str(HERE / "detect.js"), str(HERE / "output" / "trades_data.json")],
                                capture_output=True, text=True, encoding="utf-8", check=True).stdout)
if "--many" in sys.argv:   # 範例：多加兩檔賣出，示範超過 3 檔時的按鈕
    res["events"] += [{"id": "2330", "name": "台積電", "action": "sell", "date": res["updated"], "close": 1000,
                       "reason": "範例：營收近 3 月年增連 4 個月 < −5%，股價連 2 個月下跌 −12.3%"},
                      {"id": "2454", "name": "聯發科", "action": "sell", "date": res["updated"], "close": 1500,
                       "reason": "範例：營收近 3 月年增連 4 個月 < −5%，股價連 2 個月下跌 −11.0%"}]
title, body, click, acts = rm.build_summary(res, pages)
title = "【樣板預覽】" + title
print(title, body, "點通知開啟：" + str(click), "按鈕：" + "、".join(x["label"] for x in acts), sep=chr(10))
rm.notify(title, body, click, acts, ["chart_with_upwards_trend"])
print("已發送")
