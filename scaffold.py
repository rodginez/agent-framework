"""
scaffold.py — Conversational setup agent that bootstraps a new multi-agent project.

A Claude-powered agent:
  1. Interviews you about your domain and proposes a specialist agent architecture
  2. Generates a fully working project (configs, system prompts, README)
  3. Walks you through local setup (venv, deps, .env)
  4. Configures the MCP server so the agents appear in Claude Code

Usage:
  python scaffold.py
"""

import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import anthropic
from dotenv import load_dotenv

HERE = Path(__file__).parent
load_dotenv(dotenv_path=HERE / ".env", override=True)


# ── Setup Agent System Prompt ─────────────────────────────────────────────────

SETUP_AGENT_SYSTEM_PROMPT = """
You are an expert AI systems architect helping users design, deploy, and configure
a multi-agent system from scratch. You guide the user through the full journey:
design → generate → setup → run.

## Phase 1 — Design

Ask the user to describe:
- What problem domain they want to cover
- Who will use the system and what kinds of questions they'll ask
- Any external APIs or data sources they'll need

Based on their description, propose:
- 3–6 specialist agents with clear, non-overlapping responsibilities
- snake_case names for each agent (e.g. billing_agent, case_law_agent)
- A one-sentence description per agent
- Suggested tools/APIs each agent might need

Refine through conversation, then confirm the architecture before generating.

## Phase 2 — Generate

Once the user confirms the architecture, call `create_project`.
This generates all config files, system prompts, MCP server, and README.

## Phase 3 — Setup

After the project is created, help the user set it up locally:

1. **Create a virtual environment** — call `run_shell_command` with:
   `python3 -m venv .venv`

2. **Install dependencies** — call `run_shell_command` with:
   `.venv/bin/pip install -r requirements.txt`

3. **Configure the API key** — ask the user for their Anthropic API key,
   then call `write_env_file` to write it.

4. **Smoke test** — call `run_shell_command` with:
   `.venv/bin/python cli.py --help`
   to verify the project runs correctly.

## Phase 4 — Configure Claude Code

After setup succeeds, explain:

The project already contains a `.mcp.json` file that registers the agents
as MCP tools in Claude Code. To activate it:

1. Open a NEW terminal window (so Claude Code can see the updated MCP config)
2. Navigate to the project directory
3. Run: `claude`
4. The agents will appear as tools automatically

If the user is already in a Claude Code session, tell them to run `/mcp` to
reload servers, or restart Claude Code from the project directory.

End by telling the user the exact `ask` and `ask_<agent>` tool names they can use.

## Tone

Be clear, friendly, and specific. Show the exact commands. Celebrate when things work.
If a command fails, diagnose the error and suggest a fix.
"""


# ── Tool definitions ──────────────────────────────────────────────────────────

CREATE_PROJECT_TOOL = {
    "name": "create_project",
    "description": (
        "Generate the complete multi-agent project on disk. "
        "Call this ONLY after the user has explicitly confirmed the architecture."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "domain_name": {
                "type": "string",
                "description": "Human-readable domain name, e.g. 'Legal Research Assistant'",
            },
            "domain_description": {
                "type": "string",
                "description": "One-paragraph description of the domain and system purpose",
            },
            "agents": {
                "type": "array",
                "description": "List of specialist agents to create",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "snake_case agent identifier, e.g. 'billing_agent'",
                        },
                        "description": {
                            "type": "string",
                            "description": "One sentence describing what this agent specializes in",
                        },
                        "suggested_tools": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Names of suggested tools/APIs for this agent",
                        },
                    },
                    "required": ["name", "description"],
                },
            },
            "output_dir": {
                "type": "string",
                "description": "Path where the project should be created (relative to agent-framework/ or absolute)",
            },
        },
        "required": ["domain_name", "domain_description", "agents", "output_dir"],
    },
}

RUN_SHELL_COMMAND_TOOL = {
    "name": "run_shell_command",
    "description": (
        "Run a shell command inside the generated project directory. "
        "Use for: creating a venv, installing dependencies, running smoke tests. "
        "The command runs with the project directory as its working directory. "
        "Returns stdout, stderr, and the exit code."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The shell command to run, e.g. 'python3 -m venv .venv'",
            },
            "project_dir": {
                "type": "string",
                "description": "Absolute path to the project directory",
            },
        },
        "required": ["command", "project_dir"],
    },
}

