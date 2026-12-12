import subprocess


def get_frontmost_app_name() -> str:
    """macOSで現在最前面（アクティブ）のアプリケーション名を返す"""
    script = 'tell application "System Events" to get name of first application process whose frontmost is true'
    try:
        res = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def get_running_app_names() -> list[str]:
    """macOSで現在起動中（裏側含む）のアプリケーション名一覧を返す"""
    script = 'tell application "System Events" to get name of every application process whose background only is false'
    try:
        res = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=4,
        )
        if res.returncode == 0 and res.stdout.strip():
            return [name.strip() for name in res.stdout.split(",") if name.strip()]
    except Exception:
        pass
    return []
