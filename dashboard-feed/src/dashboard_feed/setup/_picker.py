"""Choosing from a numbered list."""

from dashboard_feed.setup._console import Console


def pick_number(console: Console, prompt: str, count: int) -> int | None:
    """Ask until the answer is a number from 1 to count (returned as an index from
    0), or blank (None)."""
    while True:
        answer = console.ask(prompt).strip()
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= count:
            return int(answer) - 1
        console.say(f"Enter a number from 1 to {count}, or leave it blank.")
