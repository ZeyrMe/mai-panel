from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_panel import FakeAPI, envelope


@pytest.mark.parametrize("wrapped", [False, True])
async def test_reminder_targets_are_explicit_and_never_expose_group_senders(plugin_class, wrapped):
    plugin = plugin_class()
    plugin.set_plugin_config({})
    group = {"platform": "qq", "stream_id": "group", "group_id": "9", "group_name": "测试群", "user_id": "7"}
    private = {"platform": "qq", "session_id": "private", "user_id": "8", "user_nickname": "朋友"}
    duplicate = {**private, "session_id": "duplicate"}
    rows = [
        group,
        private,
        duplicate,
        duplicate,
        {**private, "is_group_session": True, "session_id": "invalid"},
        None,
        {},
    ]
    chat = SimpleNamespace(
        get_all_streams=AsyncMock(return_value={"success": True, "streams": rows} if wrapped else rows)
    )
    api = FakeAPI({"zeyr.mai-calendar.panel_action": lambda action, payload: envelope(payload)})
    plugin._set_context(SimpleNamespace(chat=chat, api=api))
    await plugin.webui_overview()
    chat.get_all_streams.assert_not_awaited()
    targets = (await plugin.webui_calendar_targets())["targets"]
    chat.get_all_streams.assert_awaited_once_with(platform="all_platforms")
    assert {row["stream_id"] for row in targets} == {"group", "private"}
    assert any("测试群" in row["label"] and "7" not in str(row) for row in targets)
    assert any("朋友" in row["label"] and row["user_id"] == "8" for row in targets)
    response = await plugin.webui_calendar_add_todo("self", "跑步", start="明天 08:00", stream_id="private")
    assert response["data"]["stream_id"] == "private" and response["data"]["start"] == "明天 08:00"
    with pytest.raises(ValueError, match="私聊"):
        await plugin.webui_calendar_add_todo("other", "早起", stream_id="private", target_user_id="99")
    with pytest.raises(ValueError, match="会话"):
        await plugin.webui_calendar_add_todo("self", "早起", stream_id="missing")
    chat.get_all_streams.side_effect = TimeoutError
    with pytest.raises(ValueError, match="会话"):
        await plugin.webui_calendar_targets()
    response = await plugin.webui_calendar_add_todo("self", "早起")
    assert not response["data"].get("stream_id")
    plugin.config.enabled = False
    with pytest.raises(ValueError, match="停用"):
        await plugin.webui_calendar_targets()


@pytest.mark.parametrize("unwrapped", [False, True])
async def test_host_names_cache_manual_priority_and_group_scope_matrix(plugin_class, unwrapped):
    p = plugin_class()
    p.set_plugin_config({"plugin": {"config_version": "0.1.0"}})
    scope = {"mode": "all", "groups": [], "users": [], "exclude": []}
    datasets = {
        "circle": {
            "enabled": True,
            "scope_summary": scope,
            "people": [
                {"platform": "qq", "user_id": "101", "name": "手动称呼"},
                {"platform": "qq", "user_id": "102", "name": "102"},
            ],
            "group_sets": [{"name": "熟人群", "members": ["group:201"]}],
        },
        "calendar": {
            "enabled": True,
            "scope_summary": {**scope, "mode": "whitelist", "groups": ["@set:熟人群"]},
            "todos": [{"target_user_id": "102"}],
        },
        "insights": {
            "enabled": True,
            "scope_summary": scope,
            "observe_groups": [{"group": "group:202"}],
            "targets": [{"chat": "group:201"}],
        },
        "profile": {
            "enabled": True,
            "scope_summary": {**scope, "exclude": ["group:201"]},
            "clarity": [{"user_id": "102"}],
        },
        "day": {"enabled": True, "scope_summary": scope},
    }
    api = FakeAPI(
        {
            f"zeyr.mai-{name}.panel_snapshot": lambda data=data, **kw: envelope(data)
            for name, data in datasets.items()
        }
    )
    person = SimpleNamespace(
        get_id=AsyncMock(return_value={"success": True, "person_id": "internal"}),
        get_value=AsyncMock(return_value={"success": True, "value": "宿主昵称"}),
    )
    chat = SimpleNamespace(
        get_group_streams=AsyncMock(
            return_value={
                "success": True,
                "streams": [
                    {"group_id": "201", "group_name": "真实群名"},
                    {"group_id": "202", "group_name": "观察会话"},
                ],
            }
        )
    )
    p._set_context(SimpleNamespace(api=api, person=person, chat=chat))
    if unwrapped:
        from maibot_sdk.context import PluginContext

        person.get_id.return_value = PluginContext._normalize_capability_result(
            "person.get_id", person.get_id.return_value
        )
        person.get_value.return_value = PluginContext._normalize_capability_result(
            "person.get_value", person.get_value.return_value
        )
        chat.get_group_streams.return_value = PluginContext._normalize_capability_result(
            "chat.get_group_streams", chat.get_group_streams.return_value
        )
    data = await p.webui_overview()
    assert data["links"]["person_labels"] == {"qq:101": "手动称呼", "qq:102": "宿主昵称"}
    assert data["modules"]["circle"]["data"]["people"][1]["display_name"] == "宿主昵称"
    groups = {row["group_id"]: row for row in data["links"]["group_roles"]}
    assert groups["201"]["name"] == "真实群名"
    assert groups["201"]["modules"]["calendar"] == "生效"
    assert groups["201"]["modules"]["insights"] == "接收分享"
    assert groups["201"]["modules"]["profile"] == "排除"
    assert groups["202"]["modules"]["calendar"] == "排除"
    assert groups["202"]["modules"]["insights"] == "观察采集"
    assert groups["202"]["modules"]["day"] == "仅静音采集"
    await p.webui_overview()
    person.get_id.assert_awaited_once()
    chat.get_group_streams.assert_awaited_once()


