"""How setup talks to the user."""

from typing import Protocol


class SetupCancelled(Exception):
    """The user ended input before setup finished."""


class Console(Protocol):
    """Where setup asks and says things."""

    def ask(self, prompt: str) -> str:
        """Ask a question and return the answer."""

    def say(self, line: str) -> None:
        """Show a line."""


class StdioConsole:
    """The terminal."""

    def ask(self, prompt: str) -> str:
        """Prompt on the terminal; the end of input cancels setup."""
        try:
            return input(prompt)
        except (EOFError, KeyboardInterrupt):
            raise SetupCancelled from None

    def say(self, line: str) -> None:
        """Print a line."""
        print(line)
