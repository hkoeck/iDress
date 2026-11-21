import importlib.util
import json
from pathlib import Path

from app.models import Category, Pattern

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
COLOR_KEYS = {"white", "light_gray", "gray", "black", "red", "orange", "yellow", "green",
              "teal", "blue", "navy", "violet", "pink", "brown", "multi"}


def load_samples() -> dict:
    spec = importlib.util.spec_from_file_location("fetch_samples", SCRIPTS / "fetch_samples.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SAMPLES


def test_every_sample_has_valid_expectations():
    expected = json.loads((SCRIPTS / "samples_expected.json").read_text())
    expected.pop("_doc")
    assert set(expected) == set(load_samples())
    for name, entry in expected.items():
        assert {Category(c) for c in entry["category"]}, name
        assert {Pattern(p) for p in entry["pattern"]}, name
        assert set(entry["main_color"]) <= COLOR_KEYS, name
        for field in ("warmth", "formality"):
            low, high = entry[field]
            assert 1 <= low <= high <= 5, (name, field)


def test_demo_wardrobes_use_every_sample_once():
    spec = importlib.util.spec_from_file_location("seed_demo", SCRIPTS / "seed_demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assigned = [name for names in module.WARDROBES.values() for name in names]
    assert len(assigned) == len(set(assigned))
    assert set(assigned) == set(load_samples())
    for person, favourites in module.FAVOURITES.items():
        assert set(favourites) <= set(module.WARDROBES[person])
