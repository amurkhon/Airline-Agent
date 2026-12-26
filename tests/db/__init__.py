"""
Tests that need PostgreSQL. The client of the model is always mocked.

They run against their own database and wipe it before every test. Create it once
with `createdb qanotsharq_test`. The URL is DATABASE_URL with the database name
replaced; set TEST_DATABASE_URL to use another one.

Don't run them in one process with the unit tests: the engine is created when `app`
is first imported, and the unit tests point it at a database that doesn't exist.
"""
import os

from dotenv import dotenv_values
from sqlalchemy.engine import make_url


def _test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if url is None:
        base = os.environ.get("DATABASE_URL") or dotenv_values(".env")["DATABASE_URL"]
        url = make_url(base).set(database="qanotsharq_test").render_as_string(hide_password=False)
    if not (make_url(url).database or "").endswith("_test"):
        raise RuntimeError("Refusing to run: the test database name must end with _test")
    return url


# Must happen before anything imports app.config.
os.environ["DATABASE_URL"] = _test_database_url()
os.environ["GEMINI_API_KEY"] = "test"
