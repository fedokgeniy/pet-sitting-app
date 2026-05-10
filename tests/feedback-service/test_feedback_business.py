"""
Расширенные unit-тесты бизнес-логики Feedback Service.

Запускать из корня сервиса:
    cd services/feedback-service
    pytest tests/ -v
"""
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_feedback_payload(**overrides):
    base = {
        "feedback_id": "fb-001",
        "booking_id": "booking-001",
        "sitter_id": "sitter-001",
        "rating": 5,
        "comment": "Great sitter!",
        "is_moderated": False,
    }
    base.update(overrides)
    return base


@pytest.fixture()
def client():
    from unittest.mock import patch as _patch
    from fastapi.testclient import TestClient
    from app import main as main_module

    with _patch.object(main_module, "create_schema_and_tables", lambda: None), \
         _patch.object(main_module, "seed_stub_data", lambda: None), \
         _patch("app.main.start_consumer_in_background", lambda: None):
        with TestClient(main_module.app) as c:
            yield c


# ---------------------------------------------------------------------------
# Тесты: GET /feedback
# ---------------------------------------------------------------------------

class TestGetFeedbackList:
    def test_returns_list(self, client):
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.order_by.return_value.all.return_value = []
            mock_get_db.return_value = iter([db])
            resp = client.get("/feedback")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)


# ---------------------------------------------------------------------------
# Тесты: GET /feedback/{feedback_id}
# ---------------------------------------------------------------------------

class TestGetFeedbackById:
    def test_not_found_returns_404(self, client):
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = None
            mock_get_db.return_value = iter([db])
            resp = client.get("/feedback/nonexistent")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Feedback not found"

    def test_found_returns_200(self, client):
        from app.models import Feedback
        fake = Feedback(
            feedback_id="fb-001", booking_id="b-001", sitter_id="s-001",
            rating=5, comment="Great!", is_moderated=False,
            moderated_at=None, created_at=datetime.utcnow(),
        )
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.filter.return_value.first.return_value = fake
            mock_get_db.return_value = iter([db])
            resp = client.get("/feedback/fb-001")
        assert resp.status_code == 200
        assert resp.json()["feedback_id"] == "fb-001"


# ---------------------------------------------------------------------------
# Тесты: POST /feedback — бизнес-логика
# ---------------------------------------------------------------------------

class TestCreateFeedback:
    def test_create_feedback_success(self, client):
        from app.models import Feedback
        now = datetime.utcnow()
        fake = Feedback(
            feedback_id="fb-001", booking_id="booking-001",
            sitter_id="sitter-001", rating=5,
            comment="Great sitter!", is_moderated=False,
            moderated_at=None, created_at=now,
        )
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.refresh.side_effect = lambda obj: None
            mock_get_db.return_value = iter([db])
            with patch("app.main.Feedback", return_value=fake):
                resp = client.post("/feedback", json=_make_feedback_payload())
        assert resp.status_code == 200

    def test_create_feedback_missing_rating_returns_422(self, client):
        payload = _make_feedback_payload()
        del payload["rating"]
        resp = client.post("/feedback", json=payload)
        assert resp.status_code == 422

    def test_create_feedback_missing_booking_id_returns_422(self, client):
        payload = _make_feedback_payload()
        del payload["booking_id"]
        resp = client.post("/feedback", json=payload)
        assert resp.status_code == 422

    def test_create_feedback_db_error_returns_500(self, client):
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.add.side_effect = Exception("Constraint violation")
            mock_get_db.return_value = iter([db])
            resp = client.post("/feedback", json=_make_feedback_payload())
        assert resp.status_code == 500


# ---------------------------------------------------------------------------
# Тесты: GET /rating-aggregates
# ---------------------------------------------------------------------------

class TestRatingAggregates:
    def test_returns_list(self, client):
        with patch("app.main.get_db") as mock_get_db:
            db = MagicMock()
            db.query.return_value.order_by.return_value.all.return_value = []
            mock_get_db.return_value = iter([db])
            resp = client.get("/rating-aggregates")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)


# ---------------------------------------------------------------------------
# Тесты: Service Bus Consumer — process_message_data (ключевая бизнес-логика)
# ---------------------------------------------------------------------------

