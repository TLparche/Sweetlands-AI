import asyncio
import json
import socket
from argparse import Namespace
from contextlib import asynccontextmanager
from functools import wraps

import pytest

from sweetlands.tts import bridge as module
from sweetlands.tts.bridge import Bridge, BridgeError
from sweetlands.tts.harness import LuaHarness


def async_test(test):
    @wraps(test)
    def run(*args, **kwargs):
        asyncio.run(asyncio.wait_for(test(*args, **kwargs), 10))

    return run


class FakeTTS:
    def __init__(self):
        self.received = asyncio.Queue()

    async def receive(self, reader, writer):
        try:
            message = json.loads(await reader.read())
            self.received.put_nowait(message)
        finally:
            writer.close()
            await writer.wait_closed()

    async def post(self, port, message):
        _, writer = await asyncio.open_connection("127.0.0.1", port)
        raw = json.dumps(message, ensure_ascii=False).encode()
        for start in range(0, len(raw), 8192):
            writer.write(raw[start : start + 8192])
            await writer.drain()
        writer.close()
        await writer.wait_closed()

    async def reply(self, bridge, request, value):
        await self.post(
            bridge.listen_port,
            {
                "messageID": 5,
                "returnID": request["returnID"],
                "returnValue": value,
            },
        )


@asynccontextmanager
async def connected():
    fake = FakeTTS()
    async with (
        await asyncio.start_server(fake.receive, "127.0.0.1", 0) as server,
        Bridge(0, server.sockets[0].getsockname()[1]) as bridge,
    ):
        yield bridge, fake


@async_test
async def test_reordered_returns_and_interleaved_events():
    async with connected() as (bridge, fake):
        tasks = {s: asyncio.create_task(bridge.exec_lua(s)) for s in ("a", "b", "c")}
        requests = [await fake.received.get() for _ in tasks]
        assert len({r["returnID"] for r in requests}) == len(tasks)
        raw_events = [
            {
                "messageID": 3,
                "error": "fault",
                "errorMessagePrefix": "context",
                "guid": "-1",
            },
            {"messageID": 2, "message": "log"},
            {"messageID": 4, "customMessage": {"type": "state_changed", "seq": 7}},
            {"messageID": 1, "scriptStates": []},
            {"messageID": 0, "extra": "new"},
            {"messageID": 19, "future": [False, 0]},
        ]
        for event in raw_events:
            await fake.post(bridge.listen_port, event)
        values = {"a": False, "b": {"large": "한글" * 20000}, "c": None}
        for request in reversed(requests):
            assert (request["messageID"], request["guid"]) == (3, "-1")
            await fake.reply(bridge, request, values[request["script"]])
        assert {s: await task for s, task in tasks.items()} == values
        events = bridge.events()
        assert [await anext(events) for _ in raw_events] == raw_events
        await bridge.send_custom({"type": "ping"})
        assert await fake.received.get() == {
            "messageID": 2,
            "customMessage": {"type": "ping"},
        }


@async_test
async def test_timeout_and_cancel_do_not_consume_later_return():
    async with connected() as (bridge, fake):
        with pytest.raises(TimeoutError):
            await bridge.exec_lua("late", timeout=0.15)
        late = await fake.received.get()
        cancelled = asyncio.create_task(bridge.exec_lua("cancel"))
        await fake.received.get()
        cancelled.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        task = asyncio.create_task(bridge.exec_lua("again"))
        request = await fake.received.get()
        await fake.reply(bridge, late, "stale")
        assert (await anext(bridge.events()))["returnID"] == late["returnID"]
        assert not task.done()
        await fake.reply(bridge, request, 42)
        assert await task == 42


@async_test
async def test_correlated_error_and_shutdown_settle_pending_calls():
    async with connected() as (bridge, fake):
        task = asyncio.create_task(bridge.exec_lua("first"))
        request = await fake.received.get()
        error = {"messageID": 3, "returnID": request["returnID"], "error": "fault"}
        await fake.post(bridge.listen_port, error)
        with pytest.raises(BridgeError, match="fault"):
            await task
        assert await anext(bridge.events()) == error
        task = asyncio.create_task(bridge.exec_lua("second"))
        await fake.received.get()
        await bridge.close()
        with pytest.raises(BridgeError, match="종료"):
            await task


