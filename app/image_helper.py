import base64
import json
import shutil
import urllib.parse
import urllib.request
from pathlib import Path

LOCAL_IMAGES_DIR = Path("local_images")


def save_local_copy(src_path: str) -> Path:
    LOCAL_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    p = Path(src_path)
    dest = LOCAL_IMAGES_DIR / p.name
    if p.resolve() != dest.resolve():
        shutil.copy2(p, dest)
    return dest


def upload_to_imgbb(file_path: str, api_key: str) -> str:
    if not api_key.strip():
        raise ValueError("imgbb APIキーが未設定です。URLを直接入力するかAPIキーを設定してください。")

    raw_bytes = Path(file_path).read_bytes()
    b64_data = base64.b64encode(raw_bytes).decode("ascii")

    payload = urllib.parse.urlencode({
        "key": api_key.strip(),
        "image": b64_data,
        "name": Path(file_path).stem,
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.imgbb.com/1/upload",
        data=payload,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    if not body.get("success"):
        raise RuntimeError(f"imgbbアップロード失敗: {body}")

    data = body.get("data", {})
    url = data.get("url") or data.get("display_url")
    if not url:
        raise RuntimeError("アップロード後の画像URLを取得できませんでした。")
    return str(url)
