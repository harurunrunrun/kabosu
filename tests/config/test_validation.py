from __future__ import annotations

from pathlib import Path

import pytest

from kabosu.config.loader import find_config_file, find_project_root, load_document
from kabosu.errors import ConfigError

BASE = 'schema_version = 1\nkind = "project"\nid = "p"\nproblems = []\n'


def write(tmp: Path, name: str, text: str) -> Path:
    p = tmp / name
    p.write_text(text)
    return p


def test_toml_json_conflict(tmp_path: Path) -> None:
    write(tmp_path, "kabosu.toml", BASE)
    write(tmp_path, "kabosu.json", '{"schema_version": 1}')
    with pytest.raises(ConfigError, match="both kabosu.toml and kabosu.json"):
        find_config_file(tmp_path)


def test_unknown_key_reports_path(tmp_path: Path) -> None:
    p = write(tmp_path, "kabosu.toml", BASE + "[documents]\nlanguagez = []\n")
    with pytest.raises(ConfigError) as e:
        load_document(p)
    assert e.value.setting == "documents.languagez"
    assert "unknown key" in str(e.value)


def test_type_error(tmp_path: Path) -> None:
    p = write(tmp_path, "kabosu.toml", BASE.replace('id = "p"', "id = 3"))
    with pytest.raises(ConfigError, match="expected a string"):
        load_document(p)


def test_toml_datetime_and_nan_rejected(tmp_path: Path) -> None:
    p = write(tmp_path, "kabosu.toml", BASE + "output_dir = 1979-05-27\n")
    with pytest.raises(ConfigError, match="expected a string"):
        load_document(p)
    prob = ('schema_version = 1\nkind = "problem"\nid = "a"\n'
            "[limits]\ntime_seconds = nan\n")
    p = write(tmp_path, "kabosu.toml", prob)
    with pytest.raises(ConfigError, match="NaN"):
        load_document(p)


def test_json_null_duplicate_and_syntax(tmp_path: Path) -> None:
    p = write(tmp_path, "kabosu.json",
              '{"schema_version": 1, "kind": "project", "id": "p", "problems": [], '
              '"output_dir": null}')
    with pytest.raises(ConfigError, match="null"):
        load_document(p)
    p = write(tmp_path, "kabosu.json", '{"schema_version": 1, "schema_version": 1}')
    with pytest.raises(ConfigError, match="duplicate key"):
        load_document(p)
    p = write(tmp_path, "kabosu.json", '{"schema_version": 1,\n  oops}')
    with pytest.raises(ConfigError) as e:
        load_document(p)
    assert e.value.line == 2


def test_toml_syntax_position(tmp_path: Path) -> None:
    p = write(tmp_path, "kabosu.toml", "schema_version = 1\nkind = = 2\n")
    with pytest.raises(ConfigError) as e:
        load_document(p)
    assert e.value.line == 2


def test_missing_required_and_bad_version(tmp_path: Path) -> None:
    p = write(tmp_path, "kabosu.toml", 'schema_version = 1\nkind = "project"\nid = "p"\n')
    with pytest.raises(ConfigError, match="missing required key 'problems'"):
        load_document(p)
    p = write(tmp_path, "kabosu.toml", BASE.replace("schema_version = 1", "schema_version = 2"))
    with pytest.raises(ConfigError, match="schema_version"):
        load_document(p)


def test_native_and_rime_side_by_side_requires_mode(tmp_path: Path) -> None:
    write(tmp_path, "kabosu.toml", BASE)
    write(tmp_path, "PROJECT", "")
    with pytest.raises(ConfigError, match="--config-mode"):
        find_project_root(tmp_path)
    assert find_project_root(tmp_path, "rime") == (tmp_path.resolve(), "rime")
    assert find_project_root(tmp_path, "native") == (tmp_path.resolve(), "native")


def test_schema_files_are_current() -> None:
    import json

    from kabosu.config.schema import KIND_FIELDS, json_schema

    root = Path(__file__).resolve().parents[2] / "schemas"
    for kind in KIND_FIELDS:
        on_disk = json.loads((root / f"{kind}.schema.json").read_text())
        assert on_disk == json_schema(kind), f"regenerate schemas/{kind}.schema.json"
