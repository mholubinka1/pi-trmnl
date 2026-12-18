from collections.abc import Callable, Iterator

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from dashboard_feed.setup import SetupCancelled, StdioConsole

DOWN, ENTER, SPACE, CTRL_C = "\x1b[B", "\r", " ", "\x03"


Keys = Callable[[str], None]


@pytest.fixture
def keys() -> Iterator[Keys]:
    """The terminal's keyboard: what is sent here is what the user types. A Ctrl-C
    follows, so a prompt still waiting for keys cancels instead of hanging the test."""
    with (
        create_pipe_input() as pipe,
        create_app_session(input=pipe, output=DummyOutput()),
    ):
        yield lambda typed: pipe.send_text(typed + CTRL_C)


def test_the_terminal_picks_the_item_the_user_moves_to(keys: Keys) -> None:
    # Given a list of stations and "Done"
    keys(DOWN + ENTER)

    # When the user moves down once and presses Enter
    picked = StdioConsole().choose("Station to add", ["Elm", "Oak", "Done"])

    # Then the second item is picked
    assert picked == 1


def test_the_terminal_picks_the_first_item_on_enter(keys: Keys) -> None:
    keys(ENTER)

    assert StdioConsole().choose("Station to add", ["Elm", "Oak", "Done"]) == 0


@pytest.mark.parametrize(
    ("typed", "ticked"),
    [(SPACE + DOWN + DOWN + SPACE + ENTER, [0, 2]), (ENTER, [])],
    ids=["first and third", "nothing"],
)
def test_the_terminal_ticks_the_items_the_user_marks(
    keys: Keys, typed: str, ticked: list[int]
) -> None:
    # Given a list of destinations
    keys(typed)

    # When the user ticks items with Space and presses Enter
    result = StdioConsole().tick("Direction A destinations", ["X", "Y", "Z", "T"])

    # Then those items' indexes are returned in list order
    assert result == ticked


@pytest.mark.parametrize("kind", ["choose", "tick"])
def test_interrupting_a_terminal_list_cancels_setup(keys: Keys, kind: str) -> None:
    # Given a list is showing
    keys(CTRL_C)

    # When the user presses Ctrl-C, then setup is cancelled
    with pytest.raises(SetupCancelled):
        getattr(StdioConsole(), kind)("Station to add", ["Elm", "Done"])


STOPS = [
    "Alder Road (K) towards Uptown; routes 12, 73; 80 m",
    "Beech Lane (M) towards Downtown; routes 5; 150 m",
    "Done",
]


@pytest.mark.parametrize(
    ("typed", "picked"),
    [("5", 1), ("BEECH", 1), ("alder", 0)],
    ids=["a route", "a name in capitals", "part of a name"],
)
def test_typing_narrows_a_terminal_list_to_the_matching_items(
    keys: Keys, typed: str, picked: int
) -> None:
    # Given a list of stops
    # When the user types a route or part of a name and presses Enter
    keys(typed + ENTER)

    # Then the first item that matches, ignoring case, is picked
    assert StdioConsole().choose("Stop to add", STOPS) == picked
