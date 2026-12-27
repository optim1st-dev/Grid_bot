"""
core/google_drive.py — робота з Google Диском.

Містить:
- OAuth 2.0 + Drive v3
- read/write/delete/list файлів
- init_grid_structure — створення структури Grid Bot на Диску
- get_last_error — остання помилка

Структура на Диску (після init_grid_structure):
    <GOOGLE_DRIVE_FOLDER_ID>/
        grid_bot/
            settings.json    — шаблон налаштувань
            stats.json       — агрегат статистики
            history.json     — історія угод
            cycles/          — файли активних циклів
"""

import os
import json
import io
import ssl
import logging
import threading
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload, MediaIoBaseDownload

SCOPES = ["https://www.googleapis.com/auth/drive"]

_service = None
_last_error = None
_folder_cache = {}

_drive_lock = threading.RLock()

FOLDER_MIME = "application/vnd.google-apps.folder"


def _log(msg: str):
    """Внутрішній логер + збереження в _last_error."""
    global _last_error
    _last_error = msg
    try:
        logging.warning(f"[google_drive] {msg}")
    except Exception:
        pass


def get_last_error():
    """Повертає текст останньої помилки Drive (або None)."""
    return _last_error


def _reset_service():
    """Скидає закешований OAuth-клієнт (при SSL-помилках)."""
    global _service
    _service = None


def _with_drive_retry(fn):
    """
    Виконує fn() під RLock.
    При SSL-помилці — скидає клієнт і повторює один раз.
    """
    with _drive_lock:
        try:
            return fn()
        except Exception as e:
            msg = str(e)
            if (
                isinstance(e, ssl.SSLError)
                or "SSL" in msg
                or "DECRYPTION" in msg
                or "BAD_RECORD_MAC" in msg
            ):
                _log(f"Drive SSL error: {e}; resetting service and retrying once")
                _reset_service()
                return fn()
            raise


def _get_service():
    """Створює/повертає OAuth-клієнт Drive v3."""
    global _service
    with _drive_lock:
        if _service is not None:
            return _service

        client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
        client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
        refresh_token = os.getenv("GOOGLE_OAUTH_REFRESH_TOKEN", "").strip()

        if not client_id or not client_secret or not refresh_token:
            raise RuntimeError(
                "OAuth credentials not set: need GOOGLE_OAUTH_CLIENT_ID, "
                "GOOGLE_OAUTH_CLIENT_SECRET, GOOGLE_OAUTH_REFRESH_TOKEN"
            )

        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
            scopes=SCOPES,
        )
        try:
            creds.refresh(Request())
        except Exception as e:
            _log(f"OAuth refresh error: {type(e).__name__}: {e}")
            raise
        _service = build("drive", "v3", credentials=creds, cache_discovery=False)
        return _service


def _root_folder_id():
    """Повертає ID кореневої папки (GOOGLE_DRIVE_FOLDER_ID)."""
    fid = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "").strip()
    if not fid:
        raise RuntimeError("GOOGLE_DRIVE_FOLDER_ID not set")
    return fid


def _escape_q(name: str) -> str:
    """Екранує лапки/бекслеші для q-параметра Drive API."""
    return name.replace("\\", "\\\\").replace("'", "\\'")


def _find_child(name: str, parent_id: str):
    """Шукає файл/папку за назвою в конкретній папці. Перший збіг або None."""
    def _do():
        svc = _get_service()
        q = f"name = '{_escape_q(name)}' and '{parent_id}' in parents and trashed = false"
        resp = svc.files().list(
            q=q,
            fields="files(id, name, mimeType, owners, createdTime)",
            pageSize=20,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        files = resp.get("files", [])
        if not files:
            return None
        files.sort(key=lambda f: f.get("createdTime") or "")
        return files[0]
    return _with_drive_retry(_do)


def _get_or_create_folder(name: str, parent_id: str) -> str:
    """
    Повертає ID папки name у parent_id.
    Якщо її немає — створює. Кешує в _folder_cache.
    """
    with _drive_lock:
        key = (parent_id, name)
        if key in _folder_cache:
            return _folder_cache[key]

        existing = _find_child(name, parent_id)
        if existing:
            fid = existing["id"]
            _folder_cache[key] = fid
            return fid

        def _create():
            svc = _get_service()
            meta = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}
            res = svc.files().create(body=meta, fields="id").execute()
            return res.get("id")

        fid = _with_drive_retry(_create)
        _folder_cache[key] = fid
        _log(f"Created folder '{name}' id={fid}")
        return fid


def _resolve_path(rel_path: str):
    """
    Перетворює шлях "grid_bot/cycles/SOLUSDT_SHORT.json"
    у (id_папки_cycles, "SOLUSDT_SHORT.json").
    """
    with _drive_lock:
        parts = [p for p in rel_path.strip("/").split("/") if p]
        if not parts:
            raise RuntimeError("empty path")
        parent_id = _root_folder_id()
        for folder_name in parts[:-1]:
            parent_id = _get_or_create_folder(folder_name, parent_id)
        return parent_id, parts[-1]


def _resolve_folder(rel_path: str) -> str:
    """Те саме, що _resolve_path, але повертає ID кінцевої папки."""
    with _drive_lock:
        parts = [p for p in rel_path.strip("/").split("/") if p]
        parent_id = _root_folder_id()
        for folder_name in parts:
            parent_id = _get_or_create_folder(folder_name, parent_id)
        return parent_id


