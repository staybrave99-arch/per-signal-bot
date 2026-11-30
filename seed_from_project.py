"""
一次性：把分析專案（上一層 data/）已下載的原始資料，精簡成部署用格式放進 signal-bot/data/，
之後每月只需增量更新。

用法：python seed_from_project.py
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from run_monthly import DATA, KEEP, canon, save, slim   # noqa: E402
from universe import ALL                         # noqa: E402

SRC = HERE.parent / "data"
DATA.mkdir(exist_ok=True)
n = 0
for sid in ALL:
    for name in KEEP:
        f = SRC / f"{sid}_{name}.json"
        if not f.exists():
            continue
        save(DATA / f.name, canon(name, slim(name, json.loads(f.read_text(encoding="utf-8")))))
        n += 1
size = sum(p.stat().st_size for p in DATA.glob("*.json"))
print(f"已精簡 {n} 個檔案到 {DATA}（共 {size / 1e6:.1f} MB）")
