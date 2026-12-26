import json
from contextlib import nullcontext
from pathlib import Path

from fit.adapters.storage import PrivateDirectory
from fit.repository.pg import Database
from fit.service.access import Access
from fit.service.cases import ImportCatalog, Recommend
from fit.transport.http import create_app


def schema() -> str:
    db = Database("")
    access = Access(db.transaction, {})
    imports = ImportCatalog(db.transaction, PrivateDirectory(Path(".state/openapi")))
    api = create_app(access, Recommend(db.transaction), imports, nullcontext, db.pool.check)
    return json.dumps(api.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    Path("docs/api/openapi.json").write_text(schema())
