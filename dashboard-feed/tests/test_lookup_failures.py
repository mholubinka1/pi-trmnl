import httpx
import pytest

from dashboard_feed.__main__ import main


def unavailable(_: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


@pytest.mark.parametrize(
    ("command", "service"),
    [("find-stop", "TfL"), ("find-station", "NaPTAN")],
)
def test_lookup_names_the_unavailable_service_and_exits_1(
    command: str, service: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # Given the service the lookup needs answers 503
    # When the operator runs the lookup
    exit_code = main([command, "Example"], transport=httpx.MockTransport(unavailable))

    # Then it names the service in one line and exits 1
    assert exit_code == 1
    error = capsys.readouterr().err
    assert service in error
    assert len(error.strip().splitlines()) == 1
