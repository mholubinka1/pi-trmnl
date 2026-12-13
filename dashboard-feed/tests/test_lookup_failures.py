from collections.abc import Callable

import httpx
import pytest

from dashboard_feed.__main__ import main


def answers_503(_: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


def times_out(request: httpx.Request) -> httpx.Response:
    # httpx's own timeouts carry an empty message.
    raise httpx.ReadTimeout("", request=request)


@pytest.mark.parametrize(
    ("command", "service"),
    [("find-stop", "TfL"), ("find-station", "NaPTAN")],
)
@pytest.mark.parametrize("failure", [answers_503, times_out])
def test_lookup_names_the_unavailable_service_and_exits_1(
    command: str,
    service: str,
    failure: Callable[[httpx.Request], httpx.Response],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given the service the lookup needs answers 503 or times out
    # When the operator runs the lookup
    exit_code = main([command, "Example"], transport=httpx.MockTransport(failure))

    # Then it names the service in one line and exits 1
    assert exit_code == 1
    error = capsys.readouterr().err
    assert service in error
    assert len(error.strip().splitlines()) == 1
