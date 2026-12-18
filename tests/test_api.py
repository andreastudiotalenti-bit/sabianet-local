"""Offline tests for the command sender (no Home Assistant needed).

Run with:  python tests/test_api.py
"""
import asyncio
import importlib.util
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "sabianet_local"

# Minimal stand-ins so api.py can be imported without aiohttp / Home Assistant.
aiohttp = types.ModuleType("aiohttp")
aiohttp.ClientTimeout = lambda **kw: None
aiohttp.ClientError = Exception
aiohttp.ClientSession = object
sys.modules.setdefault("aiohttp", aiohttp)
pkg = types.ModuleType("sabianet_local")
pkg.__path__ = [str(ROOT)]
sys.modules["sabianet_local"] = pkg


def _load(name):
    spec = importlib.util.spec_from_file_location(f"sabianet_local.{name}", ROOT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_load("protocol")
api = _load("api")

# What the panel really sends back for /cmd: chunked header, unchunked body,
# then a stray chunk terminator. aiohttp rejects it ("Bad status line").
MALFORMED = b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n{ "result": true }\r\n0\r\n\r\n'


def test_command_accepted():
    ok = api.command_accepted
    assert ok(MALFORMED.decode())
    assert ok('0\r\n\r\n{ "result": true }')
    assert ok('noise { "x": 1 } { "result": true }')
    assert ok("0")
    assert ok("0\r\n\r\n")
    assert not ok('{ "result": false }')
    assert not ok('HTTP/1.1 200 OK\r\n\r\n{ "result": false }')
    assert not ok("")


def test_send_command_against_fake_panel():
    async def run():
        seen = {}

        async def handle(reader, writer):
            seen["req"] = await reader.read(4096)
            writer.write(MALFORMED)
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        client = api.SabianetClient(None, f"127.0.0.1:{port}")
        await client.send_command(0, 0, 7, 1792, "01FF0000")
        server.close()
        await server.wait_closed()
        req = seen["req"].decode()
        assert req.startswith("POST /cmd HTTP/1.1")
        assert req.endswith("add1=0&add2=0&add3=7&start=1792&data=01FF0000")

    asyncio.run(run())


def test_bare_zero_reply_is_success():
    async def run():
        async def handle(reader, writer):
            await reader.read(4096)
            writer.write(b"0\r\n\r\n")
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        client = api.SabianetClient(None, f"127.0.0.1:{port}")
        await client.send_command(0, 0, 7, 1792, "01FF")
        server.close()
        await server.wait_closed()

    asyncio.run(run())


def test_refused_command_raises():
    async def run():
        async def handle(reader, writer):
            await reader.read(4096)
            writer.write(b'HTTP/1.1 200 OK\r\n\r\n{ "result": false }')
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        client = api.SabianetClient(None, f"127.0.0.1:{port}")
        try:
            await client.send_command(0, 0, 7, 1792, "01FF")
        except api.SabianetError:
            pass
        else:
            raise AssertionError("refused command did not raise")
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(run())


if __name__ == "__main__":
    test_command_accepted()
    test_send_command_against_fake_panel()
    test_bare_zero_reply_is_success()
    test_refused_command_raises()
    print("api tests OK")