class TestServiceBusConsumer:
    def test_non_booking_completed_event_is_skipped(self):
        """Событие не BookingCompleted должно игнорироваться без записи в БД."""
        from app.service_bus_consumer import process_message_data

        with patch("app.service_bus_consumer.Session") as mock_session_cls:
            process_message_data({"event_type": "BookingCancelled", "payload": {}})
        mock_session_cls.assert_not_called()

    def test_booking_completed_missing_booking_id_skipped(self):
        """BookingCompleted без booking_id → ничего не записывается."""
        from app.service_bus_consumer import process_message_data

        with patch("app.service_bus_consumer.Session") as mock_session_cls:
            process_message_data({
                "event_type": "BookingCompleted",
                "payload": {"sitter_id": "s1"}  # нет booking_id
            })
        mock_session_cls.assert_not_called()

    def test_booking_completed_missing_sitter_id_skipped(self):
        """BookingCompleted без sitter_id → ничего не записывается."""
        from app.service_bus_consumer import process_message_data

        with patch("app.service_bus_consumer.Session") as mock_session_cls:
            process_message_data({
                "event_type": "BookingCompleted",
                "payload": {"booking_id": "b1"}  # нет sitter_id
            })
        mock_session_cls.assert_not_called()

    def test_booking_completed_creates_feedback_stub(self):
        """BookingCompleted с валидными данными → создаётся feedback stub."""
        from app.service_bus_consumer import process_message_data

        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        # Feedback ещё не существует
        mock_session.query.return_value.filter.return_value.first.return_value = None

        with patch("app.service_bus_consumer.Session", return_value=mock_session):
            process_message_data({
                "event_type": "BookingCompleted",
                "payload": {"booking_id": "b-new", "sitter_id": "s-new"}
            })

        mock_session.add.assert_called()
        mock_session.commit.assert_called_once()

    def test_booking_completed_existing_feedback_skipped(self):
        """Если feedback для этого booking_id уже есть → дубль не создаётся."""
        from app.service_bus_consumer import process_message_data
        from app.models import Feedback

        existing = Feedback(
            feedback_id="fb-existing", booking_id="b-exists",
            sitter_id="s1", rating=4, comment="ok",
            is_moderated=False, moderated_at=None, created_at=datetime.utcnow(),
        )
        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        mock_session.query.return_value.filter.return_value.first.return_value = existing

        with patch("app.service_bus_consumer.Session", return_value=mock_session):
            process_message_data({
                "event_type": "BookingCompleted",
                "payload": {"booking_id": "b-exists", "sitter_id": "s1"}
            })

        mock_session.add.assert_not_called()
        mock_session.commit.assert_not_called()

    def test_booking_completed_creates_new_aggregate_if_not_exists(self):
        """Если агрегат для sitter_id не существует — он должен быть создан."""
        from app.service_bus_consumer import process_message_data

        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)

        # Первый .first() — нет Feedback, второй .first() — нет агрегата
        mock_session.query.return_value.filter.return_value.first.side_effect = [None, None]

        with patch("app.service_bus_consumer.Session", return_value=mock_session):
            process_message_data({
                "event_type": "BookingCompleted",
                "payload": {"booking_id": "b-agg", "sitter_id": "s-agg"}
            })

        # add должен быть вызван минимум дважды: Feedback stub + новый агрегат
        assert mock_session.add.call_count >= 2


# ---------------------------------------------------------------------------
# Тесты: Pydantic-схемы
# ---------------------------------------------------------------------------

class TestFeedbackSchemaValidation:
    def test_feedback_create_all_required_fields(self):
        from app.schemas import FeedbackCreate
        f = FeedbackCreate(**_make_feedback_payload())
        assert f.feedback_id == "fb-001"
        assert f.rating == 5

    def test_feedback_create_optional_comment(self):
        from app.schemas import FeedbackCreate
        f = FeedbackCreate(**_make_feedback_payload(comment=None))
        assert f.comment is None

    def test_rating_aggregate_out_schema(self):
        from decimal import Decimal
        from app.schemas import RatingAggregateOut
        r = RatingAggregateOut(
            sitter_id="s1",
            average_rating=Decimal("4.75"),
            reviews_count=12,
            updated_at=datetime.utcnow(),
        )
        assert r.reviews_count == 12
        assert r.average_rating == Decimal("4.75")