@async_test
async def test_port_conflict_and_reuse_after_close():
    first = Bridge(listen_port=0)
    async with first:
        second = Bridge(listen_port=first.listen_port)
        with pytest.raises(BridgeError, match=f"다른 도구.*{first.listen_port}"):
            await second.start()
        events = asyncio.create_task(anext(first.events(), None))
        await asyncio.sleep(0)
    assert await events is None
    async with second:
        assert second.listen_port == first.listen_port


@async_test
async def test_connect_retries_until_server_is_ready():
    fake = FakeTTS()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.setblocking(False)
        async with Bridge(0, sock.getsockname()[1]) as bridge:
            pending = asyncio.create_task(bridge.exec_lua("test"))
            await asyncio.sleep(0.12)
            async with await asyncio.start_server(fake.receive, sock=sock.dup()):
                request = await fake.received.get()
                await fake.reply(bridge, request, "ok")
                assert await pending == "ok"
                assert fake.received.empty()


@async_test
async def test_dump_validates_json_and_quotes_viewer():
    h = LuaHarness()
    h.lua.execute("""
        sl_require("shell.state")
        SL.state.register("extra", function(viewer) return {viewer=viewer} end)
    """)
    viewer = '"\n\\가'
    async with connected() as (bridge, fake):
        task = asyncio.create_task(bridge.dump(viewer))
        request = await fake.received.get()
        await fake.reply(bridge, request, h.lua.execute(request["script"]))
        assert (await task).model_extra["extra"] == {"viewer": viewer}
        for invalid in (None, "{}", "bad"):
            task = asyncio.create_task(bridge.dump())
            request = await fake.received.get()
            assert request["script"] == "return SL_dumpState(nil)"
            await fake.reply(bridge, request, invalid)
            with pytest.raises(BridgeError, match="덤프"):
                await task


@async_test
async def test_cli_ping_exec_and_dump(monkeypatch, tmp_path, capsys):
    fake = FakeTTS()
    h = LuaHarness()
    async with await asyncio.start_server(fake.receive, "127.0.0.1", 0) as server:
        bridge = Bridge(0, server.sockets[0].getsockname()[1])
        monkeypatch.setattr(module, "Bridge", lambda: bridge)

        async def cli(*args):
            task = asyncio.create_task(asyncio.to_thread(module.main, args))
            request = await fake.received.get()
            assert request["messageID"] == 3
            await fake.reply(bridge, request, h.lua.execute(request["script"]))
            assert await task == 0

        await cli("ping")
        await cli("exec", "return 1+1")
        assert capsys.readouterr().out.splitlines() == ["pong", "2"]
        h.lua.execute('sl_require("shell.state")')
        out = tmp_path / "state.json"
        await cli("dump", "--viewer", "Blue", "--out", str(out))
        data = json.loads(out.read_bytes())
        assert data["schema"] == "sl.tts.state/1" and "players" not in data


@async_test
async def test_watch_appends_complete_json_lines(monkeypatch, tmp_path):
    bridge = Bridge(listen_port=0)
    await bridge.start()
    monkeypatch.setattr(module, "Bridge", lambda: bridge)
    log = tmp_path / "events.jsonl"
    log.write_text('{"old":true}\n', encoding="utf-8")
    task = asyncio.create_task(module._run(Namespace(command="watch", log=log)))
    event = {"messageID": 4, "customMessage": {"x": "한글\n"}, "future": 7}
    await FakeTTS().post(bridge.listen_port, event)
    while len(log.read_text(encoding="utf-8").splitlines()) < 2:
        await asyncio.sleep(0.01)
    await bridge.close()
    await task
    assert [json.loads(s) for s in log.read_bytes().splitlines()] == [
        {"old": True},
        event,
    ]
