"""Conversion reports shared by every exporter."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CATEGORIES = ("preserved", "adapted", "auxiliary-only", "unsupported")


@dataclass
class ConversionReport:
    target: str
    output: Path
    mode: str
    items: list[dict[str, str]] = field(default_factory=list)
    hashes: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)
    strict: bool = True

    def add(self, category: str, subject: str, detail: str) -> None:
        assert category in CATEGORIES
        self.items.append({"category": category, "subject": subject, "detail": detail})

    @property
    def ok(self) -> bool:
        return not (self.strict and any(i["category"] == "unsupported" for i in self.items))

    def to_json(self) -> dict[str, Any]:
        return {"target": self.target, "output": str(self.output), "mode": self.mode,
                "ok": self.ok, "items": self.items, "hashes": self.hashes}

    def render(self) -> str:
        lines = [f"export {self.target} ({self.mode}) -> {self.output}"]
        for cat in CATEGORIES:
            sel = [i for i in self.items if i["category"] == cat]
            if sel:
                lines.append(f"  {cat}: {len(sel)}")
                if cat != "preserved":
                    lines += [f"    - {i['subject']}: {i['detail']}" for i in sel]
        lines.append("  result: " + ("OK" if self.ok else "FAILED (unsupported items, strict)"))
        return "\n".join(lines)


