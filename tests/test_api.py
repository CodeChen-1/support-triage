from types import SimpleNamespace

import app.main as main_module
from app.database import Ticket


VALID_PAYLOAD = {
    "sender": "alex99@gmail.com",
    "subject": "Where is my keyboard?",
    "body": "I ordered a keyboard last Tuesday (order #ORD-8841) and it still says processing.",
}


def test_health_ok(client):
    response = client.get("/health")
    assert response.status_code == 200


def test_ingest_success(client, monkeypatch):
    def fake_extract(subject, body):
        return SimpleNamespace(
            category="shipping",
            urgency="high",
            sentiment="negative",
            order_id="ORD-8841",
            summary="Customer asking for delivery update on order ORD-8841.",
        )

    monkeypatch.setattr(main_module, "extract_ticket", fake_extract)

    response = client.post("/tickets/ingest", json=VALID_PAYLOAD)

    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "triaged"
    assert data["category"] == "shipping"
    assert data["order_id"] == "ORD-8841"
    assert data["suggested_reply"] is None
    assert data["tools_used"] is None


def test_ingest_validation_error(client):
    response = client.post(
        "/tickets/ingest",
        json={"sender": "not-an-email", "subject": "Hi", "body": "short"},
    )
    assert response.status_code == 422


def test_ingest_marks_ticket_failed_when_llm_crashes(client, db_session, monkeypatch):
    def fake_extract_fail(**kwargs):
        raise RuntimeError("Gemini 503 unavailable")

    monkeypatch.setattr(main_module, "extract_ticket", fake_extract_fail)

    response = client.post("/tickets/ingest", json=VALID_PAYLOAD)

    assert response.status_code == 503
    db_session.expire_all()
    saved = db_session.query(Ticket).one()
    assert saved.status == "failed"
    assert saved.sender == VALID_PAYLOAD["sender"]


def test_investigate_success(client, db_session, monkeypatch):
    ticket = Ticket(
        status="triaged",
        sender="maya.lin@example.com",
        subject="Return headphones",
        body="Can I return my wireless headphones for a refund?",
        category="refund",
        urgency="medium",
        sentiment="neutral",
        order_id=None,
        summary="Customer wants to return wireless headphones.",
    )
    db_session.add(ticket)
    db_session.commit()
    db_session.refresh(ticket)

    async def fake_investigate(**kwargs):
        return SimpleNamespace(
            suggested_reply="Opened headphones can be returned within 14 days with a 15% restocking fee.",
            tools_used=[
                "get_customer_orders({'email': 'maya.lin@example.com'})",
                "search_policies({'query': 'return headphones'})",
            ],
        )

    monkeypatch.setattr(main_module, "investigate_ticket", fake_investigate)

    response = client.post(f"/tickets/{ticket.id}/investigate")

    assert response.status_code == 200
    data = response.json()
    assert "14 days" in data["suggested_reply"]
    assert len(data["tools_used"]) == 2


def test_investigate_not_found(client):
    response = client.post("/tickets/999/investigate")
    assert response.status_code == 404


def test_investigate_agent_failure_returns_503(client, db_session, monkeypatch):
    ticket = Ticket(
        status="triaged",
        sender="alex99@gmail.com",
        subject="Where is my keyboard?",
        body="Checking on order ORD-8841.",
        category="shipping",
        urgency="high",
        sentiment="negative",
        order_id="ORD-8841",
        summary="Order status check.",
    )
    db_session.add(ticket)
    db_session.commit()
    db_session.refresh(ticket)

    async def fake_investigate_fail(subject, body):
        raise RuntimeError("Agent hit MAX_TOOL_TURNS")

    monkeypatch.setattr(main_module, "investigate_ticket", fake_investigate_fail)

    response = client.post(f"/tickets/{ticket.id}/investigate")
    assert response.status_code == 503

def test_investigate_skips_llm_for_spam(client, db_session, monkeypatch):
    ticket = Ticket(
        status="triaged",
        sender="promo@spam-deals.biz",
        subject="Win a free laptop now",
        body="Click here to claim your free prize today only.",
        category="spam",
        urgency="low",
        sentiment="neutral",
        order_id=None,
        summary="Promotional spam email.",
    )
    db_session.add(ticket)
    db_session.commit()
    db_session.refresh(ticket)

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("investigate_ticket should not be called for spam")

    monkeypatch.setattr(main_module, "investigate_ticket", fail_if_called)

    response = client.post(f"/tickets/{ticket.id}/investigate")

    assert response.status_code == 200
    data = response.json()
    assert data["suggested_reply"] is None
    assert data["tools_used"] == []


def test_list_tickets_newest_first(client, db_session):
    first = Ticket(
        status="triaged",
        sender="alex99@gmail.com",
        subject="First ticket",
        body="Checking on order ORD-8841.",
        category="shipping",
        urgency="high",
        sentiment="negative",
        order_id="ORD-8841",
        summary="First order check.",
    )
    second = Ticket(
        status="triaged",
        sender="maya.lin@example.com",
        subject="Second ticket",
        body="Can I return my wireless headphones?",
        category="refund",
        urgency="medium",
        sentiment="neutral",
        order_id=None,
        summary="Second return request.",
    )
    db_session.add_all([first, second])
    db_session.commit()

    response = client.get("/tickets")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert data[0]["summary"] == "Second return request."
    assert data[1]["summary"] == "First order check."