"""Talk to the agent.

    python -m water_guard "Can we close pipe 60?"     one question
    python -m water_guard                             a conversation
    python -m water_guard --no-ai "close pipe 60"     without a language model
"""

import argparse
import sys
from pathlib import Path

from water_guard.agent import Agent, Reply
from water_guard.build import build_agent, tracing
from water_guard.config import load_settings
from water_guard.logs import configure_logging

LOG_FILE = Path("logs/water_guard.jsonl")


def show(reply: Reply) -> None:
    reader = "AI" if reply.read_by_model else "rules, without AI"
    print(f"\n{reply.text}\n\n[read by {reader} | reference {reply.trace_id}]\n")


def talk(agent: Agent) -> None:
    print("Ask about a pipe closure in Net3. Press Enter on an empty line to stop.")
    while question := input("> ").strip():
        show(agent.ask(question))


def main() -> int:
    parser = argparse.ArgumentParser(prog="water_guard", description="Check pipe closures in Net3.")
    parser.add_argument("question", nargs="*", help="your question, for example in quotes")
    parser.add_argument("--no-ai", action="store_true", help="read the question with rules only")
    arguments = parser.parse_args()

    settings = load_settings()
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as log, tracing(settings) as is_traced:
        configure_logging(settings.log_level, log)
        print(f"Future AGI tracing: {'on' if is_traced else 'off, no keys in .env'}")
        agent = build_agent(settings, use_model=not arguments.no_ai)
        if not arguments.question:
            talk(agent)
            return 0
        reply = agent.ask(" ".join(arguments.question))
        show(reply)
    return 1 if reply.kind == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
