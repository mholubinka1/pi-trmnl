"""How setup talks to the user."""

from typing import Protocol

import questionary


class SetupCancelled(Exception):
    """The user ended input before setup finished."""


class Console(Protocol):
    """Where setup asks and says things."""

    def ask(self, prompt: str) -> str:
        """Ask a question and return the answer."""

    def say(self, line: str) -> None:
        """Show a line."""

    def choose(self, prompt: str, items: list[str]) -> int:
        """Pick one item from an arrow-key list; return its index."""

    def tick(self, prompt: str, items: list[str]) -> list[int]:
        """Tick any items in an arrow-key list; return their indexes in list order."""


class StdioConsole:
    """The terminal."""

    def ask(self, prompt: str) -> str:
        """Prompt on the terminal; the end of input cancels setup."""
        try:
            return input(prompt)
        except EOFError, KeyboardInterrupt:
            raise SetupCancelled from None

    def say(self, line: str) -> None:
        """Print a line."""
        print(line)

    def choose(self, prompt: str, items: list[str]) -> int:
        """Pick one item with the arrow keys; Ctrl-C cancels setup."""
        choices = [questionary.Choice(item, value=i) for i, item in enumerate(items)]
        try:
            return int(questionary.select(prompt, choices=choices).unsafe_ask())
        except EOFError, KeyboardInterrupt:
            raise SetupCancelled from None

    def tick(self, prompt: str, items: list[str]) -> list[int]:
        """Tick items with Space; Ctrl-C cancels setup."""
        choices = [questionary.Choice(item, value=i) for i, item in enumerate(items)]
        try:
            return sorted(questionary.checkbox(prompt, choices=choices).unsafe_ask())
        except EOFError, KeyboardInterrupt:
            raise SetupCancelled from None
