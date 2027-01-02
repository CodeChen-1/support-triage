import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.mcpserver import MCPServer

from app.database import Order, PolicyChunk, SessionLocal
from app.embeddings import embed_text

mcp = MCPServer("support-triage-orders")


def _serialize_order(order: Order) -> dict:
    return {
        "order_id": order.order_id,
        "customer_email": order.customer_email,
        "item_name": order.item_name,
        "status": order.status,
        "amount_usd": f"${order.amount_cents / 100:.2f}",
        "tracking_number": order.tracking_number,
        "created_at": order.created_at.isoformat(),
    }


@mcp.tool()
def get_order_by_id(order_id: str) -> dict:
    """Look up a single customer order by its exact order_id (e.g., ORD-8841)."""
    db = SessionLocal()
    try:
        order = db.get(Order, order_id.strip().upper())
        if not order:
            return {"found": False, "order_id": order_id, "message": "Order not found."}
        return {"found": True, "order": _serialize_order(order)}
    finally:
        db.close()


@mcp.tool()
def get_customer_orders(email: str) -> dict:
    """List all orders associated with a customer's email address."""
    db = SessionLocal()
    try:
        orders = (
            db.query(Order)
            .filter(Order.customer_email == email.strip().lower())
            .order_by(Order.created_at.desc())
            .all()
        )
        return {
            "customer_email": email,
            "count": len(orders),
            "orders": [_serialize_order(o) for o in orders],
        }
    finally:
        db.close()

MIN_POLICY_SIMILARITY = 0.65


@mcp.tool()
def search_policies(query: str, top_k: int = 3) -> dict:
    """Search store policies (returns, refunds, cancellations, shipping) relevant to a customer question."""
    limit = max(1, min(top_k, 5))
    query_embedding = embed_text(query.strip(), task_type="RETRIEVAL_QUERY")
    db = SessionLocal()
    try:
        distance_col = PolicyChunk.embedding.cosine_distance(query_embedding).label(
            "distance"
        )
        rows = (
            db.query(PolicyChunk, distance_col)
            .order_by(distance_col)
            .limit(limit)
            .all()
        )
        matches = []
        for chunk, distance in rows:
            similarity = round(1.0 - float(distance), 4)
            if similarity >= MIN_POLICY_SIMILARITY:
                matches.append(
                    {
                        "source_file": chunk.source_file,
                        "section_title": chunk.section_title,
                        "content": chunk.content,
                        "similarity": similarity,
                    }
                )
        if not matches:
            return {
                "found": False,
                "query": query,
                "matches": [],
                "message": "No relevant store policy found.",
            }
        return {"found": True, "query": query, "matches": matches}
    finally:
        db.close()

if __name__ == "__main__":
    mcp.run()