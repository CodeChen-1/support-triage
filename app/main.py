import logging

from fastapi import Depends, FastAPI, HTTPException, status
from contextlib import asynccontextmanager
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import Base, Ticket, engine, get_db
from app.extractor import extract_ticket
from app.schemas import TicketIngestRequest, TicketResponse
from app.agent import investigate_ticket

logger = logging.getLogger(__name__)

def init_db() -> None:
    Base.metadata.create_all(bind=engine)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="AI Support & Operations Triage System", lifespan=lifespan)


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

@app.post("/tickets/{ticket_id}/investigate", response_model=TicketResponse)
async def investigate_saved_ticket(ticket_id: int, db: Session = Depends(get_db)):
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ticket {ticket_id} not found",
        )
    
    if ticket.category == "spam":
        ticket.suggested_reply = None
        ticket.tools_used = []
        db.commit()
        db.refresh(ticket)
        return ticket
    
    try:
        result = await investigate_ticket(
            sender=ticket.sender,
            subject=ticket.subject,
            body=ticket.body,
            order_id=ticket.order_id,
        )
    except Exception:
        logger.exception("Agent investigation failed for ticket %s", ticket.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI investigation failed. Please retry later.",
        )

    ticket.suggested_reply = result.suggested_reply
    ticket.tools_used = result.tools_used
    db.commit()
    db.refresh(ticket)

    return ticket

@app.get("/tickets", response_model=list[TicketResponse])
def list_tickets(db: Session = Depends(get_db)):
    return (
        db.query(Ticket)
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .all()
    )