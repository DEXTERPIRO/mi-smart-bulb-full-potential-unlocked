"""Mock unit tests for SQLite PresetStore."""

from pathlib import Path
import pytest

from mi_ambient.services.presets import DEFAULT_PRESETS, PresetStore


def test_seeds_eight_defaults_and_survives_reopen(tmp_path: Path):
    db = tmp_path / "presets.db"
    store = PresetStore(db_path=db)
    presets = store.list_presets()
    assert len(presets) == 8
    assert len(DEFAULT_PRESETS) == 8

    # Reopen should not duplicate defaults
    reopened = PresetStore(db_path=db)
    assert len(reopened.list_presets()) == 8


def test_create_rename_delete_survives_restart(tmp_path: Path):
    db = tmp_path / "presets.db"
    store = PresetStore(db_path=db)

    created = store.create_preset(
        name="Late Coding",
        mode="rgb",
        brightness=40,
        color_temp=3000,
        rgb=(30, 144, 255),
    )
    assert created.name == "Late Coding"

    # Duplicate name rejected
    with pytest.raises(ValueError):
        store.create_preset("Late Coding", "ct", 50, 4000, (255, 255, 255))

    store.rename_preset(created.id, "Deep Focus")

    # Reopen simulates app restart
    reopened = PresetStore(db_path=db)
    names = [p.name for p in reopened.list_presets()]
    assert "Deep Focus" in names
    assert "Late Coding" not in names

    reopened.delete_preset(created.id)
    assert all(p.id != created.id for p in PresetStore(db_path=db).list_presets())
