from __future__ import annotations

import io
import json
import zipfile
from contextlib import contextmanager
from pathlib import Path

from theme_pack import (
    MAX_THEMES,
    ThemeError,
    delete_theme,
    export_theme,
    install_pack,
    list_themes,
    load_pack,
    load_theme,
    read_active_theme,
    write_active_theme,
)


@contextmanager
def raises_theme(match: str = ""):
    """Tiny stand-in for pytest.raises so the file has no third-party import."""

    try:
        yield
    except ThemeError as exc:
        if match and match not in str(exc):
            raise AssertionError(f"expected {match!r} in {exc!r}") from exc
        return
    raise AssertionError("expected ThemeError")


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 96
OGG = b"OggS" + b"0" * 96


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buffer.getvalue()


def _theme(**overrides) -> dict:
    theme = {
        "format": "ama.theme.pack",
        "version": 2,
        "id": "neon-night",
        "name": "霓虹夜",
        "author": "tester",
        "license": "CC-BY-4.0",
        "layout": "phone",
        "tokens": {
            "ink": "#F2F4FF",
            "muted": "#9AA3C7",
            "accent": "#7C5CFF",
            "paper": "#12131CEE",
            "card": "#1B1D2B",
            "line": "#FFFFFF22",
            "radius": 99,
            "blur": 18,
            "alpha": 1.7,
        },
        "assets": {
            "wallpaper": "wall.png",
            "preview": "preview.png",
            "sound": "tick.ogg",
            "icons": {"web": "icons/web.png", "nope": "icons/nope.png"},
        },
    }
    theme.update(overrides)
    return theme


def _pack(theme: dict, extra: dict[str, bytes] | None = None) -> bytes:
    files = {"theme.json": json.dumps(theme).encode("utf-8")}
    files.update({
        "wall.png": PNG,
        "preview.png": PNG,
        "tick.ogg": OGG,
        "icons/web.png": PNG,
        "icons/nope.png": PNG,
    })
    files.update(extra or {})
    return _zip(files)


def test_import_list_apply_export_delete_round_trip(tmp_path: Path) -> None:
    meta = install_pack(_pack(_theme()), tmp_path / "themes")

    assert meta["name"] == "霓虹夜"
    assert meta["tokens"]["ink"] == "#f2f4ff"
    assert meta["tokens"]["radius"] == 40
    assert meta["tokens"]["alpha"] == 1.0
    assert meta["layout"] == "phone"
    assert meta["assets"]["icons"] == {"web": "icons/web.png"}

    themes = list_themes(tmp_path / "themes")
    assert [item["id"] for item in themes] == ["neon-night"]

    loaded = load_theme(tmp_path / "themes", "neon-night")
    assert loaded["assets"]["wallpaper"].startswith("data:image/png;base64,")
    assert loaded["assets"]["icons"]["web"].startswith("data:image/png;base64,")

    exported = export_theme(tmp_path / "themes", "neon-night")
    with zipfile.ZipFile(io.BytesIO(exported)) as zf:
        names = set(zf.namelist())
    assert names == {"theme.json", "wallpaper.png", "preview.png", "sound.ogg", "icons/web.png"}

    install_pack(exported, tmp_path / "themes2")
    assert list_themes(tmp_path / "themes2")[0]["id"] == "neon-night"

    delete_theme(tmp_path / "themes", "neon-night")
    assert list_themes(tmp_path / "themes") == []


def test_rejects_path_traversal(tmp_path: Path) -> None:
    raw = _pack(_theme(), {"../evil.txt": b"x"})
    with raises_theme("非法的文件路径"):
        load_pack(raw)


def test_rejects_duplicate_entries(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("theme.json", json.dumps(_theme()))
        zf.writestr("wall.png", PNG)
        zf.writestr("wall.png", PNG)
    with raises_theme("重复的文件"):
        load_pack(buffer.getvalue())


def test_rejects_extension_content_mismatch(tmp_path: Path) -> None:
    raw = _pack(_theme(), {"wall.png": OGG})
    with raises_theme("文件内容和扩展名不符"):
        load_pack(raw)


def test_rejects_invalid_id_and_format() -> None:
    with raises_theme("主题 id"):
        load_pack(_pack(_theme(id="Bad/Id")))
    with raises_theme("format"):
        load_pack(_pack(_theme(format="other.pack")))


def test_rejects_oversized_member() -> None:
    huge = PNG + b"0" * 1_300_000
    raw = _pack(_theme(), {"wall.png": huge})
    with raises_theme("文件过大"):
        load_pack(raw)


def test_rejects_oversized_uncompressed_total() -> None:
    raw = _zip({"theme.json": json.dumps(_theme()).encode("utf-8"), "big.bin": b"\0" * (13 * 1024 * 1024)})
    with raises_theme("解压后过大"):
        load_pack(raw)


def test_rejects_too_many_themes(tmp_path: Path) -> None:
    themes = tmp_path / "themes"
    themes.mkdir()
    for index in range(MAX_THEMES):
        (themes / f"theme-{index}").mkdir()
    with raises_theme("上限"):
        install_pack(_pack(_theme()), themes)


def test_reinstall_overwrites_the_same_id(tmp_path: Path) -> None:
    themes = tmp_path / "themes"
    install_pack(_pack(_theme()), themes)
    install_pack(_pack(_theme(name="改名")), themes)

    themes_list = list_themes(themes)
    assert len(themes_list) == 1
    assert themes_list[0]["name"] == "改名"


def test_unknown_icons_are_ignored(tmp_path: Path) -> None:
    meta = install_pack(_pack(_theme()), tmp_path / "themes")
    assert "nope" not in meta["assets"]["icons"]


def test_active_theme_round_trip(tmp_path: Path) -> None:
    assert read_active_theme(tmp_path) == ""
    write_active_theme(tmp_path, "neon-night")
    assert read_active_theme(tmp_path) == "neon-night"
    write_active_theme(tmp_path, "")
    assert read_active_theme(tmp_path) == ""


def test_list_skips_broken_dirs(tmp_path: Path) -> None:
    themes = tmp_path / "themes"
    (themes / "broken").mkdir(parents=True)
    (themes / "broken" / "theme.json").write_text("{nope", encoding="utf-8")
    install_pack(_pack(_theme()), themes)

    assert [item["id"] for item in list_themes(themes)] == ["neon-night"]
