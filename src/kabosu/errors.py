"""Error type carrying enough context to act on the failure."""

from __future__ import annotations

from pathlib import Path


class KabosuError(Exception):
    """A user-facing failure.

    Every error names what failed and, where known, the file, the setting
    path, the problem, the action, the cause and how to retry.
    """

    def __init__(
        self,
        message: str,
        *,
        file: Path | str | None = None,
        setting: str | None = None,
        problem: str | None = None,
        action: str | None = None,
        hint: str | None = None,
        line: int | None = None,
        column: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.file = str(file) if file is not None else None
        self.setting = setting
        self.problem = problem
        self.action = action
        self.hint = hint
        self.line = line
        self.column = column

    def __str__(self) -> str:
        where = ""
        if self.file:
            where = self.file
            if self.line is not None:
                where += f":{self.line}"
                if self.column is not None:
                    where += f":{self.column}"
            where += ": "
        parts = [f"{where}{self.message}"]
        if self.setting:
            parts.append(f"  setting: {self.setting}")
        if self.problem:
            parts.append(f"  problem: {self.problem}")
        if self.action:
            parts.append(f"  action: {self.action}")
        if self.hint:
            parts.append(f"  hint: {self.hint}")
        return "\n".join(parts)

    def to_json(self) -> dict[str, object]:
        return {k: v for k, v in {
            "message": self.message, "file": self.file, "setting": self.setting,
            "problem": self.problem, "action": self.action, "hint": self.hint,
            "line": self.line, "column": self.column,
        }.items() if v is not None}


class ConfigError(KabosuError):
    pass


class UnsupportedError(KabosuError):
    """A requested capability is not supported (never a silent success)."""
