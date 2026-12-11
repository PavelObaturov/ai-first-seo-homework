"""Клиент Google Drive API v3 (OAuth, Desktop app).

Авторизация:
- configs/gdrive/credentials.json — OAuth-клиент (Desktop application) из
  Google Cloud Console (APIs & Services → Credentials);
- configs/gdrive/token.json — создаётся сам при первом запуске (откроется
  браузер), дальше обновляется по refresh_token без участия человека.
- Scope drive.file: приложение видит ТОЛЬКО файлы и папки, созданные им самим.
  Это non-sensitive scope — не требует верификации приложения Google.
  Чтобы refresh_token не протухал за 7 дней, приложение в OAuth consent screen
  должно быть в статусе «In production».

Идемпотентность заливки: md5 локального файла сравнивается с md5Checksum
в Drive — совпало: пропуск; отличается: обновление ТОЙ ЖЕ записи (id и
ссылка сохраняются); нет в папке: создание.
"""

import hashlib
import io
import json
import os
import re
import tempfile
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

SCOPES = ["https://www.googleapis.com/auth/drive.file"]

_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = _ROOT / "configs" / "gdrive"
CREDENTIALS_PATH = CONFIG_DIR / "credentials.json"
TOKEN_PATH = CONFIG_DIR / "token.json"

FOLDER_MIME = "application/vnd.google-apps.folder"

# локальное расширение → MIME для заливки
MIME_BY_EXT = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".json": "application/json",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".html": "text/html",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

# конвертация в Google-форматы при --convert (файл станет Google Sheets/Docs/Slides)
CONVERT_TO = {
    ".xlsx": "application/vnd.google-apps.spreadsheet",
    ".csv": "application/vnd.google-apps.spreadsheet",
    ".docx": "application/vnd.google-apps.document",
    ".md": "application/vnd.google-apps.document",
    ".txt": "application/vnd.google-apps.document",
    ".pptx": "application/vnd.google-apps.presentation",
}

# экспорт Google-форматов при скачивании: mime → (mime экспорта, расширение)
EXPORT_AS = {
    "application/vnd.google-apps.spreadsheet":
        (MIME_BY_EXT[".xlsx"], ".xlsx"),
    "application/vnd.google-apps.document":
        (MIME_BY_EXT[".docx"], ".docx"),
    "application/vnd.google-apps.presentation":
        (MIME_BY_EXT[".pptx"], ".pptx"),
}


class DriveError(RuntimeError):
    pass


def save_private_json(path, content):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    json.loads(content)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name); stream.write(content)
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists(): temporary.unlink()


def build_service():
    # Routine commands never trigger OAuth or silently borrow a GSC/GA4 token.
    if not TOKEN_PATH.exists():
        raise DriveError('Drive не подключён. Отдельный вход: authorize.py --connect; обычная команда браузер не открывает.')
    saved_scopes=json.loads(TOKEN_PATH.read_text(encoding='utf-8')).get('scopes',[])
    if SCOPES[0] not in saved_scopes:
        raise DriveError('Этот токен не выдаёт drive.file; другие Google-токены не переиспользуются')
    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request()); save_private_json(TOKEN_PATH, creds.to_json())
    if not creds.valid:
        raise DriveError('Доступ Drive недействителен. Нужна отдельная повторная авторизация.')
    from google_auth_httplib2 import AuthorizedHttp
    import httplib2
    return build('drive', 'v3', http=AuthorizedHttp(creds, http=httplib2.Http(timeout=30)), cache_discovery=False)


def _allow_write(allow_writes):
    if not allow_writes:
        raise DriveError('Remote mutation requires explicit --apply and user authorization')


def _quote(value):
    return str(value).replace('\\', '\\\\').replace("'", "\\'")


def _id(value):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', str(value)):
        raise DriveError('Invalid Drive ID')
    return str(value)


