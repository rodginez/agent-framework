"""
Config loader — reads YAML files and builds Agent / Supervisor instances.

Public API:
    load_agent(path, client)             → Agent
    load_agents_from_dir(dir, client)    → list[Agent]  (auto-discovery)
    load_supervisor_config(path)         → dict
"""

from pathlib import Path

import yaml
import anthropic

from agentcore.agent import Agent, AgentConfig


def load_agent(config_path: str | Path, client: anthropic.Anthropic) -> Agent:
    """Load a single agent from a YAML file."""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Agent config not found: {path}")

    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)

    config = AgentConfig.from_dict(data)
    return Agent(config, client)


def load_agents_from_dir(
    agents_dir: str | Path,
    client: anthropic.Anthropic,
) -> list[Agent]:
    """
    Auto-discover and load all *.yaml files in agents_dir.
    Returns agents sorted by filename for deterministic ordering.
    Ignores files whose name starts with '_' (useful for disabled/draft agents).
    """
    directory = Path(agents_dir)
    if not directory.is_dir():
        raise NotADirectoryError(f"Agents directory not found: {directory}")

    yaml_files = sorted(
        f for f in directory.glob("*.yaml") if not f.name.startswith("_")
    )
    if not yaml_files:
        raise ValueError(f"No agent YAML configs found in: {directory}")

    agents = []
    for path in yaml_files:
        try:
            agents.append(load_agent(path, client))
        except Exception as exc:
            raise RuntimeError(f"Failed to load agent from {path}: {exc}") from exc

    return agents


def load_supervisor_config(config_path: str | Path) -> dict:
    """Load the supervisor YAML config as a plain dict."""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Supervisor config not found: {path}")

    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)
