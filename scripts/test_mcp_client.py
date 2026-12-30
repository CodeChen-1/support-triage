import asyncio
import json
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER_PATH = Path(__file__).resolve().parent.parent / "mcp_server" / "server.py"


async def main() -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_PATH)],
    )

    async with Client(stdio_client(params)) as client:
        tools_response = await client.list_tools()
        print("--- Discovered MCP Tools ---")
        for tool in tools_response.tools:
            print(f"- {tool.name}: {tool.description}")
            print(json.dumps(tool.input_schema, indent=2))

        print("\n--- Calling get_order_by_id('ORD-8841') ---")
        order_result = await client.call_tool("get_order_by_id", {"order_id": "ORD-8841"})
        print(order_result.content[0].text)

        print("\n--- Calling get_customer_orders('alex99@gmail.com') ---")
        customer_result = await client.call_tool(
            "get_customer_orders", {"email": "alex99@gmail.com"}
        )
        print(customer_result.content[0].text)


if __name__ == "__main__":
    asyncio.run(main())