import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import Base, Order, SessionLocal, engine

SEED_ORDERS = [
    Order(
        order_id="ORD-8841",
        customer_email="alex99@gmail.com",
        item_name="Mechanical Keyboard (Tactile Switch)",
        status="processing",
        amount_cents=12999,
        tracking_number=None,
    ),
    Order(
        order_id="ORD-8102",
        customer_email="alex99@gmail.com",
        item_name="USB-C Coiled Cable",
        status="delivered",
        amount_cents=2499,
        tracking_number="TRK-900112",
    ),
    Order(
        order_id="ORD-1029",
        customer_email="maya.lin@example.com",
        item_name="Wireless Noise-Cancelling Headphones",
        status="delivered",
        amount_cents=19900,
        tracking_number="TRK-440281",
    ),
    Order(
        order_id="ORD-5590",
        customer_email="dan.patel@example.com",
        item_name="Ergonomic Vertical Mouse",
        status="delivered",
        amount_cents=5950,
        tracking_number="TRK-778231",
    ),
    Order(
        order_id="ORD-7732",
        customer_email="sara.k@example.com",
        item_name="Blue Wireless Mouse",
        status="shipped",
        amount_cents=3500,
        tracking_number="TRK-661904",
    ),
    Order(
        order_id="ORD-4410",
        customer_email="jordan.r@example.com",
        item_name="15-inch Ultrabook Laptop",
        status="delivered",
        amount_cents=114900,
        tracking_number="TRK-332198",
    ),
]


def seed() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        for order in SEED_ORDERS:
            db.merge(order)
        db.commit()
        print(f"Seeded {len(SEED_ORDERS)} orders.")
    finally:
        db.close()


if __name__ == "__main__":
    seed()