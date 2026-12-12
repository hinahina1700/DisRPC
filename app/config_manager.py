import json
from pathlib import Path
from typing import List
from pydantic import BaseModel

CONFIG_DIR = Path.home() / "Library" / "Application Support" / "DisRPC"
CONFIG_PATH = CONFIG_DIR / "config.json"


class ButtonItem(BaseModel):
    label: str = ""
    url: str = ""


class StatusProfile(BaseModel):
    details: str = "作業中・配信準備中"
    state: str = "オリジナルツール開発中"
    large_image: str = ""
    large_text: str = ""
    small_image: str = ""
    small_text: str = ""
    show_elapsed: bool = True
    start_datetime: str = ""
    buttons: List[ButtonItem] = []


class AppRule(BaseModel):
    name: str = "新規ルール"
    app_keyword: str = ""          # アプリ名に含まれる文字列（例: Code, Safari, Discord）
    match_mode: str = "running"    # "running"（起動中・裏でも発動） or "frontmost"（最前面のみ）
    enabled: bool = True
    client_id: str = ""
    details: str = ""
    state: str = ""
    start_datetime: str = ""
    large_image: str = ""
    large_text: str = ""
    small_image: str = ""
    small_text: str = ""


class AppConfig(BaseModel):
    client_id: str = ""
    enabled: bool = True
    auto_watch_apps: bool = True
    prefer_frontmost: bool = True  # 複数ルール一致時に最前面アプリを優先するか
    imgbb_api_key: str = ""
    default_profile: StatusProfile = StatusProfile()
    app_rules: List[AppRule] = []


def load_config() -> AppConfig:
    if not CONFIG_PATH.exists():
        default_cfg = AppConfig()
        save_config(default_cfg)
        return default_cfg
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return AppConfig(**data)
    except Exception:
        return AppConfig()


def save_config(config: AppConfig) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config.model_dump(), f, ensure_ascii=False, indent=2)
