import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_webui_json_matches_registered_private_apis(plugin_class):
    spec = json.loads((ROOT / "webui.json").read_text(encoding="utf-8"))
    assert spec["schema_version"] == 2
    assert "custom_pages" in spec["required_capabilities"]
    assert len(spec["pages"]) == 1

    page = spec["pages"][0]
    assert page["mode"] == "custom"
    entry = ROOT / page["entry"]
    assert entry.is_file()
    assert not entry.is_symlink()

    instance = plugin_class()
    instance.set_plugin_config({})
    apis = {
        comp["name"]: comp for comp in instance.get_components() if str(comp.get("type", "")).upper() == "API"
    }
    for binding_group in (page.get("queries", {}), page.get("actions", {})):
        for binding in binding_group.values():
            api_name = binding["api"]
            assert api_name in apis, f"Missing @API for {api_name}"
            meta = apis[api_name].get("metadata", {})
            assert meta.get("public") is False, f"{api_name} should remain private"


def test_panel_html_respects_csp_and_size():
    html_text = (ROOT / "webui" / "panel.html").read_text(encoding="utf-8")
    assert len(html_text.encode("utf-8")) < 512 * 1024
    assert not re.search(r"https?://", html_text), "Custom page HTML must not embed external URLs"
    assert "window.maibot" in html_text
    assert "--maibot-viewport-top" in html_text
