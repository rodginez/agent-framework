"""
Tool Registry — central map of tool_name → (function, anthropic_schema).

Agents declare which tools they want by name in their YAML config.
The registry resolves those names at load time and fails fast if any are missing.

Usage:
    # In your tools/registry.py, register domain tools:
    from agentcore.registry import register
    register(my_function, MY_TOOL_SCHEMA)

    # The registry is then used automatically by Agent when it loads.

Adding a new tool:
    1. Implement the function in tools/<your_module>.py
    2. Define its Anthropic tool schema (input_schema, description, name)
    3. Call register(fn, schema) — either in that module or in tools/registry.py
    4. Reference it by name in any config/agents/*.yaml
"""

from typing import Callable

# Internal store: tool_name → {"fn": callable, "schema": dict}
_REGISTRY: dict[str, dict] = {}


def register(fn: Callable, schema: dict) -> None:
    """Register a tool function alongside its Anthropic tool schema."""
    name = schema["name"]
    _REGISTRY[name] = {"fn": fn, "schema": schema}


def get_tool(name: str) -> dict:
    """Return {"fn": ..., "schema": ...} for a registered tool name.

    Raises KeyError with a helpful message if the tool is not registered.
    """
    if name not in _REGISTRY:
        raise KeyError(
            f"Tool '{name}' is not registered. "
            f"Available tools: {sorted(_REGISTRY.keys()) or '(none yet)'}\n"
            f"Register it in tools/registry.py before referencing it in agent YAML configs."
        )
    return _REGISTRY[name]


def list_tools() -> list[str]:
    """Return sorted list of all registered tool names."""
    return sorted(_REGISTRY.keys())


def build_tool_definitions(tool_names: list[str]) -> list[dict]:
    """Return a list of Anthropic tool schemas for the given names."""
    return [get_tool(name)["schema"] for name in tool_names]


def build_tool_map(tool_names: list[str]) -> dict[str, Callable]:
    """Return a name→function dict for the given tool names."""
    return {name: get_tool(name)["fn"] for name in tool_names}
