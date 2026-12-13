"""
把分析專案（上一層 d:\\Python\\PER）的核心程式複製到 signal-bot，確保部署版與已驗證的分析版完全相同。
修改分析專案的策略或頁面後，執行一次再 commit。

用法：python sync_core.py
"""
import shutil
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).parent
SRC = HERE.parent
CORE = ["trades.js", "buys.js", "accum.js", "trades_template.html", "universe.py", "strategy_data.py", "per_deviation.py", "trade_chart.py"]

for f in CORE:
    shutil.copy2(SRC / f, HERE / f)
    print("複製", f)
