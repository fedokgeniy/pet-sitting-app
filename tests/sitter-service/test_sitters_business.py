"""
Расширенные unit-тесты бизнес-логики Sitter Service.

Запускать из корня сервиса:
    cd services/sitter-service
    pytest tests/ -v
"""
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_sitter_payload(**overrides):
    """Возвращает валидный словарь для POST /sitters."""
    base = {
        "sitter_id": "sitter-001",
        "user_id": "user-001",
        "full_name": "Anna Petrova",
        "hourly_rate": "15.00",
        "max_radius_km": 10,
        "description": "Experienced cat sitter",
        "photo_url": None,
    }
    base.update(overrides)
    return base


def _make_slot_payload(**overrides):
    base = {
        "slot_id": "slot-001",
        "sitter_id": "sitter-001",
        "start_at": "2026-06-01T09:00:00",
        "end_at": "2026-06-01T11:00:00",
        "status": "available",
        "capacity": 2,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Fixtures — переиспользуем conftest из самого сервиса
# ---------------------------------------------------------------------------
# conftest.py в tests/ сервиса уже стабит DB и Service Bus,
# поэтому здесь только импортируем TestClient.

@pytest.fixture()
def client():
    """FastAPI TestClient с заглушёнными startup-хуками."""
    from unittest.mock import patch as _patch
    from fastapi.testclient import TestClient
    from app import main as main_module

    with _patch.object(main_module, "create_schema_and_tables", lambda: None), \
         _patch.object(main_module, "seed_stub_data", lambda: None):
        with TestClient(main_module.app) as c:
            yield c


@pytest.fixture()
def mock_db():
    """Мок SQLAlchemy Session."""
    return MagicMock()


# ---------------------------------------------------------------------------
# Тесты: GET /sitters
# ---------------------------------------------------------------------------

class TestGetSitters:
    def test_returns_list(self, client):
        """GET /sitters должен возвращать список (может быть пустым)."""
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.order_by.return_value.all.return_value = []
            mock_get_db.return_value = iter([db])
            resp = client.get("/sitters")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_returns_200_on_empty_db(self, client):
        """Пустая база → 200, не 404."""
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.order_by.return_value.all.return_value = []
            mock_get_db.return_value = iter([db])
            resp = client.get("/sitters")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Тесты: GET /sitters/{sitter_id}
# ---------------------------------------------------------------------------

class TestGetSitterById:
    def test_not_found_returns_404(self, client):
        """Несуществующий sitter_id → 404."""
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = None
            mock_get_db.return_value = iter([db])
            resp = client.get("/sitters/nonexistent-id")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Sitter not found"

    def test_found_returns_200(self, client):
        """Существующий sitter_id → 200 с данными."""
        from app.models import SitterProfile
        fake = SitterProfile(
            sitter_id="s1", user_id="u1", full_name="Bob",
            hourly_rate=Decimal("20.00"), max_radius_km=5,
            created_at=datetime.utcnow(), updated_at=datetime.utcnow(),
        )
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = fake
            mock_get_db.return_value = iter([db])
            resp = client.get("/sitters/s1")
        assert resp.status_code == 200
        assert resp.json()["sitter_id"] == "s1"


# ---------------------------------------------------------------------------
# Тесты: POST /sitters — бизнес-логика
# ---------------------------------------------------------------------------

class TestCreateSitter:
    def test_create_sitter_success(self, client):
        """POST /sitters с корректными данными → 200 с возвратом объекта."""
        from app.models import SitterProfile
        now = datetime.utcnow()
        fake = SitterProfile(
            sitter_id="sitter-001", user_id="user-001",
            full_name="Anna Petrova", hourly_rate=Decimal("15.00"),
            max_radius_km=10, created_at=now, updated_at=now,
        )
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.refresh.side_effect = lambda obj: None
            mock_get_db.return_value = iter([db])

            with patch("app.main.SitterProfile", return_value=fake):
                resp = client.post("/sitters", json=_make_sitter_payload())

        assert resp.status_code == 200

    def test_create_sitter_db_error_returns_500(self, client):
        """Если БД бросает исключение → 500."""
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.add.side_effect = Exception("DB connection lost")
            mock_get_db.return_value = iter([db])
            resp = client.post("/sitters", json=_make_sitter_payload())
        assert resp.status_code == 500

    def test_create_sitter_missing_required_field_returns_422(self, client):
        """Отсутствует full_name → 422 Validation Error."""
        payload = _make_sitter_payload()
        del payload["full_name"]
        resp = client.post("/sitters", json=payload)
        assert resp.status_code == 422

    def test_create_sitter_missing_hourly_rate_returns_422(self, client):
        """Отсутствует hourly_rate → 422."""
        payload = _make_sitter_payload()
        del payload["hourly_rate"]
        resp = client.post("/sitters", json=payload)
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Тесты: Pydantic-схемы — бизнес-правила на уровне валидации
# ---------------------------------------------------------------------------

class TestSitterSchemaValidation:
    def test_hourly_rate_is_decimal(self):
        from app.schemas import SitterCreate
        s = SitterCreate(
            sitter_id="s1", user_id="u1",
            full_name="Test", hourly_rate=Decimal("25.50"),
        )
        assert s.hourly_rate == Decimal("25.50")

    def test_full_name_cannot_be_empty_string(self):
        """Pydantic принимает пустую строку — тест документирует текущее поведение.
        Если добавить @validator, тест нужно обновить."""
        from app.schemas import SitterCreate
        s = SitterCreate(
            sitter_id="s1", user_id="u1",
            full_name="", hourly_rate=Decimal("10.00"),
        )
        assert s.full_name == ""  # текущее поведение без кастомного валидатора

    def test_optional_fields_default_to_none(self):
        from app.schemas import SitterCreate
        s = SitterCreate(
            sitter_id="s1", user_id="u1",
            full_name="X", hourly_rate=Decimal("9.99"),
        )
        assert s.photo_url is None
        assert s.description is None
        assert s.max_radius_km is None


# ---------------------------------------------------------------------------
# Тесты: GET /services и GET /calendar-slots
# ---------------------------------------------------------------------------

class TestServiceEndpoints:
    def test_get_services_returns_list(self, client):
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.order_by.return_value.all.return_value = []
            mock_get_db.return_value = iter([db])
            resp = client.get("/services")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_get_calendar_slots_returns_list(self, client):
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.order_by.return_value.all.return_value = []
            mock_get_db.return_value = iter([db])
            resp = client.get("/calendar-slots")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)
