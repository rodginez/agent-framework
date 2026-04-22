"""
agentcore — generic multi-agent supervisor engine.

Drop-in for any problem domain. Provides:
  - Agent: config-driven specialist powered by Claude tool use
  - SupervisorAgent: routes queries to specialists via Claude tool use
  - Tool registry: map tool names → functions + Anthropic schemas
  - Config loaders: YAML → Agent / SupervisorAgent

Domain-specific tools live in the sibling tools/ package.
Domain-specific configs live in config/.
"""
