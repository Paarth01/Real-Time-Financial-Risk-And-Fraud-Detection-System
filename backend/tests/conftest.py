"""Point the app at a throwaway SQLite database before anything imports config.

Environment variables take priority over backend/.env, so the tests never touch
a real database.
"""

import os
import tempfile
from pathlib import Path

_db = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_db.as_posix()}"
os.environ["DEBUG"] = "false"
