"""House of Common 下议院 —— 启动入口。

用法：
    python main.py
"""

from __future__ import annotations

import sys


def main() -> int:
    try:
        from hoc.ui import run
    except ImportError as exc:
        print("依赖缺失：", exc)
        print("请先执行：pip install -r requirements.txt")
        return 1
    try:
        run()
    except KeyboardInterrupt:
        print("\n已退出。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
