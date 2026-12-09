from unremarkable import config


def test_defaults_have_dashboard_keys():
    assert config.DEFAULTS["headlines"]["max_age_hours"] == 3
    assert config.DEFAULTS["comic"]["sources"][:3] == ["warandpeas", "pdl", "theycantalk"]
    assert config.DEFAULTS["calendar"]["week_start"] == 6
    assert config.DEFAULTS["clock"] == {"waveform": "A2", "clean_minutes": 15,
                                        "tick_on_battery": True}


def test_merge_keeps_sibling_defaults():
    cfg = config.merge(config.DEFAULTS, {"calendar": {"days_ahead": 5}})
    assert cfg["calendar"]["days_ahead"] == 5 and cfg["calendar"]["week_start"] == 6