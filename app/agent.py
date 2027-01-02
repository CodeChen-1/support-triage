import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import APIError
from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import BaseModel

load_dotenv()

MODEL_NAME = "gemini-3.5-flash-lite"
MAX_TOOL_TURNS = 4
MAX_RETRIES = 3
RETRYABLE_STATUS_CODES = {429, 503, 504}
SERVER_PATH = Path(__file__).resolve().parent.parent / "mcp_server" / "server.py"

AGENT_SYSTEM_PROMPT = """You are a customer support agent for an e-commerce store.
Investigate the customer's ticket using the available order and policy tools, then write a concise, helpful reply.

Rules:
- If an order_id is mentioned, call get_order_by_id first.
- If no order_id is mentioned and the ticket is about an order, refund, or shipping, call get_customer_orders using the sender's email.
- If the ticket asks about returns, refunds, restocking fees, cancellations, or shipping/missing-package rules, call search_policies before answering.
- If the ticket is spam, do not call any tools.
- Never invent order statuses, prices, tracking numbers, return windows, fees, or shipping labels. Only state facts returned by tools.
- If search_policies returns no relevant policy, do not guess the rule; let the customer know a support specialist will confirm.
- Keep the final reply polite, concise, and ready to send to the customer."""

genai_client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY"),
    http_options=types.HttpOptions(timeout=15000),
)


class InvestigationResult(BaseModel):
    suggested_reply: str
    tools_used: list[str]


async def _generate_with_retry(
    contents: list[types.Content],
    tools: list[types.Tool],
) -> types.GenerateContentResponse:
    for attempt in range(MAX_RETRIES):
        try:
            return await asyncio.to_thread(
                genai_client.models.generate_content,
                model=MODEL_NAME,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=AGENT_SYSTEM_PROMPT,
                    temperature=0.0,
                    tools=tools,
                ),
            )
        except APIError as exc:
            if exc.code in RETRYABLE_STATUS_CODES and attempt < MAX_RETRIES - 1:
                await asyncio.sleep(2 ** (attempt + 1))
                continue
            raise
    raise RuntimeError("Exceeded maximum retries")


async def investigate_ticket(
    sender: str,
    subject: str,
    body: str,
    order_id: str | None = None,
) -> InvestigationResult:
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_PATH)],
    )

    tools_used: list[str] = []

    async with Client(stdio_client(params)) as mcp_client:
        mcp_tools = await mcp_client.list_tools()
        declarations = [
            types.FunctionDeclaration(
                name=t.name,
                description=t.description or "",
                parameters_json_schema=t.input_schema,
            )
            for t in mcp_tools.tools
        ]
        gemini_tools = [types.Tool(function_declarations=declarations)]

        user_prompt = (
            f"Customer Email: {sender}\n"
            f"Extracted Order ID: {order_id or 'None'}\n"
            f"Subject: {subject}\n\n"
            f"Body:\n{body}"
        )
        contents: list[types.Content] = [
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=user_prompt)],
            )
        ]

        for _ in range(MAX_TOOL_TURNS):
            response = await _generate_with_retry(contents, gemini_tools)

            if not response.function_calls:
                return InvestigationResult(
                    suggested_reply=(response.text or "").strip(),
                    tools_used=tools_used,
                )

            contents.append(response.candidates[0].content)
            tool_response_parts: list[types.Part] = []

            for call in response.function_calls:
                args = dict(call.args or {})
                tools_used.append(f"{call.name}({args})")
                mcp_result = await mcp_client.call_tool(call.name, args)
                result_text = mcp_result.content[0].text if mcp_result.content else ""
                tool_response_parts.append(
                    types.Part.from_function_response(
                        name=call.name,
                        response={"result": result_text},
                    )
                )

            contents.append(types.Content(role="user", parts=tool_response_parts))

    raise RuntimeError("Agent exceeded maximum tool turns without producing a reply")