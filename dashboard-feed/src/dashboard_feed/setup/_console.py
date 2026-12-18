"""How setup talks to the user."""

from collections.abc import Callable
from typing import Any, Protocol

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


def _ask_list(
    factory: Callable[..., Any], prompt: str, items: list[str], **options: Any
) -> Any:
    """Run a questionary list prompt over the items, valued by index; Ctrl-C and the
    end of input cancel setup."""
    choices = [questionary.Choice(item, value=i) for i, item in enumerate(items)]
    try:
        return factory(prompt, choices=choices, **options).unsafe_ask()
    except EOFError, KeyboardInterrupt:
        raise SetupCancelled from None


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
        """Pick one item with the arrow keys, or type to narrow the list; Ctrl-C
        cancels setup."""
        # The search filter needs the j/k keys off: they are letters to type.
        return int(
            _ask_list(
                questionary.select,
                prompt,
                items,
                use_search_filter=True,
                use_jk_keys=False,
            )
        )

    def tick(self, prompt: str, items: list[str]) -> list[int]:
        """Tick items with Space; Ctrl-C cancels setup."""
        return sorted(_ask_list(questionary.checkbox, prompt, items))
