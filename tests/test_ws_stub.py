"""AYON metadata writes of `PremiereServerStub`, without Premiere.

`ayon_premiere.api` needs the AYON launcher's environment, so the stub
module is loaded on its own with its websocket imports replaced.
"""
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

WS_STUB = (
    Path(__file__).resolve().parents[1]
    / "client" / "ayon_premiere" / "api" / "ws_stub.py"
)


@pytest.fixture
def stub(monkeypatch):
    package = types.ModuleType("premiere_api")
    package.__path__ = [str(WS_STUB.parent)]
    webserver = types.ModuleType("premiere_api.webserver")
    webserver.WebServerTool = object
    wsrpc = types.ModuleType("wsrpc_aiohttp")
    wsrpc.WebSocketAsync = object
    for name, module in (
        ("premiere_api", package),
        ("premiere_api.webserver", webserver),
        ("wsrpc_aiohttp", wsrpc),
    ):
        monkeypatch.setitem(sys.modules, name, module)
    spec = importlib.util.spec_from_file_location(
        "premiere_api.ws_stub", WS_STUB)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    stored = []

    class Client:
        def call(self, route, payload):
            assert route == "Premiere.imprint"
            stored[:] = json.loads(payload)

    stub = module.PremiereServerStub.__new__(module.PremiereServerStub)
    stub.websocketserver = types.SimpleNamespace(call=lambda result: result)
    stub.client = Client()
    stub.get_metadata = lambda: json.loads(json.dumps(stored))
    stub.get_items = lambda **kwargs: []
    stub.stored = stored
    return stub


def test_publish_context_is_replaced(stub):
    stub.imprint("publish_context", {"id": "publish_context", "value": 1})
    stub.imprint("publish_context", {"id": "publish_context", "value": 2})

    assert stub.stored == [{"id": "publish_context", "value": 2}]


def test_instances_are_kept_next_to_publish_context(stub):
    instance = {"id": "ayon.create.instance", "instance_id": "abc"}
    stub.imprint("abc", instance)
    stub.imprint("publish_context", {"id": "publish_context", "value": 1})
    stub.imprint("abc", dict(instance, active=False))

    assert stub.stored == [
        dict(instance, active=False),
        {"id": "publish_context", "value": 1},
    ]
