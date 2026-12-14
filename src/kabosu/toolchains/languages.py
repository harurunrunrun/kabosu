"""Language table: extension inference and built-in compile defaults."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LanguageInfo:
    name: str
    extensions: tuple[str, ...]
    compiled: bool
    default_standard: str | None
    default_flags: tuple[str, ...]
    #: Whether kabosu's test suite exercises this language end to end.
    tested: bool


LANGUAGES: dict[str, LanguageInfo] = {
    "c": LanguageInfo("c", (".c",), True, "c17", ("-O2",), True),
    "cxx": LanguageInfo("cxx", (".cc", ".cpp", ".cxx"), True, "c++23", ("-O2",), True),
    "python": LanguageInfo("python", (".py",), False, None, (), True),
    "script": LanguageInfo("script", (".sh", ".pl", ".rb"), False, None, (), True),
    "rust": LanguageInfo("rust", (".rs",), True, None, ("-C", "opt-level=2"), False),
    "go": LanguageInfo("go", (".go",), True, None, (), False),
    "java": LanguageInfo("java", (".java",), True, None, (), False),
    "kotlin": LanguageInfo("kotlin", (".kt",), True, None, (), False),
}


def infer_language(source: Path) -> str | None:
    ext = source.suffix.lower()
    for info in LANGUAGES.values():
        if ext in info.extensions:
            return info.name
    return None
