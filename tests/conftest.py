import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def client(tmp_path):
    settings = Settings(db_path=str(tmp_path / "test_vessels.sqlite3"), data_source="none")
    with TestClient(create_app(settings)) as c:
        yield c
