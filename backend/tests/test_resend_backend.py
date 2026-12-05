"""The Resend email backend: payload shape, failure behaviour, and that the key never leaks."""

import httpx
import pytest
from django.core.mail import EmailMultiAlternatives

from apps.common import resend_backend
from apps.common.resend_backend import ResendEmailBackend


def _backend(handler, **kw):
    backend = ResendEmailBackend(api_key=kw.pop("api_key", "re_test_key"), **kw)
    real_client = httpx.Client

    def client(**ckw):
        return real_client(transport=httpx.MockTransport(handler), **ckw)

    resend_backend.httpx.Client = client
    return backend, lambda: setattr(resend_backend.httpx, "Client", real_client)


def test_sends_text_and_html_with_bearer_key():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["json"] = __import__("json").loads(request.content)
        return httpx.Response(200, json={"id": "abc"})

    backend, restore = _backend(handler)
    try:
        msg = EmailMultiAlternatives(
            "Hi", "plain", "Bridgga <a@x.com>", ["b@y.com"], reply_to=["r@x.com"]
        )
        msg.attach_alternative("<b>rich</b>", "text/html")
        assert backend.send_messages([msg]) == 1
    finally:
        restore()
    assert seen["auth"] == "Bearer re_test_key"
    assert seen["json"]["from"] == "Bridgga <a@x.com>"
    assert seen["json"]["to"] == ["b@y.com"]
    assert seen["json"]["text"] == "plain"
    assert seen["json"]["html"] == "<b>rich</b>"
    assert seen["json"]["reply_to"] == ["r@x.com"]


def test_a_rejected_send_raises_and_does_not_leak_the_key(caplog):
    backend, restore = _backend(
        lambda r: httpx.Response(403, json={"message": "domain not verified"})
    )
    try:
        msg = EmailMultiAlternatives("Hi", "plain", "a@x.com", ["b@y.com"])
        with pytest.raises(httpx.HTTPStatusError):
            backend.send_messages([msg])
    finally:
        restore()
    assert "re_test_key" not in caplog.text
    assert "domain not verified" in caplog.text


def test_fail_silently_counts_only_what_was_sent():
    backend, restore = _backend(lambda r: httpx.Response(500), fail_silently=True)
    try:
        assert (
            backend.send_messages([EmailMultiAlternatives("Hi", "p", "a@x.com", ["b@y.com"])]) == 0
        )
    finally:
        restore()


def test_missing_key_is_an_error_not_a_silent_drop():
    backend = ResendEmailBackend(api_key="")
    with pytest.raises(ValueError):
        backend.send_messages([EmailMultiAlternatives("Hi", "p", "a@x.com", ["b@y.com"])])
