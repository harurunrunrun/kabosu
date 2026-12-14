"""Declarative schema for native configuration files.

One table of :class:`Field` objects per configuration kind drives both the
validation of loaded JSON/TOML values and the generated JSON Schema files in
``schemas/``. Values are restricted to what JSON and TOML share: no TOML
dates, no NaN or infinity, no ``null``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from kabosu.errors import ConfigError

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Field:
    type: str  # string | integer | number | boolean | array | object | program
    required: bool = False
    description: str = ""
    enum: tuple[str, ...] | None = None
    pattern: str | None = None
    items: Field | None = None
    fields: dict[str, Field] | None = None
    #: For objects whose keys are free-form names (e.g. judges.<name>).
    values: Field | None = None
    #: Objects that accept any extra key (adapter-specific tables).
    open: bool = False
    minimum: float | None = None


def _s(desc: str, **kw: Any) -> Field:
    return Field("string", description=desc, **kw)


def _strs(desc: str) -> Field:
    return Field("array", description=desc, items=Field("string"))


ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.+-]*$"
HEX16 = r"^[0-9a-fA-F]{16}$"

COMPILE = Field("object", description="Compiler settings", fields={
    "standard": _s("Language standard, e.g. c++23"),
    "flags": _strs("Flags; replaces inherited flags"),
    "extra_flags": _strs("Flags appended to inherited flags"),
})

PROGRAM_TABLE: dict[str, Field] = {
    "source": _s("Source file, relative to this config file", required=True),
    "language": _s("Language (c, cxx, python, script, rust, go, java); inferred from extension"),
    "protocol": _s("Calling convention of this program"),
    "argv": _strs("Extra command-line arguments"),
    "dependencies": _strs("Extra files the program needs (headers, data)"),
    "compile": COMPILE,
}

#: A program is either a source path string or a table.
PROGRAM = Field("program", description="Source path, or a table with 'source'",
                fields=PROGRAM_TABLE)

COMMON = {
    "schema_version": Field("integer", required=True, description="Must be 1"),
    "kind": Field("string", required=True, enum=("project", "problem", "solution", "testset")),
}

PROJECT_FIELDS: dict[str, Field] = {
    **COMMON,
    "id": _s("Stable project ID", required=True, pattern=ID_PATTERN),
    "output_dir": _s("Output directory (default kabosu-out)"),
    "default_config_mode": _s("Configuration used when a Rime PROJECT is in the same directory",
                              enum=("native", "rime")),
    "toolchain_profile": _s("Toolchain profile name"),
    "master_seed": _s("16-digit hexadecimal master seed", pattern=HEX16),
    "problems": Field("array", required=True, description="Problems in contest order",
                      items=Field("object", fields={
                          "id": _s("Problem ID", required=True, pattern=ID_PATTERN),
                          "path": _s("Problem directory", required=True),
                          "label": _s("Contest label, e.g. A"),
                      })),
    "defaults": Field("object", description="Compiler defaults per language",
                      values=COMPILE),
    "documents": Field("object", fields={
        "statements_manager_project": _s("statements-manager problemset.toml"),
        "languages": _strs("Document languages"),
        "problemset_language": _s("Default problem set language"),
    }),
    "judges": Field("object", description="Judge connections", values=Field(
        "object", open=True, fields={"adapter": _s("Adapter name", required=True)})),
    "reports": Field("object", fields={
        "wikify": Field("object", fields={
            "publisher": _s("Publisher", required=True, enum=("pukiwiki",)),
            "url": _s("Wiki URL", required=True),
            "page": _s("Page name", required=True),
            "style": _s("summary or full", enum=("summary", "full")),
            "encoding": _s("Page encoding"),
            "credential_ref": _s("Credential reference, e.g. env:NAME"),
            "auth_realm": _s("HTTP basic auth realm"),
        }),
    }),
}

JUDGE = Field("object", fields={
    "kind": _s("Problem kind", enum=("batch", "interactive", "communication")),
    "comparison": _s("Output comparison", enum=("exact", "lines", "tokens", "float", "checker")),
    "float_absolute_error": Field("number", minimum=0),
    "float_relative_error": Field("number", minimum=0),
    "protocol": _s("Protocol of the main judge program"),
    "checker": PROGRAM,
    "checker_protocol": _s("Protocol of the checker when 'protocol' names another program"),
    "interactor": PROGRAM,
    "interactor_protocol": _s("Protocol of the interactor"),
    "manager": PROGRAM,
    "transformer": PROGRAM,
})

EXECUTION = Field("object", fields={
    "mode": _s("Execution mode",
               enum=("batch", "interactive", "multi-pass", "multi-process", "run-twice")),
    "max_passes": Field("integer", minimum=1),
    "processes": Field("integer", minimum=2),
    "interactive_passes": Field("boolean", description="Each pass is interactive"),
    "first_run": _s("run-twice stage 1", enum=("batch", "interactive")),
    "second_run": _s("run-twice stage 2", enum=("batch", "interactive")),
})

PROBLEM_FIELDS: dict[str, Field] = {
    **COMMON,
    "id": _s("Stable problem ID", required=True, pattern=ID_PATTERN),
    "title": _s("Display title"),
    "solutions": _strs("Solution directories"),
    "testsets": _strs("Testset directories"),
    "reference_solution": _s("ID of the solution producing answers"),
    "limits": Field("object", required=True, fields={
        "time_seconds": Field("number", required=True, minimum=0),
        "memory_mib": Field("integer", minimum=1),
        "output_mib": Field("integer", minimum=1),
    }),
    "judge": JUDGE,
    "execution": EXECUTION,
    "defaults": Field("object", values=COMPILE),
    "statements": Field("object", fields={
        "provider": _s("Statement provider", required=True, enum=("statements-manager",)),
        "config": _s("statements-manager problem.toml", required=True),
    }),
    "editorials": Field("array", items=Field("object", fields={
        "language": _s("Language", required=True),
        "source": _s("Source document", required=True),
    })),
    "targets": Field("object", description="Per-judge settings", values=Field("object", open=True)),
    "wiki": Field("object", fields={
        "page": _s("Wiki page name"),
        "assignees": _strs("Assignees"),
        "requires_custom_judge": Field("boolean"),
    }),
}

SOLUTION_FIELDS: dict[str, Field] = {
    **COMMON,
    "id": _s("Solution ID", required=True, pattern=ID_PATTERN),
    **{k: v for k, v in PROGRAM_TABLE.items() if k != "protocol"},
    "expect": Field("object", fields={
        "result": _s("accepted or rejected", enum=("accepted", "rejected")),
        "cases": _strs("Glob patterns of case IDs (default: all)"),
        "match": _s("any: some selected case fails; all: every selected case fails",
                    enum=("any", "all")),
        "verdicts": _strs("Allowed failure verdicts"),
        "score": Field("integer", description="Expected total score with subtasks"),
    }),
}

CASE = Field("object", fields={
    "id": _s("Case ID", required=True, pattern=ID_PATTERN),
    "input": _s("Static input file"),
    "answer": _s("Static answer file"),
    "generator": _s("Generator ID (stdout mode)"),
    "args": _strs("Generator arguments; placeholders {seed} {case_id} {problem_id}"),
    "seed": _s("Explicit 16-digit hex seed", pattern=HEX16),
    "group": _s("sample or secret", enum=("sample", "secret")),
    "comment": _s("Free-form comment"),
})

TESTSET_FIELDS: dict[str, Field] = {
    **COMMON,
    "id": _s("Testset ID", required=True, pattern=ID_PATTERN),
    "static_inputs": _strs("Glob patterns of static input files"),
    "answer_extensions": _strs("Answer file extensions tried for static inputs"),
    "invalid_inputs": _strs("Glob patterns of inputs the validators must reject"),
    "samples": _strs("Glob patterns of case IDs published as samples"),
    "cases": Field("array", items=CASE),
    "generators": Field("array", items=Field("object", fields={
        "id": _s("Generator ID", required=True, pattern=ID_PATTERN),
        "mode": _s("stdout: one case per run; files: writes *.in into its cwd",
                   enum=("stdout", "files")),
        "args": _strs("Arguments for files mode"),
        **{k: v for k, v in PROGRAM_TABLE.items() if k not in ("protocol", "argv")},
    })),
    "validators": Field("array", items=Field("object", fields={
        "id": _s("Validator ID", required=True, pattern=ID_PATTERN),
        **{k: v for k, v in PROGRAM_TABLE.items() if k != "protocol"},
    })),
    "subtasks": Field("array", items=Field("object", fields={
        "id": _s("Subtask ID", required=True),
        "score": Field("integer", required=True),
        "cases": _strs("Glob patterns of case IDs"),
    })),
}

KIND_FIELDS = {
    "project": PROJECT_FIELDS,
    "problem": PROBLEM_FIELDS,
    "solution": SOLUTION_FIELDS,
    "testset": TESTSET_FIELDS,
}


def validate(value: Any, spec: Field, path: str, file: str) -> None:
    """Validate ``value`` against ``spec``; raise ConfigError on the first problem."""

    def fail(msg: str) -> None:
        raise ConfigError(msg, file=file, setting=path or "<root>")

    t = spec.type
    if t == "program":
        if isinstance(value, str):
            return
        if not isinstance(value, dict):
            fail("expected a source path string or a table")
        validate(value, Field("object", fields=spec.fields), path, file)
        return
    if t == "string":
        if not isinstance(value, str):
            fail(f"expected a string, got {_type_name(value)}")
        if spec.enum is not None and value not in spec.enum:
            fail(f"invalid value {value!r}; expected one of {', '.join(spec.enum)}")
        if spec.pattern is not None and not re.match(spec.pattern, value):
            fail(f"invalid value {value!r}; must match {spec.pattern}")
    elif t == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            fail(f"expected an integer, got {_type_name(value)}")
        if not -(2**63) <= value < 2**63:
            fail("integer out of 64-bit range; use a string field")
        if spec.minimum is not None and value < spec.minimum:
            fail(f"must be >= {spec.minimum}")
    elif t == "number":
        if isinstance(value, bool) or not isinstance(value, int | float):
            fail(f"expected a number, got {_type_name(value)}")
        if isinstance(value, float) and not math.isfinite(value):
            fail("NaN and infinity are not allowed")
        if spec.minimum is not None and value < spec.minimum:
            fail(f"must be >= {spec.minimum}")
    elif t == "boolean":
        if not isinstance(value, bool):
            fail(f"expected a boolean, got {_type_name(value)}")
    elif t == "array":
        if not isinstance(value, list):
            fail(f"expected an array, got {_type_name(value)}")
        assert spec.items is not None
        for i, item in enumerate(value):
            validate(item, spec.items, f"{path}[{i}]", file)
    elif t == "object":
        if not isinstance(value, dict):
            fail(f"expected a table, got {_type_name(value)}")
        if spec.values is not None and spec.fields is None:
            for k, v in value.items():
                validate(v, spec.values, f"{path}.{k}" if path else k, file)
            return
        fields = spec.fields or {}
        for k, v in value.items():
            sub = f"{path}.{k}" if path else k
            if k in fields:
                validate(v, fields[k], sub, file)
            elif not spec.open:
                raise ConfigError(f"unknown key {k!r}", file=file, setting=sub,
                                  hint=f"known keys: {', '.join(sorted(fields))}")
        for k, f in fields.items():
            if f.required and k not in value:
                raise ConfigError(f"missing required key {k!r}", file=file,
                                  setting=f"{path}.{k}" if path else k)
    else:  # pragma: no cover
        raise AssertionError(t)


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    return type(value).__name__


def validate_document(doc: dict[str, Any], file: str) -> str:
    """Validate a whole config document; return its kind."""
    if doc.get("schema_version") != SCHEMA_VERSION:
        raise ConfigError(f"schema_version must be {SCHEMA_VERSION}", file=file,
                          setting="schema_version")
    kind = doc.get("kind")
    if kind not in KIND_FIELDS:
        raise ConfigError(f"invalid kind {kind!r}", file=file, setting="kind",
                          hint="expected project, problem, solution or testset")
    validate(doc, Field("object", fields=KIND_FIELDS[kind]), "", file)
    return str(kind)


# ---------------------------------------------------------------------------
# JSON Schema generation
# ---------------------------------------------------------------------------


@dataclass
class _Gen:
    defs: dict[str, Any] = field(default_factory=dict)

    def convert(self, spec: Field) -> dict[str, Any]:
        out: dict[str, Any]
        if spec.type == "program":
            out = {"oneOf": [{"type": "string"},
                             self.convert(Field("object", fields=spec.fields))]}
        elif spec.type == "object":
            out = {"type": "object"}
            if spec.fields is not None:
                out["properties"] = {k: self.convert(v) for k, v in spec.fields.items()}
                req = [k for k, v in spec.fields.items() if v.required]
                if req:
                    out["required"] = req
                out["additionalProperties"] = bool(spec.open)
            if spec.values is not None and spec.fields is None:
                out["additionalProperties"] = self.convert(spec.values)
        elif spec.type == "array":
            assert spec.items is not None
            out = {"type": "array", "items": self.convert(spec.items)}
        else:
            out = {"type": spec.type}
            if spec.enum:
                out["enum"] = list(spec.enum)
            if spec.pattern:
                out["pattern"] = spec.pattern
            if spec.minimum is not None:
                out["minimum"] = spec.minimum
        if spec.description:
            out["description"] = spec.description
        return out


def json_schema(kind: str) -> dict[str, Any]:
    gen = _Gen()
    body = gen.convert(Field("object", fields=KIND_FIELDS[kind]))
    body["properties"]["kind"] = {"const": kind}
    body["properties"]["schema_version"] = {"const": SCHEMA_VERSION}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://kabosu.invalid/schemas/{kind}.schema.json",
        "title": f"kabosu {kind} configuration (schema_version {SCHEMA_VERSION})",
        **body,
    }