def md5_of(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def list_files(service, folder_id=None, limit=1000):
    if not 1 <= limit <= 5000: raise DriveError('List limit must be 1..5000')
    query = 'trashed = false'
    if folder_id: query += " and '"+_id(folder_id)+"' in parents"
    rows, page_token, seen = [], None, set()
    while True:
        result = service.files().list(q=query, pageSize=min(1000, limit-len(rows)),
            pageToken=page_token, fields='nextPageToken, files(id, name, mimeType, size, modifiedTime, webViewLink, md5Checksum)',
            supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        if not isinstance(result, dict) or not isinstance(result.get('files', []), list):
            raise DriveError('Unexpected Drive list schema')
        if len(result.get('files',[]))>limit-len(rows):
            raise DriveError('Oversized Drive list response')
        rows.extend(result.get('files', [])); page_token=result.get('nextPageToken')
        if not page_token: return rows
        if page_token in seen or len(rows)>=limit:
            raise DriveError('Drive list incomplete/repeated; choose a narrower folder')
        seen.add(page_token)


def find_or_create_folder(service, name: str, parent_id: str | None = None, allow_writes=False) -> dict:
    """Папка по имени (внутри parent_id): найдена → возвращаем, нет → создаём."""
    _allow_write(allow_writes)
    q = f"name = '{_quote(name)}' and mimeType = '{FOLDER_MIME}' and trashed = false"
    q += " and '"+_id(parent_id or 'root')+"' in parents"
    found = service.files().list(q=q, fields="files(id, name, webViewLink)",
                                 supportsAllDrives=True).execute().get("files", [])
    if len(found)>1: raise DriveError('Several folders have this name; specify parent/id')
    if found:
        return {**found[0], "created": False}
    body = {"name": name, "mimeType": FOLDER_MIME}
    if parent_id:
        body["parents"] = [parent_id]
    made = service.files().create(body=body, fields="id, name, webViewLink",
                                  supportsAllDrives=True).execute()
    return {**made, "created": True}


def upload_file(service, path: Path, folder_id: str, convert: bool = False, allow_writes=False) -> dict:
    """Идемпотентная заливка: новый / обновлён / без изменений (по md5).

    convert=True — конвертация в Google-формат (xlsx/csv → Sheets,
    docx/md/txt → Docs): файл открывается в браузере, но md5-сверка
    для него недоступна (Google-форматы не имеют md5) — всегда обновление.
    """
    _allow_write(allow_writes)
    path = Path(path); _id(folder_id)
    if not path.is_file(): raise DriveError("Local upload file not found")
    mime = MIME_BY_EXT.get(path.suffix.lower(), "application/octet-stream")
    target_mime = CONVERT_TO.get(path.suffix.lower()) if convert else None

    if convert and not target_mime: raise DriveError('Unsupported conversion')
    candidates = [f for f in list_files(service, folder_id)
                  if f['name'] in ({path.name, path.stem} if target_mime else {path.name})]
    if len(candidates)>1: raise DriveError('Ambiguous duplicate remote filenames; no upload sent')
    by_name = {f['name']:f for f in candidates}
    if target_mime:
        # Drive хранит сконвертированные файлы БЕЗ расширения — их ищем первыми
        existing = by_name.get(path.stem) or by_name.get(path.name)
    else:
        existing = by_name.get(path.name)
    media = MediaFileUpload(str(path), mimetype=mime, resumable=True)

    if existing is None:
        body = {"name": path.name, "parents": [folder_id]}
        if target_mime:
            body["mimeType"] = target_mime
        made = service.files().create(body=body, media_body=media,
                                      fields="id, name, webViewLink",
                                      supportsAllDrives=True).execute()
        return {"status": "новый", "id": made["id"], "link": made.get("webViewLink", "")}

    if not target_mime and existing.get("md5Checksum") == md5_of(path):
        return {"status": "без изменений", "id": existing["id"],
                "link": existing.get("webViewLink", "")}

    if target_mime and existing.get('mimeType') != target_mime:
        raise DriveError('Existing object has a different format; conversion will not overwrite it')
    updated = service.files().update(fileId=existing["id"], media_body=media,
                                     fields="id, name, webViewLink",
                                     supportsAllDrives=True).execute()
    return {"status": "обновлён", "id": updated["id"],
            "link": updated.get("webViewLink", existing.get("webViewLink", ""))}


def download_file(service, file_id: str, out_dir: Path) -> Path:
    """Скачивание файла; Google-форматы экспортируются (Sheets → xlsx и т.д.)."""
    file_id = _id(file_id)
    meta = service.files().get(fileId=file_id, fields="name, mimeType",
                               supportsAllDrives=True).execute()
    name, mime = meta["name"], meta["mimeType"]
    if mime in EXPORT_AS:
        export_mime, ext = EXPORT_AS[mime]
        request = service.files().export_media(fileId=file_id, mimeType=export_mime)
        if not name.lower().endswith(ext):
            name += ext
    elif mime == FOLDER_MIME:
        raise SystemExit("[ERROR] Это папка — скачивать можно файлы (смотри list)")
    else:
        request = service.files().get_media(fileId=file_id)

    if name in ('', '.', '..') or Path(name).name != name or any(c in name for c in '/\\:'):
        raise DriveError('Unsafe remote filename')
    out_dir=Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / name
    if out_path.exists(): raise DriveError('Download target exists; choose another folder')
    temporary=out_dir/(name+'.part')
    if temporary.exists(): raise DriveError('Partial target exists; choose another folder')
    with temporary.open('xb') as f:
        downloader = MediaIoBaseDownload(f, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    os.rename(temporary,out_path)
    return out_path


def share_anyone(service, file_id: str, allow_writes=False) -> str:
    """Доступ «всем, у кого есть ссылка» (чтение). Возвращает ссылку."""
    _allow_write(allow_writes); file_id=_id(file_id)
    permissions=service.permissions().list(fileId=file_id,fields='nextPageToken,permissions(id,type,role)', supportsAllDrives=True).execute()
    if permissions.get('nextPageToken'):
        raise DriveError('Permission list incomplete; no changes made')
    existing=[p for p in permissions.get('permissions',[]) if p.get('type')=='anyone']
    if existing and any(p.get('role')!='reader' for p in existing):
        raise DriveError('Existing anyone access is broader; no automatic permission changes')
    if not existing:
        service.permissions().create(fileId=file_id,
                                 body={"type": "anyone", "role": "reader"},
                                 supportsAllDrives=True).execute()
    meta = service.files().get(fileId=file_id, fields="webViewLink",
                               supportsAllDrives=True).execute()
    return meta.get("webViewLink", "")
