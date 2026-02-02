import json
import os
from typing import Optional, Any
import aiohttp


MCP_SESSION_ID_HEADER = "Mcp-Session-Id"


def _ssl_verify_from_env() -> bool:
    """False if MCP_SSL_VERIFY is 'false', '0' or 'no' (для корпоративного прокси/SSL)."""
    v = os.getenv("MCP_SSL_VERIFY", "true").strip().lower()
    return v not in ("false", "0", "no")


class CustomMCPClient:
    """Pure Python MCP client without external MCP libraries"""

    def __init__(self, mcp_server_url: str, ssl_verify: Optional[bool] = None) -> None:
        self.server_url = mcp_server_url
        self.session_id: Optional[str] = None
        self.http_session: Optional[aiohttp.ClientSession] = None
        self.ssl_verify = ssl_verify if ssl_verify is not None else _ssl_verify_from_env()

    @classmethod
    async def create(
        cls, mcp_server_url: str, ssl_verify: Optional[bool] = None
    ) -> "CustomMCPClient":
        """Async factory method to create and connect CustomMCPClient"""
        instance = cls(mcp_server_url, ssl_verify=ssl_verify)
        await instance.connect()
        return instance

    async def _send_request(self, method: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Send JSON-RPC request to MCP server"""
        if self.http_session is None:
            raise RuntimeError("HTTP session not initialized")

        request_data: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
        }
        if params is not None:
            request_data["params"] = params

        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id and method != "initialize":
            headers[MCP_SESSION_ID_HEADER] = self.session_id

        async with self.http_session.post(
            self.server_url, json=request_data, headers=headers
        ) as resp:
            if not self.session_id and resp.headers.get(MCP_SESSION_ID_HEADER):
                self.session_id = resp.headers[MCP_SESSION_ID_HEADER]

            if resp.status == 202:
                return {}

            content_type = resp.headers.get("Content-Type", "")
            if "text/event-stream" in content_type.lower():
                response_data = await self._parse_sse_response_streaming(resp)
            else:
                response_data = await resp.json()

        if "error" in response_data:
            error = response_data["error"]
            raise RuntimeError(f"MCP Error {error['code']}: {error['message']}")
        return response_data


    async def _parse_sse_response_streaming(self, response: aiohttp.ClientResponse) -> dict[str, Any]:
        """Parse Server-Sent Events response with streaming"""
        async for line in response.content:
            line_str = line.decode("utf-8").strip()
            if not line_str or line_str.startswith(":"):
                continue
            if line_str.startswith("data: "):
                data_part = line_str[6:]
                if data_part != "[DONE]":
                    return json.loads(data_part)
        raise RuntimeError("No valid data found in SSE response")

    async def connect(self) -> None:
        """Connect to MCP server and initialize session"""
        timeout = aiohttp.ClientTimeout(total=30, connect=10)
        connector = aiohttp.TCPConnector(
            limit=100, limit_per_host=10, ssl=self.ssl_verify
        )
        self.http_session = aiohttp.ClientSession(timeout=timeout, connector=connector)
        try:
            init_params = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "clientInfo": {"name": "my-custom-mcp-client", "version": "1.0.0"},
            }
            init_result = await self._send_request("initialize", init_params)
            await self._send_notification("notifications/initialized")
            print(init_result)
        except Exception as e:
            raise RuntimeError(f"Failed to connect to MCP server: {e}") from e

    async def _send_notification(self, method: str) -> None:
        """Send notification (no response expected)"""
        if self.http_session is None:
            raise RuntimeError("HTTP session not initialized")
        request_data = {"jsonrpc": "2.0", "method": method}
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers[MCP_SESSION_ID_HEADER] = self.session_id
        async with self.http_session.post(
            self.server_url, json=request_data, headers=headers
        ) as resp:
            if MCP_SESSION_ID_HEADER in resp.headers:
                self.session_id = resp.headers[MCP_SESSION_ID_HEADER]
                print(f"Session ID: {self.session_id}")

    async def get_tools(self) -> list[dict[str, Any]]:
        """Get available tools from MCP server"""
        if not self.session_id:
            raise RuntimeError("MCP client not connected. Call connect() first.")
        response = await self._send_request("tools/list")
        tools_raw = response.get("result", {}).get("tools", [])
        return [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("inputSchema", {"type": "object", "properties": {}}),
                },
            }
            for t in tools_raw
        ]

    async def call_tool(self, tool_name: str, tool_args: dict[str, Any]) -> Any:
        """Call a specific tool on the MCP server"""
        if self.http_session is None:
            raise RuntimeError("MCP client not connected. Call connect() first.")
        print(f"    Calling `{tool_name}` with {tool_args}")
        params = {"name": tool_name, "arguments": tool_args}
        response = await self._send_request("tools/call", params)
        if content := response.get("result", {}).get("content", []):
            if item := content[0]:
                text_result = item.get("text", "")
                print(f"    ⚙️: {text_result}\n")
                return text_result
        return "Unexpected error occurred!"