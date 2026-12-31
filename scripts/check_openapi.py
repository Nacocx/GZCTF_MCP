"""Compare the official specification with the HTTP operations used by this MCP."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

import httpx

from gzctf_mcp.client import Client
from gzctf_mcp.config import Settings
from gzctf_mcp.server import create_server

RECORDS = Path(__file__).resolve().parents[1] / "docs" / "records"
MAPPING = RECORDS / "api-review-20261117.json"
BASELINE = RECORDS / "openapi-1.10.2.json"
URL = "https://gzctf.gzti.me/openapi.json"


def fingerprint(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def snapshot(spec, mapped):
    schemas = spec["components"]["schemas"]
    used = set()

    def shape(node):
        if isinstance(node, list):
            return [shape(item) for item in node]
        if not isinstance(node, dict):
            return node
        ref = node.get("$ref", "")
        if ref.startswith("#/components/schemas/"):
            name = ref.split("/")[-1]
            if name not in used:
                used.add(name)
                shape(schemas[name])
        result = {}
        for k, v in node.items():
            if k == "properties":
                result[k] = {name: shape(prop) for name, prop in v.items()}
            elif k not in {"description", "summary", "tags", "example", "examples", "x-position"}:
                result[k] = shape(v)
        return result

    operations = {}
    for path, methods in spec["paths"].items():
        for method, operation in methods.items():
            if method not in {"get", "put", "post", "delete", "patch", "head", "options", "trace"}:
                continue
            key = f"{method.upper()} {path}"
            if key in mapped:
                contract = [methods.get("parameters", []), operation]
                operations[key] = fingerprint(shape(contract))
            else:
                operations[key] = None
    return {
        "operations": operations,
        "schemas": {name: fingerprint(shape(schemas[name])) for name in sorted(used)},
    }


def compare(previous, current):
    changes = []
    for kind in ("operations", "schemas"):
        old, new = previous[kind], current[kind]
        for key in sorted(old.keys() | new.keys()):
            if key not in old:
                changes.append(f"added {key}")
            elif key not in new:
                changes.append(f"removed {key}")
            elif old[key] != new[key]:
                changes.append(f"changed {key}")
    return changes


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--spec", type=Path, help="Offline OpenAPI JSON instead of the public reference"
    )
    parser.add_argument(
        "--snapshot", type=Path, help="Write a separate candidate snapshot for review"
    )
    args = parser.parse_args()
    if args.spec:
        raw = args.spec.read_bytes()
    else:
        async with httpx.AsyncClient(timeout=25) as public:
            response = await public.get(URL)
            response.raise_for_status()
            raw = response.content
    mapping = json.loads(MAPPING.read_text())
    # Runtime site management reuses existing endpoints. Preserve the dated audit.
    mapping["tools"].update(
        site_connect=mapping["tools"]["auth_login"] + mapping["tools"]["check_session"],
        site_list=[],
        site_switch=[],
        site_remove=[],
    )
    mapped = {route for routes in mapping["tools"].values() for route in routes}
    current = snapshot(json.loads(raw), mapped)
    current["openapiSha256"] = hashlib.sha256(raw).hexdigest()
    if args.snapshot:
        with args.snapshot.open("x") as f:
            json.dump(current, f, indent=2)
            f.write("\n")
    client = Client(Settings())
    try:
        server = create_server(client.settings, client)
        tools = {tool.name for tool in await server.list_tools()}
    finally:
        await client.close()
    changes = compare(json.loads(BASELINE.read_text()), current)
    changes += [f"tool mapping differs: {name}" for name in sorted(tools ^ mapping["tools"].keys())]
    missing = mapped - current["operations"].keys()
    print(
        f"{len(tools)} tools, {len(mapped) - len(missing)}/{len(mapped)} mapped operations present, "
        f"{len(current['operations'])} total, {len(current['schemas'])} referenced schemas"
    )
    for change in changes:
        print(change)
    if missing:
        print("Missing mapped routes:", sorted(missing))
    return int(bool(missing or changes))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
