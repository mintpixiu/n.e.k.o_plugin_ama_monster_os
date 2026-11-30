"""Theme pack (``.amatheme``) import, storage, export and validation.

Standard library only. Nothing from the archive is executed, no archive file
name is written to disk verbatim, and every limit is checked while reading so a
lying ZIP header cannot allocate more than the cap.
"""

from __future__ import annotations

import base64
import io
import json
import re
import shutil
import stat
import zipfile
from pathlib import Path
from typing import Any, Mapping

MAX_ZIP_BYTES = 4 * 1024 * 1024
MAX_ENTRIES = 40
MAX_TOTAL_BYTES = 12 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024
MAX_IMAGE_BYTES = 1_200_000
MAX_AUDIO_BYTES = 1_000_000
MAX_THEMES = 30

ID_RE = re.compile(r"[a-z0-9_-]{1,40}")
COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?")

COLOR_TOKENS = ("ink", "muted", "accent", "paper", "card", "line")
NUMBER_TOKENS = {"radius": (0, 40), "blur": (0, 40), "alpha": (0.2, 1.0)}
LAYOUTS = ("desktop", "phone")
VIEW_IDS = ("home", "web", "steam", "codex", "tokens", "food", "studio", "core", "bridge", "about")

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_EXTS = {".ogg", ".wav", ".mp3"}
MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ogg": "audio/ogg",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
}

_THEME_FILE = "theme.json"
_ACTIVE_FILE = "theme_active.json"


class ThemeError(ValueError):
    """The pack is rejected; the message is safe to show to the user."""


def _magic_ok(ext: str, data: bytes) -> bool:
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext == ".wav":
        return data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    if ext == ".ogg":
        return data.startswith(b"OggS")
    if ext == ".mp3":
        return data.startswith(b"ID3") or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")
    return False


def _check_entry_name(name: str) -> None:
    if (
        not name
        or "\\" in name
        or ":" in name
        or name.startswith("/")
        or ".." in name.split("/")
        or any(ord(char) < 0x20 or ord(char) == 0x7F for char in name)
    ):
        raise ThemeError(f"非法的文件路径：{name!r}")


def _read_limited(zf: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    if info.file_size > limit:
        raise ThemeError(f"文件过大：{info.filename}")
    with zf.open(info) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ThemeError(f"文件过大：{info.filename}")
    return data


def _clean_tokens(raw: object) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, Any] = {}
    for key in COLOR_TOKENS:
        value = raw.get(key)
        if isinstance(value, str) and COLOR_RE.fullmatch(value):
            out[key] = value.lower()
    for key, (low, high) in NUMBER_TOKENS.items():
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = max(low, min(high, value))
    return out


def _text(meta: Mapping[str, Any], key: str, limit: int) -> str:
    value = meta.get(key)
    return value.strip()[:limit] if isinstance(value, str) else ""