def _read_file(rel_path: str):
    """Читає байти файлу. Повертає None якщо файлу немає."""
    with _drive_lock:
        parent_id, filename = _resolve_path(rel_path)
        existing = _find_child(filename, parent_id)
        if not existing:
            return None

        def _do():
            svc = _get_service()
            request = svc.files().get_media(
                fileId=existing["id"], supportsAllDrives=True
            )
            fh = io.BytesIO()
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()
            return fh.getvalue()

        return _with_drive_retry(_do)


def _write_file(rel_path: str, data: bytes, mime_type: str = "application/json"):
    """Записує файл (update якщо існує, create якщо ні)."""
    with _drive_lock:
        parent_id, filename = _resolve_path(rel_path)
        existing = _find_child(filename, parent_id)

        def _do():
            svc = _get_service()
            stream = io.BytesIO(data)
            stream.seek(0)
            media = MediaIoBaseUpload(stream, mimetype=mime_type, resumable=False)
            if existing:
                res = svc.files().update(
                    fileId=existing["id"],
                    media_body=media,
                    supportsAllDrives=True,
                ).execute()
                return res.get("id")
            meta = {"name": filename, "parents": [parent_id]}
            res = svc.files().create(
                body=meta,
                media_body=media,
                fields="id",
                supportsAllDrives=True,
            ).execute()
            return res.get("id")

        return _with_drive_retry(_do)


def _delete_file(rel_path: str) -> bool:
    """Видаляє файл (якщо існує)."""
    with _drive_lock:
        parent_id, filename = _resolve_path(rel_path)
        existing = _find_child(filename, parent_id)
        if not existing:
            return False

        def _do():
            svc = _get_service()
            svc.files().delete(
                fileId=existing["id"], supportsAllDrives=True
            ).execute()
            return True

        return _with_drive_retry(_do)


def read_json(rel_path: str, default=None):
    """Читає JSON-файл. При помилці повертає default."""
    try:
        data = _read_file(rel_path)
        if data is None:
            return default
        text = data.decode("utf-8").strip()
        if not text:
            return default
        return json.loads(text)
    except Exception as e:
        _log(f"read_json({rel_path}) error: {type(e).__name__}: {e}")
        return default


def write_json(rel_path: str, obj):
    """Серіалізує obj у JSON і записує на Диск."""
    data = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
    _write_file(rel_path, data, "application/json")


def delete_file(rel_path: str) -> bool:
    """Публічна обгортка видалення файлу."""
    return _delete_file(rel_path)


def list_folder(rel_path: str):
    """Повертає список файлів у папці."""
    try:
        with _drive_lock:
            folder_id = _resolve_folder(rel_path)

            def _do():
                svc = _get_service()
                resp = svc.files().list(
                    q=f"'{folder_id}' in parents and trashed = false",
                    fields="files(id, name, mimeType, createdTime)",
                    pageSize=100,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                ).execute()
                return resp.get("files", [])

            return _with_drive_retry(_do)
    except Exception as e:
        _log(f"list_folder({rel_path}) error: {type(e).__name__}: {e}")
        raise


def init_grid_structure(force: bool = False) -> dict:
    """
    Ініціалізує структуру Grid Bot на Google Диску.

    Створює:
    - папки: grid_bot, grid_bot/cycles
    - файли: grid_bot/settings.json, grid_bot/stats.json, grid_bot/history.json
    - видаляє легасі settings.json у корені (якщо був)
    """
    from grid_bot.state import DEFAULT_SETTINGS, DEFAULT_STATS

    with _drive_lock:
        result = {
            "created_folders": [],
            "created_files": [],
            "deleted_files": [],
            "existing_folders": [],
            "existing_files": [],
            "errors": [],
        }

        def _do():
            root_id = _root_folder_id()

            try:
                old = _find_child("settings.json", root_id)
                if old:
                    _get_service().files().delete(
                        fileId=old["id"], supportsAllDrives=True
                    ).execute()
                    result["deleted_files"].append("settings.json")
            except Exception as e:
                result["errors"].append(f"delete root settings.json: {e}")

            for folder in ("grid_bot", "grid_bot/cycles"):
                parts = folder.split("/")
                parent = root_id
                for p in parts:
                    key = (parent, p)
                    existed = key in _folder_cache or _find_child(p, parent) is not None
                    fid = _get_or_create_folder(p, parent)
                    parent = fid
                    if existed:
                        if folder not in result["existing_folders"]:
                            result["existing_folders"].append(folder)
                    else:
                        if folder not in result["created_folders"]:
                            result["created_folders"].append(folder)

            defaults = {
                "grid_bot/settings.json": DEFAULT_SETTINGS,
                "grid_bot/stats.json": DEFAULT_STATS,
                "grid_bot/history.json": [],
            }
            for path, default_obj in defaults.items():
                parent_id, filename = _resolve_path(path)
                existing = _find_child(filename, parent_id)
                if existing:
                    result["existing_files"].append(path)
                else:
                    write_json(path, default_obj)
                    result["created_files"].append(path)
            return result

        try:
            return _with_drive_retry(_do)
        except Exception as e:
            result["errors"].append(str(e))
            _log(f"init_grid_structure error: {e}")
            return result
