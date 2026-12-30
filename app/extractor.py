import os

from dotenv import load_dotenv
from google import genai
from google.genai import types

from app.schemas import TicketExtraction

load_dotenv()

MODEL_NAME = "gemini-3.5-flash-lite"

SYSTEM_PROMPT = """You are a customer support triage assistant for an e-commerce store.
Extract structured ticket metadata from the customer email.

Rules:
- category must be one of: enquiry, refund, shipping, complaint, spam, unknown.
- urgency must be one of: low, medium, high.
- sentiment must be one of: positive, neutral, negative.
- order_id must be extracted verbatim if present, otherwise return null. Never invent an order_id.
- summary must be a single concise sentence under 200 characters."""

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY"),
    http_options=types.HttpOptions(timeout=15000),
)


def extract_ticket(subject: str, body: str) -> TicketExtraction:
    prompt = f"Subject: {subject}\n\nBody:\n{body}"

    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.0,
            response_mime_type="application/json",
            response_schema=TicketExtraction,
        ),
    )

    if not response.text:
        raise ValueError("LLM returned an empty response")

    return TicketExtraction.model_validate_json(response.text)