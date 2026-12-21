"""Migration config: uses the app's DATABASE_URL."""

from pathlib import Path

from app.config import get_settings

DATABASE_URL = get_settings().database_url
MIGRATIONS_DIR = Path(__file__).parent / "auto_generated"
MIGRATIONS_TABLE = "schema_migrations"
