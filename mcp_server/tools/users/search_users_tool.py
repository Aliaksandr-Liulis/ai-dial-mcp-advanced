from typing import Any

from mcp_server.tools.users.base import BaseUserServiceTool


class SearchUsersTool(BaseUserServiceTool):

    @property
    def name(self) -> str:
        return "search_users"

    @property
    def description(self) -> str:
        return "Searches users by optional filters: name, surname, email, gender."

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Filter by name"},
                "surname": {"type": "string", "description": "Filter by surname"},
                "email": {"type": "string", "description": "Filter by email"},
                "gender": {"type": "string", "description": "Filter by gender"},
            },
        }

    async def execute(self, arguments: dict[str, Any]) -> str:
        return await self._user_client.search_users(**arguments)