"""``kabosu config convert``: switch native configs between TOML and JSON."""

from __future__ import annotations

from pathlib import Path

from kabosu.config.loader import CONFIG_NAMES, load_document
from kabosu.config.writer import write_new
from kabosu.errors import ConfigError


def convert_tree(start: Path, to: str, keep: bool = False) -> list[tuple[Path, Path]]:
    """Convert every native config under ``start``. Comments are not carried over."""
    src_name = "kabosu.json" if to == "toml" else "kabosu.toml"
    dst_name = f"kabosu.{to}"
    assert dst_name in CONFIG_NAMES
    sources = sorted(p for p in start.resolve().rglob(src_name)
                     if "kabosu-out" not in p.parts)
    plans = []
    for src in sources:
        dst = src.with_name(dst_name)
        if dst.exists():
            raise ConfigError(f"{dst} already exists", file=dst)
        doc = load_document(src)  # validate before writing anything
        plans.append((src, dst, doc.data))
    done = []
    for src, dst, data in plans:
        write_new(dst, data)
        if not keep:
            src.unlink()
        done.append((src, dst))
    return done
