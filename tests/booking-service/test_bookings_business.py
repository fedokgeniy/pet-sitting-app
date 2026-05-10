"""
Расширенные unit-тесты бизнес-логики Booking Service.

Запускать из корня сервиса:
    cd services/booking-service
    pytest tests/ -v
"""
from datetime import datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_booking_payload(**overrides):
    base = {
        "booking_id": "booking-001",
        "owner_id": "owner-001",
        "pet_id": "pet-001",
        "sitter_id": "sitter-001",
        "service_type_id": "service-001",
        "start_at": "2026-06-01T09:00:00",
        "end_at": "2026-06-01T11:00:00",
        "status": "pending",
        "total_price": "30.00",
        "instructions": None,
        "idempotency_key": "idem-001",
    }
    base.update(overrides)
    return base


@pytest.fixture()
def client():
    from unittest.mock import patch as _patch
    from fastapi.testclient import TestClient
    from app import main as main_module

    with _patch.object(main_module, "create_schema_and_tables", lambda: None), \
         _patch.object(main_module, "seed_stub_data", lambda: None):
        with TestClient(main_module.app) as c:
            yield c


# ---------------------------------------------------------------------------
# Тесты: GET /bookings
# ---------------------------------------------------------------------------

class TestGetBookings:
    def test_returns_list(self, client):
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.order_by.return_value.all.return_value = []
            mock_get_db.return_value = iter([db])
            resp = client.get("/bookings")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)


# ---------------------------------------------------------------------------
# Тесты: GET /bookings/{booking_id}
# ---------------------------------------------------------------------------

class TestGetBookingById:
    def test_not_found_returns_404(self, client):
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = None
            mock_get_db.return_value = iter([db])
            resp = client.get("/bookings/nonexistent")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Booking not found"

    def test_found_returns_200(self, client):
        from app.models import Booking
        now = datetime.utcnow()
        fake = Booking(
            booking_id="b1", owner_id="o1", pet_id="p1",
            sitter_id="s1", service_type_id="t1",
            start_at=now, end_at=now, status="pending",
            total_price=Decimal("30.00"),
            created_at=now, updated_at=now,
        )
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = fake
            mock_get_db.return_value = iter([db])
            resp = client.get("/bookings/b1")
        assert resp.status_code == 200
        assert resp.json()["booking_id"] == "b1"


# ---------------------------------------------------------------------------
# Тесты: POST /bookings — создание бронирования
# ---------------------------------------------------------------------------

class TestCreateBooking:
    def test_create_booking_success(self, client):
        from app.models import Booking
        now = datetime.utcnow()
        fake = Booking(
            booking_id="booking-001", owner_id="owner-001", pet_id="pet-001",
            sitter_id="sitter-001", service_type_id="service-001",
            start_at=now, end_at=now, status="pending",
            total_price=Decimal("30.00"),
            created_at=now, updated_at=now,
        )
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.refresh.side_effect = lambda obj: None
            mock_get_db.return_value = iter([db])
            with patch("app.main.Booking", return_value=fake):
                resp = client.post("/bookings", json=_make_booking_payload())
        assert resp.status_code == 200

    def test_create_booking_missing_sitter_id_returns_422(self, client):
        payload = _make_booking_payload()
        del payload["sitter_id"]
        resp = client.post("/bookings", json=payload)
        assert resp.status_code == 422

    def test_create_booking_missing_total_price_returns_422(self, client):
        payload = _make_booking_payload()
        del payload["total_price"]
        resp = client.post("/bookings", json=payload)
        assert resp.status_code == 422

    def test_create_booking_db_error_returns_500(self, client):
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.add.side_effect = Exception("Azure SQL timeout")
            mock_get_db.return_value = iter([db])
            resp = client.post("/bookings", json=_make_booking_payload())
        assert resp.status_code == 500


# ---------------------------------------------------------------------------
# Тесты: POST /bookings/{id}/status — смена статуса (ключевая бизнес-логика)
# ---------------------------------------------------------------------------

