import asyncio
from types import SimpleNamespace

import pytest


class FakeAPI:
    def __init__(self, handlers):
        self.handlers = handlers
        self.calls = []

    async def get(self, name, version="1"):
        return name in self.handlers

    async def call(self, name, version="1", **kwargs):
        self.calls.append((name, kwargs))
        handler = self.handlers[name]
        if asyncio.iscoroutinefunction(handler):
            return await handler(**kwargs)
        return handler(**kwargs)


def envelope(data):
    return {"success": True, "result": {"schema_version": 1, "success": True, "data": data}}


@pytest.mark.asyncio
async def test_overview_handles_zero_and_partial_modules(plugin_class):
    plugin = plugin_class()
    plugin.set_plugin_config({"plugin": {"config_version": "0.1.0"}})
    plugin._set_context(SimpleNamespace(api=FakeAPI({})))

    empty = await plugin.webui_overview()
    assert empty["enabled"] is True
    assert all(not item["installed"] for item in empty["modules"].values())

    async def slow_insights(**kwargs):
        await asyncio.sleep(1.5)
        return envelope({})

    plugin.set_plugin_config({"plugin": {"config_version": "0.1.0"}, "module_timeout_seconds": 0.5})
    plugin._set_context(
        SimpleNamespace(
            api=FakeAPI(
                {
                    "zeyr.mai-day.panel_snapshot": lambda **kw: envelope(
                        {
                            "calendar_date": "2026-11-27",
                            "state": {"sleeping": False},
                            "events": [
                                {
                                    "kind": "shared",
                                    "calendar_date": "2026-11-27",
                                    "at": "2026-11-27T14:00:00",
                                    "text": "分享新闻",
                                }
                            ],
                            "frequency": [{"stream_id": "s1", "current": 0.0}],
                            "share_window": {"allowed": True, "reason": "open"},
                        }
                    ),
                    "zeyr.mai-calendar.panel_snapshot": lambda **kw: envelope(
                        {
                            "today": "2026-11-27",
                            "todos": [
                                {
                                    "status": "open",
                                    "start": "2026-11-27T19:00:00+08:00",
                                    "text": "打游戏",
                                    "owner_type": "mutual",
                                }
                            ],
                        }
                    ),
                    "zeyr.mai-circle.panel_snapshot": lambda **kw: envelope(
                        {"people": [{"user_id": "1001", "name": "阿云"}]}
                    ),
                    "zeyr.mai-insights.panel_snapshot": slow_insights,
                }
            )
        )
    )
    partial = await plugin.webui_overview()
    assert partial["modules"]["day"]["ok"] is True
    assert partial["modules"]["calendar"]["ok"] is True
    assert partial["modules"]["circle"]["ok"] is True
    assert partial["modules"]["insights"]["installed"] is True
    assert partial["modules"]["insights"]["ok"] is False
    assert partial["modules"]["profile"]["installed"] is False
    assert partial["links"]["user_labels"] == {"1001": "阿云"}
    assert len(partial["links"]["day_pins"]) == 2


@pytest.mark.asyncio
async def test_actions_forward_and_raise_on_errors(plugin_class):
    plugin = plugin_class()
    plugin.set_plugin_config({"plugin": {"config_version": "0.1.0"}})
    api = FakeAPI(
        {
            "zeyr.mai-day.panel_action": lambda action, payload: envelope({"action": action, **payload}),
            "zeyr.mai-calendar.panel_action": lambda action, payload: {
                "success": True,
                "result": {"schema_version": 1, "success": False, "error": "冲突"},
            },
        }
    )
    plugin._set_context(SimpleNamespace(api=api))

    res = await plugin.webui_day_wake(minutes=30)
    assert res["ok"] is True
    assert res["data"]["minutes"] == 30

    with pytest.raises(ValueError, match="冲突"):
        await plugin.webui_calendar_add_todo(owner_type="self", text="开会")

    with pytest.raises(ValueError, match="未安装"):
        await plugin.webui_profile_reset_clarity()
