import os
import sys
import tempfile
from pathlib import Path

# Isolated throwaway DB + storage per test session; must be set before app modules import.
_tmp = Path(tempfile.mkdtemp(prefix="ap_sentinel_test_"))
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_tmp / 'test.db'}"
os.environ["STORAGE_DIR"] = str(_tmp / "uploads")
os.environ["LLM_MODE"] = "offline"
os.environ["ANTHROPIC_API_KEY"] = ""
BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import SessionLocal, init_db  # noqa: E402
from app.engine.llm import OfflineLLM, set_llm  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import reset_demo  # noqa: E402

INVOICES = BACKEND.parent / "test_invoices"


@pytest.fixture(autouse=True)
def offline_llm():
    set_llm(OfflineLLM())
    yield
    set_llm(None)


@pytest.fixture()
def anyio_backend():
    return "asyncio"


@pytest.fixture()
def client():
    with TestClient(app) as c:
        c.post("/api/reset-demo")
        yield c


@pytest.fixture()
async def db():
    await init_db()
    async with SessionLocal() as session:
        await reset_demo(session)
        yield session


@pytest.fixture(scope="session")
def invoice_files():
    if not (INVOICES / "01_happy_path_apex_PO-1001.pdf").exists():
        from scripts.generate_test_invoices import main

        main()
    return INVOICES
