import re
from pathlib import Path

SOURCE = (Path(__file__).resolve().parent.parent / "static" / "i18n.js").read_text()


def keys(block: str) -> list[str]:
    start = SOURCE.index(f"  {block}: {{")
    end = SOURCE.index("\n  },", start)
    return re.findall(r'"([\w.\-]+)":', SOURCE[start:end])


def test_both_languages_have_the_same_keys_once():
    de, en = keys("de"), keys("en")
    assert len(de) == len(set(de)), "duplicate German keys"
    assert len(en) == len(set(en)), "duplicate English keys"
    assert set(de) == set(en), set(de) ^ set(en)


def test_push_hint_points_to_the_profile_field():
    source = (Path(__file__).resolve().parent.parent / "static" / "i18n.js").read_text()
    assert "IDRESS_MORNING_AT" not in source
    assert "bei „Morgen-Vorschlag um“" in source and "under “Morning suggestion at”" in source