class TestUpdateBookingStatus:
    def test_status_update_not_found_returns_404(self, client):
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = None
            mock_get_db.return_value = iter([db])
            resp = client.post("/bookings/nonexistent/status",
                               json={"status": "completed", "changed_by": "sitter"})
        assert resp.status_code == 404

    def test_status_update_to_completed_calls_service_bus(self, client):
        """При статусе completed должно публиковаться событие в Service Bus."""
        from app.models import Booking
        now = datetime.utcnow()
        fake = Booking(
            booking_id="b1", owner_id="o1", pet_id="p1",
            sitter_id="s1", service_type_id="t1",
            start_at=now, end_at=now, status="pending",
            total_price=Decimal("30.00"),
            created_at=now, updated_at=now,
        )
        with patch("app.main.get_db") as mock_get_db, \
             patch("app.main.publish_booking_event") as mock_publish, \
             patch("app.main.BookingStatusHistory") as mock_history:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = fake
            db.refresh.side_effect = lambda obj: None
            mock_history.return_value = MagicMock()
            mock_get_db.return_value = iter([db])
            resp = client.post("/bookings/b1/status",
                               json={"status": "completed", "changed_by": "sitter"})
        mock_publish.assert_called_once()
        call_kwargs = mock_publish.call_args
        assert call_kwargs[1]["event_type"] == "BookingCompleted" or \
               (call_kwargs[0] and call_kwargs[0][0] == "BookingCompleted")

    def test_status_update_to_cancelled_calls_service_bus(self, client):
        """При статусе cancelled тоже должно публиковаться событие."""
        from app.models import Booking
        now = datetime.utcnow()
        fake = Booking(
            booking_id="b2", owner_id="o1", pet_id="p1",
            sitter_id="s1", service_type_id="t1",
            start_at=now, end_at=now, status="pending",
            total_price=Decimal("20.00"),
            created_at=now, updated_at=now,
        )
        with patch("app.main.get_db") as mock_get_db, \
             patch("app.main.publish_booking_event") as mock_publish, \
             patch("app.main.BookingStatusHistory") as mock_history:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = fake
            db.refresh.side_effect = lambda obj: None
            mock_history.return_value = MagicMock()
            mock_get_db.return_value = iter([db])
            resp = client.post("/bookings/b2/status",
                               json={"status": "cancelled", "changed_by": "owner"})
        mock_publish.assert_called_once()

    def test_status_update_to_confirmed_does_not_call_service_bus(self, client):
        """При статусе confirmed событие НЕ должно публиковаться."""
        from app.models import Booking
        now = datetime.utcnow()
        fake = Booking(
            booking_id="b3", owner_id="o1", pet_id="p1",
            sitter_id="s1", service_type_id="t1",
            start_at=now, end_at=now, status="pending",
            total_price=Decimal("20.00"),
            created_at=now, updated_at=now,
        )
        with patch("app.main.get_db") as mock_get_db, \
             patch("app.main.publish_booking_event") as mock_publish, \
             patch("app.main.BookingStatusHistory") as mock_history:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = fake
            db.refresh.side_effect = lambda obj: None
            mock_history.return_value = MagicMock()
            mock_get_db.return_value = iter([db])
            resp = client.post("/bookings/b3/status",
                               json={"status": "confirmed", "changed_by": "sitter"})
        mock_publish.assert_not_called()

    def test_status_history_entry_created_on_update(self, client):
        """При каждом обновлении статуса должна создаваться запись в BookingStatusHistory."""
        from app.models import Booking
        now = datetime.utcnow()
        fake = Booking(
            booking_id="b4", owner_id="o1", pet_id="p1",
            sitter_id="s1", service_type_id="t1",
            start_at=now, end_at=now, status="pending",
            total_price=Decimal("15.00"),
            created_at=now, updated_at=now,
        )
        with patch("app.main.get_db") as mock_get_db, \
             patch("app.main.publish_booking_event"), \
             patch("app.main.BookingStatusHistory") as mock_history_cls:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = fake
            db.refresh.side_effect = lambda obj: None
            mock_history_instance = MagicMock()
            mock_history_cls.return_value = mock_history_instance
            mock_get_db.return_value = iter([db])
            client.post("/bookings/b4/status",
                        json={"status": "completed", "changed_by": "system"})
        mock_history_cls.assert_called_once()
        db.add.assert_called_with(mock_history_instance)


# ---------------------------------------------------------------------------
# Тесты: Pydantic-схемы
# ---------------------------------------------------------------------------

class TestBookingSchemaValidation:
    def test_booking_create_all_required_fields(self):
        from app.schemas import BookingCreate
        b = BookingCreate(**_make_booking_payload())
        assert b.booking_id == "booking-001"
        assert b.status == "pending"

    def test_booking_status_update_schema(self):
        from app.schemas import BookingStatusUpdate
        u = BookingStatusUpdate(status="cancelled", changed_by="owner")
        assert u.status == "cancelled"
        assert u.changed_by == "owner"

    def test_booking_create_optional_instructions(self):
        from app.schemas import BookingCreate
        b = BookingCreate(**_make_booking_payload(instructions=None))
        assert b.instructions is None

    def test_booking_create_with_instructions(self):
        from app.schemas import BookingCreate
        b = BookingCreate(**_make_booking_payload(instructions="No dogs"))
        assert b.instructions == "No dogs"
