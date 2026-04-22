# Agent Framework

A generic, config-driven multi-agent architecture for any problem domain.
Define specialist agents in YAML — no Python required. Deploy a new domain in minutes.

## What it does

You describe a complex problem domain. A conversational setup agent (powered by Claude)
interviews you, proposes a pool of specialist agents, and generates a fully working project —
complete with routing logic, system prompts, MCP server, and this README.

```
python scaffold.py
```

## Architecture

```mermaid
graph TB
    subgraph Clients["Clients"]
        Chat["Claude.ai\n(Web Chat)"]
        CLI["Claude Code\n(Terminal)"]
        REPL["cli.py\n(Direct REPL)"]
    end

    subgraph Transport["Transport"]
        HTTP["HTTP + SSE\n--transport streamable-http"]
        STDIO["stdio\n(subprocess pipe)"]
    end

    subgraph Server["server.py — MCP Server"]
        ASK["ask(question)\nauto-routed"]
        AGENTS_TOOLS["ask_<agent>(question)\none tool per agent YAML\nauto-generated at startup"]
    end

    subgraph Core["agentcore/"]
        SUP["SupervisorAgent\nroutes via Claude tool use"]
        AGENT["Agent\nagentic tool-use loop"]
        REG["Tool Registry\nname → function + schema"]
        CFG["Config Loader\nYAML → Agent"]
    end

    subgraph Config["config/"]
        SY["supervisor.yaml"]
        AY["agents/*.yaml\n(one per specialist)"]
    end

    subgraph Tools["tools/"]
        TR["registry.py\n(domain registers here)"]
        IMPL["your_tool.py\n(API calls, DB queries…)"]
    end

    Chat -->|HTTPS| HTTP
    CLI -->|spawns| STDIO
    REPL -->|direct call| SUP

    HTTP --> Server
    STDIO --> Server

    ASK & AGENTS_TOOLS --> SUP
    SUP --> AGENT
    AGENT --> REG
    REG --> IMPL

    SY -.->|configures| SUP
    AY -.->|configures| AGENT
    TR -.->|populates| REG
```

## How it works

| Component | Responsibility |
|---|---|
| **Supervisor** | Reads the user's question, decides which specialist(s) to call via Claude tool use, synthesizes the final answer |
| **Agent** | Specialist powered by a YAML-defined system prompt; runs its own tool-use loop to call APIs/functions |
| **Tool Registry** | Maps tool names (strings) to Python functions + Anthropic schemas; agents reference tools by name in YAML |
| **Config Loader** | Auto-discovers all `*.yaml` files in `config/agents/` at startup |
| **MCP Server** | Exposes `ask` + one `ask_<agent>` tool per agent YAML; auto-generated, no hard-coding |

## Quick start

### 1. Clone and install

```bash
git clone <this-repo>
cd agent-framework
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add your ANTHROPIC_API_KEY
```

### 2. Scaffold a new domain

```bash
python scaffold.py
```

The setup agent will interview you and generate a complete project:

```
🤖 Multi-Agent Project Setup
──────────────────────────────────────────────────
Tell me about the domain you want to cover.

You: I want a support system for a legal research firm
Agent: Interesting. What kind of legal questions — case law lookups, contract
       analysis, regulatory compliance? Who are the primary users?
...
Agent: Here's what I'm proposing:
  • case_law_agent — searches precedents and relevant case law
  • contracts_agent — analyzes contract clauses and flags issues
  • compliance_agent — checks regulatory requirements

  Shall I generate the project?

You: yes

🚀 Generating your project...
  ⚡ Supervisor prompt... ✓
  ⚡ case_law_agent... ✓
  ⚡ contracts_agent... ✓
  ⚡ compliance_agent... ✓
  ⚡ README.md... ✓

✅ Project created at: ../legal-research
```

### 3. Run the generated project

```bash
cd ../legal-research
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python cli.py
```

## Adding a new domain manually

If you prefer to skip the scaffold conversation, copy the template agent config:

```bash
cp config/agents/example_agent.yaml config/agents/my_agent.yaml
# edit it, then restart
```

The supervisor auto-discovers all `*.yaml` files in `config/agents/` at startup.
Files prefixed with `_` are ignored (useful for disabling agents without deleting them).

## Adding tools to an agent

1. **Implement** the function in `tools/your_module.py`
2. **Register** it in `tools/registry.py`:

```python
from agentcore.registry import register

def search_database(query: str) -> dict:
    # ... call your API ...
    return {"results": [...]}

register(search_database, {
    "name": "search_database",
    "description": "Search the internal database for relevant records.",
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search query"}
        },
        "required": ["query"],
    },
})
```

3. **Reference by name** in any agent YAML:

```yaml
tools:
  - search_database
```

## Connecting to Claude.ai

Run the MCP server in HTTP mode:

```bash
python server.py --transport streamable-http --port 8000
```

Then expose it publicly (e.g. `ngrok http 8000`) and add the URL in
**Claude.ai → Settings → Integrations** (requires Pro/Team plan).

For local use with Claude Code, the `.mcp.json` in the project root registers
the server automatically via `stdio` transport.

## Project structure

```
agent-framework/
├── agentcore/              ← generic engine, copy into every domain project
│   ├── agent.py            ← config-driven Agent (YAML → Claude tool-use loop)
│   ├── supervisor.py       ← SupervisorAgent (routes via Claude tool use)
│   ├── config_loader.py    ← YAML auto-discovery and loading
│   └── registry.py         ← tool name → (function, Anthropic schema) map
├── tools/
│   ├── __init__.py         ← triggers registration on import
│   └── registry.py         ← domain registers its tools here
├── config/
│   ├── supervisor.yaml     ← model, max_tokens, agents_dir, system prompt
│   └── agents/
│       └── example_agent.yaml   ← template agent config
├── server.py               ← MCP server (auto-generates tools from agent YAMLs)
├── cli.py                  ← interactive REPL + single-question mode
├── scaffold.py             ← conversational setup agent for new domains
├── requirements.txt
└── .env.example
```

## Design principles

- **Config over code** — adding an agent or changing its behavior never requires Python changes
- **Convention over configuration** — drop a YAML, get an agent; register a function, get a tool
- **Fast to new domains** — `scaffold.py` goes from idea to working project in one conversation
- **Two surfaces** — same agents work via the terminal REPL and via Claude.ai (MCP)
- **Fail fast** — unknown tool names in YAML raise at load time, not at query time

## Requirements

- Python 3.11+
- An [Anthropic API key](https://console.anthropic.com/)
