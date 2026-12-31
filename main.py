import asyncio
import base64
import json
import queue
import re
import shutil
import subprocess
import threading
import time
import tkinter as tk
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from tkinter import filedialog
from typing import List

import customtkinter as ctk
from pydantic import BaseModel, Field
from pypresence import Presence

CONFIG_DIR = Path.home() / "Library" / "Application Support" / "DisRPC"
CONFIG_PATH = CONFIG_DIR / "config.json"
LOCAL_IMAGES_DIR = CONFIG_DIR / "local_images"
APP_VERSION = "0.1.0"
VERSION_JSON_URL = "https://raw.githubusercontent.com/hinahina1700/DisRPC/main/version.json"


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
    buttons: List[ButtonItem] = Field(default_factory=list)


class AppRule(BaseModel):
    name: str = "新規ルール"
    app_keyword: str = ""
    match_mode: str = "running"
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
    prefer_frontmost: bool = True
    imgbb_api_key: str = ""
    default_profile: StatusProfile = Field(default_factory=StatusProfile)
    app_rules: List[AppRule] = Field(default_factory=list)


def load_config() -> AppConfig:
    if not CONFIG_PATH.exists():
        config = AppConfig()
        save_config(config)
        return config
    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as file:
            return AppConfig(**json.load(file))
    except Exception:
        return AppConfig()


def save_config(config: AppConfig) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with CONFIG_PATH.open("w", encoding="utf-8") as file:
        json.dump(config.model_dump(), file, ensure_ascii=False, indent=2)


def save_local_copy(src_path: str) -> Path:
    LOCAL_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    source = Path(src_path)
    destination = LOCAL_IMAGES_DIR / source.name
    if source.resolve() != destination.resolve():
        shutil.copy2(source, destination)
    return destination


def upload_to_imgbb(file_path: str, api_key: str) -> str:
    if not api_key.strip():
        raise ValueError("imgbb APIキーが未設定です。URLを直接入力するかAPIキーを設定してください。")
    image_data = base64.b64encode(Path(file_path).read_bytes()).decode("ascii")
    payload = urllib.parse.urlencode(
        {"key": api_key.strip(), "image": image_data, "name": Path(file_path).stem}
    ).encode("utf-8")
    request = urllib.request.Request(
        "https://api.imgbb.com/1/upload", data=payload, method="POST"
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        body = json.loads(response.read().decode("utf-8"))
    if not body.get("success"):
        raise RuntimeError(f"imgbbアップロード失敗: {body}")
    data = body.get("data", {})
    url = data.get("url") or data.get("display_url")
    if not url:
        raise RuntimeError("アップロード後の画像URLを取得できませんでした。")
    return str(url)


def get_frontmost_app_name() -> str:
    script = (
        'tell application "System Events" to get name of first application process '
        "whose frontmost is true"
    )
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=3,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    except Exception:
        return ""


def get_running_app_names() -> list[str]:
    script = (
        'tell application "System Events" to get name of every application process '
        "whose background only is false"
    )
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=4,
        )
        if result.returncode == 0 and result.stdout.strip():
            return [name.strip() for name in result.stdout.split(",") if name.strip()]
    except Exception:
        pass
    return []


