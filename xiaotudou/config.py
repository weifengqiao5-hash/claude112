"""数据目录与本地存储。所有模块都通过这里拿路径、读写配置，不要自己拼路径。"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from .models import Account, Settings

APP_NAME = "XiaoTuDou"
APP_TITLE = "小土豆"


def data_dir() -> Path:
    """用户数据根目录。Windows: %APPDATA%\\XiaoTuDou；可用环境变量 XIAOTUDOU_DATA_DIR 覆盖（测试用）。"""
    override = os.environ.get("XIAOTUDOU_DATA_DIR")
    if override:
        p = Path(override)
    elif sys.platform == "win32":
        p = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME
    else:
        p = Path.home() / ".xiaotudou"
    p.mkdir(parents=True, exist_ok=True)
    return p


def profiles_dir() -> Path:
    """每个账号一个浏览器配置目录：profiles/<account.id>/"""
    p = data_dir() / "profiles"
    p.mkdir(parents=True, exist_ok=True)
    return p


def logs_dir() -> Path:
    p = data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _atomic_write_json(path: Path, obj: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default: Any) -> Any:
    """读不到返回 default；文件损坏时备份成 .broken-<时间戳> 再返回 default，保证程序能启动。"""
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        try:
            path.rename(path.with_name(f"{path.name}.broken-{int(time.time())}"))
        except OSError:
            pass
        return default


class Store:
    """accounts.json 与 settings.json 的读写。"""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.accounts_path = self.root / "accounts.json"
        self.settings_path = self.root / "settings.json"

    def load_accounts(self) -> list[Account]:
        raw = _read_json(self.accounts_path, [])
        out: list[Account] = []
        for item in raw if isinstance(raw, list) else []:
            try:
                out.append(Account.from_dict(item))
            except (KeyError, ValueError, TypeError):
                continue
        return out

    def save_accounts(self, accounts: list[Account]) -> None:
        _atomic_write_json(self.accounts_path, [a.to_dict() for a in accounts])

    def load_settings(self) -> Settings:
        raw = _read_json(self.settings_path, {})
        return Settings.from_dict(raw if isinstance(raw, dict) else {})

    def save_settings(self, settings: Settings) -> None:
        _atomic_write_json(self.settings_path, settings.to_dict())
