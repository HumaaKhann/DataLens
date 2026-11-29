"""Reproducible TypeScript API contract generator from FastAPI OpenAPI schemas."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from backend.app.main import create_app
from backend.core.config import REPO_ROOT

DEFAULT_TS_OUTPUT_PATH = REPO_ROOT / "frontend" / "src" / "types" / "api.ts"

_HEADER = """/**
 * AUTO-GENERATED FROM LIVE FASTAPI / PYDANTIC OPENAPI SPECIFICATION.
 * Do not edit manually. Regenerate via:
 *   .\\.venv\\Scripts\\python.exe -m backend.app.codegen
 */

"""


def _schema_to_ts(node: dict[str, Any]) -> str:
    """Convert an OpenAPI 3.1 JSON Schema node into a strict TypeScript type expression."""
    if "$ref" in node:
        ref = str(node["$ref"])
        return ref.rsplit("/", maxsplit=1)[-1]

    if "const" in node:
        val = node["const"]
        if isinstance(val, str):
            return repr(val).replace("'", '"')
        if isinstance(val, bool):
            return "true" if val else "false"
        if val is None:
            return "null"
        return str(val)

    if "enum" in node:
        members: list[str] = []
        for item in node["enum"]:
            if isinstance(item, str):
                escaped = item.replace("\\", "\\\\").replace('"', '\\"')
                members.append(f'"{escaped}"')
            elif isinstance(item, bool):
                members.append("true" if item else "false")
            elif item is None:
                members.append("null")
            else:
                members.append(str(item))
        return " | ".join(members) if members else "unknown"

    if "anyOf" in node:
        parts = [_schema_to_ts(sub) for sub in node["anyOf"]]
        deduped = list(dict.fromkeys(parts))
        return " | ".join(deduped)

    if "allOf" in node:
        parts = [_schema_to_ts(sub) for sub in node["allOf"]]
        return " & ".join(dict.fromkeys(parts))

    typ = node.get("type")
    if isinstance(typ, list):
        return " | ".join(_schema_to_ts({"type": t}) for t in typ)

    if typ in ("integer", "number"):
        return "number"
    if typ == "string":
        return "string"
    if typ == "boolean":
        return "boolean"
    if typ == "null":
        return "null"
    if typ == "array":
        items = node.get("items") or {}
        inner = _schema_to_ts(items)
        if " | " in inner or " & " in inner:
            return f"({inner})[]"
        return f"{inner}[]"
    if typ == "object":
        add_props = node.get("additionalProperties")
        if isinstance(add_props, dict):
            return f"Record<string, {_schema_to_ts(add_props)}>"
        return "Record<string, unknown>"

    return "unknown"


def render_typescript_contracts(openapi_spec: dict[str, Any] | None = None) -> str:
    """Render deterministic TypeScript interfaces matching all FastAPI component schemas."""
    spec = openapi_spec or create_app().openapi()
    schemas: dict[str, dict[str, Any]] = spec.get("components", {}).get("schemas", {})

    lines: list[str] = [_HEADER]
    for name in sorted(schemas):
        schema = schemas[name]
        doc = schema.get("description")
        if doc:
            lines.append(f"/** {str(doc).strip()} */\n")

        props: dict[str, dict[str, Any]] = schema.get("properties", {})
        if props or schema.get("type") == "object":
            required = set(schema.get("required", []))
            lines.append(f"export interface {name} {{\n")
            for prop_name, prop_schema in props.items():
                opt = "" if prop_name in required else "?"
                ts_type = _schema_to_ts(prop_schema)
                lines.append(f"  {prop_name}{opt}: {ts_type};\n")
            lines.append("}\n\n")
        else:
            lines.append(f"export type {name} = {_schema_to_ts(schema)};\n\n")

    # Emit typed route path map directly from spec["paths"]
    paths: dict[str, Any] = spec.get("paths", {})
    lines.append("export const API_ENDPOINTS = {\n")
    for path in sorted(paths):
        lines.append(f'  "{path}": "{path}",\n')
    lines.append("} as const;\n")
    return "".join(lines)


def write_typescript_contracts(output_path: Path | None = None) -> Path:
    """Write generated TypeScript API contracts to disk."""
    target = output_path or DEFAULT_TS_OUTPUT_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    content = render_typescript_contracts()
    target.write_text(content, encoding="utf-8", newline="\n")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.app.codegen",
        description="Generate TypeScript contracts from FastAPI OpenAPI schema.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_TS_OUTPUT_PATH,
        help="Target TypeScript output file path.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if target file differs from live FastAPI OpenAPI output.",
    )
    args = parser.parse_args(argv)
    generated = render_typescript_contracts()

    if args.check:
        if not args.output.exists():
            print(f"Missing generated contracts file: {args.output}")
            return 1
        existing = args.output.read_text(encoding="utf-8")
        if existing != generated:
            print(f"TypeScript contracts out of date: {args.output}")
            return 1
        print(f"TypeScript contracts match OpenAPI spec cleanly: {args.output}")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(generated, encoding="utf-8", newline="\n")
    print(f"Generated TypeScript API contracts at {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
