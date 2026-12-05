"""程序入口：python -m xiaotudou [--fake] [--self-check]"""

from __future__ import annotations

import argparse
import logging
import sys

from .config import Store, logs_dir


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(logs_dir() / "xiaotudou.log", encoding="utf-8")],
    )


def self_check() -> int:
    """打包后的冒烟测试：关键依赖都能导入就返回 0。不打开任何窗口。"""
    try:
        import playwright.sync_api  # noqa: F401
        import PySide6.QtWidgets  # noqa: F401

        from .automation import playwright_service  # noqa: F401
        from .ui import app  # noqa: F401
    except Exception:
        logging.exception("self-check 失败")
        return 1
    logging.info("self-check 通过")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="xiaotudou")
    parser.add_argument("--fake", action="store_true", help="使用模拟服务，不打开真实浏览器")
    parser.add_argument("--self-check", action="store_true", help="只检查依赖能否加载，然后退出")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    _setup_logging()
    if args.self_check:
        return self_check()

    store = Store()

    # 界面由 A 实现：xiaotudou/ui/app.py 里的 run(store, fake) -> int
    from .ui.app import run

    return run(store, fake=args.fake)
