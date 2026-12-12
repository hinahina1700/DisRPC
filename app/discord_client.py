import asyncio
import queue
import threading
import time
from datetime import datetime
from pypresence import Presence
from app.config_manager import AppConfig, AppRule


def _clean_text_min2(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip()
    if len(s) < 2:
        return None
    return s[:128]


def _clean_str(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip()
    return s if s else None


def _parse_start_timestamp(start_dt_str: str | None, fallback_ts: int) -> tuple[int, str | None]:
    if not start_dt_str or not start_dt_str.strip():
        return fallback_ts, None

    raw = start_dt_str.strip()
    formats = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
    ]
    for fmt in formats:
        try:
            dt = datetime.strptime(raw, fmt)
            ts = int(dt.timestamp())
            if ts < 1:
                return fallback_ts, "開始日時は1970-01-01 00:00:01以降を指定してください。"
            return ts, None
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

        self.connected: bool = False
        self.last_error: str = ""
        self.active_source: str = "デフォルト"

    def _worker_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        rpc: Presence | None = None
        current_client_id: str = ""
        start_timestamp: int = int(time.time())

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
            except Exception as e:
                close_rpc()
                self.last_error = f"Discord接続エラー: {type(e).__name__}: {e}"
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
            except Exception:
                continue

            try:
                if action == "update":
                    config: AppConfig
                    matched_rule: AppRule | None
                    config, matched_rule = payload

                    if not config.enabled:
                        close_rpc()
                        self.last_error = ""
                        self.active_source = "無効"
                        continue

                    p = config.default_profile
                    target_client_id = (
                        matched_rule.client_id.strip()
                        if matched_rule and matched_rule.client_id.strip()
                        else config.client_id.strip()
                    )

                    if not ensure_connected(target_client_id):
                        continue

                    valid_buttons = [
                        {"label": b.label.strip()[:32], "url": b.url.strip()}
                        for b in p.buttons
                        if len(b.label.strip()) >= 1 and b.url.strip().startswith(("http://", "https://"))
                    ][:2]

                    if matched_rule:
                        self.active_source = f"ルール: {matched_rule.name or matched_rule.app_keyword}"
                        raw_details = matched_rule.details if matched_rule.details.strip() else p.details
                        raw_state = matched_rule.state if matched_rule.state.strip() else p.state
                        raw_start_dt = (
                            matched_rule.start_datetime.strip()
                            if matched_rule.start_datetime.strip()
                            else p.start_datetime.strip()
                        )
                        large_img = _clean_str(matched_rule.large_image) or _clean_str(p.large_image)
                        large_txt = _clean_text_min2(matched_rule.large_text) or _clean_text_min2(p.large_text)
                        small_img = _clean_str(matched_rule.small_image) or _clean_str(p.small_image)
                        small_txt = _clean_text_min2(matched_rule.small_text) or _clean_text_min2(p.small_text)
                    else:
                        self.active_source = "デフォルト"
                        raw_details = p.details
                        raw_state = p.state
                        raw_start_dt = p.start_datetime.strip()
                        large_img = _clean_str(p.large_image)
                        large_txt = _clean_text_min2(p.large_text)
                        small_img = _clean_str(p.small_image)
                        small_txt = _clean_text_min2(p.small_text)

                    dt_err = None
                    effective_start = None
                    if p.show_elapsed:
                        effective_start, dt_err = _parse_start_timestamp(raw_start_dt, start_timestamp)

                    rpc_payload = {
                        "details": _clean_text_min2(raw_details),
                        "state": _clean_text_min2(raw_state),
                        "large_image": large_img,
                        "large_text": large_txt if large_img else None,
                        "small_image": small_img,
                        "small_text": small_txt if small_img else None,
                        "buttons": valid_buttons if valid_buttons else None,
                        "start": effective_start,
                    }
                    rpc_payload = {k: v for k, v in rpc_payload.items() if v is not None}

                    assert rpc is not None
                    try:
                        rpc.update(**rpc_payload)
                        self.connected = True
                        self.last_error = dt_err or ""
                    except Exception:
                        # パイプ切れや一時エラー時は一度リセットして再接続を試みる
                        if open_rpc(target_client_id) and rpc is not None:
                            try:
                                rpc.update(**rpc_payload)
                                self.connected = True
                                self.last_error = dt_err or ""
                            except Exception as e2:
                                close_rpc()
                                self.last_error = f"ステータス更新エラー: {type(e2).__name__}: {e2}"

                elif action == "disconnect":
                    close_rpc()
                    self.last_error = ""

            except Exception as e:
                close_rpc()
                self.last_error = f"ワーカーエラー: {type(e).__name__}: {e}"

    def update_presence(self, config: AppConfig, matched_rule: AppRule | None = None) -> bool:
        self._cmd_queue.put(("update", (config, matched_rule)))
        time.sleep(0.2)
        return self.connected or not config.enabled

    def disconnect(self) -> None:
        self._cmd_queue.put(("disconnect", None))
        time.sleep(0.1)
