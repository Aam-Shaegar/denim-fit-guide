import json
import subprocess
from pathlib import Path


def shape(value):
    if isinstance(value, dict):
        return {
            k: shape(v)
            for k, v in value.items()
            if k not in {"description", "title", "example", "examples"}
        }
    if isinstance(value, list):
        return [shape(v) for v in value]
    return value


def require_compatible(before: dict, after: dict):
    def keep(obj):
        return {k: v for k, v in obj.items() if k not in {"required", "properties"}}

    def stable(path, old, new):
        if shape(old) != shape(new):
            raise ValueError(f"incompatible: {path}")

    old = before["components"]
    new = after["components"]
    for name, scheme in old.get("securitySchemes", {}).items():
        stable(name, scheme, new.get("securitySchemes", {}).get(name))
    for name, previous in old["schemas"].items():
        current = new["schemas"].get(name)
        if current is None:
            raise ValueError(f"removed: {name}")
        for field, definition in previous.get("properties", {}).items():
            stable(f"{name}.{field}", definition, current.get("properties", {}).get(field))
        stable(
            name + ".required",
            sorted(previous.get("required", [])),
            sorted(current.get("required", [])),
        )
        stable(name, keep(previous), keep(current))
    for path, methods in before["paths"].items():
        for method, operation in methods.items():
            label = method + " " + path
            now = after["paths"].get(path, {}).get(method)
            if not now:
                raise ValueError(f"removed: {label}")
            for field in ("security", "operationId", "requestBody"):
                stable(label + " " + field, operation.get(field), now.get(field))
            for status, reply in operation.get("responses", {}).items():
                current = now.get("responses", {}).get(status)
                if current is None:
                    raise ValueError("response removed: " + label + " " + status)
                for mime, schema in reply.get("content", {}).items():
                    stable(label + " " + status, schema, current.get("content", {}).get(mime))
            params = {(x["in"], x["name"]): x for x in now.get("parameters", [])}
            for parameter in operation.get("parameters", []):
                key = parameter["in"], parameter["name"]
                stable(label + " " + key[1], parameter, params.pop(key, None))
            if any(p.get("required") for p in params.values()):
                raise ValueError("new required parameter: " + label)


def main():
    tags = subprocess.check_output(
        ["git", "tag", "--merged", "HEAD", "--list", "v1.*", "--sort=-version:refname"], text=True
    ).splitlines()
    parent = subprocess.check_output(
        ["git", "rev-list", "--max-count=2", "HEAD"], text=True
    ).splitlines()
    for ref in dict.fromkeys([*parent[1:], *tags]):
        for file in ("docs/api/openapi.json", "docs/api/scoring.json"):
            saved = subprocess.run(
                ["git", "show", ref + ":" + file], capture_output=True, check=True
            )
            require_compatible(json.loads(saved.stdout), json.loads(Path(file).read_text()))
            print(ref, file, "compatible")


if __name__ == "__main__":
    main()
