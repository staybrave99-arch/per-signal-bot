"""
發一則「樣板預覽」通知到 ntfy，確認格式用（先執行 python run_monthly.py --offline --dry-run --force 產生 output/）。

用法：
  python preview_notice.py TOPIC            用最新觀察月的實際訊號（累計段落用 2025-12 起的歷史模擬帳本，標示為範例）
  python preview_notice.py TOPIC --many     加上範例個股，看超過 3 檔時的樣子
  python preview_notice.py TOPIC --page     另外輸出網頁預覽 output/preview_index.html
  python preview_notice.py TOPIC --final    以「觀察日已確認」的版本預覽（預設為暫定版本）；範例都假設最後 2 檔是新增的
"""
import json
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import ledger as lg        # noqa: E402
import run_monthly as rm   # noqa: E402

SIM_START = "2025-12"
JS_SIM = r"""const A=require('./accum.js'),B=require('./buys.js'),D=require(process.argv[1]),S=process.argv[2],out={};
D.stocks.forEach(s=>{const r=s.rows,on=i=>i>=0&&B.signal(r,i,A.P4.rule,A.P4.p);r.forEach((x,i)=>{if(x.m<S||!on(i))return;let k=1;while(on(i-k))k++;
(out[x.m]=out[x.m]||{updated:x.d,events:[]}).events.push({id:s.id,name:s.name,date:x.d,close:x.close,first:k===1,k});});});
process.stdout.write(JSON.stringify(out));"""


def simulate(td, start):
    """以歷史月份模擬帳本（start 起每月的 B4 訊號依序寫入），只供預覽。"""
    months = json.loads(subprocess.run(["node", "-e", JS_SIM, str(td_path), start], cwd=HERE, capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    old, lg.LEDGER_START, led = lg.LEDGER_START, start, {}
    for m in sorted(months):
        led = lg.record(led, {"month": m, "updated": months[m]["updated"], "events": months[m]["events"]})
    lg.LEDGER_START = old
    return led


rm.NTFY_TOPIC = sys.argv[1]
pages = "https://staybrave99-arch.github.io/per-signal-bot/"
td_path = HERE / "output" / "trades_data.json"
res = json.loads(subprocess.run(["node", str(HERE / "detect_b4.js"), str(td_path)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
if "--many" in sys.argv:
    res["events"] += [{"id": "2330", "name": "台積電", "date": res["updated"], "close": 1000, "first": False, "k": 2},
                      {"id": "2454", "name": "聯發科", "date": res["updated"], "close": 1500, "first": True, "k": 1}]
td = json.loads(td_path.read_text(encoding="utf-8"))
led = simulate(td, SIM_START)
stats = {m: lg.stats(led, td, res["amt"], m) for m in lg.MODES}
new = [e["id"] for e in res["events"]][-2:]          # 範例：假設最後 2 檔是這次新增的
final = "--final" in sys.argv
title, body, click, acts = rm.build_summary(res, pages, stats, new, [], final, [])
if not final:   # 範例：以 15 日收盤暫定
    body = body.replace(f"資料日期：{res['updated']}", f"資料日期：{res['updated']}（範例）", 1)
title = "【樣板預覽】" + title
if "--page" in sys.argv:   # 同時輸出網頁預覽（同一份模擬帳本）
    import site_page   # noqa: E402
    notified = {e["id"]: res["updated"] for e in res["events"]}
    (HERE / "output" / "preview_index.html").write_text(site_page.build(res, td, notified, [], final), encoding="utf-8")
print(title, body, "點通知開啟：" + str(click), "按鈕：" + "、".join(x["label"] for x in acts), sep=chr(10))
rm.notify(title, body, click, acts, ["chart_with_upwards_trend"])
print("已發送")
