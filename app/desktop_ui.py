import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog

import customtkinter as ctk

from app.config_manager import AppConfig, AppRule, ButtonItem, StatusProfile, load_config, save_config
from app.discord_client import DiscordRPCManager
from app.image_helper import save_local_copy
from app.updater import APP_VERSION, check_for_updates
from app.watchers.mac_app import get_frontmost_app_name, get_running_app_names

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


class SplashScreen(ctk.CTk):
    """起動時に表示するスプラッシュ画面。"""

    def __init__(self, on_finished):
        super().__init__()
        self.on_finished = on_finished
        self._finished = False

        self.overrideredirect(True)
        self.geometry("380x220")
        self._center_window()

        frame = ctk.CTkFrame(self, corner_radius=16, border_width=1, border_color="#2c3e50")
        frame.pack(fill="both", expand=True, padx=8, pady=8)

        ctk.CTkLabel(
            frame,
            text="DisRPC",
            font=ctk.CTkFont(size=28, weight="bold"),
            text_color="#60a5fa",
        ).pack(pady=(34, 2))

        ctk.CTkLabel(
            frame,
            text=f"by 17Loom  •  v{APP_VERSION}",
            font=ctk.CTkFont(size=12),
            text_color="#94a3b8",
        ).pack(pady=(0, 18))

        self.status_lbl = ctk.CTkLabel(
            frame,
            text="初期化中...",
            font=ctk.CTkFont(size=12),
            text_color="#cbd5e1",
        )
        self.status_lbl.pack(pady=(0, 8))

        self.progress = ctk.CTkProgressBar(frame, width=240, mode="indeterminate")
        self.progress.pack()
        self.progress.start()

        self.after(150, lambda: self.status_lbl.configure(text="設定と連動ルールを読み込み中..."))
        self.after(950, self._finish)

    def _center_window(self):
        self.update_idletasks()
        w, h = 380, 220
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _finish(self):
        if self._finished:
            return
        self._finished = True
        try:
            self.progress.stop()
        except Exception:
            pass
        self.destroy()
        self.on_finished()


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
        self.title(f"DisRPC  •  v{APP_VERSION}")
        self.geometry("620x760")
        self.minsize(560, 700)

        self.rpc_manager = DiscordRPCManager()
        self.config: AppConfig = load_config()
        self._stop_event = threading.Event()
        self._current_front_app: str = ""
        self._update_url: str = ""

        self._build_ui()
        self._load_into_form()

        self._apply_and_save(show_msg=False)
        self._bg_thread = threading.Thread(target=self._background_loop, daemon=True)
        self._bg_thread.start()

        check_for_updates(self, self._on_update_available)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _on_update_available(self, latest_version: str, release_url: str, notes: str):
        self._update_url = release_url
        detail = f" ({notes})" if notes else ""
        self.update_label.configure(text=f"新しいバージョン v{latest_version} が公開されています{detail}")
        self.update_banner.pack(fill="x", padx=14, pady=(0, 6), before=self.watch_bar)

    def _open_update_url(self):
        if self._update_url:
            webbrowser.open(self._update_url)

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

        self.update_banner = ctk.CTkFrame(self, corner_radius=10, fg_color="#1e3a5f")
        self.update_label = ctk.CTkLabel(
            self.update_banner,
            text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#bae6fd",
        )
        self.update_label.pack(side="left", padx=12, pady=7)
        ctk.CTkButton(
            self.update_banner,
            text="ダウンロード先を開く",
            width=130,
            height=26,
            command=self._open_update_url,
        ).pack(side="right", padx=10, pady=6)

        self.watch_bar = ctk.CTkFrame(self, corner_radius=10)
        self.watch_bar.pack(fill="x", padx=14, pady=(0, 6))

        self.front_app_label = ctk.CTkLabel(
            self.watch_bar,
            text="最前面: -  |  適用中: デフォルト",
            font=ctk.CTkFont(size=12),
        )
        self.front_app_label.pack(side="left", padx=12, pady=7)

        self.prefer_front_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(self.watch_bar, text="最前面優先", variable=self.prefer_front_var, width=85).pack(
            side="right", padx=(0, 8)
        )
        ctk.CTkButton(
            self.watch_bar, text="連動ルール設定", width=115, height=28, command=self._open_rules_window
        ).pack(side="right", padx=(0, 8))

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
    splash = SplashScreen(on_finished=lambda: DesktopRPCApp().mainloop())
    splash.mainloop()
