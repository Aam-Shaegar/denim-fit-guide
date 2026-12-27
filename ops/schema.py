import argparse
import json
from contextlib import nullcontext
from pathlib import Path
from secrets import token_hex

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


def scoring_schema(path: Path) -> str:
    from ml.scoring import file_digest
    from ml.server import application

    api = application(path, token_hex(24), file_digest(path / "release.json"))
    return json.dumps(api.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path)
    args = parser.parse_args()
    Path("docs/api/openapi.json").write_text(schema())
    if args.model:
        Path("docs/api/scoring.json").write_text(scoring_schema(args.model))