async def test_group_scope_overrides_and_new_panel_actions(plugin_class):
    p = plugin_class()
    p.set_plugin_config({"plugin": {"config_version": "0.1.0"}})
    api = FakeAPI(
        {
            "zeyr.mai-insights.panel_snapshot": lambda **kw: envelope(
                {
                    "enabled": True,
                    "scope_summary": {"mode": "all", "groups": [], "users": [], "exclude": []},
                    "scope_overrides": {"qq:group:301": "exclude"},
                    "observe_groups": [],
                    "targets": [],
                }
            ),
            "zeyr.mai-calendar.panel_snapshot": lambda **kw: envelope(
                {
                    "enabled": True,
                    "scope_summary": {"mode": "whitelist", "groups": [], "users": [], "exclude": []},
                    "scope_overrides": {"qq:group:301": "include"},
                }
            ),
            "zeyr.mai-insights.panel_action": lambda action, payload: envelope({"action": action, **payload}),
            "zeyr.mai-day.panel_action": lambda action, payload: envelope({"action": action, **payload}),
            "zeyr.mai-calendar.panel_action": lambda action, payload: envelope({"action": action, **payload}),
        }
    )
    p._set_context(SimpleNamespace(api=api))
    data = await p.webui_overview()
    groups = {row["group_id"]: row for row in data["links"]["group_roles"]}
    assert groups["301"]["modules"]["insights"] == "排除"
    assert groups["301"]["modules"]["calendar"] == "生效"

    role_res = await p.webui_group_set_role(
        module="insights", group_id="301", observe=True, share_target=False, scope_rule="include"
    )
    assert role_res["data"]["observe"] is True
    assert role_res["data"]["scope_rule"] == "include"

    sched_res = await p.webui_day_save_schedule(
        preset="relaxed",
        week_template_json='{"weekdays":[{"start":"10:00","end":"22:00","title":"宅","flexibility":"open","sleeping":false}],"weekend":[]}',
        daily_polish_enabled=True,
    )
    assert sched_res["data"]["preset"] == "relaxed"
    assert sched_res["data"]["week_template"]["weekdays"][0]["title"] == "宅"

    ev_res = await p.webui_calendar_upsert_event(title="测试生日", date="2000-01-01", calendar="lunar")
    assert ev_res["data"]["calendar"] == "lunar"

    feed_res = await p.webui_insights_upsert_feed(id="demo", url="https://example.com/rss.xml", tags=["tech"])
    assert feed_res["data"]["url"] == "https://example.com/rss.xml"


async def test_directory_failure_keeps_ids_and_never_labels_unknown_scope_active(plugin_class):
    p = plugin_class()
    p.set_plugin_config({"plugin": {"config_version": "0.1.0"}})
    p._set_context(
        SimpleNamespace(
            api=FakeAPI(
                {
                    "zeyr.mai-circle.panel_snapshot": lambda **kw: envelope(
                        {
                            "people": [{"user_id": "101"}],
                            "group_sets": [{"name": "test", "members": ["group:201"]}],
                            "scope_summary": {"mode": "whitelist", "groups": ["@set:missing"]},
                        }
                    )
                }
            )
        )
    )
    data = await p.webui_overview()
    assert data["modules"]["circle"]["data"]["people"][0]["display_name"] == "101"
    assert data["links"]["group_roles"][0]["modules"]["circle"] == "引用待解析"


async def test_story_actions_forward_typed_payloads(plugin_class):
    p = plugin_class()
    p.set_plugin_config({"plugin": {"config_version": "0.1.0"}})
    api = FakeAPI({"zeyr.mai-day.panel_action": lambda action, payload: envelope(payload)})
    p._set_context(SimpleNamespace(api=api))
    assert (await p.webui_day_save_story("block", "经过"))["data"]["summary"] == "经过"
    assert (await p.webui_day_generate_story("block"))["ok"]
    assert api.calls[-1][1] == {"action": "generate_story", "payload": {"block_id": "block"}}


@pytest.mark.parametrize("rule", ["include", "exclude", "inherit"])
@pytest.mark.parametrize("observe", [True, False])
async def test_observation_toggle_keeps_current_day_scope(plugin_class, rule, observe):
    plugin = plugin_class()
    plugin.set_plugin_config({})
    overrides = {"qq:group:301": "exclude"}
    if rule != "inherit":
        overrides["other:group:301"] = rule
    api = FakeAPI(
        {
            "zeyr.mai-day.panel_snapshot": lambda: envelope({"scope_overrides": overrides}),
            "zeyr.mai-day.panel_action": lambda action, payload: envelope(payload),
        }
    )
    plugin._set_context(SimpleNamespace(api=api))
    await plugin.webui_group_set_role("day", "301", platform="other", observe=observe)
    assert api.calls[-1][1] == {
        "action": "set_group_scope",
        "payload": {"platform": "other", "group_id": "301", "observation": observe, "rule": rule},
    }


async def test_day_scope_unavailable_stops_toggle_but_allows_explicit_choice(plugin_class):
    plugin = plugin_class()
    plugin.set_plugin_config({})
    api = FakeAPI({"zeyr.mai-day.panel_action": lambda action, payload: envelope(payload)})
    plugin._set_context(SimpleNamespace(api=api))
    with pytest.raises(ValueError, match="作息生效规则"):
        await plugin.webui_group_set_role("day", "301", observe=True)
    assert not api.calls
    response = await plugin.webui_group_set_role("day", "301", scope_rule="inherit", observe=False)
    assert response["data"]["rule"] == "inherit"
    assert response["data"]["observation"] is False