def load_pack(raw: bytes) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Validate a pack. Returns (clean theme.json, {generated file name: bytes})."""

    if len(raw) > MAX_ZIP_BYTES:
        raise ThemeError("主题包超过 4MB")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            infos = [info for info in zf.infolist() if not info.is_dir()]
            if len(infos) > MAX_ENTRIES:
                raise ThemeError("主题包里的文件太多")
            if sum(info.file_size for info in infos) > MAX_TOTAL_BYTES:
                raise ThemeError("主题包解压后过大")

            by_name: dict[str, zipfile.ZipInfo] = {}
            for info in infos:
                _check_entry_name(info.filename)
                if info.flag_bits & 0x1:
                    raise ThemeError("不支持加密的主题包")
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise ThemeError("主题包里不能有符号链接")
                if info.filename in by_name:
                    raise ThemeError(f"重复的文件：{info.filename}")
                by_name[info.filename] = info

            if _THEME_FILE not in by_name:
                raise ThemeError("缺少 theme.json")
            try:
                meta = json.loads(_read_limited(zf, by_name[_THEME_FILE], MAX_JSON_BYTES))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ThemeError("theme.json 不是有效的 JSON") from None
            if not isinstance(meta, dict) or meta.get("format") != "ama.theme.pack":
                raise ThemeError("theme.json 的 format 不对")

            theme_id = meta.get("id")
            if not isinstance(theme_id, str) or not ID_RE.fullmatch(theme_id):
                raise ThemeError("主题 id 只能用小写字母、数字、- 和 _（1–40 位）")

            layout = meta.get("layout")
            clean: dict[str, Any] = {
                "format": "ama.theme.pack",
                "version": 2,
                "id": theme_id,
                "name": _text(meta, "name", 60) or theme_id,
                "author": _text(meta, "author", 60),
                "license": _text(meta, "license", 60),
                "layout": layout if layout in LAYOUTS else "desktop",
                "tokens": _clean_tokens(meta.get("tokens")),
                "assets": {"icons": {}},
            }

            files: dict[str, bytes] = {}
            assets = meta.get("assets") if isinstance(meta.get("assets"), dict) else {}

            def take(source: object, dest_stem: str, exts: set[str], limit: int) -> str | None:
                if not isinstance(source, str) or source not in by_name:
                    return None
                ext = Path(source).suffix.lower()
                if ext not in exts:
                    raise ThemeError(f"不支持的文件类型：{source}")
                data = _read_limited(zf, by_name[source], limit)
                if not _magic_ok(ext, data):
                    raise ThemeError(f"文件内容和扩展名不符：{source}")
                dest = f"{dest_stem}{ext}"
                files[dest] = data
                return dest

            for key in ("wallpaper", "preview"):
                dest = take(assets.get(key), key, IMAGE_EXTS, MAX_IMAGE_BYTES)
                if dest:
                    clean["assets"][key] = dest
            sound = take(assets.get("sound"), "sound", AUDIO_EXTS, MAX_AUDIO_BYTES)
            if sound:
                clean["assets"]["sound"] = sound

            icons = assets.get("icons") if isinstance(assets.get("icons"), dict) else {}
            for view_id, source in icons.items():
                if view_id in VIEW_IDS:
                    dest = take(source, f"icons/{view_id}", IMAGE_EXTS, MAX_IMAGE_BYTES)
                    if dest:
                        clean["assets"]["icons"][view_id] = dest
    except zipfile.BadZipFile:
        raise ThemeError("不是有效的主题包（zip）") from None
    return clean, files


def install_pack(raw: bytes, themes_dir: Path) -> dict[str, Any]:
    """Validate and store a pack under ``themes_dir/<id>/``. Returns the clean meta."""

    meta, files = load_pack(raw)
    themes_dir = Path(themes_dir)
    themes_dir.mkdir(parents=True, exist_ok=True)
    target = themes_dir / meta["id"]

    existing = [path for path in themes_dir.iterdir() if path.is_dir() and not path.name.startswith(".")]
    if not target.exists() and len(existing) >= MAX_THEMES:
        raise ThemeError(f"主题数量已到上限（{MAX_THEMES} 个），请先删掉一些")

    tmp = themes_dir / f".tmp-{meta['id']}"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        (tmp / "icons").mkdir(parents=True)
        for name, data in files.items():
            destination = tmp / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        (tmp / _THEME_FILE).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        shutil.rmtree(target, ignore_errors=True)
        tmp.rename(target)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return meta


def _safe_theme_dir(themes_dir: Path, theme_id: str) -> Path:
    if not isinstance(theme_id, str) or not ID_RE.fullmatch(theme_id):
        raise ThemeError("主题 id 不合法")
    root = Path(themes_dir).resolve()
    target = (root / theme_id).resolve()
    if target.parent != root:
        raise ThemeError("主题 id 不合法")
    return target


def _read_meta(theme_dir: Path) -> dict[str, Any] | None:
    try:
        raw = (theme_dir / _THEME_FILE).read_text(encoding="utf-8")
        meta = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(meta, dict) or meta.get("format") != "ama.theme.pack":
        return None
    if meta.get("id") != theme_dir.name or not ID_RE.fullmatch(str(meta.get("id") or "")):
        return None
    clean: dict[str, Any] = {
        "format": "ama.theme.pack",
        "version": 2,
        "id": meta["id"],
        "name": _text(meta, "name", 60) or meta["id"],
        "author": _text(meta, "author", 60),
        "license": _text(meta, "license", 60),
        "layout": meta.get("layout") if meta.get("layout") in LAYOUTS else "desktop",
        "tokens": _clean_tokens(meta.get("tokens")),
        "assets": {"icons": {}},
    }
    assets = meta.get("assets") if isinstance(meta.get("assets"), dict) else {}
    for key in ("wallpaper", "preview", "sound"):
        value = assets.get(key)
        if isinstance(value, str) and "/" not in value and "\\" not in value and (theme_dir / value).is_file():
            clean["assets"][key] = value
    icons = assets.get("icons") if isinstance(assets.get("icons"), dict) else {}
    for view_id, value in icons.items():
        if view_id in VIEW_IDS and isinstance(value, str) and "/" in value:
            relative = value.split("/", 1)[1]
            if "/" not in relative and "\\" not in relative and (theme_dir / value).is_file():
                clean["assets"]["icons"][view_id] = value
    return clean


def list_themes(themes_dir: Path) -> list[dict[str, Any]]:
    """Return metadata for every installed theme, sorted by name then id."""

    root = Path(themes_dir)
    if not root.is_dir():
        return []
    themes: list[dict[str, Any]] = []
    for entry in root.iterdir():
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        meta = _read_meta(entry)
        if meta is not None:
            themes.append(meta)
    themes.sort(key=lambda item: (str(item.get("name") or "").casefold(), str(item.get("id") or "")))
    return themes


def _data_url(path: Path) -> str:
    mime = MIME_BY_EXT.get(path.suffix.lower(), "application/octet-stream")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def load_theme(themes_dir: Path, theme_id: str) -> dict[str, Any]:
    """Return one installed theme including its image assets as data URLs."""

    theme_dir = _safe_theme_dir(Path(themes_dir), theme_id)
    meta = _read_meta(theme_dir)
    if meta is None:
        raise ThemeError("主题不存在或已损坏")
    theme = {
        "format": "ama.theme.pack",
        "version": 2,
        **meta,
        "assets": {"icons": {}},
    }
    assets = meta.get("assets") or {}
    for key in ("wallpaper", "preview", "sound"):
        relative = assets.get(key)
        if isinstance(relative, str):
            path = theme_dir / relative
            if path.is_file():
                theme["assets"][key] = _data_url(path)
    for view_id, relative in (assets.get("icons") or {}).items():
        path = theme_dir / relative
        if path.is_file():
            theme["assets"]["icons"][view_id] = _data_url(path)
    return theme


def delete_theme(themes_dir: Path, theme_id: str) -> None:
    theme_dir = _safe_theme_dir(Path(themes_dir), theme_id)
    if not theme_dir.is_dir():
        raise ThemeError("主题不存在")
    shutil.rmtree(theme_dir)


def export_theme(themes_dir: Path, theme_id: str) -> bytes:
    """Build a shareable ``.amatheme`` zip from an installed theme."""

    theme_dir = _safe_theme_dir(Path(themes_dir), theme_id)
    meta = _read_meta(theme_dir)
    if meta is None:
        raise ThemeError("主题不存在或已损坏")

    files: dict[str, bytes] = {
        _THEME_FILE: (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    }
    assets = meta.get("assets") or {}
    for key in ("wallpaper", "preview", "sound"):
        relative = assets.get(key)
        if isinstance(relative, str) and (theme_dir / relative).is_file():
            files[relative] = (theme_dir / relative).read_bytes()
    for relative in (assets.get("icons") or {}).values():
        if isinstance(relative, str) and (theme_dir / relative).is_file():
            files[relative] = (theme_dir / relative).read_bytes()

    total = sum(len(data) for data in files.values())
    if total > MAX_TOTAL_BYTES:
        raise ThemeError("主题包超过大小限制")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name in sorted(files):
            zf.writestr(name, files[name])
    return buffer.getvalue()


def read_active_theme(data_dir: Path) -> str:
    path = Path(data_dir) / _ACTIVE_FILE
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return ""
    theme_id = payload.get("id") if isinstance(payload, dict) else None
    return theme_id if isinstance(theme_id, str) and ID_RE.fullmatch(theme_id) else ""


def write_active_theme(data_dir: Path, theme_id: str) -> None:
    path = Path(data_dir) / _ACTIVE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if theme_id:
        payload = {"id": theme_id}
    else:
        payload = {}
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    temporary.replace(path)


__all__ = [
    "MAX_THEMES",
    "ThemeError",
    "delete_theme",
    "export_theme",
    "install_pack",
    "list_themes",
    "load_pack",
    "load_theme",
    "read_active_theme",
    "write_active_theme",
]
