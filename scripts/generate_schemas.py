"""Regenerate schemas/*.schema.json from kabosu.config.schema."""

import json
from pathlib import Path

from kabosu.config.schema import KIND_FIELDS, json_schema

root = Path(__file__).resolve().parent.parent / "schemas"
root.mkdir(exist_ok=True)
for kind in KIND_FIELDS:
    (root / f"{kind}.schema.json").write_text(json.dumps(json_schema(kind), indent=2) + "\n")
    print(f"wrote schemas/{kind}.schema.json")
