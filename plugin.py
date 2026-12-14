"""Aggregation BFF plugin for the zeyr MaiBot plugin ecosystem WebUI."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from maibot_sdk import API, MaiBotPlugin

from .config_models import Config
from .directory import DirectoryMixin

MODULES = {
    "day": "zeyr.mai-day",
    "calendar": "zeyr.mai-calendar",
    "insights": "zeyr.mai-insights",
    "circle": "zeyr.mai-circle",
    "profile": "zeyr.mai-profile",
    "extract": "zeyr.deep-extract",
}


def unwrap_api_envelope(payload: Any) -> tuple[bool, Any, str]:
    """Unwrap nested host/plugin API response envelopes into (ok, data, error)."""
    current = payload
    while isinstance(current, dict) and "result" in current and "schema_version" not in current:
        if not current.get("success", True):
            return False, None, str(current.get("error") or "宿主 API 调用失败")
        current = current.get("result")
    if not isinstance(current, dict):
        return False, None, "插件返回格式无效"
    if not current.get("success", False):
        return False, None, str(current.get("error") or "插件调用失败")
    return True, current.get("data"), ""


class Plugin(DirectoryMixin, MaiBotPlugin):
    """Aggregate panel snapshots and forward typed actions to installed sibling plugins."""

    config_model = Config

    async def on_load(self) -> None:
        self.ctx.logger.info("麦麦生活台已加载")

    async def on_unload(self) -> None:
        return None

    async def on_config_update(self, scope: str, config_data: dict[str, Any], version: str) -> None:
        return None

    async def _probe_module(self, module: str, api_name: str, **kwargs: Any) -> dict[str, Any]:
        plugin_id = MODULES[module]
        full_name = f"{plugin_id}.{api_name}"
        started = time.perf_counter()
        try:
            async with asyncio.timeout(self.config.module_timeout_seconds):
                available = await self.ctx.api.get(full_name, version="1")
                if not available:
                    return {
                        "module": module,
                        "plugin_id": plugin_id,
                        "installed": False,
                        "ok": False,
                        "data": None,
                        "error": "",
                        "latency_ms": int((time.perf_counter() - started) * 1000),
                    }
                raw = await self.ctx.api.call(full_name, version="1", **kwargs)
        except TimeoutError:
            return {
                "module": module,
                "plugin_id": plugin_id,
                "installed": True,
                "ok": False,
                "data": None,
                "error": "响应超时",
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
        except Exception as exc:
            return {
                "module": module,
                "plugin_id": plugin_id,
                "installed": True,
                "ok": False,
                "data": None,
                "error": str(exc) or type(exc).__name__,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
        ok, data, error = unwrap_api_envelope(raw)
        return {
            "module": module,
            "plugin_id": plugin_id,
            "installed": True,
            "ok": ok,
            "data": data if ok else None,
            "error": error,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    async def _forward_action(
        self, module: str, action: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if not self.config.enabled:
            raise ValueError("麦麦生活台当前已停用")
        plugin_id = MODULES[module]
        full_name = f"{plugin_id}.panel_action"
        timeout_sec = max(self.config.module_timeout_seconds, 6.0 if action == "sync_holidays" else 3.0)
        async with asyncio.timeout(timeout_sec):
            if not await self.ctx.api.get(full_name, version="1"):
                raise ValueError(f"未安装或未启用 {plugin_id}，请同时检查宿主联动补丁")
            raw = await self.ctx.api.call(full_name, version="1", action=action, payload=payload or {})
        ok, data, error = unwrap_api_envelope(raw)
        if not ok:
            raise ValueError(error or "操作执行失败")
        return {"ok": True, "module": module, "action": action, "data": data}

    @staticmethod
    def _enrich_overview(modules: dict[str, dict[str, Any]]) -> dict[str, Any]:
        """Compute cross-plugin links (friendly user labels, today pins, sleep frequency map)."""
        user_labels: dict[str, str] = {}
        circle_data = (modules.get("circle") or {}).get("data") or {}
        for person in circle_data.get("people") or []:
            uid = str(person.get("user_id") or "")
            name = str(person.get("name") or "")
            if uid and name and name != uid:
                user_labels[uid] = name

        day_data = (modules.get("day") or {}).get("data") or {}
        calendar_data = (modules.get("calendar") or {}).get("data") or {}
        insights_data = (modules.get("insights") or {}).get("data") or {}

        today_key = str(day_data.get("calendar_date") or calendar_data.get("today") or "")
        day_pins: list[dict[str, str]] = []
        for todo in calendar_data.get("todos") or []:
            if todo.get("status") != "open":
                continue
            start = str(todo.get("start") or "")
            if today_key and start.startswith(today_key):
                day_pins.append(
                    {
                        "kind": "todo",
                        "time": start[11:16],
                        "title": str(todo.get("text") or ""),
                        "tag": str(todo.get("owner_type") or "self"),
                    }
                )
        for ev in day_data.get("events") or []:
            if ev.get("kind") == "shared" and (not today_key or ev.get("calendar_date") == today_key):
                day_pins.append(
                    {
                        "kind": "shared",
                        "time": str(ev.get("at") or "")[11:16],
                        "title": str(ev.get("text") or ""),
                        "tag": "见闻",
                    }
                )

        sleeping = bool((day_data.get("state") or {}).get("sleeping"))
        sleep_streams = {
            row.get("stream_id"): float(row.get("current", 0.0))
            for row in (day_data.get("frequency") or [])
            if row.get("stream_id")
        }
        return {
            "user_labels": user_labels,
            "day_pins": day_pins,
            "day_sleeping": sleeping,
            "day_share_window": day_data.get("share_window"),
            "sleep_streams": sleep_streams,
            "insights_running": any((insights_data.get("jobs") or {}).values()),
        }

    @API("webui_overview", public=False, version="1")
    async def webui_overview(self, month: str = "", **kwargs: Any) -> dict[str, Any]:
        if not self.config.enabled:
            return {"enabled": False, "modules": {}, "links": {}}
        results = await asyncio.gather(
            self._probe_module("day", "panel_snapshot"),
            self._probe_module("calendar", "panel_snapshot", month=month, limit=self.config.todos_limit),
            self._probe_module("insights", "panel_snapshot", limit=self.config.insights_limit),
            self._probe_module("circle", "panel_snapshot"),
            self._probe_module("profile", "panel_snapshot"),
            self._probe_module("extract", "panel_snapshot"),
        )
        modules = {item["module"]: item for item in results}
        links = self._enrich_overview(modules)
        await self.enrich_directory(modules, links)
        return {
            "enabled": True,
            "generated_at": time.time(),
            "modules": modules,
            "links": links,
        }

    @API("webui_calendar_month", public=False, version="1")
    async def webui_calendar_month(self, month: str, **kwargs: Any) -> dict[str, Any]:
        if not self.config.enabled:
            raise ValueError("麦麦生活台当前已停用")
        probe = await self._probe_module(
            "calendar", "panel_snapshot", month=month, limit=self.config.todos_limit
        )
        if not probe["installed"]:
            raise ValueError("未安装麦记插件")
        if not probe["ok"]:
            raise ValueError(probe["error"] or "加载月份失败")
        return probe["data"]

    @API("webui_profile_probe", public=False, version="1")
    async def webui_profile_probe(self, topic: str, **kwargs: Any) -> dict[str, Any]:
        if not self.config.enabled:
            raise ValueError("麦麦生活台当前已停用")
        probe = await self._probe_module("profile", "panel_snapshot", topic=topic)
        if not probe["installed"]:
            raise ValueError("未安装麦设插件")
        if not probe["ok"]:
            raise ValueError(probe["error"] or "试查失败")
        return probe["data"]

    @API("webui_check_conflict", public=False, version="1")
    async def webui_check_conflict(self, start: str, end: str = "", **kwargs: Any) -> dict[str, Any]:
        res = await self._forward_action("calendar", "check_conflict", {"start": start, "end": end})
        return res["data"]

    @API("webui_day_wake", public=False, version="1")
    async def webui_day_wake(self, minutes: int | None = None, **kwargs: Any) -> dict[str, Any]:
        payload = {"minutes": minutes} if minutes is not None else {}
        return await self._forward_action("day", "wake_now", payload)

    @API("webui_day_replan", public=False, version="1")
    async def webui_day_replan(self, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("day", "replan_future")

    @API("webui_day_add_manual", public=False, version="1")
    async def webui_day_add_manual(
        self,
        start: str,
        end: str,
        title: str,
        flexibility: str = "locked",
        day: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        return await self._forward_action(
            "day",
            "add_manual",
            {"start": start, "end": end, "title": title, "flexibility": flexibility, "day": day},
        )

    @API("webui_day_add_note", public=False, version="1")
    async def webui_day_add_note(self, text: str, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("day", "add_note", {"text": text})

    @API("webui_day_save_story", public=False, version="1")
    async def webui_day_save_story(self, block_id: str, summary: str, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("day", "save_story", {"block_id": block_id, "summary": summary})

    @API("webui_day_generate_story", public=False, version="1")
    async def webui_day_generate_story(self, block_id: str, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("day", "generate_story", {"block_id": block_id})

    @API("webui_calendar_targets", public=False, version="1")
    async def webui_calendar_targets(self, **kwargs: Any) -> dict[str, Any]:
        return {"targets": await self.reminder_targets()}

    @API("webui_calendar_add_todo", public=False, version="1")
    async def webui_calendar_add_todo(
        self,
        owner_type: str,
        text: str,
        start: str = "",
        end: str = "",
        flexibility: str = "soft",
        remind_days: int = 0,
        target_user_id: str = "",
        repeat: str = "none",
        repeat_count: int = 1,
        stream_id: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        if repeat not in ("none", "daily", "weekly", "monthly"):
            raise ValueError("重复周期无效")
        if (
            type(repeat_count) is not int
            or not (1 <= repeat_count <= 12)
            or (repeat == "none") != (repeat_count == 1)
        ):
            raise ValueError("单次待办次数为 1，重复待办需填写 2 至 12 次（含首次）")
        if stream_id:
            targets = await self.reminder_targets()
            target = next((row for row in targets if row["stream_id"] == stream_id), None)
            if not target:
                raise ValueError("目标会话不可用，请重新打开新增待办并选择会话")
            if target["user_id"] and target_user_id and target["user_id"] != target_user_id:
                raise ValueError("私聊会话与提醒对象不一致")
        return await self._forward_action(
            "calendar",
            "add_todo",
            {
                "owner_type": owner_type,
                "text": text,
                "start": start,
                "end": end,
                "flexibility": flexibility,
                "remind_days": remind_days,
                "target_user_id": target_user_id,
                "stream_id": stream_id,
                "repeat": repeat,
                "repeat_count": repeat_count,
            },
        )

    @API("webui_calendar_export_ical", public=False, version="1")
    async def webui_calendar_export_ical(self, **kwargs: Any) -> dict[str, Any]:
        response = await self._forward_action("calendar", "export_ical")
        return response["data"]

    @API("webui_calendar_update_todo", public=False, version="1")
    async def webui_calendar_update_todo(self, op: str, todo_id: str, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("calendar", f"{op}_todo", {"todo_id": todo_id})

    @API("webui_calendar_cleanup", public=False, version="1")
    async def webui_calendar_cleanup(self, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("calendar", "cleanup_todos")

    @API("webui_calendar_sync_holidays", public=False, version="1")
    async def webui_calendar_sync_holidays(self, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("calendar", "sync_holidays")

    @API("webui_insights_collect", public=False, version="1")
    async def webui_insights_collect(self, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("insights", "collect_now")

    @API("webui_insights_digest", public=False, version="1")
    async def webui_insights_digest(self, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("insights", "digest_now")

    @API("webui_insights_clear_cooldowns", public=False, version="1")
    async def webui_insights_clear_cooldowns(self, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("insights", "clear_cooldowns")

    @API("webui_circle_upsert_person", public=False, version="1")
    async def webui_circle_upsert_person(
        self,
        user_id: str,
        platform: str = "qq",
        name: str = "",
        tags: list[str] | None = None,
        custom_note: str = "",
        is_bot: bool = False,
        owner_name: str = "",
        bot_role: str = "",
        persona_master: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return await self._forward_action(
            "circle",
            "upsert_person",
            {
                "platform": platform,
                "user_id": user_id,
                "name": name,
                "tags": tags or [],
                "custom_note": custom_note,
                "is_bot": is_bot,
                "owner_name": owner_name,
                "bot_role": bot_role,
                "persona_master": persona_master,
            },
        )

    @API("webui_circle_delete_person", public=False, version="1")
    async def webui_circle_delete_person(
        self, user_id: str, platform: str = "qq", **kwargs: Any
    ) -> dict[str, Any]:
        return await self._forward_action(
            "circle", "delete_person", {"platform": platform, "user_id": user_id}
        )

    @API("webui_circle_reset_affinity", public=False, version="1")
    async def webui_circle_reset_affinity(
        self, all: bool = False, platform: str = "qq", user_id: str = "", **kwargs: Any
    ) -> dict[str, Any]:
        return await self._forward_action(
            "circle", "reset_affinity", {"all": all, "platform": platform, "user_id": user_id}
        )

    @API("webui_profile_reset_clarity", public=False, version="1")
    async def webui_profile_reset_clarity(self, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("profile", "reset_clarity")

    @API("webui_group_set_role", public=False, version="1")
    async def webui_group_set_role(
        self,
        module: str,
        group_id: str,
        platform: str = "qq",
        scope_rule: str = "",
        observe: bool | None = None,
        share_target: bool | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        if module not in MODULES or module == "extract":
            raise ValueError("未知模块")
        if module == "insights" and (observe is not None or share_target is not None):
            payload: dict[str, Any] = {"platform": platform, "group_id": group_id}
            if scope_rule:
                payload["scope_rule"] = scope_rule
            if observe is not None:
                payload["observe"] = observe
            if share_target is not None:
                payload["share_target"] = share_target
            return await self._forward_action("insights", "set_group_role", payload)
        if module == "day":
            if observe is not None and not scope_rule:
                if not self.config.enabled:
                    raise ValueError("麦麦生活台当前已停用")
                probe = await self._probe_module("day", "panel_snapshot")
                snapshot = probe["data"]
                overrides = snapshot.get("scope_overrides") if isinstance(snapshot, dict) else None
                if not isinstance(overrides, dict):
                    raise ValueError("无法读取作息生效规则，请刷新后重试")
                key = f"{platform.strip() or 'qq'}:group:{group_id.strip()}"
                scope_rule = overrides.get(key, "inherit")
            payload = {"platform": platform, "group_id": group_id, "rule": scope_rule or "inherit"}
            if observe is not None:
                payload["observation"] = observe
            return await self._forward_action("day", "set_group_scope", payload)
        return await self._forward_action(
            module,
            "set_group_scope",
            {"platform": platform, "group_id": group_id, "rule": scope_rule or "inherit"},
        )

    @API("webui_day_save_schedule", public=False, version="1")
    async def webui_day_save_schedule(
        self,
        preset: str = "",
        week_template_json: str = "",
        reset_template: bool = False,
        daily_polish_enabled: bool | None = None,
        story_backfill_enabled: bool | None = None,
        replan_today: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "reset_template": bool(reset_template),
            "replan_today": bool(replan_today),
        }
        if preset:
            payload["preset"] = preset
        if week_template_json.strip():
            parsed = json.loads(week_template_json)
            if not isinstance(parsed, dict):
                raise ValueError("作息模板格式须为 JSON 对象")
            payload["week_template"] = parsed
        if daily_polish_enabled is not None:
            payload["daily_polish_enabled"] = bool(daily_polish_enabled)
        if story_backfill_enabled is not None:
            payload["story_backfill_enabled"] = bool(story_backfill_enabled)
        return await self._forward_action("day", "save_schedule", payload)

    @API("webui_calendar_upsert_event", public=False, version="1")
    async def webui_calendar_upsert_event(
        self,
        title: str,
        date: str,
        id: str = "",
        kind: str = "birthday",
        calendar: str = "solar",
        leap_month: bool = False,
        yearly: bool = True,
        reminder_days: int = 7,
        note: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        return await self._forward_action(
            "calendar",
            "upsert_event",
            {
                "id": id,
                "title": title,
                "date": date,
                "kind": kind,
                "calendar": calendar,
                "leap_month": leap_month,
                "yearly": yearly,
                "reminder_days": reminder_days,
                "note": note,
            },
        )

    @API("webui_calendar_delete_event", public=False, version="1")
    async def webui_calendar_delete_event(self, id: str, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("calendar", "delete_event", {"id": id})

    @API("webui_insights_upsert_feed", public=False, version="1")
    async def webui_insights_upsert_feed(
        self,
        url: str = "",
        id: str = "",
        source_key: str = "",
        tags: list[str] | None = None,
        enabled: bool = True,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return await self._forward_action(
            "insights",
            "upsert_feed",
            {
                "source_key": source_key,
                "id": id,
                "url": url,
                "tags": tags or ["default"],
                "enabled": enabled,
            },
        )

    @API("webui_insights_delete_feed", public=False, version="1")
    async def webui_insights_delete_feed(self, source_key: str, **kwargs: Any) -> dict[str, Any]:
        return await self._forward_action("insights", "delete_feed", {"source_key": source_key})


def create_plugin() -> Plugin:
    return Plugin()
