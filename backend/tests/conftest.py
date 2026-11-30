import atexit
import os
import shutil
import sqlite3
import tempfile
from urllib.parse import unquote, urlparse

# ============================================================================
# 1. Production Database Isolation Guard (Active BEFORE any backend import)
# ============================================================================
_REPO_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
_PROD_DB_CANONICAL = os.path.normcase(os.path.abspath(os.path.join(_REPO_ROOT, "storage", "dispatches.db")))

_TEST_SESSION_DB_DIR = tempfile.mkdtemp(prefix="agentdesk_pytest_db_")
_TEST_SESSION_DB_PATH = os.path.join(_TEST_SESSION_DB_DIR, "test_session_dispatches.db")

os.environ["AGENTDESK_DB_PATH"] = _TEST_SESSION_DB_PATH
os.environ["AGENTDESK_BLOCK_PROD_DB"] = "1"


def _cleanup_test_db_dir():
    try:
        shutil.rmtree(_TEST_SESSION_DB_DIR, ignore_errors=True)
    except Exception:
        pass


atexit.register(_cleanup_test_db_dir)

_original_sqlite_connect = sqlite3.connect


def _normalize_sqlite_target(database) -> str:
    raw = os.fspath(database)
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="ignore")
    raw = str(raw).strip()
    if raw == ":memory:" or raw.startswith("file::memory:"):
        return ""
    if raw.startswith("file:"):
        parsed = urlparse(raw)
        uri_path = unquote(parsed.path)
        if os.name == "nt" and uri_path.startswith("/") and len(uri_path) > 2 and uri_path[2] == ":":
            uri_path = uri_path[1:]
        raw = uri_path
    return os.path.normcase(os.path.abspath(raw))


def _guarded_sqlite_connect(database, *args, **kwargs):
    """
    Blocks automated tests from opening production storage/dispatches.db for read-write access.
    Explicit read-only URI inspection (uri=True with mode=ro) remains permitted.
    """
    raw_str = str(os.fspath(database)) if not isinstance(database, bytes) else database.decode("utf-8", errors="ignore")
    is_ro_uri = bool(kwargs.get("uri")) and "mode=ro" in raw_str.lower()
    if not is_ro_uri and _normalize_sqlite_target(database) == _PROD_DB_CANONICAL:
        raise PermissionError(
            "Blocked write/read-write access to production storage/dispatches.db during automated tests."
        )
    return _original_sqlite_connect(database, *args, **kwargs)


sqlite3.connect = _guarded_sqlite_connect

# ============================================================================
# 2. Authenticated TestClient Injection (After DB isolation is active)
# ============================================================================
import pytest
from starlette.testclient import TestClient as StarletteTestClient
from backend.security.auth import get_session_token

# Ensure TestClient instances created across test modules automatically include
# valid Bearer authorization by default to maintain full regression compatibility.
_original_testclient_init = StarletteTestClient.__init__


def _authenticated_testclient_init(self, *args, **kwargs):
    headers = kwargs.get("headers")
    if headers is None:
        headers = {}
    else:
        headers = dict(headers)

    # Allow security tests to explicitly opt out of default token injection
    if headers.get("X-Skip-Auth-Injection") == "1":
        del headers["X-Skip-Auth-Injection"]
    elif "Authorization" not in headers:
        token = get_session_token()
        headers["Authorization"] = f"Bearer {token}"

    kwargs["headers"] = headers
    _original_testclient_init(self, *args, **kwargs)


StarletteTestClient.__init__ = _authenticated_testclient_init
