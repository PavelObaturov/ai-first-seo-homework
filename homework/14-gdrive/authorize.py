"""Explicit Desktop OAuth with a local callback and drive.file scope.

Without --connect, only presence of local files is checked. No browser is opened.
"""
import argparse
import json
from pathlib import Path
import sys

from gdrive_client import DriveError as GA4Error, SCOPES, save_private_json

BASE = Path(__file__).resolve().parents[2]
CONFIG_DIR = BASE / "configs" / "gdrive"
CLIENT_SECRET = CONFIG_DIR / "credentials.json"
TOKEN = CONFIG_DIR / "token.json"


def desktop_config(path):
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise GA4Error("Не удалось прочитать client_secret.json из Google Cloud.") from None
    installed = payload.get("installed") if isinstance(payload, dict) else None
    if not isinstance(installed, dict) or not installed.get("client_id") or not installed.get("client_secret"):
        raise GA4Error("Нужен скачанный OAuth-клиент типа Desktop app, с разделом installed.")
    if installed.get("auth_uri") not in ("https://accounts.google.com/o/oauth2/auth", "https://accounts.google.com/o/oauth2/v2/auth"):
        raise GA4Error("Неожиданный сервер авторизации в client_secret.json.")
    if installed.get("token_uri") != "https://oauth2.googleapis.com/token":
        raise GA4Error("Неожиданный сервер токенов в client_secret.json.")
    return payload


def main():
    parser = argparse.ArgumentParser(description="Подключение Google Drive")
    parser.add_argument("--connect", action="store_true", help="Открыть вход Google и сохранить доступ локально")
    parser.add_argument("--replace-token", action="store_true", help="Заменить существующий token.json после нового входа")
    parser.add_argument("--timeout", type=int, default=600, help="Ожидание ответа Google в секундах (30–1800, по умолчанию 600)")
    parser.add_argument("--no-browser", action="store_true", help="Показать ссылку входа вместо автоматического открытия браузера")
    args = parser.parse_args()
    if not 30 <= args.timeout <= 1800:
        parser.error("--timeout должен быть от 30 до 1800 секунд.")
    if not args.connect:
        print(json.dumps({"client_file_present": CLIENT_SECRET.exists(), "reusable_gsc_client_present": (BASE / 'configs' / 'gsc' / 'client_secret.json').exists(), "token_file_present": TOKEN.exists(),
            "service_account_present": (CONFIG_DIR / "service_account.json").exists(),
            "network_requests": 0, "browser_opened": False}, ensure_ascii=False))
        return 0
    if TOKEN.exists() and not args.replace_token:
        print("[ERROR] token.json уже существует. Для намеренной повторной авторизации нужен --replace-token.")
        return 1
    client_path = CLIENT_SECRET if CLIENT_SECRET.exists() else BASE / "configs" / "gsc" / "client_secret.json"
    if not client_path.exists():
        print(f"[ERROR] Сначала сохраните OAuth-клиент Desktop app в {CLIENT_SECRET}.")
        return 1
    try:
        payload = desktop_config(client_path)
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow = InstalledAppFlow.from_client_config(payload, SCOPES, autogenerate_code_verifier=True)
        creds = flow.run_local_server(host="127.0.0.1", bind_addr="127.0.0.1", port=0,
            prompt="consent", access_type="offline", timeout_seconds=args.timeout,
            open_browser=not args.no_browser,
            authorization_prompt_message="{url}" if args.no_browser else "В браузере откроется Google. Войдите и подтвердите доступ drive.file.",
            success_message="Доступ получен. Эту вкладку можно закрыть и вернуться в Codex.")
        if not creds or not creds.valid or not creds.has_scopes(SCOPES) or not creds.refresh_token:
            raise GA4Error("Google не вернул полный доступ с refresh_token; файл не сохранён.")
        save_private_json(TOKEN, creds.to_json())
    except Exception as error:
        message = str(error) if isinstance(error, GA4Error) else f"Авторизация не завершена ({type(error).__name__})."
        print(f"[ERROR] {message}")
        return 1
    print(f"[OK] Доступ сохранён локально: {TOKEN}. Значения токенов не выводятся.")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
