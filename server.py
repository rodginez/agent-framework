"""
Generic Multi-Agent MCP Server

Exposes the supervisor and all specialist agents as MCP tools.
Tools are generated automatically from config/agents/*.yaml — no hard-coding.

Generated tools:
  ask             — general question, supervisor auto-routes to the right specialist
  ask_<agent>     — force-route to a specific specialist (one tool per agent YAML)

Transport modes:
  stdio           — for Claude Code / local MCP clients (default)
  streamable-http — for Claude.ai / remote MCP clients

Usage:
  # Claude Code (stdio, via .mcp.json)
  python server.py

  # Claude.ai / remote (HTTP)
  python server.py --transport streamable-http --port 8000
"""

import os
import textwrap
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
import anthropic

# ── Bootstrap ─────────────────────────────────────────────────────────────────

load_dotenv(dotenv_path=Path(__file__).parent / ".env", override=True)

api_key = os.getenv("ANTHROPIC_API_KEY")
if not api_key:
    raise RuntimeError("ANTHROPIC_API_KEY not set. Add it to .env in the project root.")

# Resolve relative paths (config/, tools/) from this file's directory
os.chdir(Path(__file__).parent)

# Import domain tools — triggers registration in tools/registry.py
import tools  # noqa: F401, E402

client = anthropic.Anthropic(api_key=api_key)

# Lazy-load the supervisor on first tool call (keeps startup fast)
_supervisor = None


def _get_supervisor():
    global _supervisor
    if _supervisor is None:
        from agentcore.supervisor import SupervisorAgent
        _supervisor = SupervisorAgent(client)
    return _supervisor


# ── MCP Server ────────────────────────────────────────────────────────────────

# Read domain name from supervisor config for MCP server metadata
import yaml  # noqa: E402
_cfg_path = Path("config/supervisor.yaml")
_domain_name = "agent-system"
if _cfg_path.exists():
    _raw = yaml.safe_load(_cfg_path.read_text())
    # Extract domain name from system prompt first line, or use default
    _first_line = _raw.get("system_prompt", "").strip().splitlines()[0] if _raw else ""
    _domain_name = _first_line[:60] if _first_line else "agent-system"

mcp = FastMCP(
    name=_domain_name,
    instructions=(
        "Multi-agent system with specialist routing. "
        "Use 'ask' for any question — it auto-routes to the right specialist. "
        "Use the specific ask_<agent> tools to force a particular specialist."
    ),
)


# ── General tool (auto-routed) ────────────────────────────────────────────────

@mcp.tool()
def ask(question: str) -> str:
    """
    Ask any question. The supervisor automatically routes to the right specialist agent.

    Use this when you are not sure which specialist to use, or when the question
    may span multiple domains.
    """
    return _get_supervisor().run(question)


# ── Per-agent tools (auto-generated from YAML configs) ────────────────────────

def _register_agent_tools() -> None:
    """
    Read agent configs and register one MCP tool per agent.
    Called once at startup — agents discovered dynamically, no hard-coding.
    """
    agents_dir = Path("config/agents")
    if not agents_dir.is_dir():
        return

    for yaml_path in sorted(agents_dir.glob("*.yaml")):
        if yaml_path.name.startswith("_"):
            continue  # disabled/draft agents

        try:
            cfg = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        except Exception:
            continue

        agent_name = cfg.get("name", "").strip()
        agent_description = cfg.get("description", "").strip()

        if not agent_name:
            continue

        tool_name = f"ask_{agent_name}"
        docstring = textwrap.dedent(f"""
            Force-route to the '{agent_name}' specialist.

            {agent_description}
        """).strip()

        # Capture agent_name in closure
        def _make_tool_fn(name: str):
            def _tool_fn(question: str) -> str:
                agent = _get_supervisor()._agents.get(name)
                if agent is None:
                    return f"Agent '{name}' not found. Check config/agents/{name}.yaml."
                return agent.run(question)
            _tool_fn.__name__ = f"ask_{name}"
            _tool_fn.__doc__ = docstring
            return _tool_fn

        mcp.tool(name=tool_name, description=docstring)(_make_tool_fn(agent_name))


_register_agent_tools()


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Multi-Agent MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="stdio for Claude Code; streamable-http for Claude.ai / remote clients",
    )
    parser.add_argument("--host", default="0.0.0.0", help="Bind host (HTTP mode only)")
    parser.add_argument("--port", type=int, default=8000, help="Listen port (HTTP mode only)")
    args = parser.parse_args()

    if args.transport == "streamable-http":
        mcp.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")
