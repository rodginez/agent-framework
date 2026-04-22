"""
Generic config-driven Agent.

Loads everything it needs from a YAML config dict:
  - system_prompt  — specialist instructions
  - tools          — list of tool names (resolved from the registry at load time)
  - model          — Claude model to use
  - max_tokens     — response token budget

No agent-specific Python subclasses needed.
Adding a new specialist = drop a YAML file in config/agents/ and restart.
"""

import json
from dataclasses import dataclass, field
from typing import Any

import anthropic

from agentcore.registry import build_tool_definitions, build_tool_map

DEFAULT_MODEL = "claude-opus-4-7"
DEFAULT_MAX_TOKENS = 4096


@dataclass
class AgentConfig:
    """Parsed, validated agent configuration."""

    name: str
    description: str
    system_prompt: str
    tool_names: list[str] = field(default_factory=list)
    model: str = DEFAULT_MODEL
    max_tokens: int = DEFAULT_MAX_TOKENS

    @classmethod
    def from_dict(cls, data: dict) -> "AgentConfig":
        required = ("name", "description", "system_prompt")
        for key in required:
            if key not in data:
                raise ValueError(f"Agent config missing required field: '{key}'")
        return cls(
            name=data["name"],
            description=data["description"],
            system_prompt=data["system_prompt"].strip(),
            tool_names=data.get("tools", []),
            model=data.get("model", DEFAULT_MODEL),
            max_tokens=int(data.get("max_tokens", DEFAULT_MAX_TOKENS)),
        )


class Agent:
    """
    A specialist agent that runs Claude with a configured system prompt and tool set.

    Runs the full agentic tool-use loop:
      user message → Claude → tool calls → results → Claude → ... → final answer

    Usage:
        config = AgentConfig.from_dict(yaml_data)
        agent = Agent(config, anthropic_client)
        answer = agent.run("Your question here")
    """

    def __init__(self, config: AgentConfig, client: anthropic.Anthropic):
        self.config = config
        self.client = client
        # Resolved at construction time — fails fast if a tool name is unknown
        self._tool_definitions = build_tool_definitions(config.tool_names)
        self._tool_map = build_tool_map(config.tool_names)

    @property
    def name(self) -> str:
        return self.config.name

    @property
    def description(self) -> str:
        return self.config.description

    def _dispatch_tool(self, tool_name: str, tool_input: dict) -> str:
        fn = self._tool_map.get(tool_name)
        if fn is None:
            return json.dumps({"error": f"Unknown tool: '{tool_name}'"})
        try:
            return json.dumps(fn(**tool_input), ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"error": str(exc)})

    def run(self, user_message: str) -> str:
        """
        Run the agentic tool-use loop for a single query.
        Returns the final text answer from Claude.
        """
        messages: list[dict[str, Any]] = [{"role": "user", "content": user_message}]

        while True:
            kwargs: dict[str, Any] = {
                "model": self.config.model,
                "max_tokens": self.config.max_tokens,
                "system": self.config.system_prompt,
                "messages": messages,
            }
            if self._tool_definitions:
                kwargs["tools"] = self._tool_definitions

            response = self.client.messages.create(**kwargs)

            tool_use_blocks = [b for b in response.content if b.type == "tool_use"]

            # No more tool calls → return the final answer
            if not tool_use_blocks or response.stop_reason == "end_turn":
                for block in response.content:
                    if hasattr(block, "text"):
                        return block.text
                return ""

            # Append assistant turn
            messages.append({"role": "assistant", "content": response.content})

            # Execute all tool calls, collect results
            tool_results = []
            for block in tool_use_blocks:
                result = self._dispatch_tool(block.name, block.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result,
                })

            messages.append({"role": "user", "content": tool_results})
