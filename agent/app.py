import asyncio
import os
import re

from agent.clients.custom_mcp_client import CustomMCPClient
from agent.clients.mcp_client import MCPClient
from agent.clients.dial_client import DialClient
from agent.models.message import Message, Role


def _sanitize_unicode(text: str) -> str:
    """Убирает surrogate-символы, из‑за которых падает UTF-8 при отправке в API."""
    if not text:
        return text
    return re.sub(r"[\ud800-\udfff]", "", text)


async def main():
    api_key = os.getenv("AZURE_OPENAI_API_KEY", "").strip()
    if not api_key:
        print(
            "Задайте AZURE_OPENAI_API_KEY:\n"
            "  export AZURE_OPENAI_API_KEY=your_key_here\n"
            "  python -m agent.app"
        )
        return

    tools_list: list[dict] = []
    tool_name_client_map: dict[str, MCPClient | CustomMCPClient] = {}
    clients_to_close: list[CustomMCPClient] = []

    # Local MCP server (UMS) — должен быть запущен: uvicorn mcp_server.server:app --host 0.0.0.0 --port 8006
    try:
        ums_client = await CustomMCPClient.create("http://localhost:8006/mcp")
        clients_to_close.append(ums_client)
        ums_tools = await ums_client.get_tools()
        for t in ums_tools:
            name = t["function"]["name"]
            tools_list.append(t)
            tool_name_client_map[name] = ums_client
        print("✓ Подключён к локальному MCP (localhost:8006)")
    except Exception as e:
        print(
            "⚠ Локальный MCP не доступен (localhost:8006). Запустите сервер:\n"
            "  uvicorn mcp_server.server:app --host 0.0.0.0 --port 8006 --reload"
        )
        print(f"  Ошибка: {e}\n")

    # Удалённый MCP (ssl_verify=False при проблемах с корпоративным прокси/сертификатами)
    try:
        remote_client = await CustomMCPClient.create(
            "https://remote.mcpservers.org/fetch/mcp", ssl_verify=False
        )
        clients_to_close.append(remote_client)
        remote_tools = await remote_client.get_tools()
        for t in remote_tools:
            name = t["function"]["name"]
            tools_list.append(t)
            tool_name_client_map[name] = remote_client
        print("✓ Подключён к удалённому MCP (remote.mcpservers.org)")
    except Exception as e:
        print("⚠ Удалённый MCP недоступен:", e, "\n")

    if not tools_list:
        print("Нет доступных MCP-серверов. Запустите хотя бы один (локальный или проверьте сеть).")
        return

    dial_client = DialClient(
        api_key=api_key,
        endpoint="https://ai-proxy.lab.epam.com",
        tools=tools_list,
        tool_name_client_map=tool_name_client_map,
    )

    messages: list[Message] = [
        Message(
            role=Role.SYSTEM,
            content="You are a helpful assistant. Use the available tools when needed to handle user requests.",
        )
    ]

    try:
        while True:
            user_input = input("You: ").strip()
            if not user_input:
                continue
            user_input = _sanitize_unicode(user_input)
            messages.append(Message(role=Role.USER, content=user_input))
            ai_message = await dial_client.get_completion(messages)
            messages.append(ai_message)
            if ai_message.content:
                print(f"🤖: {ai_message.content}")
    finally:
        for client in clients_to_close:
            if getattr(client, "http_session", None) and not client.http_session.closed:
                await client.http_session.close()

if __name__ == "__main__":
    asyncio.run(main())


# Check if Arkadiy Dobkin present as a user, if not then search info about him in the web and add him