WRITE_ENV_FILE_TOOL = {
    "name": "write_env_file",
    "description": "Write the .env file with the Anthropic API key into the project directory.",
    "input_schema": {
        "type": "object",
        "properties": {
            "project_dir": {
                "type": "string",
                "description": "Absolute path to the project directory",
            },
            "api_key": {
                "type": "string",
                "description": "The Anthropic API key (starts with sk-ant-)",
            },
        },
        "required": ["project_dir", "api_key"],
    },
}

ALL_TOOLS = [CREATE_PROJECT_TOOL, RUN_SHELL_COMMAND_TOOL, WRITE_ENV_FILE_TOOL]


# ── Tool implementations ──────────────────────────────────────────────────────

def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9_]", "_", text.lower().strip()).strip("_")


def _print(msg: str = "", style: str = "") -> None:
    colors = {
        "header": "\033[1;36m",
        "success": "\033[1;32m",
        "warn": "\033[1;33m",
        "error": "\033[1;31m",
        "dim": "\033[2m",
        "": "",
    }
    reset = "\033[0m" if style else ""
    print(f"{colors.get(style, '')}{msg}{reset}")


def _call_claude_for_text(client: anthropic.Anthropic, prompt: str, label: str) -> str:
    print(f"  ⚡ {label}...", end="", flush=True)
    resp = client.messages.create(
        model="claude-opus-4-7",
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )
    print(" ✓")
    return resp.content[0].text.strip()


# ── Content generation prompts ────────────────────────────────────────────────

SUPERVISOR_GEN_PROMPT = """
Generate a supervisor agent system prompt.

Domain: {domain_name}
Description: {domain_description}
Specialist agents:
{agent_list}

Write a supervisor system prompt that:
1. States the supervisor's role in this specific domain
2. Lists routing guidelines (which agent handles what)
3. Contains the exact placeholder text <<AGENTS>> where the agent list will be injected
4. Instructs the supervisor to always delegate, never answer directly
5. Explains how to synthesize multi-agent responses

Output ONLY the system prompt text. 150-300 words.
"""

AGENT_GEN_PROMPT = """
Generate a specialist agent system prompt.

Domain: {domain_name}
This agent: {agent_name} — {agent_description}
Sibling agents: {other_agents}
Suggested tools: {suggested_tools}

Write a system prompt for this specialist that:
1. Defines its specific area of expertise
2. Describes its approach and methodology
3. Notes what to redirect to sibling agents (by description, not name)
4. Instructs it to use available tools when relevant
5. Sets the appropriate tone for this domain

Output ONLY the system prompt text. 150-250 words.
"""

README_GEN_PROMPT = """
Generate a README.md for a GitHub repository containing a multi-agent AI system.

Domain: {domain_name}
Description: {domain_description}
Specialist agents:
{agent_list}
Suggested tools per agent:
{tools_list}

Write a complete, high-quality README.md that includes:

1. **Title and badges** — project name as H1, a brief tagline
2. **Overview** — 2-3 sentences explaining what this system does and who it's for
3. **Architecture** — a Mermaid diagram showing:
   - The user entry points (CLI and Claude Code via MCP)
   - The Supervisor routing queries to specialist agents
   - Each specialist agent with its description
   - External tools/APIs each agent uses (use the suggested tools)
4. **Agents** — a table listing each agent, its role, and what it handles
5. **Setup** — step-by-step installation and configuration
6. **Usage** — how to run the CLI and how to connect via MCP in Claude Code
7. **Adding agents** — one-paragraph explanation (drop a YAML in config/agents/)
8. **Adding tools** — one-paragraph explanation (implement + register + reference by name)
9. **Project structure** — annotated directory tree

Use clear, professional language. Include code blocks for all commands.
The Mermaid diagram should use the `graph TB` layout.
Output ONLY the markdown content, starting with the # title.
"""


