import argparse
import asyncio
import errno
import json
import sys
from collections.abc import AsyncIterator
from contextlib import nullcontext, suppress
from itertools import count
from pathlib import Path
from secrets import randbelow

from pydantic import JsonValue, ValidationError

from .luadata import quote
from .state_schema import StateDump


class BridgeError(Exception):
    pass


class Bridge:
    def __init__(self, listen_port=39998, tts_port=39999, *, timeout=5.0):
        self.listen_port = listen_port
        self.tts_port = tts_port
        self.timeout = timeout
        self._server: asyncio.Server | None = None
        self._clients: set[asyncio.StreamWriter] = set()
        self._ids = count(1 + randbelow(1 << 30))
        self._pending: dict[int, asyncio.Future] = {}
        self._events: asyncio.Queue[dict | None] = asyncio.Queue()

    async def start(self):
        if self._server is not None:
            return
        self._events = asyncio.Queue()
        try:
            self._server = await asyncio.start_server(
                self._receive, "127.0.0.1", self.listen_port
            )
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) in (
                10013,
                10048,
            ):
                raise BridgeError(
                    f"다른 도구(VSCode TTS 확장 등)가 {self.listen_port}을 사용 중입니다"
                ) from exc
            raise
        self.listen_port = self._server.sockets[0].getsockname()[1]

    async def close(self):
        server, self._server = self._server, None
        if server is None:
            return
        server.close()
        for writer in self._clients:
            writer.close()
        for future in self._pending.values():
            if not future.done():
                future.set_result(None)
        self._events.put_nowait(None)
        await server.wait_closed()

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, *exc):
        await self.close()

    async def _receive(self, reader, writer):
        self._clients.add(writer)
        try:
            async with asyncio.timeout(self.timeout):
                raw = await reader.read()
            message = json.loads(raw)
            if not isinstance(message, dict):
                raise TypeError
            ident = message.get("returnID")
            kind = message.get("messageID")
            if kind in (3, 5) and type(ident) is int:
                future = self._pending.get(ident)
                if future is not None and not future.done():
                    future.set_result(message)
                    if kind == 5 and message.keys() <= {
                        "messageID",
                        "returnID",
                        "returnValue",
                    }:
                        return
            self._events.put_nowait(message)
        except (TypeError, ValueError, RecursionError, OSError):
            if self._server is not None:
                self._events.put_nowait({"error": "TTS 수신 메시지를 읽을 수 없습니다"})
        finally:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()
            self._clients.discard(writer)

    async def _send(self, message):
        payload = json.dumps(message, allow_nan=False).encode()
        server = self._server
        if server is None:
            raise BridgeError("브리지 수신기를 먼저 시작하세요")
        while self._server is server:
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", self.tts_port)
            except ConnectionRefusedError:
                await asyncio.sleep(0.1)
                continue
            try:
                if self._server is not server:
                    raise BridgeError("브리지 연결이 종료되었습니다")
                writer.write(payload)
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()
            return
        raise BridgeError("브리지 연결이 종료되었습니다")

    async def exec_lua(self, script: str, timeout: float | None = None) -> JsonValue:
        ident = next(self._ids)
        future = asyncio.get_running_loop().create_future()
        self._pending[ident] = future
        try:
            async with asyncio.timeout(self.timeout if timeout is None else timeout):
                await self._send(
                    {"messageID": 3, "guid": "-1", "script": script, "returnID": ident}
                )
                reply = await future
                if reply is None:
                    raise BridgeError("브리지 연결이 종료되었습니다")
                if reply["messageID"] == 3:
                    raise BridgeError(f"Lua 실행 오류: {reply.get('error', '')}")
                return reply.get("returnValue")
        except TimeoutError as exc:
            raise TimeoutError("TTS 실행 응답 시간이 초과되었습니다") from exc
        finally:
            del self._pending[ident]
            future.cancel()

    async def send_custom(self, msg: dict):
        try:
            async with asyncio.timeout(self.timeout):
                await self._send({"messageID": 2, "customMessage": msg})
        except TimeoutError as exc:
            raise TimeoutError("TTS 연결 시간이 초과되었습니다") from exc

    async def dump(self, viewer: str | None = None) -> StateDump:
        arg = "nil" if viewer is None else quote(viewer)
        value = await self.exec_lua(f"return SL_dumpState({arg})")
        if not isinstance(value, str):
            raise BridgeError("상태 덤프가 JSON 문자열이 아닙니다")
        try:
            return StateDump.model_validate_json(value)
        except ValidationError as exc:
            raise BridgeError("상태 덤프 형식이 잘못되었습니다") from exc

    async def events(self) -> AsyncIterator[dict]:
        queue = self._events
        if self._server is None:
            return
        while (event := await queue.get()) is not None:
            yield event
        queue.put_nowait(None)


async def _run(args):
    async with Bridge() as bridge:
        if args.command == "ping":
            if await bridge.exec_lua('return "pong"') != "pong":
                raise BridgeError("TTS 확인 응답이 잘못되었습니다")
            print("pong")
        elif args.command == "exec":
            value = await bridge.exec_lua(args.script)
            print(
                value
                if isinstance(value, str)
                else json.dumps(value, ensure_ascii=False)
            )
        elif args.command == "dump":
            state = await bridge.dump(args.viewer)
            data = state.model_dump_json(by_alias=True, exclude_unset=True, indent=2)
            if args.out:
                args.out.write_text(data + "\n", encoding="utf-8")
            else:
                print(data)
        elif args.command == "watch":
            output = (
                args.log.open("a", encoding="utf-8")
                if args.log
                else nullcontext(sys.stdout)
            )
            with output as stream:
                async for event in bridge.events():
                    print(
                        json.dumps(event, ensure_ascii=False), file=stream, flush=True
                    )


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sl-bridge")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ping")
    commands.add_parser("exec").add_argument("script")
    dump = commands.add_parser("dump")
    dump.add_argument("--viewer")
    dump.add_argument("--out", type=Path)
    commands.add_parser("watch").add_argument("--log", type=Path)
    try:
        asyncio.run(_run(parser.parse_args(argv)))
    except KeyboardInterrupt:
        return 130
    except (BridgeError, TimeoutError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"입출력 오류 ({exc.errno})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
