"""Test-only server. Its SQLite file is always created in a temporary directory."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.main import create_app
from core.finance_service import FinanceService
from database.initialize import initialize


if __name__ == "__main__":
    with TemporaryDirectory(prefix="smart-finance-browser-") as directory:
        path = Path(directory) / "browser.sqlite3"
        initialize(path)
        app = create_app(FinanceService(path))
        uvicorn.run(app, host="127.0.0.1", port=8018)