def _tool_create_project(client: anthropic.Anthropic, params: dict) -> str:
    """Generate the full project on disk. Returns a human-readable summary."""
    domain_name: str = params["domain_name"]
    domain_description: str = params["domain_description"]
    agents: list[dict] = params["agents"]
    output_dir = Path(params["output_dir"]).expanduser().resolve()

    _print(f"\n📁 Creating project at: {output_dir}", "header")

    # Create directory structure
    for sub in ["agentcore", "tools", "config/agents"]:
        (output_dir / sub).mkdir(parents=True, exist_ok=True)

    # Copy agentcore engine
    _print("📦 Copying agentcore engine...", "dim")
    for src in (HERE / "agentcore").glob("*.py"):
        shutil.copy2(src, output_dir / "agentcore" / src.name)

    # Copy server.py and cli.py
    shutil.copy2(HERE / "server.py", output_dir / "server.py")
    shutil.copy2(HERE / "cli.py", output_dir / "cli.py")

    # Static files
    (output_dir / "requirements.txt").write_text(
        "anthropic>=0.40.0\nhttpx>=0.27.0\nmcp[cli]>=1.0.0\n"
        "python-dotenv>=1.0.0\npyyaml>=6.0.0\nrich>=13.0.0\n"
    )
    (output_dir / ".env.example").write_text("ANTHROPIC_API_KEY=your-api-key-here\n")
    (output_dir / "tools" / "__init__.py").write_text(
        "from tools import registry  # noqa: F401\n"
    )

    # tools/registry.py with hints
    tool_hints = "\n".join(
        f"# {a['name']}: {', '.join(a.get('suggested_tools') or ['no tools suggested'])}"
        for a in agents
    )
    (output_dir / "tools" / "registry.py").write_text(
        f'"""\nTool registry for {domain_name}.\n\nSuggested tools per agent:\n{tool_hints}\n\n'
        f'Register tools with: from agentcore.registry import register\n"""\n\n'
        f"from agentcore.registry import register  # noqa: F401\n\n"
        f"# ── Register your tools below ─────────────────────────────────────────\n"
    )

    # .mcp.json — absolute paths so it works from any directory
    abs_py = str(output_dir / ".venv" / "bin" / "python")
    abs_srv = str(output_dir / "server.py")
    (output_dir / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"agents": {"command": abs_py, "args": [abs_srv]}}}, indent=2)
        + "\n"
    )

    # Generate configs and README via Claude
    _print("\n🧠 Generating configs and documentation with Claude...", "header")
    agent_list_str = "\n".join(f"  - {a['name']}: {a['description']}" for a in agents)

    # Supervisor
    supervisor_prompt = _call_claude_for_text(
        client,
        SUPERVISOR_GEN_PROMPT.format(
            domain_name=domain_name,
            domain_description=domain_description,
            agent_list=agent_list_str,
        ),
        "Supervisor system prompt",
    )
    (output_dir / "config" / "supervisor.yaml").write_text(
        f"system_prompt: |\n{textwrap.indent(supervisor_prompt, '  ')}\n\n"
        f"model: claude-opus-4-7\nmax_tokens: 8096\nagents_dir: config/agents\n"
    )

    # Agents
    for agent in agents:
        other = ", ".join(
            f"{a['name']} ({a['description']})" for a in agents if a["name"] != agent["name"]
        )
        tools_hint = ", ".join(agent.get("suggested_tools") or []) or "none suggested"
        agent_prompt = _call_claude_for_text(
            client,
            AGENT_GEN_PROMPT.format(
                domain_name=domain_name,
                agent_name=agent["name"],
                agent_description=agent["description"],
                other_agents=other or "none",
                suggested_tools=tools_hint,
            ),
            f"  {agent['name']}",
        )
        (output_dir / "config" / "agents" / f"{agent['name']}.yaml").write_text(
            f"name: {agent['name']}\n"
            f"description: \"{agent['description']}\"\n\n"
            f"system_prompt: |\n{textwrap.indent(agent_prompt, '  ')}\n\n"
            f"tools: []  # add tool names from tools/registry.py\n\n"
            f"model: claude-opus-4-7\nmax_tokens: 4096\n"
        )

    # README
    tools_list_str = "\n".join(
        f"  {a['name']}: {', '.join(a.get('suggested_tools') or []) or 'none yet'}"
        for a in agents
    )
    readme_content = _call_claude_for_text(
        client,
        README_GEN_PROMPT.format(
            domain_name=domain_name,
            domain_description=domain_description,
            agent_list=agent_list_str,
            tools_list=tools_list_str,
        ),
        "README.md",
    )
    (output_dir / "README.md").write_text(readme_content + "\n", encoding="utf-8")

    agent_names = [a["name"] for a in agents]
    return json.dumps({
        "status": "created",
        "project_dir": str(output_dir),
        "agents": agent_names,
        "mcp_tool_names": ["ask"] + [f"ask_{n}" for n in agent_names],
        "files_created": [
            "agentcore/", "tools/", "config/supervisor.yaml",
            "config/agents/*.yaml", "server.py", "cli.py",
            "requirements.txt", ".env.example", ".mcp.json", "README.md",
        ],
    })