def parse_version(version_str: str) -> tuple[int, ...]:
    parts = []
    for segment in version_str.strip().lstrip("vV").split("."):
        digits = "".join(character for character in segment if character.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def check_for_updates(root, on_update_available) -> None:
    def worker() -> None:
        try:
            request = urllib.request.Request(VERSION_JSON_URL)
            with urllib.request.urlopen(request, timeout=2.5) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                return
            latest = str(payload.get("version", "")).strip()
            release_url = str(
                payload.get("url")
                or "https://github.com/hinahina1700/DisRPC/releases/latest"
            ).strip()
            notes = str(payload.get("notes", "")).strip()
            if latest and parse_version(latest) > parse_version(APP_VERSION):
                root.after(0, lambda: on_update_available(latest, release_url, notes))
        except Exception:
            return

    threading.Thread(target=worker, daemon=True).start()


def _clean_text_min2(value: str | None) -> str | None:
    cleaned = value.strip() if value else ""
    return cleaned[:128] if len(cleaned) >= 2 else None


def _clean_str(value: str | None) -> str | None:
    cleaned = value.strip() if value else ""
    return cleaned or None


def _clean_image(value: str | None) -> str | None:
    image = _clean_str(value)
    if not image:
        return None
    if image.startswith(("http://", "https://")):
        return image
    if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", image):
        return image
    return None


def _clean_buttons(buttons: list[ButtonItem]) -> list[dict[str, str]]:
    valid = []
    for button in buttons:
        label = button.label.strip()
        url = button.url.strip()
        if 1 <= len(label) <= 32 and url.startswith(("http://", "https://")):
            valid.append({"label": label, "url": url})
        if len(valid) == 2:
            break
    return valid


def _safe_start_timestamp(timestamp: int | None) -> int | None:
    if timestamp is None:
        return None
    now = int(time.time())
    if timestamp < now - 365 * 24 * 60 * 60 or timestamp > now:
        return now
    return timestamp


def _parse_start_timestamp(
    start_dt_str: str | None, fallback_ts: int
) -> tuple[int, str | None]:
    if not start_dt_str or not start_dt_str.strip():
        return fallback_ts, None
    raw = start_dt_str.strip()
    formats = (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
    )
    for date_format in formats:
        try:
            timestamp = int(datetime.strptime(raw, date_format).timestamp())
            if timestamp < 1:
                return fallback_ts, "開始日時は1970-01-01 00:00:01以降を指定してください。"
            return timestamp, None
        except ValueError:
            continue
    return fallback_ts, (
        f"開始日時の形式が不正です（入力: '{raw}'）。"
        " 'YYYY-MM-DD HH:MM:SS' または 'YYYY-MM-DD' 形式で入力してください。"
    )


class DiscordRPCManager:
    def __init__(self):
        self._cmd_queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._thread.start()
        self.connected = False
        self.last_error = ""
        self.active_source = "デフォルト"

    def _worker_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        rpc: Presence | None = None
        current_client_id = ""
        start_timestamp = int(time.time())

        def close_rpc() -> None:
            nonlocal rpc, current_client_id
            if rpc is not None:
                try:
                    rpc.clear()
                except Exception:
                    pass
                try:
                    rpc.close()
                except Exception:
                    pass
            rpc = None
            current_client_id = ""
            self.connected = False

        def open_rpc(client_id: str) -> bool:
            nonlocal rpc, current_client_id, start_timestamp
            close_rpc()
            try:
                new_rpc = Presence(client_id, loop=loop)
                new_rpc.connect()
                rpc = new_rpc
                current_client_id = client_id
                start_timestamp = int(time.time())
                self.connected = True
                self.last_error = ""
                return True
            except Exception as error:
                close_rpc()
                self.last_error = f"Discord接続エラー: {type(error).__name__}: {error}"
                return False

        def ensure_connected(client_id: str) -> bool:
            if not client_id:
                close_rpc()
                self.last_error = "Application ID (Client ID) が未設定です"
                return False
            if rpc is None or current_client_id != client_id or not self.connected:
                return open_rpc(client_id)
            return True

        while True:
            try:
                action, payload = self._cmd_queue.get(timeout=1.0)
            except queue.Empty:
                continue
            try:
                if action == "update":
                    config, matched_rule = payload
                    if not config.enabled:
                        close_rpc()
                        self.last_error = ""
                        self.active_source = "無効"
                        continue

                    profile = config.default_profile
                    target_client_id = (
                        matched_rule.client_id.strip()
                        if matched_rule and matched_rule.client_id.strip()
                        else config.client_id.strip()
                    )
                    if not ensure_connected(target_client_id):
                        continue

                    if matched_rule:
                        self.active_source = (
                            f"ルール: {matched_rule.name or matched_rule.app_keyword}"
                        )
                        raw_details = matched_rule.details.strip() or profile.details
                        raw_state = matched_rule.state.strip() or profile.state
                        raw_start_dt = (
                            matched_rule.start_datetime.strip()
                            or profile.start_datetime.strip()
                        )
                        large_img = _clean_image(matched_rule.large_image) or _clean_image(
                            profile.large_image
                        )
                        large_text = _clean_text_min2(
                            matched_rule.large_text
                        ) or _clean_text_min2(profile.large_text)
                        small_img = _clean_image(matched_rule.small_image) or _clean_image(
                            profile.small_image
                        )
                        small_text = _clean_text_min2(
                            matched_rule.small_text
                        ) or _clean_text_min2(profile.small_text)
                    else:
                        self.active_source = "デフォルト"
                        raw_details = profile.details
                        raw_state = profile.state
                        raw_start_dt = profile.start_datetime.strip()
                        large_img = _clean_image(profile.large_image)
                        large_text = _clean_text_min2(profile.large_text)
                        small_img = _clean_image(profile.small_image)
                        small_text = _clean_text_min2(profile.small_text)

                    date_error = None
                    effective_start = None
                    if profile.show_elapsed:
                        effective_start, date_error = _parse_start_timestamp(
                            raw_start_dt, start_timestamp
                        )
                    rpc_payload = {
                        "details": _clean_text_min2(raw_details),
                        "state": _clean_text_min2(raw_state),
                        "large_image": large_img,
                        "large_text": large_text if large_img else None,
                        "small_image": small_img,
                        "small_text": small_text if small_img else None,
                        "buttons": _clean_buttons(profile.buttons) or None,
                        "start": _safe_start_timestamp(effective_start),
                    }
                    rpc_payload = {
                        key: value
                        for key, value in rpc_payload.items()
                        if value is not None
                    }

                    assert rpc is not None
                    try:
                        rpc.update(**rpc_payload)
                        self.connected = True
                        self.last_error = date_error or ""
                    except Exception:
                        if open_rpc(target_client_id) and rpc is not None:
                            try:
                                rpc.update(**rpc_payload)
                                self.connected = True
                                self.last_error = date_error or ""
                            except Exception as error:
                                close_rpc()
                                self.last_error = (
                                    f"ステータス更新エラー: {type(error).__name__}: {error}"
                                )
                elif action == "disconnect":
                    close_rpc()
                    self.last_error = ""
            except Exception as error:
                close_rpc()
                self.last_error = f"ワーカーエラー: {type(error).__name__}: {error}"

    def update_presence(
        self, config: AppConfig, matched_rule: AppRule | None = None
    ) -> bool:
        self._cmd_queue.put(("update", (config, matched_rule)))
        time.sleep(0.2)
        return self.connected or not config.enabled

    def disconnect(self) -> None:
        self._cmd_queue.put(("disconnect", None))
        time.sleep(0.1)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


def _find_matching_rule(config: AppConfig, front_app: str, running_apps: list[str]) -> AppRule | None:
    if not config.auto_watch_apps:
        return None

    front_l = (front_app or "").lower()
    running_l = [a.lower() for a in running_apps]

    front_matches: list[AppRule] = []
    running_matches: list[AppRule] = []

    for rule in config.app_rules:
        if not rule.enabled:
            continue
        kw = rule.app_keyword.strip().lower()
        if not kw:
            continue

        is_front = bool(front_l and kw in front_l)
        is_running = any(kw in r for r in running_l)

        if rule.match_mode == "frontmost":
            if is_front:
                front_matches.append(rule)
        else:
            if is_front:
                front_matches.append(rule)
            elif is_running:
                running_matches.append(rule)

    if config.prefer_frontmost and front_matches:
        return front_matches[0]
    if running_matches:
        return running_matches[0]
    if front_matches:
        return front_matches[0]
    return None


class RuleEditorWindow(ctk.CTkToplevel):
    def __init__(self, parent, rule: AppRule, on_save):
        super().__init__(parent)
        self.title("アプリ連動ルール編集")
        self.geometry("480x560")
        self.grab_set()

        self.rule = rule
        self.on_save = on_save

        pad_x = 16

        self.enabled_var = ctk.BooleanVar(value=rule.enabled)
        ctk.CTkSwitch(self, text="このルールを有効にする", variable=self.enabled_var).pack(
            anchor="w", padx=pad_x, pady=(14, 8)
        )

        ctk.CTkLabel(self, text="ルール名").pack(anchor="w", padx=pad_x)
        self.name_entry = ctk.CTkEntry(self, placeholder_text="例: 1995年タイムリープ")
        self.name_entry.pack(fill="x", padx=pad_x, pady=(2, 8))
        self.name_entry.insert(0, rule.name)

        ctk.CTkLabel(self, text="対象アプリ名キーワード（部分一致）").pack(anchor="w", padx=pad_x)
        kw_row = ctk.CTkFrame(self, fg_color="transparent")
        kw_row.pack(fill="x", padx=pad_x, pady=(2, 8))
        self.kw_entry = ctk.CTkEntry(kw_row, placeholder_text="例: Code, Spotify, Figma")
        self.kw_entry.pack(side="left", fill="x", expand=True)
        self.kw_entry.insert(0, rule.app_keyword)
        ctk.CTkButton(kw_row, text="最前面取得", width=95, command=self._fill_front_app).pack(
            side="left", padx=(6, 0)
        )

        ctk.CTkLabel(self, text="発動タイミング").pack(anchor="w", padx=pad_x)
        mode_labels = {
            "running": "起動中なら裏側でも発動",
            "frontmost": "最前面の時だけ発動",
        }
        self._reverse_modes = {v: k for k, v in mode_labels.items()}
        self.mode_menu = ctk.CTkOptionMenu(
            self,
            values=[mode_labels["running"], mode_labels["frontmost"]],
        )
        self.mode_menu.set(mode_labels.get(rule.match_mode, mode_labels["running"]))
        self.mode_menu.pack(fill="x", padx=pad_x, pady=(2, 8))

        ctk.CTkLabel(self, text="1行目 Details / 2行目 State（空欄ならデフォルト）").pack(anchor="w", padx=pad_x)
        self.details_entry = ctk.CTkEntry(self, placeholder_text="1行目 Details（空欄可）")
        self.details_entry.pack(fill="x", padx=pad_x, pady=(2, 6))
        self.details_entry.insert(0, rule.details)

        self.state_entry = ctk.CTkEntry(self, placeholder_text="2行目 State（空欄可）")
        self.state_entry.pack(fill="x", padx=pad_x, pady=(0, 8))
        self.state_entry.insert(0, rule.state)

        ctk.CTkLabel(self, text="開始日時（例: 1995-01-01 00:00:00 / 空欄ならデフォルト）").pack(
            anchor="w", padx=pad_x
        )
        dt_row = ctk.CTkFrame(self, fg_color="transparent")
        dt_row.pack(fill="x", padx=pad_x, pady=(2, 8))
        self.dt_entry = ctk.CTkEntry(dt_row, placeholder_text="YYYY-MM-DD HH:MM:SS")
        self.dt_entry.pack(side="left", fill="x", expand=True)
        self.dt_entry.insert(0, rule.start_datetime)
        ctk.CTkButton(dt_row, text="1995年", width=75, command=self._set_1995).pack(side="left", padx=(6, 0))

        ctk.CTkLabel(self, text="専用 Application ID（空欄ならデフォルト）").pack(anchor="w", padx=pad_x)
        self.cid_entry = ctk.CTkEntry(self, placeholder_text="空欄可")
        self.cid_entry.pack(fill="x", padx=pad_x, pady=(2, 12))
        self.cid_entry.insert(0, rule.client_id)

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=pad_x, pady=(4, 14))
        ctk.CTkButton(btn_row, text="保存", command=self._save).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            btn_row, text="キャンセル", fg_color="gray35", hover_color="gray25", command=self.destroy
        ).pack(side="right")

    def _fill_front_app(self):
        app_name = get_frontmost_app_name()
        if app_name:
            self.kw_entry.delete(0, tk.END)
            self.kw_entry.insert(0, app_name)

    def _set_1995(self):
        self.dt_entry.delete(0, tk.END)
        self.dt_entry.insert(0, "1995-01-01 00:00:00")

    def _save(self):
        mode_key = self._reverse_modes.get(self.mode_menu.get(), "running")
        updated = AppRule(
            name=self.name_entry.get().strip() or "名称未設定ルール",
            app_keyword=self.kw_entry.get().strip(),
            match_mode=mode_key,
            enabled=self.enabled_var.get(),
            client_id=self.cid_entry.get().strip(),
            details=self.details_entry.get(),
            state=self.state_entry.get(),
            start_datetime=self.dt_entry.get().strip(),
            large_image=self.rule.large_image,
            large_text=self.rule.large_text,
            small_image=self.rule.small_image,
            small_text=self.rule.small_text,
        )
        self.on_save(updated)
        self.destroy()


