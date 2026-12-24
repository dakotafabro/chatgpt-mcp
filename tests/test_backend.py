import asyncio

import httpx

from chatgpt_mcp import parser

SHARE = "https://chatgpt.com/share/6b1eef99-809c-83e8-af83-58b6920256ec"


def _node(parent, text, role, children=()):
    return {
        "parent": parent,
        "children": list(children),
        "message": {
            "author": {"role": role},
            "content": {"content_type": "text", "parts": [text]},
            "metadata": {},
        },
    }


PAYLOAD = {
    "title": "Branching chat",
    "create_time": 1.0,
    "current_node": "c",
    "mapping": {
        "a": _node(None, "question", "user", ["b", "b2"]),
        "b": _node("a", "first answer", "assistant", ["c"]),
        "b2": _node("a", "discarded answer", "assistant"),
        "c": _node("b", "follow up", "user"),
    },
}


def _run(handler, url=SHARE):
    transport = httpx.MockTransport(handler)
    original = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = transport
        return original(*args, **kwargs)

    parser.httpx.AsyncClient = client
    try:
        return asyncio.run(parser.fetch_conversation(url))
    finally:
        parser.httpx.AsyncClient = original


def test_backend_endpoint_is_read_and_follows_the_current_branch():
    def handler(request):
        assert "/backend-api/share/" in str(request.url)
        return httpx.Response(200, json=PAYLOAD)

    conv = _run(handler)
    assert conv.title == "Branching chat"
    assert [m.content for m in conv.messages] == ["question", "first answer", "follow up"]


def test_falls_back_to_the_page_when_the_backend_endpoint_fails():
    def handler(request):
        if "/backend-api/" in str(request.url):
            return httpx.Response(403)
        return httpx.Response(200, text="<html></html>")

    try:
        _run(handler)
    except ValueError as err:
        assert "Could not extract conversation data" in str(err)
    else:
        raise AssertionError("expected ValueError")


PRIVATE_BODY = "synthetic private conversation text"
LOGIN_PAGE = "<html><body>Log in to continue</body></html>"


def _expect_no_content(handler, url=SHARE):
    try:
        _run(handler, url)
    except ValueError as err:
        assert PRIVATE_BODY not in str(err)
    else:
        raise AssertionError("expected ValueError")


def test_backend_auth_failures_return_no_conversation():
    for status in (401, 403, 404):
        def handler(request, status=status):
            if "/backend-api/" in str(request.url):
                return httpx.Response(status, json={"detail": "Unauthorized"})
            return httpx.Response(200, text=LOGIN_PAGE)

        _expect_no_content(handler)


def test_backend_success_without_a_conversation_is_ignored():
    def handler(request):
        if "/backend-api/" in str(request.url):
            return httpx.Response(200, json={"detail": "Unauthorized"})
        return httpx.Response(200, text=LOGIN_PAGE)

    _expect_no_content(handler)


def test_authenticated_share_links_still_fail_with_a_clear_error():
    url = "https://chatgpt.com/share/e/6b1eef99-809c-83e8-af83-58b6920256ec"

    def handler(request):
        if "/backend-api/" in str(request.url):
            return httpx.Response(401)
        return httpx.Response(200, text=LOGIN_PAGE)

    try:
        _run(handler, url)
    except ValueError as err:
        assert "require authentication" in str(err)
    else:
        raise AssertionError("expected ValueError")


def test_authenticated_share_links_never_use_the_backend_endpoint():
    url = "https://chatgpt.com/share/e/6b1eef99-809c-83e8-af83-58b6920256ec"
    requested = []

    def handler(request):
        requested.append(str(request.url))
        if "/backend-api/" in str(request.url):
            return httpx.Response(200, json=PAYLOAD)
        return httpx.Response(200, text=LOGIN_PAGE)

    try:
        _run(handler, url)
    except ValueError as err:
        assert "require authentication" in str(err)
    else:
        raise AssertionError("expected ValueError")
    assert not any("/backend-api/" in u for u in requested)
