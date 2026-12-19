"""Model-free controls for one bounded Fabro cancellation transport."""

import asyncio

import httpx
import pytest

from forge_factory.afo.dependency_wait import probe_delay
from forge_factory.fabro.client import FabroClient, FabroUnavailable


class HeaderOnlyResponse(httpx.AsyncByteStream):
    def __init__(self):
        self.closed = False

    async def __aiter__(self):
        raise AssertionError("Cancellation must not read the response body")
        yield b""

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize("status", [202, 302, 401, 409, 500])
def test_bounded_cancel_posts_once_without_following_redirect_or_reading_body(status, monkeypatch):
    requests = []
    payload = HeaderOnlyResponse()

    async def handle(request):
        requests.append(request)
        return httpx.Response(status, headers={"Location": "http://127.0.0.1:32291/other"}, stream=payload)

    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:32292")
    with FabroClient("http://127.0.0.1:32290", token="fixture-token", transport=httpx.MockTransport(handle)) as client:
        assert client.bounded_cancel("fixture-run_1", timeout_s=1) == status

    request, = requests
    assert request.method == "POST"
    assert str(request.url) == "http://127.0.0.1:32290/api/v1/runs/fixture-run_1/cancel"
    assert request.headers["authorization"] == "Bearer fixture-token"
    assert request.content == b""
    assert payload.closed


@pytest.mark.parametrize("run_id,timeout", [("", 1), ("other/run", 1), ("../run", 1), ("a?x=1", 1),
                                            ("a%2fb", 1), ("a" * 129, 1), (None, 1), ("a", True),
                                            ("a", 0), ("a", 6.1), ("a", float("nan")), ("a", float("inf"))])
def test_bounded_cancel_rejects_invalid_id_or_deadline_before_transport(run_id, timeout):
    async def handle(request):
        pytest.fail("Invalid cancel arguments reached the transport")

    with FabroClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(FabroUnavailable, match="BOUNDED_CANCEL_ARGUMENT_INVALID"):
            client.bounded_cancel(run_id, timeout_s=timeout)


def test_bounded_cancel_times_out_and_never_retries():
    sent = []

    async def handle(request):
        sent.append(request.method)
        await asyncio.sleep(10)
        pytest.fail("The total deadline failed to cancel the request")

    with FabroClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(FabroUnavailable, match="BOUNDED_CANCEL_TIMEOUT"):
            client.bounded_cancel("fixture-run", timeout_s=0.03)

    assert sent == ["POST"]


def test_bounded_cancel_reports_uncertain_transport_once():
    sent = []

    async def handle(request):
        sent.append(request.method)
        raise httpx.ReadError("fixture loss", request=request)

    with FabroClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(FabroUnavailable, match="BOUNDED_CANCEL_TRANSPORT_UNAVAILABLE"):
            client.bounded_cancel("fixture-run", timeout_s=1)

    assert sent == ["POST"]


def test_bounded_cancel_refuses_running_event_loop():
    async def run():
        with FabroClient() as client:
            with pytest.raises(FabroUnavailable, match="BOUNDED_CANCEL_SYNC_IN_ASYNC_CONTEXT"):
                client.bounded_cancel("fixture-run", timeout_s=1)

    asyncio.run(run())


def test_ordinary_cancel_still_returns_status():
    def handle(request):
        assert request.method == "POST"
        assert request.url.path == "/api/v1/runs/fixture-run/cancel"
        return httpx.Response(202)

    with FabroClient(transport=httpx.MockTransport(handle)) as client:
        assert client.cancel("fixture-run") == 202


def test_cancel_ordinals_share_bounded_dependency_wait_delays():
    assert [probe_delay(i) for i in range(3)] == [15, 30, 60]
    assert probe_delay(100) == 600
    assert probe_delay(2, minimum=5, maximum=12) == 12
