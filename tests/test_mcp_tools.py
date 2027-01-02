import mcp_server.server as mcp_server
from app.database import Order


def test_get_order_by_id_normalizes_case_and_handles_missing(
    test_session_factory, db_session, monkeypatch
):
    db_session.add(
        Order(
            order_id="ORD-8841",
            customer_email="alex99@gmail.com",
            item_name="Mechanical Keyboard (Tactile Switch)",
            status="processing",
            amount_cents=12999,
            tracking_number=None,
        )
    )
    db_session.commit()
    monkeypatch.setattr(mcp_server, "SessionLocal", test_session_factory)

    found = mcp_server.get_order_by_id(" ord-8841 ")
    assert found["found"] is True
    assert found["order"]["order_id"] == "ORD-8841"
    assert found["order"]["status"] == "processing"

    missing = mcp_server.get_order_by_id("ORD-0000")
    assert missing["found"] is False


def test_get_customer_orders_normalizes_email(
    test_session_factory, db_session, monkeypatch
):
    db_session.add(
        Order(
            order_id="ORD-1029",
            customer_email="maya.lin@example.com",
            item_name="Wireless Noise-Cancelling Headphones",
            status="delivered",
            amount_cents=19900,
            tracking_number="TRK-99102",
        )
    )
    db_session.commit()
    monkeypatch.setattr(mcp_server, "SessionLocal", test_session_factory)

    result = mcp_server.get_customer_orders(" MAYA.LIN@EXAMPLE.COM ")
    assert result["count"] == 1
    assert len(result["orders"]) == 1
    assert result["orders"][0]["order_id"] == "ORD-1029"

    empty = mcp_server.get_customer_orders("nobody@example.com")
    assert empty["count"] == 0
    assert empty["orders"] == []