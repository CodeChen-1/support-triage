import logging

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import Base, Ticket, engine, get_db
from app.extractor import extract_ticket
from app.schemas import TicketIngestRequest, TicketResponse

logger = logging.getLogger(__name__)

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Support Triage API")


@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "connected"}
    except Exception:
        raise HTTPException(status_code=503, detail="Database connection failed")


@app.post(
    "/tickets/ingest",
    response_model=TicketResponse,
    status_code=status.HTTP_201_CREATED,
)
def ingest_ticket(payload: TicketIngestRequest, db: Session = Depends(get_db)):
    ticket = Ticket(
        sender=payload.sender,
        subject=payload.subject,
        body=payload.body,
        status="pending",
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)

    try:
        extracted = extract_ticket(payload.subject, payload.body)
    except Exception:
        logger.exception("LLM extraction failed for ticket %s", ticket.id)
        ticket.status = "failed"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ticket saved, but AI extraction failed. Please retry later.",
        )

    ticket.category = extracted.category
    ticket.urgency = extracted.urgency
    ticket.sentiment = extracted.sentiment
    ticket.order_id = extracted.order_id
    ticket.summary = extracted.summary
    ticket.status = "triaged"
    db.commit()
    db.refresh(ticket)

    return ticket