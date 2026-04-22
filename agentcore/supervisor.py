"""
Supervisor Agent — routes user queries to specialist agents via Claude tool use.

Agents are auto-discovered from the agents_dir specified in supervisor.yaml.
Each loaded Agent becomes a callable "tool" from the supervisor's perspective.

Adding a new specialist = drop a YAML file in config/agents/ and restart.
Removing a specialist = delete or prefix its YAML with '_' and restart.

Flow:
  User query
      │
      ▼
  Supervisor (Claude) ── tool-use to call specialist(s)
      │
      ├─► agent_A.run(question)
      ├─► agent_B.run(question)   ← parallel if supervisor decides to call multiple
      │
      ▼
  Synthesized final answer
"""

import json
from pathlib import Path
from typing import Any

import anthropic

from agentcore.agent import Agent
from agentcore.config_loader import load_agents_from_dir, load_supervisor_config

DEFAULT_SUPERVISOR_CONFIG = "config/supervisor.yaml"
DEFAULT_MODEL = "claude-opus-4-7"
DEFAULT_MAX_TOKENS = 8096


def _build_agent_tool_definition(agent: Agent) -> dict:
    """Build an Anthropic tool schema that represents a specialist agent."""
    return {
        "name": agent.name,
        "description": agent.description,
        "input_schema": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": (
                        "The question to send to this specialist. "
                        "Be specific and include all relevant context."
                    ),
                }
            },
            "required": ["question"],
        },
    }


class SupervisorAgent:
    """
    Config-driven supervisor that routes queries to specialist agents.

    Agents are loaded from YAML files in the configured agents_dir.
    The supervisor itself is also configured via YAML (config/supervisor.yaml).

    The supervisor treats each specialist as a Claude tool — it decides which
    agent(s) to call, calls them, and synthesizes a final answer.
    """

    def __init__(
        self,
        client: anthropic.Anthropic,
        supervisor_config_path: str | Path = DEFAULT_SUPERVISOR_CONFIG,
    ):
        self.client = client

        # Load supervisor config
        cfg = load_supervisor_config(supervisor_config_path)
        self._system_prompt = cfg["system_prompt"].strip()
        self._model = cfg.get("model", DEFAULT_MODEL)
        self._max_tokens = int(cfg.get("max_tokens", DEFAULT_MAX_TOKENS))

        # Auto-discover and load specialist agents
        agents_dir = cfg.get("agents_dir", "config/agents")
        self._agents: dict[str, Agent] = {
            agent.name: agent
            for agent in load_agents_from_dir(agents_dir, client)
        }

        # Build tool definitions for each agent (the supervisor "calls" agents as tools)
        self._agent_tool_definitions = [
            _build_agent_tool_definition(agent)
            for agent in self._agents.values()
        ]

        # Inject agent descriptions into the system prompt
        agent_summary = "\n".join(
            f"  • {a.name}: {a.description}" for a in self._agents.values()
        )
        self._system_prompt = self._system_prompt.replace(
            "<<AGENTS>>",
            f"Available specialist agents:\n{agent_summary}",
        )

    @property
    def agent_names(self) -> list[str]:
        return list(self._agents.keys())

    def run(self, user_query: str, verbose: bool = False) -> str:
        """
        Process a user query end-to-end.
        Returns the final synthesized answer string.
        """
        messages: list[dict[str, Any]] = [{"role": "user", "content": user_query}]

        if verbose:
            print(f"\n[Supervisor] Query: {user_query}")
            print(f"[Supervisor] Available agents: {self.agent_names}")

        while True:
            response = self.client.messages.create(
                model=self._model,
                max_tokens=self._max_tokens,
                system=self._system_prompt,
                tools=self._agent_tool_definitions,
                messages=messages,
            )

            tool_use_blocks = [b for b in response.content if b.type == "tool_use"]

            # No more delegations → return the synthesized answer
            if not tool_use_blocks or response.stop_reason == "end_turn":
                for block in response.content:
                    if hasattr(block, "text"):
                        return block.text
                return ""

            messages.append({"role": "assistant", "content": response.content})

            # Call each specialist and collect results
            tool_results = []
            for block in tool_use_blocks:
                agent_name = block.name
                question = block.input.get("question", user_query)

                if verbose:
                    print(f"[Supervisor] → {agent_name}: {question}")

                agent = self._agents.get(agent_name)
                if agent is None:
                    answer = json.dumps({"error": f"Unknown agent: '{agent_name}'"})
                else:
                    answer = agent.run(question)
                    if verbose:
                        preview = answer[:200] + "..." if len(answer) > 200 else answer
                        print(f"[{agent_name}] ↩ {preview}")

                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": answer,
                })

            messages.append({"role": "user", "content": tool_results})
