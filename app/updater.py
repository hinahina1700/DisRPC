import threading
import requests

APP_VERSION = "0.1.0"
VERSION_JSON_URL = "https://raw.githubusercontent.com/hinahina1700/DisRPC/main/version.json"


def parse_version(version_str: str) -> tuple[int, ...]:
    cleaned = version_str.strip().lstrip("vV")
    parts: list[int] = []
    for segment in cleaned.split("."):
        digits = "".join(ch for ch in segment if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def check_for_updates(root, on_update_available) -> None:
    """起動後にバックグラウンドで最新バージョンを確認し、新しければメインスレッドで通知する。"""

    def _worker() -> None:
        try:
            response = requests.get(VERSION_JSON_URL, timeout=2.5)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                return

            latest_version = str(payload.get("version", "")).strip()
            release_url = str(
                payload.get("url") or "https://github.com/hinahina1700/DisRPC/releases/latest"
            ).strip()
            notes = str(payload.get("notes", "")).strip()

            if not latest_version:
                return

            if parse_version(latest_version) > parse_version(APP_VERSION):
                root.after(0, lambda: on_update_available(latest_version, release_url, notes))
        except Exception:
            # 通信エラー・タイムアウト・JSON不正時は静かにスキップし、通常動作を優先
            return

    threading.Thread(target=_worker, daemon=True).start()