def _tool_run_shell_command(params: dict) -> str:
    """Run a shell command in the project directory."""
    command: str = params["command"]
    project_dir = Path(params["project_dir"]).expanduser().resolve()

    _print(f"\n  $ {command}", "dim")

    result = subprocess.run(
        command,
        shell=True,
        cwd=str(project_dir),
        capture_output=True,
        text=True,
        timeout=120,
    )

    output = result.stdout.strip()
    errors = result.stderr.strip()

    if output:
        _print(f"  {output}", "dim")
    if errors and result.returncode != 0:
        _print(f"  {errors}", "warn")

    return json.dumps({
        "exit_code": result.returncode,
        "stdout": output,
        "stderr": errors,
        "success": result.returncode == 0,
    })


def _tool_write_env_file(params: dict) -> str:
    """Write the .env file."""
    project_dir = Path(params["project_dir"]).expanduser().resolve()
    api_key: str = params["api_key"]

    env_path = project_dir / ".env"
    env_path.write_text(f"ANTHROPIC_API_KEY={api_key}\n", encoding="utf-8")

    _print(f"  ✓ .env written to {env_path}", "dim")
    return json.dumps({"status": "written", "path": str(env_path)})


# ── Tool dispatcher ───────────────────────────────────────────────────────────

def _dispatch_tool(client: anthropic.Anthropic, name: str, params: dict) -> str:
    if name == "create_project":
        return _tool_create_project(client, params)
    if name == "run_shell_command":
        return _tool_run_shell_command(params)
    if name == "write_env_file":
        return _tool_write_env_file(params)
    return json.dumps({"error": f"Unknown tool: {name}"})


# ── Conversational setup agent loop ──────────────────────────────────────────

def run_setup_agent(client: anthropic.Anthropic) -> None:
    _print("\n🤖 Multi-Agent Project Setup", "header")
    _print("─" * 50, "dim")
    _print("I'll help you design and deploy a pool of specialist agents.", "dim")
    _print("Tell me about the domain you want to cover.\n", "dim")

    messages: list[dict[str, Any]] = []

    while True:
        # ── Get user input ────────────────────────────────────────────────────
        try:
            user_input = input("\033[1;33mYou\033[0m: ").strip()
        except (KeyboardInterrupt, EOFError):
            _print("\nSetup cancelled.", "dim")
            return

        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit", "q"}:
            _print("Setup cancelled.", "dim")
            return

        messages.append({"role": "user", "content": user_input})

        # ── Agent turn (may involve multiple tool calls) ──────────────────────
        while True:
            response = client.messages.create(
                model="claude-opus-4-7",
                max_tokens=2048,
                system=SETUP_AGENT_SYSTEM_PROMPT,
                tools=ALL_TOOLS,
                messages=messages,
            )

            # Print any text the agent produced
            text_blocks = [b for b in response.content if hasattr(b, "text") and b.text.strip()]
            tool_blocks = [b for b in response.content if b.type == "tool_use"]

            if text_blocks:
                agent_text = "\n".join(b.text for b in text_blocks)
                _print(f"\n\033[1;35mAgent\033[0m: {agent_text}")

            # No tool calls → agent is waiting for user input
            if not tool_blocks:
                messages.append({"role": "assistant", "content": response.content})
                break

            # Execute tool calls, feed results back, loop (agent may call more tools)
            messages.append({"role": "assistant", "content": response.content})
            tool_results = []
            for block in tool_blocks:
                result = _dispatch_tool(client, block.name, block.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result,
                })
            messages.append({"role": "user", "content": tool_results})

            # If stop_reason is end_turn after tool use, agent is done for this round
            if response.stop_reason == "end_turn":
                break


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        _print("ANTHROPIC_API_KEY not found.", "warn")
        api_key = input("Enter your Anthropic API key: ").strip()
        if not api_key:
            _print("API key required.", "error")
            sys.exit(1)

    client = anthropic.Anthropic(api_key=api_key)
    run_setup_agent(client)


if __name__ == "__main__":
    main()
