"""v3.0 battery refresh: tick_on_battery as minutes (0 = never, 1 = every minute)."""

import copy
import json

from unremarkable import demo, render


def _render_with_minutes(tmp_path, minutes):
    ctx = demo.collect(base=tmp_path, battery=None, at=None)
    ctx["cfg"] = copy.deepcopy(ctx["cfg"])  # don't leak into the shared DEMO_CONFIG
    ctx["cfg"]["clock"]["tick_on_battery"] = minutes
    render.render(ctx, tmp_path)
    return json.loads((tmp_path / "clock.json").read_text())


def test_render_true_means_every_minute(tmp_path):
    cj = _render_with_minutes(tmp_path, True)
    assert cj["tick_battery_minutes"] == 1
    assert cj["tick_on_battery"] is True  # bool kept for back-compat


def test_render_false_means_never(tmp_path):
    cj = _render_with_minutes(tmp_path, False)
    assert cj["tick_battery_minutes"] == 0
    assert cj["tick_on_battery"] is False


def test_render_minutes_value(tmp_path):
    cj = _render_with_minutes(tmp_path, 15)
    assert cj["tick_battery_minutes"] == 15
    assert cj["tick_on_battery"] is True  # present for back-compat readers
