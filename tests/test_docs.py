import ast
import json
import re
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from tools.contracts import require_compatible
from tools.links import pages, references


def blocks(page: Path):
    return re.findall(r"```(\w+)\n(.*?)\n```", page.read_text(), re.S)


def test_documentation_links_and_examples():
    count, urls = references(Path.cwd(), pages())
    assert count and urls
    for page in pages():
        for language, source in blocks(page):
            if language == "json":
                json.loads(source)
            elif language == "python":
                ast.parse(source, filename=str(page))
            elif language == "sh":
                subprocess.run(["bash", "-n"], input=source, text=True, check=True)
            elif language == "js":
                subprocess.run(
                    ["node", "--input-type=module", "--check"], input=source, text=True, check=True
                )


def test_invalid_links_are_rejected(tmp_path):
    page = tmp_path / "page.md"
    for target in ("other.md", "../page.md", "#missing", "//example.test", "file:///tmp/other.md"):
        page.write_text(f"[wrong]({target})")
        with pytest.raises(ValueError):
            references(tmp_path, [page])
    page.write_text("# Номер версии\n\n[valid](#номер-версии)")
    assert references(tmp_path, [page]) == (1, set())


def test_documented_event(api):
    parts = dict(blocks(Path("docs/integrations/orders.md")))
    namespace = {}
    exec(compile(parts["python"], "orders.md", "exec"), namespace)
    event = json.loads(parts["json"])
    body, headers = namespace["envelope"](event, "sample", api.access.shops["sample"].event_key)
    for created in (True, False):
        response = api.client.post("/v1/events", headers=headers, content=body)
        assert response.status_code == 200 and response.json() == {"created": created}


def test_documented_access_matrix():
    spec = json.loads(Path("docs/api/openapi.json").read_text())
    expected = {
        (method.upper(), path.removeprefix("/v1"))
        for path, methods in spec["paths"].items()
        if path.startswith("/v1/")
        for method in methods
    }
    doc = Path("docs/integrations/contracts.md").read_text()
    routes = {
        operation
        for line in doc.splitlines()
        if line.startswith("| ")
        for operation in re.findall(
            r"(GET|POST|PUT|DELETE|PATCH) (/[\w./{}-]+)", line.split("|")[1]
        )
    }
    assert routes == expected


@pytest.mark.parametrize("filename", ["openapi.json", "scoring.json"])
def test_backward_compatibility_and_optional_additions(filename):
    spec = json.loads((Path("docs/api") / filename).read_text())
    model = "Reference" if filename == "openapi.json" else "Features"
    prop = "waist_flat_cm" if model == "Reference" else "sku"
    current = deepcopy(spec)
    schema = current["components"]["schemas"][model]
    schema["properties"]["extra_optional"] = {"type": "string"}
    require_compatible(spec, current)
    schema["required"].append("extra_optional")
    with pytest.raises(ValueError, match="required"):
        require_compatible(spec, current)
    schema["required"].pop()
    schema["properties"].pop(prop)
    with pytest.raises(ValueError, match=prop):
        require_compatible(spec, current)
    current = deepcopy(spec)
    current["paths"].pop("/ready")
    with pytest.raises(ValueError, match="removed"):
        require_compatible(spec, current)
    current = deepcopy(spec)
    current["paths"]["/ready"]["get"]["parameters"] = [
        {"in": "header", "name": "extra", "required": True}
    ]
    with pytest.raises(ValueError, match="parameter"):
        require_compatible(spec, current)
