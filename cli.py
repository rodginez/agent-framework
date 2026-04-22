"""
Generic Multi-Agent CLI

Usage:
  # Interactive REPL
  python cli.py

  # Single question
  python cli.py "Your question here"

  # Verbose mode (shows routing decisions)
  python cli.py --verbose "Your question here"
"""

import os
import sys
import argparse
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt
from rich.rule import Rule
from rich.text import Text
import yaml

import anthropic
from agentcore.supervisor import SupervisorAgent

# Import domain tools — triggers registration in tools/registry.py
import tools  # noqa: F401

load_dotenv(dotenv_path=Path(__file__).parent / ".env", override=True)
os.chdir(Path(__file__).parent)

console = Console()

# Read domain name from supervisor config
_cfg = {}
_cfg_path = Path("config/supervisor.yaml")
if _cfg_path.exists():
    _cfg = yaml.safe_load(_cfg_path.read_text()) or {}

_domain_line = _cfg.get("system_prompt", "Multi-Agent System").strip().splitlines()[0]
DOMAIN_TITLE = _domain_line[:60] if _domain_line else "Multi-Agent System"

BANNER = f"""
╔══════════════════════════════════════════════════════╗
║  🤖  {DOMAIN_TITLE:<48}  ║
╚══════════════════════════════════════════════════════╝
"""


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Multi-Agent CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "question",
        nargs="?",
        help="Ask a single question (omit for interactive REPL mode)",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Show routing decisions and agent call details",
    )
    return parser


def ask(supervisor: SupervisorAgent, question: str, verbose: bool = False) -> None:
    console.print()
    console.print(Panel(Text(question, style="bold cyan"), title="Question", border_style="cyan"))

    with console.status("[bold yellow]Routing to specialist agents...[/bold yellow]"):
        answer = supervisor.run(question, verbose=verbose)

    console.print()
    console.print(Rule("[bold green]Answer[/bold green]", style="green"))
    console.print(Markdown(answer))
    console.print()


def interactive_loop(supervisor: SupervisorAgent, verbose: bool = False) -> None:
    console.print(BANNER, style="bold magenta")

    agent_names = supervisor.agent_names
    console.print(f"[dim]Specialist agents loaded: {', '.join(agent_names)}[/dim]")
    console.print("Type [bold cyan]exit[/bold cyan] or [bold cyan]quit[/bold cyan] to leave.\n")

    while True:
        try:
            question = Prompt.ask("[bold yellow]Your question[/bold yellow]").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Goodbye![/dim]")
            break

        if not question:
            continue

        if question.lower() in {"exit", "quit", "q"}:
            console.print("[dim]Goodbye![/dim]")
            break

        ask(supervisor, question, verbose=verbose)


def main() -> None:
    parser = build_arg_parser()
    args = parser.parse_args()

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        console.print(
            "[bold red]Error:[/bold red] ANTHROPIC_API_KEY not set. "
            "Copy .env.example → .env and add your key."
        )
        sys.exit(1)

    client = anthropic.Anthropic(api_key=api_key)
    supervisor = SupervisorAgent(client)

    if args.question:
        ask(supervisor, args.question, verbose=args.verbose)
    else:
        interactive_loop(supervisor, verbose=args.verbose)


if __name__ == "__main__":
    main()