class RulesManagerWindow(ctk.CTkToplevel):
    def __init__(self, parent, app_ui: "DesktopRPCApp"):
        super().__init__(parent)
        self.title("アプリ連動ルール管理")
        self.geometry("580x400")
        self.grab_set()
        self.app_ui = app_ui
        self.selected_idx: int | None = None

        ctk.CTkLabel(
            self,
            text="ルール一覧（上から順に判定・クリックで選択）",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(14, 6))

        self.list_frame = ctk.CTkScrollableFrame(self, height=220)
        self.list_frame.pack(fill="both", expand=True, padx=16)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=12)
        ctk.CTkButton(bar, text="＋ 追加", width=95, command=self._add_rule).pack(side="left")
        ctk.CTkButton(bar, text="編集", width=75, command=self._edit_rule).pack(side="left", padx=(8, 0))
        ctk.CTkButton(
            bar, text="削除", width=75, fg_color="#9e2a2b", hover_color="#7a1c1d", command=self._delete_rule
        ).pack(side="left", padx=(8, 0))
        ctk.CTkButton(bar, text="閉じる", width=85, fg_color="gray35", hover_color="gray25", command=self.destroy).pack(
            side="right"
        )

        self._reload_list()

    def _select_row(self, idx: int):
        self.selected_idx = idx
        self._reload_list()

    def _reload_list(self):
        for w in self.list_frame.winfo_children():
            w.destroy()

        for idx, r in enumerate(self.app_ui.config.app_rules):
            is_sel = idx == self.selected_idx
            bg = "#1f538d" if is_sel else "gray22"
            card = ctk.CTkFrame(self.list_frame, fg_color=bg, corner_radius=8)
            card.pack(fill="x", pady=3)

            state_str = "ON" if r.enabled else "OFF"
            mode_str = "裏OK" if r.match_mode != "frontmost" else "表のみ"
            dt_str = f" | {r.start_datetime}" if r.start_datetime.strip() else ""
            label_text = f"[{state_str}] {r.name}  ({r.app_keyword or '未指定'} / {mode_str}{dt_str})"

            ctk.CTkButton(
                card,
                text=label_text,
                anchor="w",
                fg_color="transparent",
                hover_color="gray28",
                command=lambda i=idx: self._select_row(i),
            ).pack(fill="x", padx=6, pady=3)

    def _add_rule(self):
        front = get_frontmost_app_name()
        default_kw = front if front and "Python" not in front else ""
        new_rule = AppRule(name="新しいアプリ設定", app_keyword=default_kw, match_mode="running")

        def on_saved(r: AppRule):
            self.app_ui.config.app_rules.append(r)
            self.selected_idx = len(self.app_ui.config.app_rules) - 1
            save_config(self.app_ui.config)
            self._reload_list()
            self.app_ui._apply_and_save(show_msg=True)

        RuleEditorWindow(self, new_rule, on_saved)

    def _edit_rule(self):
        if self.selected_idx is None or self.selected_idx >= len(self.app_ui.config.app_rules):
            return
        idx = self.selected_idx
        target_rule = self.app_ui.config.app_rules[idx]

        def on_saved(r: AppRule):
            self.app_ui.config.app_rules[idx] = r
            save_config(self.app_ui.config)
            self._reload_list()
            self.app_ui._apply_and_save(show_msg=True)

        RuleEditorWindow(self, target_rule, on_saved)

    def _delete_rule(self):
        if self.selected_idx is None or self.selected_idx >= len(self.app_ui.config.app_rules):
            return
        del self.app_ui.config.app_rules[self.selected_idx]
        self.selected_idx = None
        save_config(self.app_ui.config)
        self._reload_list()
        self.app_ui._apply_and_save(show_msg=True)


class DesktopRPCApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Discord RPC Studio")
        self.geometry("620x740")
        self.minsize(560, 680)

        self.rpc_manager = DiscordRPCManager()
        self.config: AppConfig = load_config()
        self._stop_event = threading.Event()
        self._current_front_app: str = ""

        self._build_ui()
        self._load_into_form()

        self._apply_and_save(show_msg=False)
        self._bg_thread = threading.Thread(target=self._background_loop, daemon=True)
        self._bg_thread.start()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        header = ctk.CTkFrame(self, corner_radius=10)
        header.pack(fill="x", padx=14, pady=(12, 6))

        self.status_badge = ctk.CTkLabel(
            header,
            text="● 未接続",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#f23f43",
        )
        self.status_badge.pack(side="left", padx=12, pady=8)

        self.enabled_var = ctk.BooleanVar(value=True)
        ctk.CTkSwitch(header, text="RPC有効", variable=self.enabled_var).pack(side="right", padx=12)

        self.auto_watch_var = ctk.BooleanVar(value=True)
        ctk.CTkSwitch(header, text="自動連動", variable=self.auto_watch_var).pack(side="right", padx=(0, 6))

        watch_bar = ctk.CTkFrame(self, corner_radius=10)
        watch_bar.pack(fill="x", padx=14, pady=(0, 6))

        self.front_app_label = ctk.CTkLabel(
            watch_bar,
            text="最前面: -  |  適用中: デフォルト",
            font=ctk.CTkFont(size=12),
        )
        self.front_app_label.pack(side="left", padx=12, pady=7)

        self.prefer_front_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(watch_bar, text="最前面優先", variable=self.prefer_front_var, width=85).pack(
            side="right", padx=(0, 8)
        )
        ctk.CTkButton(watch_bar, text="連動ルール設定", width=115, height=28, command=self._open_rules_window).pack(
            side="right", padx=(0, 8)
        )

        main_box = ctk.CTkFrame(self, fg_color="transparent")
        main_box.pack(fill="both", expand=True, padx=14, pady=(0, 6))

        grp_conn = ctk.CTkFrame(main_box, corner_radius=10)
        grp_conn.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(grp_conn, text="基本設定", font=ctk.CTkFont(size=12, weight="bold")).pack(
            anchor="w", padx=10, pady=(6, 2)
        )
        self.client_id_entry = ctk.CTkEntry(grp_conn, height=30, placeholder_text="Application ID (Client ID)")
        self.client_id_entry.pack(fill="x", padx=10, pady=(0, 8))

        grp_txt = ctk.CTkFrame(main_box, corner_radius=10)
        grp_txt.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(grp_txt, text="表示テキスト・経過時間", font=ctk.CTkFont(size=12, weight="bold")).pack(
            anchor="w", padx=10, pady=(6, 2)
        )
        self.details_entry = ctk.CTkEntry(grp_txt, height=30, placeholder_text="1行目 Details（2文字以上推奨・空欄可）")
        self.details_entry.pack(fill="x", padx=10, pady=(0, 5))

        self.state_entry = ctk.CTkEntry(grp_txt, height=30, placeholder_text="2行目 State（2文字以上推奨・空欄可）")
        self.state_entry.pack(fill="x", padx=10, pady=(0, 6))

        dt_row = ctk.CTkFrame(grp_txt, fg_color="transparent")
        dt_row.pack(fill="x", padx=10, pady=(0, 8))
        self.elapsed_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(dt_row, text="経過時間", variable=self.elapsed_var, width=85).pack(side="left")
        self.start_dt_entry = ctk.CTkEntry(dt_row, height=30, placeholder_text="開始日時（空欄=現在 / 例: 1995-01-01 00:00:00）")
        self.start_dt_entry.pack(side="left", fill="x", expand=True, padx=(4, 6))
        ctk.CTkButton(dt_row, text="1995年", width=65, height=30, command=self._set_1995).pack(side="left", padx=(0, 4))
        ctk.CTkButton(
            dt_row,
            text="クリア",
            width=60,
            height=30,
            fg_color="gray35",
            hover_color="gray25",
            command=lambda: self.start_dt_entry.delete(0, tk.END),
        ).pack(side="left")

        grp_img = ctk.CTkFrame(main_box, corner_radius=10)
        grp_img.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(
            grp_img,
            text="画像（https://... 直リンクURL / アセットキー / ローカル控え保存）",
            font=ctk.CTkFont(size=12, weight="bold"),
        ).pack(anchor="w", padx=10, pady=(6, 2))

        r1 = ctk.CTkFrame(grp_img, fg_color="transparent")
        r1.pack(fill="x", padx=10, pady=(0, 5))
        self.large_img_entry = ctk.CTkEntry(r1, height=30, placeholder_text="メイン画像 URL / キー")
        self.large_img_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(r1, text="控え保存", width=70, height=30, command=lambda: self._pick_image("large")).pack(
            side="left", padx=(4, 4)
        )
        self.large_txt_entry = ctk.CTkEntry(r1, width=135, height=30, placeholder_text="ホバー文言")
        self.large_txt_entry.pack(side="left")

        r2 = ctk.CTkFrame(grp_img, fg_color="transparent")
        r2.pack(fill="x", padx=10, pady=(0, 8))
        self.small_img_entry = ctk.CTkEntry(r2, height=30, placeholder_text="サブ小アイコン URL / キー")
        self.small_img_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(r2, text="控え保存", width=70, height=30, command=lambda: self._pick_image("small")).pack(
            side="left", padx=(4, 4)
        )
        self.small_txt_entry = ctk.CTkEntry(r2, width=135, height=30, placeholder_text="ホバー文言")
        self.small_txt_entry.pack(side="left")

        grp_btn = ctk.CTkFrame(main_box, corner_radius=10)
        grp_btn.pack(fill="x")
        ctk.CTkLabel(grp_btn, text="リンクボタン（最大2つ）", font=ctk.CTkFont(size=12, weight="bold")).pack(
            anchor="w", padx=10, pady=(6, 2)
        )

        b1_row = ctk.CTkFrame(grp_btn, fg_color="transparent")
        b1_row.pack(fill="x", padx=10, pady=(0, 5))
        self.btn1_label = ctk.CTkEntry(b1_row, width=150, height=30, placeholder_text="ボタン1 ラベル")
        self.btn1_label.pack(side="left", padx=(0, 6))
        self.btn1_url = ctk.CTkEntry(b1_row, height=30, placeholder_text="ボタン1 URL (https://...)")
        self.btn1_url.pack(side="left", fill="x", expand=True)

        b2_row = ctk.CTkFrame(grp_btn, fg_color="transparent")
        b2_row.pack(fill="x", padx=10, pady=(0, 8))
        self.btn2_label = ctk.CTkEntry(b2_row, width=150, height=30, placeholder_text="ボタン2 ラベル")
        self.btn2_label.pack(side="left", padx=(0, 6))
        self.btn2_url = ctk.CTkEntry(b2_row, height=30, placeholder_text="ボタン2 URL (https://...)")
        self.btn2_url.pack(side="left", fill="x", expand=True)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=14, pady=(0, 12))

        self.save_btn = ctk.CTkButton(
            footer,
            text="保存してDiscordに即時反映",
            height=38,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=lambda: self._apply_and_save(True),
        )
        self.save_btn.pack(fill="x")

        self.msg_label = ctk.CTkLabel(footer, text="", text_color="#f59e0b", wraplength=590)
        self.msg_label.pack(anchor="w", pady=(4, 0))

    def _open_rules_window(self):
        self.config = self._collect_config()
        save_config(self.config)
        RulesManagerWindow(self, self)

    def _set_1995(self):
        self.start_dt_entry.delete(0, tk.END)
        self.start_dt_entry.insert(0, "1995-01-01 00:00:00")

    def _pick_image(self, target: str):
        file_path = filedialog.askopenfilename(
            title="画像ファイルを選択",
            filetypes=[
                ("画像ファイル", "*.png *.jpg *.jpeg *.webp *.gif"),
                ("すべてのファイル", "*.*"),
            ],
        )
        if not file_path:
            return

        entry = self.large_img_entry if target == "large" else self.small_img_entry
        try:
            saved_path = save_local_copy(file_path)
            entry.delete(0, tk.END)
            entry.insert(0, str(saved_path))
            self._refresh_status_ui(
                f"控え保存しました: {saved_path}（Discord表示には https://... 直リンクURLを入力してください）"
            )
        except Exception as e:
            self._refresh_status_ui(f"画像選択エラー: {e}")

    def _load_into_form(self):
        p = self.config.default_profile
        self.enabled_var.set(self.config.enabled)
        self.auto_watch_var.set(self.config.auto_watch_apps)
        self.prefer_front_var.set(self.config.prefer_frontmost)

        self.client_id_entry.delete(0, tk.END)
        self.client_id_entry.insert(0, self.config.client_id or "")

        self.details_entry.delete(0, tk.END)
        self.details_entry.insert(0, p.details or "")

        self.state_entry.delete(0, tk.END)
        self.state_entry.insert(0, p.state or "")

        self.elapsed_var.set(p.show_elapsed)

        self.start_dt_entry.delete(0, tk.END)
        self.start_dt_entry.insert(0, p.start_datetime or "")

        self.large_img_entry.delete(0, tk.END)
        self.large_img_entry.insert(0, p.large_image or "")

        self.large_txt_entry.delete(0, tk.END)
        self.large_txt_entry.insert(0, p.large_text or "")

        self.small_img_entry.delete(0, tk.END)
        self.small_img_entry.insert(0, p.small_image or "")

        self.small_txt_entry.delete(0, tk.END)
        self.small_txt_entry.insert(0, p.small_text or "")

        b1 = p.buttons[0] if len(p.buttons) > 0 else ButtonItem()
        b2 = p.buttons[1] if len(p.buttons) > 1 else ButtonItem()

        self.btn1_label.delete(0, tk.END)
        self.btn1_label.insert(0, b1.label or "")
        self.btn1_url.delete(0, tk.END)
        self.btn1_url.insert(0, b1.url or "")

        self.btn2_label.delete(0, tk.END)
        self.btn2_label.insert(0, b2.label or "")
        self.btn2_url.delete(0, tk.END)
        self.btn2_url.insert(0, b2.url or "")

    def _collect_config(self) -> AppConfig:
        profile = StatusProfile(
            details=self.details_entry.get(),
            state=self.state_entry.get(),
            show_elapsed=self.elapsed_var.get(),
            start_datetime=self.start_dt_entry.get().strip(),
            large_image=self.large_img_entry.get().strip(),
            large_text=self.large_txt_entry.get(),
            small_image=self.small_img_entry.get().strip(),
            small_text=self.small_txt_entry.get(),
            buttons=[
                ButtonItem(label=self.btn1_label.get(), url=self.btn1_url.get()),
                ButtonItem(label=self.btn2_label.get(), url=self.btn2_url.get()),
            ],
        )
        return AppConfig(
            client_id=self.client_id_entry.get().strip(),
            enabled=self.enabled_var.get(),
            auto_watch_apps=self.auto_watch_var.get(),
            prefer_frontmost=self.prefer_front_var.get(),
            imgbb_api_key="",
            default_profile=profile,
            app_rules=self.config.app_rules,
        )

    def _refresh_status_ui(self, msg: str = "", ok: bool = False):
        if self.rpc_manager.connected:
            self.status_badge.configure(text="● Discord 接続中", text_color="#23a559")
        else:
            self.status_badge.configure(text="● 未接続", text_color="#f23f43")

        front_txt = self._current_front_app or "-"
        self.front_app_label.configure(text=f"最前面: {front_txt}  |  適用中: {self.rpc_manager.active_source}")

        err = self.rpc_manager.last_error
        if err:
            self.msg_label.configure(text=err, text_color="#f23f43")
        elif msg:
            self.msg_label.configure(text=msg, text_color="#23a559" if ok else "#f59e0b")
        else:
            self.msg_label.configure(text="")

    def _tick_once(self, show_msg: bool = False):
        front = get_frontmost_app_name()
        running = get_running_app_names() if self.config.auto_watch_apps else []
        self._current_front_app = front
        matched = _find_matching_rule(self.config, front, running)
        self.rpc_manager.update_presence(self.config, matched)
        time.sleep(0.1)
        self._refresh_status_ui("保存して反映しました。" if show_msg else "", ok=True)

    def _apply_and_save(self, show_msg: bool):
        self.config = self._collect_config()
        save_config(self.config)
        self._tick_once(show_msg=show_msg)

    def _background_loop(self):
        while not self._stop_event.is_set():
            time.sleep(5)
            if self._stop_event.is_set():
                break
            front = get_frontmost_app_name()
            running = get_running_app_names() if self.config.auto_watch_apps else []
            matched = _find_matching_rule(self.config, front, running)
            self._current_front_app = front
            self.rpc_manager.update_presence(self.config, matched)
            self.after(0, lambda: self._refresh_status_ui())

    def _on_close(self):
        self._stop_event.set()
        self.rpc_manager.disconnect()
        self.destroy()


def run_desktop_app():
    app = DesktopRPCApp()
    app.mainloop()


if __name__ == "__main__":
    run_desktop_app()
