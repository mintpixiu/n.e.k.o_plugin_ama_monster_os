"""Ama Monster OS — a NEKO-styled shell preview for Project N.E.K.O.

The facade is intentionally thin: it owns the SDK lifecycle, the Hosted UI
context/action bridge, and two callable entries.  All shell state lives in
:mod:`shell_runtime`, and all host-specific behaviour lives behind
:class:`system_port.NekoHostSystemPort` so a future built-in desktop build can
reuse the window and runtime with a different system port.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
from typing import Any

from plugin.sdk.plugin import (
    NekoPluginBase,
    Ok,
    lifecycle,
    neko_plugin,
    plugin_entry,
    tr,
    ui,
)

from .arknights_codex import codex_detail, codex_operators, codex_payload, codex_summary, tools_payload
from .arknights_sync import sync_index
from .food_manual import food_manual_payload
from .shell_runtime import SHELL_CHANNEL, SHELL_DISPLAY_VERSION, SHELL_NAME, AmaOsRuntime
from .steam_account import SteamAccountService
from .system_port import NekoHostSystemPort
from .theme_pack import (
    MAX_THEMES,
    MAX_ZIP_BYTES,
    ThemeError,
    delete_theme,
    export_theme,
    install_pack,
    list_themes,
    load_theme,
    read_active_theme,
    write_active_theme,
)
from .token_radar import TokenPriceService
from .ui_profile import (
    MAX_UI_PROFILE_BYTES,
    export_ui_profile,
    normalize_ui_profile,
    parse_ui_profile_payload,
)

PULSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
    "required": [],
}

CONTRACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
    "required": [],
}

WEB_SEARCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Search query. Keep the user's original language; do not translate it.",
        },
        "max_results": {
            "type": "integer",
            "minimum": 3,
            "maximum": 8,
            "default": 5,
            "description": "Number of results to request (3-8).",
        },
    },
    "required": ["query"],
}

STEAM_SEARCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Game title or numeric Steam AppID, e.g. Hades or 1145360.",
        },
        "max_results": {
            "type": "integer",
            "minimum": 3,
            "maximum": 5,
            "default": 3,
            "description": "Number of game matches to enrich with price history (3-5).",
        },
    },
    "required": ["query"],
}


STEAM_DEALS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "max_results": {
            "type": "integer",
            "minimum": 3,
            "maximum": 8,
            "default": 6,
            "description": "Number of sale picks to return (3-8).",
        },
    },
}

UI_PROFILE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "profile": {
            "type": "object",
            "description": "Safe appearance profile: brand, glyph, accent, wallpaper, radius, density, theme.",
            "additionalProperties": True,
        },
    },
    "required": ["profile"],
}

STEAM_FREE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
}

CODEX_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Operator name (Chinese or English), faction, race, or tag to search.",
        },
        "classes": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Optional class filter, e.g. 狙击 / 近卫.",
        },
        "rarities": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "Optional rarity filter, e.g. 6 for six-star operators.",
        },
        "max_results": {
            "type": "integer",
            "minimum": 1,
            "maximum": 1000,
            "default": 120,
        },
    },
}

CODEX_DETAIL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "operator_id": {
            "type": "string",
            "description": "Codex operator id, e.g. silverash.",
        },
    },
    "required": ["operator_id"],
}

STEAM_LOGIN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
}

STEAM_ACCOUNT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "finish": {
            "type": "boolean",
            "default": True,
            "description": "Check whether the browser already completed the OpenID login.",
        },
    },
}

# No-argument entries get their own empty schema instead of borrowing another
# entry's parameter shape.
STEAM_LOGOUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
}

CODEX_SYNC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
}

THEME_IMPORT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "filename": {
            "type": "string",
            "description": "Original .amatheme file name, for display only.",
        },
        "data": {
            "type": "string",
            "description": "Base64 of the .amatheme zip (data: URLs are also accepted).",
        },
    },
    "required": ["data"],
}

THEME_ID_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "theme_id": {
            "type": "string",
            "description": "Installed theme id.",
        },
    },
    "required": ["theme_id"],
}

THEME_APPLY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "theme_id": {
            "type": "string",
            "description": "Theme id to apply; omit or leave empty to clear the active theme.",
        },
    },
}

TOKEN_PRICES_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "force": {
            "type": "boolean",
            "default": False,
            "description": "Bypass the 55-second cache and fetch the public catalog now.",
        },
    },
}

FOOD_DRAW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "avoid": {
            "type": "string",
            "description": "Optional dish id from the previous draw, to avoid repeating it.",
        },
        "category": {
            "type": "string",
            "description": "Optional dish category filter, e.g. 中式热食 or 面食粉类.",
        },
    },
}

COOK_SEARCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "foods": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Selected ingredients, e.g. 土豆, 鸡肉, 米.",
        },
        "tool": {
            "type": "string",
            "description": "Optional cookware filter, e.g. 电饭煲 or 空气炸锅.",
        },
        "mode": {
            "type": "string",
            "enum": ["loose", "strict", "survival"],
            "default": "loose",
            "description": (
                "loose (模糊) allows up to two missing ingredients; strict (严格) "
                "requires every selected ingredient; survival (生存) may only use "
                "selected ingredients."
            ),
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 200,
            "default": 160,
        },
    },
    "required": ["foods"],
}


@neko_plugin
class AmaMonsterOsPlugin(NekoPluginBase):
    """The first window of Ama Monster OS, hosted inside N.E.K.O."""

    def __init__(self, ctx: Any) -> None:
        super().__init__(ctx)
        self._runtime = AmaOsRuntime(NekoHostSystemPort(self))
        # One long-lived service so the loopback listener opened by
        # ``ama_steam_login`` is the same one polled by ``ama_steam_account``.
        self._steam = SteamAccountService(self.data_path())

    def _ui_profile_path(self):
        return self.data_path("ui_profile.json")

    def _steam_account(self) -> SteamAccountService:
        return self._steam

    def _load_ui_profile(self) -> None:
        try:
            path = self._ui_profile_path()
            if not path.is_file():
                return
            raw = path.read_text(encoding="utf-8")
            if len(raw.encode("utf-8", errors="ignore")) > MAX_UI_PROFILE_BYTES:
                return
            profile, error = parse_ui_profile_payload(raw)
            if profile is not None:
                self._runtime.set_ui_profile(profile)
                self.logger.info("Loaded custom UI profile from %s", path)
            elif error:
                self.logger.warning("Ignoring invalid UI profile: %s", error)
        except Exception as exc:
            self.logger.warning("Could not load UI profile: %s", exc)

    # ------------------------------------------------------------------
    # Lifecycle: cheap, no background tasks, no I/O at import time.
    # ------------------------------------------------------------------

    @lifecycle(id="startup")
    async def on_startup(self, **_):
        self._load_ui_profile()
        try:
            self._runtime.set_codex(codex_summary(codex_operators(self.data_path())))
        except Exception as exc:
            self.logger.warning("Could not build the codex summary: %s", exc)
        self._runtime.set_food(food_manual_payload())
        try:
            themes = await asyncio.to_thread(list_themes, self.data_path("themes"))
            active_theme = await asyncio.to_thread(read_active_theme, self.data_path())
            self._runtime.set_themes(themes)
            self._runtime.set_active_theme(active_theme)
        except Exception as exc:
            self.logger.warning("Could not load the theme library: %s", exc)
        try:
            status = await asyncio.to_thread(self._steam_account().status)
            self._runtime.set_steam_account(status)
        except Exception as exc:
            self.logger.warning("Could not read the Steam account: %s", exc)
        await self._runtime.start()
        contract = self._runtime.contract()
        self.logger.info(
            "Ama Monster OS %s (%s) ready; bridge=%s mode=%s",
            SHELL_DISPLAY_VERSION,
            SHELL_CHANNEL,
            contract.get("contract_version", "unknown"),
            contract.get("mode", "unknown"),
        )
        return Ok({
            "status": "ready",
            "shell": SHELL_NAME,
            "version": SHELL_DISPLAY_VERSION,
            "channel": SHELL_CHANNEL,
            "bridge": contract.get("contract_version", ""),
            "mode": contract.get("mode", ""),
        })

    @lifecycle(id="shutdown")
    async def on_shutdown(self, **_):
        await self._runtime.stop()
        try:
            await asyncio.to_thread(self._steam_account().stop)
        except Exception as exc:
            self.logger.warning("Could not stop the Steam login listener: %s", exc)
        return Ok({"status": "sleeping"})

    # ------------------------------------------------------------------
    # Hosted UI
    # ------------------------------------------------------------------

    @ui.context(id="os_shell")
    async def os_shell_context(self):
        """Return the serializable snapshot consumed by ``ui/panel.tsx``."""

        return await self._runtime.snapshot()

    @ui.action(
        id="ama_pulse",
        label=tr("actions.pulse.label", default="Pulse check"),
        icon="refresh",
        tone="primary",
        order=10,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_pulse",
        name=tr("entries.pulse.name", default="Pulse check"),
        description=tr(
            "entries.pulse.description",
            default="Wake Ama's shell and ask it to answer one pulse.",
        ),
        input_schema=PULSE_SCHEMA,
        llm_result_fields=["summary"],
        timeout=15,
    )
    async def ama_pulse(self, **_):
        result = await self._runtime.pulse()
        return Ok(result)

    @ui.action(
        id="ama_web_search",
        label=tr("actions.web_search.label", default="Web search"),
        icon="search",
        tone="primary",
        order=20,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_web_search",
        name=tr("entries.web_search.name", default="Web search"),
        description=tr(
            "entries.web_search.description",
            default="Search the web through the host's search service, with a direct fallback.",
        ),
        input_schema=WEB_SEARCH_SCHEMA,
        llm_result_fields=["summary"],
        timeout=60,
    )
    async def ama_web_search(self, query: Any = "", max_results: Any = 5, **_):
        if not isinstance(query, str) or not query.strip():
            return Ok({
                "ok": False,
                "status": "error",
                "query": "",
                "count": 0,
                "results": [],
                "error": "empty_query",
                "summary": self.i18n.t("web.emptyQuery", default="Search query is empty."),
            })
        try:
            limit = int(max_results)
        except (TypeError, ValueError):
            limit = 5
        result = await self._runtime.search_web(query, limit)
        return Ok(result)

    @ui.action(
        id="ama_steam_search",
        label=tr("actions.steam_search.label", default="Steam price check"),
        icon="search",
        tone="default",
        order=30,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_steam_search",
        name=tr("entries.steam_search.name", default="Steam price check"),
        description=tr(
            "entries.steam_search.description",
            default="Look up current lowest prices and all-time lows for Steam games via CheapShark (USD).",
        ),
        input_schema=STEAM_SEARCH_SCHEMA,
        llm_result_fields=["summary"],
        timeout=45,
    )
    async def ama_steam_search(self, query: Any = "", max_results: Any = 3, **_):
        if not isinstance(query, str) or not query.strip():
            return Ok({
                "ok": False,
                "status": "error",
                "query": "",
                "count": 0,
                "results": [],
                "error": "empty_query",
                "summary": self.i18n.t("steam.emptyQuery", default="Game name or Steam AppID is empty."),
            })
        try:
            limit = int(max_results)
        except (TypeError, ValueError):
            limit = 3
        result = await self._runtime.search_game_prices(query, limit)
        return Ok(result)

    @ui.action(
        id="ama_steam_deals",
        label=tr("actions.steam_deals.label", default="Steam sale picks"),
        icon="search",
        tone="default",
        order=31,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_steam_deals",
        name=tr("entries.steam_deals.name", default="Steam sale picks"),
        description=tr(
            "entries.steam_deals.description",
            default="Pick high-discount Steam games, enriched with historical lows, plus a curated free-to-play shelf.",
        ),
        input_schema=STEAM_DEALS_SCHEMA,
        llm_result_fields=["summary"],
        timeout=45,
    )
    async def ama_steam_deals(self, max_results: Any = 6, **_):
        try:
            limit = int(max_results)
        except (TypeError, ValueError):
            limit = 6
        result = await self._runtime.steam_deals(limit)
        return Ok(result)

    @ui.action(
        id="ama_steam_free",
        label=tr("actions.steam_free.label", default="Shuffle free shelf"),
        icon="refresh",
        tone="default",
        order=32,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_steam_free",
        name=tr("entries.steam_free.name", default="Shuffle free shelf"),
        description=tr(
            "entries.steam_free.description",
            default="Rotate to the next group of permanently free Steam games.",
        ),
        input_schema=STEAM_FREE_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
    )
    async def ama_steam_free(self, **_):
        result = self._runtime.shuffle_free_shelf()
        return Ok({
            **result,
            "summary": self.i18n.t(
                "entries.steam_free.summary",
                default="Free shelf group {group}/{groups}.",
            ).replace("{group}", str(result["group"])).replace("{groups}", str(result["groups"])),
        })

    @ui.action(
        id="ama_arknights_codex",
        label=tr("actions.codex.label", default="Arknights codex"),
        icon="search",
        tone="default",
        order=29,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_arknights_codex",
        name=tr("entries.codex.name", default="Arknights codex"),
        description=tr(
            "entries.codex.description",
            default=(
                "Search the bundled offline Arknights operator codex by name, "
                "class, rarity or faction. Contains no official artwork."
            ),
        ),
        input_schema=CODEX_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
    )
    async def ama_arknights_codex(self, query: Any = "", classes: Any = None, rarities: Any = None, max_results: Any = 120, **_):
        class_filter = [str(item) for item in classes] if isinstance(classes, (list, tuple)) else []
        rarity_filter: list[int] = []
        if isinstance(rarities, (list, tuple)):
            for item in rarities:
                try:
                    rarity_filter.append(int(item))
                except (TypeError, ValueError):
                    continue
        try:
            limit = int(max_results)
        except (TypeError, ValueError):
            limit = 120
        payload = await asyncio.to_thread(
            codex_payload,
            str(query or ""),
            class_filter,
            rarity_filter,
            limit,
            self.data_path(),
        )
        self._runtime.set_codex(payload["summary"])
        return Ok({
            **payload,
            # `summary` must stay a string for the LLM/tool result contract, so the
            # structured counts travel under their own key.
            "codex_summary": payload.get("summary") or {},
            "summary": self.i18n.t("entries.codex.summary", default="Codex matched {count} operator(s).")
            .replace("{count}", str(payload["count"])),
        })

    @ui.action(
        id="ama_arknights_sync",
        label=tr("actions.codex_sync.label", default="Sync full roster"),
        icon="refresh",
        tone="default",
        order=28,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_arknights_sync",
        name=tr("entries.codex_sync.name", default="Sync full Arknights roster"),
        description=tr(
            "entries.codex_sync.description",
            default=(
                "Download the public game-data operator tables, keep factual fields "
                "only, and cache the full roster locally. No artwork is downloaded."
            ),
        ),
        input_schema=CODEX_SYNC_SCHEMA,
        llm_result_fields=["summary"],
        timeout=180,
        metadata={"agent_hidden": True},
    )
    async def ama_arknights_sync(self, **_):
        try:
            result = await asyncio.to_thread(sync_index, self.data_path())
        except Exception as exc:
            self.logger.warning("Arknights roster sync failed: %s", exc)
            return Ok({
                "ok": False,
                "error": "sync_failed",
                "summary": self.i18n.t(
                    "entries.codex_sync.failed",
                    default="Could not download the roster. Check the network and retry.",
                ),
            })
        summary = codex_summary(codex_operators(self.data_path()))
        self._runtime.set_codex(summary)
        return Ok({
            **result,
            "summary": self.i18n.t(
                "entries.codex_sync.summary",
                default="Synced {count} operators from public game data.",
            ).replace("{count}", str(result.get("count", 0))),
        })

    @ui.action(
        id="ama_arknights_detail",
        label=tr("actions.codex_detail.label", default="Operator detail"),
        icon="search",
        tone="default",
        order=30,
        refresh_context=False,
    )
    @plugin_entry(
        id="ama_arknights_detail",
        name=tr("entries.codex_detail.name", default="Operator detail"),
        description=tr(
            "entries.codex_detail.description",
            default=(
                "Return one codex operator with bundled skin samples, a data-only "
                "story brief, and a list of external Arknights helper tools."
            ),
        ),
        input_schema=CODEX_DETAIL_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
    )
    async def ama_arknights_detail(self, operator_id: Any = "", **_):
        payload = await asyncio.to_thread(codex_detail, str(operator_id or ""), self.data_path())
        if not payload.get("ok"):
            return Ok({
                "ok": False,
                "error": "not_found",
                "summary": self.i18n.t("entries.codex_detail.missing", default="Operator not found in the codex."),
            })
        operator = payload.get("operator") or {}
        return Ok({
            **payload,
            "tools": tools_payload(),
            "summary": self.i18n.t("entries.codex_detail.summary", default="Codex detail for {name}.")
            .replace("{name}", str(operator.get("name_cn") or "")),
        })

    @ui.action(
        id="ama_steam_login",
        label=tr("actions.steam_login.label", default="Sign in to Steam"),
        icon="search",
        tone="default",
        order=33,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_steam_login",
        name=tr("entries.steam_login.name", default="Sign in to Steam"),
        description=tr(
            "entries.steam_login.description",
            default=(
                "Start the Steam OpenID login: open a loopback listener and return "
                "the steamcommunity.com login URL. Never asks for a Steam password."
            ),
        ),
        input_schema=STEAM_LOGIN_SCHEMA,
        llm_result_fields=["summary"],
        timeout=20,
        metadata={"agent_hidden": True},
    )
    async def ama_steam_login(self, **_):
        service = self._steam_account()
        started = await asyncio.to_thread(service.start_login)
        self._runtime.set_steam_account(await asyncio.to_thread(service.status))
        accelerator = started.get("accelerator") or {}
        return Ok({
            **started,
            "summary": (
                "Steam 登录已启动，请在浏览器完成登录。"
                if accelerator.get("available")
                else "Steam 登录已启动；如果打不开 steamcommunity.com，请先开启 Steam++ 加速。"
            ),
        })

    @ui.action(
        id="ama_steam_account",
        label=tr("actions.steam_account.label", default="Steam account status"),
        icon="refresh",
        tone="default",
        order=34,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_steam_account",
        name=tr("entries.steam_account.name", default="Steam account status"),
        description=tr(
            "entries.steam_account.description",
            default=(
                "Read the linked Steam account, accelerator detection, and finish "
                "a pending OpenID login when the browser has returned."
            ),
        ),
        input_schema=STEAM_ACCOUNT_SCHEMA,
        llm_result_fields=["summary"],
        timeout=30,
        metadata={"agent_hidden": True},
    )
    async def ama_steam_account(self, finish: Any = True, **_):
        service = self._steam_account()
        should_finish = finish is not False
        result: dict[str, Any] = {"ok": True, "status": "idle"}
        if should_finish:
            result = await asyncio.to_thread(service.poll_login)
        status_payload = await asyncio.to_thread(service.status)
        if result.get("status") == "linked":
            status_payload["account"] = result.get("account") or status_payload.get("account") or {}
        self._runtime.set_steam_account(status_payload)
        account = status_payload.get("account") or {}
        linked = bool(account.get("steam_id"))
        return Ok({
            **status_payload,
            **result,
            "linked": linked,
            "summary": (
                self.i18n.t("entries.steam_account.linked", default="Steam account linked: {name}.")
                .replace("{name}", str(account.get("nickname") or account.get("steam_id") or ""))
                if linked
                else self.i18n.t("entries.steam_account.unlinked", default="No Steam account linked.")
            ),
        })

    @ui.action(
        id="ama_steam_logout",
        label=tr("actions.steam_logout.label", default="Sign out of Steam"),
        icon="refresh",
        tone="default",
        order=35,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_steam_logout",
        name=tr("entries.steam_logout.name", default="Sign out of Steam"),
        description=tr(
            "entries.steam_logout.description",
            default="Forget the stored Steam OpenID profile on this machine.",
        ),
        input_schema=STEAM_LOGOUT_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
        metadata={"agent_hidden": True},
    )
    async def ama_steam_logout(self, **_):
        service = self._steam_account()
        await asyncio.to_thread(service.clear)
        await asyncio.to_thread(service.stop)
        status_payload = await asyncio.to_thread(service.status)
        self._runtime.set_steam_account(status_payload)
        return Ok({
            **status_payload,
            "linked": False,
            "summary": self.i18n.t("entries.steam_logout.summary", default="Steam account signed out."),
        })

    @ui.action(
        id="ama_ui_profile_save",
        label=tr("actions.ui_profile_save.label", default="Save appearance"),
        icon="refresh",
        tone="primary",
        order=40,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_ui_profile_save",
        name=tr("entries.ui_profile_save.name", default="Save appearance"),
        description=tr(
            "entries.ui_profile_save.description",
            default="Persist a validated custom UI profile for the Ama Monster OS window.",
        ),
        input_schema=UI_PROFILE_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
        metadata={"agent_hidden": True},
    )
    async def ama_ui_profile_save(self, profile: Any = None, **_):
        normalized = normalize_ui_profile(profile)
        self._runtime.set_ui_profile(normalized)
        try:
            path = self._ui_profile_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(f"{path.name}.tmp")
            temporary.write_text(
                json.dumps(export_ui_profile(normalized), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            temporary.replace(path)
        except Exception as exc:
            self.logger.warning("Could not persist UI profile: %s", exc)
            return Ok({
                "ok": False,
                "profile": normalized,
                "error": "persist_failed",
                "summary": self.i18n.t(
                    "studio.saveFailed",
                    default="Appearance applied for this session, but could not be saved.",
                ),
            })
        return Ok({
            "ok": True,
            "profile": normalized,
            "summary": self.i18n.t("studio.saved", default="Appearance saved."),
        })

    @ui.action(
        id="ama_token_prices",
        label=tr("actions.token_prices.label", default="Refresh token prices"),
        icon="search",
        tone="primary",
        order=41,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_token_prices",
        name=tr("entries.token_prices.name", default="Refresh token prices"),
        description=tr(
            "entries.token_prices.description",
            default=(
                "Fetch current public model list prices, update the local daily "
                "price history, and return the token radar snapshot."
            ),
        ),
        input_schema=TOKEN_PRICES_SCHEMA,
        llm_result_fields=["summary"],
        timeout=45,
    )
    async def ama_token_prices(self, force: Any = False, **_):
        force_refresh = force is True or str(force).strip().lower() in ("1", "true", "yes")
        service = TokenPriceService(self.data_path())
        try:
            snapshot = await asyncio.to_thread(service.refresh, force_refresh)
        except Exception as exc:
            self.logger.warning("Token radar refresh failed: %s", exc)
            return Ok({
                "ok": False,
                "error": "token_radar_failed",
                "summary": self.i18n.t(
                    "tokens.error",
                    default="Token prices are temporarily unavailable.",
                ),
            })
        self._runtime.set_token_radar(snapshot)
        model_count = len(snapshot.get("models") or [])
        return Ok({
            "ok": bool(snapshot.get("ok", True)),
            "token_radar": snapshot,
            "summary": self.i18n.t(
                "tokens.updated",
                default="Token prices updated: {count} models.",
            ).replace("{count}", str(model_count)),
        })

    @ui.action(
        id="ama_food_manual",
        label=tr("actions.food_manual.label", default="食用手册"),
        icon="search",
        tone="default",
        order=42,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_food_manual",
        name=tr("entries.food_manual.name", default="食用手册"),
        description=tr(
            "entries.food_manual.description",
            default=(
                "Read the offline food manual: coupon-acquisition tips for the "
                "main delivery platforms, recommended nationwide brands, and "
                "delivery or pickup notes. Not a live price or promotion feed."
            ),
        ),
        input_schema=PULSE_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
    )
    async def ama_food_manual(self, **_):
        payload = food_manual_payload()
        self._runtime.set_food(payload)
        counts = payload.get("summary") or {}
        summary = (
            self.i18n.t(
                "entries.food_manual.summary",
                default="Food manual loaded: {platforms} platforms, {brands} brands, {dishes} dishes.",
            )
            .replace("{platforms}", str(counts.get("platforms", 0)))
            .replace("{brands}", str(counts.get("brands", 0)))
            .replace("{dishes}", str(counts.get("dishes", 0)))
        )
        return Ok({
            **payload,
            # `summary` must stay a string for the LLM/tool result contract, so
            # the structured counts travel under their own key.
            "food_summary": payload.get("summary") or {},
            "summary": summary,
        })

    @ui.action(
        id="ama_food_draw",
        label=tr("actions.food_draw.label", default="今天吃什么"),
        icon="refresh",
        tone="primary",
        order=43,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_food_draw",
        name=tr("entries.food_draw.name", default="今天吃什么"),
        description=tr(
            "entries.food_draw.description",
            default=(
                "Draw one random meal choice and attach a delivery platform, a "
                "coupon tip, a price hint, and delivery or pickup notes."
            ),
        ),
        input_schema=FOOD_DRAW_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
    )
    async def ama_food_draw(self, avoid: Any = "", category: Any = "", **_):
        result = self._runtime.draw_food(str(avoid or ""), str(category or ""))
        dish = result.get("dish") or {}
        platform = result.get("platform") or {}
        summary = (
            self.i18n.t(
                "entries.food_draw.summary",
                default="Today: {dish} via {platform}. Claim a coupon before ordering.",
            )
            .replace("{dish}", str(dish.get("name") or ""))
            .replace("{platform}", str(platform.get("name") or ""))
        )
        return Ok({**result, "summary": summary})

    @ui.action(
        id="ama_cook_search",
        label=tr("actions.cook_search.label", default="找菜谱"),
        icon="search",
        tone="default",
        order=44,
        refresh_context=False,
    )
    @plugin_entry(
        id="ama_cook_search",
        name=tr("entries.cook_search.name", default="找菜谱"),
        description=tr(
            "entries.cook_search.description",
            default=(
                "Match the bundled 食用手册 recipe catalog against selected "
                "ingredients and cookware in loose, strict, or survival mode."
            ),
        ),
        input_schema=COOK_SEARCH_SCHEMA,
        llm_result_fields=["summary"],
        timeout=15,
    )
    async def ama_cook_search(self, foods: Any = None, tool: Any = "", mode: Any = "loose", limit: Any = 160, **_):
        selected = [str(item) for item in foods] if isinstance(foods, (list, tuple)) else []
        try:
            max_results = int(limit)
        except (TypeError, ValueError):
            max_results = 160
        result = self._runtime.search_recipes(selected, str(tool or ""), str(mode or "loose"), max_results)
        count = int(result.get("count") or 0)
        summary = (
            self.i18n.t(
                "entries.cook_search.summary",
                default="Recipes you can cook: {count}.",
            ).replace("{count}", str(count))
        )
        return Ok({**result, "summary": summary})

    @ui.action(
        id="ama_cook_random",
        label=tr("actions.cook_random.label", default="随机一道"),
        icon="refresh",
        tone="primary",
        order=45,
        refresh_context=False,
    )
    @plugin_entry(
        id="ama_cook_random",
        name=tr("entries.cook_random.name", default="随机一道"),
        description=tr(
            "entries.cook_random.description",
            default="Return one random recipe from the bundled 食用手册 catalog.",
        ),
        input_schema=PULSE_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
    )
    async def ama_cook_random(self, **_):
        result = self._runtime.random_recipe()
        recipe = result.get("recipe") or {}
        summary = (
            self.i18n.t(
                "entries.cook_random.summary",
                default="Today's recipe: {name}.",
            ).replace("{name}", str(recipe.get("name") or ""))
        )
        return Ok({**result, "summary": summary})

    # ------------------------------------------------------------------
    # Theme packs (.amatheme)
    # ------------------------------------------------------------------

    def _themes_dir(self):
        return self.data_path("themes")

    async def _theme_library(self) -> list[dict[str, Any]]:
        themes = await asyncio.to_thread(list_themes, self._themes_dir())
        self._runtime.set_themes(themes)
        return themes

    @ui.action(
        id="ama_theme_list",
        label=tr("actions.theme_list.label", default="Theme library"),
        icon="refresh",
        tone="default",
        order=46,
        refresh_context=False,
    )
    @plugin_entry(
        id="ama_theme_list",
        name=tr("entries.theme_list.name", default="List theme packs"),
        description=tr(
            "entries.theme_list.description",
            default="List the installed .amatheme theme packs and which one is active.",
        ),
        input_schema=PULSE_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
        metadata={"agent_hidden": True},
    )
    async def ama_theme_list(self, **_):
        themes = await self._theme_library()
        return Ok({
            "ok": True,
            "themes": themes,
            "active_theme_id": self._runtime.active_theme_id,
            "count": len(themes),
            "max": MAX_THEMES,
            "summary": self.i18n.t(
                "entries.theme_list.summary",
                default="Installed themes: {count}/{max}.",
            ).replace("{count}", str(len(themes))).replace("{max}", str(MAX_THEMES)),
        })

    @ui.action(
        id="ama_theme_import",
        label=tr("actions.theme_import.label", default="Import theme pack"),
        icon="refresh",
        tone="primary",
        order=47,
        refresh_context=False,
    )
    @plugin_entry(
        id="ama_theme_import",
        name=tr("entries.theme_import.name", default="Import theme pack"),
        description=tr(
            "entries.theme_import.description",
            default="Validate and install a .amatheme theme pack from base64 bytes. Nothing in the archive is executed.",
        ),
        input_schema=THEME_IMPORT_SCHEMA,
        llm_result_fields=["summary"],
        timeout=20,
        metadata={"agent_hidden": True},
    )
    async def ama_theme_import(self, filename: Any = "", data: Any = "", **_):
        if not isinstance(data, str) or not data.strip():
            return Ok({
                "ok": False,
                "error": "empty_data",
                "summary": self.i18n.t("theme.importEmpty", default="The theme pack is empty."),
            })
        encoded = data.strip()
        if encoded.startswith("data:"):
            encoded = encoded.split(",", 1)[-1]
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            return Ok({
                "ok": False,
                "error": "bad_base64",
                "summary": self.i18n.t("theme.importBad", default="The theme pack is not valid base64."),
            })
        if len(raw) > MAX_ZIP_BYTES:
            return Ok({
                "ok": False,
                "error": "too_large",
                "summary": self.i18n.t("theme.importTooLarge", default="The theme pack is larger than 4 MB."),
            })
        try:
            meta = await asyncio.to_thread(install_pack, raw, self._themes_dir())
        except ThemeError as exc:
            return Ok({"ok": False, "error": "invalid_pack", "summary": str(exc)})
        except OSError as exc:
            self.logger.warning("Could not store theme pack: %s", exc)
            return Ok({
                "ok": False,
                "error": "store_failed",
                "summary": self.i18n.t("theme.error", default="The theme pack could not be stored."),
            })
        themes = await self._theme_library()
        name = str(meta.get("name") or meta.get("id") or "")
        return Ok({
            "ok": True,
            "theme": meta,
            "themes": themes,
            "active_theme_id": self._runtime.active_theme_id,
            "summary": self.i18n.t(
                "theme.imported",
                default="Imported theme \u201c{name}\u201d.",
            ).replace("{name}", name),
        })

    @ui.action(
        id="ama_theme_apply",
        label=tr("actions.theme_apply.label", default="Apply theme pack"),
        icon="refresh",
        tone="primary",
        order=48,
        refresh_context=True,
    )
    @plugin_entry(
        id="ama_theme_apply",
        name=tr("entries.theme_apply.name", default="Apply theme pack"),
        description=tr(
            "entries.theme_apply.description",
            default="Apply an installed theme pack (or clear it with an empty id) and return its tokens and image assets as data URLs.",
        ),
        input_schema=THEME_APPLY_SCHEMA,
        llm_result_fields=["summary"],
        timeout=20,
        metadata={"agent_hidden": True},
    )
    async def ama_theme_apply(self, theme_id: Any = "", **_):
        target = str(theme_id or "").strip()
        if not target:
            await asyncio.to_thread(write_active_theme, self.data_path(), "")
            self._runtime.set_active_theme("")
            return Ok({
                "ok": True,
                "theme": None,
                "active_theme_id": "",
                "themes": await self._theme_library(),
                "summary": self.i18n.t("theme.clearDone", default="Active theme cleared."),
            })
        try:
            theme = await asyncio.to_thread(load_theme, self._themes_dir(), target)
        except ThemeError as exc:
            return Ok({"ok": False, "error": "invalid_theme", "summary": str(exc)})
        await asyncio.to_thread(write_active_theme, self.data_path(), target)
        self._runtime.set_active_theme(target)
        name = str(theme.get("name") or target)
        return Ok({
            "ok": True,
            "theme": theme,
            "active_theme_id": target,
            "themes": await self._theme_library(),
            "summary": self.i18n.t(
                "theme.applied",
                default="Applied theme \u201c{name}\u201d.",
            ).replace("{name}", name),
        })

    @ui.action(
        id="ama_theme_delete",
        label=tr("actions.theme_delete.label", default="Delete theme pack"),
        icon="refresh",
        tone="default",
        order=49,
        refresh_context=False,
    )
    @plugin_entry(
        id="ama_theme_delete",
        name=tr("entries.theme_delete.name", default="Delete theme pack"),
        description=tr(
            "entries.theme_delete.description",
            default="Delete one installed theme pack; clearing the active theme if it was the deleted one.",
        ),
        input_schema=THEME_ID_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
        metadata={"agent_hidden": True},
    )
    async def ama_theme_delete(self, theme_id: Any = "", **_):
        target = str(theme_id or "").strip()
        try:
            await asyncio.to_thread(delete_theme, self._themes_dir(), target)
        except ThemeError as exc:
            return Ok({"ok": False, "error": "invalid_theme", "summary": str(exc)})
        except OSError as exc:
            self.logger.warning("Could not delete theme pack: %s", exc)
            return Ok({"ok": False, "error": "delete_failed", "summary": self.i18n.t("theme.error", default="The theme pack could not be deleted.")})
        if self._runtime.active_theme_id == target:
            await asyncio.to_thread(write_active_theme, self.data_path(), "")
            self._runtime.set_active_theme("")
        return Ok({
            "ok": True,
            "active_theme_id": self._runtime.active_theme_id,
            "themes": await self._theme_library(),
            "summary": self.i18n.t("theme.deleted", default="Theme deleted."),
        })

    @ui.action(
        id="ama_theme_export",
        label=tr("actions.theme_export.label", default="Export theme pack"),
        icon="refresh",
        tone="default",
        order=50,
        refresh_context=False,
    )
    @plugin_entry(
        id="ama_theme_export",
        name=tr("entries.theme_export.name", default="Export theme pack"),
        description=tr(
            "entries.theme_export.description",
            default="Rebuild a shareable .amatheme zip from an installed theme and return it as base64.",
        ),
        input_schema=THEME_ID_SCHEMA,
        llm_result_fields=["summary"],
        timeout=15,
        metadata={"agent_hidden": True},
    )
    async def ama_theme_export(self, theme_id: Any = "", **_):
        target = str(theme_id or "").strip()
        try:
            raw = await asyncio.to_thread(export_theme, self._themes_dir(), target)
        except ThemeError as exc:
            return Ok({"ok": False, "error": "invalid_theme", "summary": str(exc)})
        except OSError as exc:
            self.logger.warning("Could not export theme pack: %s", exc)
            return Ok({"ok": False, "error": "export_failed", "summary": self.i18n.t("theme.error", default="The theme pack could not be exported.")})
        size_kb = max(1, round(len(raw) / 1024))
        return Ok({
            "ok": True,
            "filename": f"{target}.amatheme",
            "data": base64.b64encode(raw).decode("ascii"),
            "size": len(raw),
            "summary": self.i18n.t(
                "theme.exported",
                default="Theme pack ready: {name} ({size} KB).",
            ).replace("{name}", target).replace("{size}", str(size_kb)),
        })

    # ------------------------------------------------------------------
    # Future integration surface
    # ------------------------------------------------------------------

    @plugin_entry(
        id="ama_system_contract",
        name=tr("entries.contract.name", default="Read system bridge contract"),
        description=tr(
            "entries.contract.description",
            default=(
                "Read the stable Ama Monster OS system-bridge contract (v1) used "
                "by the hosted plugin and reserved for the future built-in app."
            ),
        ),
        input_schema=CONTRACT_SCHEMA,
        llm_result_fields=["summary"],
        timeout=10,
    )
    async def ama_system_contract(self, **_):
        manifest = self._runtime.contract()
        summary = self.i18n.t(
            "entries.contract.summary",
            default="Ama Monster OS system bridge contract v1.0.0.",
        )
        return Ok({
            "summary": summary,
            "contract": manifest,
            "version": SHELL_DISPLAY_VERSION,
            "channel": SHELL_CHANNEL,
        })


__all__ = ["AmaMonsterOsPlugin"]
