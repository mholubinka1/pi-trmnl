"""Choosing from a numbered list."""

from dashboard_feed.setup._console import Console


def numbered(number: int, text: str) -> str:
    """A line of a numbered list."""
    return f"{number:>4}. {text}"


def number_in_range(text: str, count: int) -> int | None:
    """The index from 0 of text read as a number from 1 to count, or None. Only
    ASCII digits count."""
    if not (text.isascii() and text.isdigit()):
        return None
    number = int(text)
    return number - 1 if 1 <= number <= count else None


def pick_number(console: Console, prompt: str, count: int) -> int | None:
    """Ask until the answer is a number from 1 to count (returned as an index from
    0), or blank (None)."""
    while True:
        answer = console.ask(prompt).strip()
        if not answer:
            return None
        index = number_in_range(answer, count)
        if index is not None:
            return index
        console.say(f"Enter a number from 1 to {count}, or leave it blank.")
