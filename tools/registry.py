"""
Domain tool registry.

This file is where you register every tool available to your agents.
Import your tool functions and their Anthropic schemas here, then call register().

Example:
    from agentcore.registry import register
    from tools.my_api import search_items, SEARCH_ITEMS_SCHEMA

    register(search_items, SEARCH_ITEMS_SCHEMA)

After registering, reference tools by their schema "name" in agent YAML configs:
    tools:
      - search_items

─────────────────────────────────────────────────────────────────────────────
TOOL SCHEMA FORMAT

Each tool needs an Anthropic-compatible schema dict:

    MY_TOOL_SCHEMA = {
        "name": "my_tool_name",
        "description": "What this tool does — Claude reads this to decide when to use it.",
        "input_schema": {
            "type": "object",
            "properties": {
                "param_name": {
                    "type": "string",
                    "description": "What this parameter is for.",
                },
            },
            "required": ["param_name"],
        },
    }
─────────────────────────────────────────────────────────────────────────────
"""

from agentcore.registry import register  # noqa: F401 — re-export for convenience

# ── Register your domain tools below ─────────────────────────────────────────
#
# from tools.my_module import my_function, MY_FUNCTION_SCHEMA
# register(my_function, MY_FUNCTION_SCHEMA)
