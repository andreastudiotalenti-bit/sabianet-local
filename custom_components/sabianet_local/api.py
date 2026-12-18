"""Small client for the local HTTP interface of a SabiaNet touch panel."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import aiohttp

from .protocol import SabianetError, parse_json

_LOGGER = logging.getLogger(__name__)

_TIMEOUT = aiohttp.ClientTimeout(total=10)
_FORM = {"Content-Type": "application/x-www-form-urlencoded"}


class SabianetConnectionError(SabianetError):
    """The panel could not be reached."""


class SabianetClient:
    """Read data from the panel and send commands to it."""

    def __init__(self, session: aiohttp.ClientSession, host: str) -> None:
        self._session = session
        self.host = host.strip().rstrip("/")
        if self.host.startswith("http://"):
            self.host = self.host[7:]
        self._base = f"http://{self.host}"

    async def _request(self, method: str, path: str, body: str | None = None) -> str:
        last: Exception | None = None
        # The panel's small web server sometimes drops a connection: try again.
        for attempt in range(3):
            try:
                async with self._session.request(
                    method,
                    f"{self._base}/{path}",
                    data=body,
                    headers=_FORM if body is not None else None,
                    timeout=_TIMEOUT,
                ) as resp:
                    resp.raise_for_status()
                    raw = await resp.read()
                    return raw.decode("utf-8", errors="replace")
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                last = err
                if method != "GET":
                    break
                await asyncio.sleep(0.5 * (attempt + 1))
        raise SabianetConnectionError(f"{method} /{path}: {last}") from last

    async def get(self, path: str) -> dict[str, Any]:
        return parse_json(await self._request("GET", path))

    async def get_status(self) -> dict[str, Any]:
        return await self.get("status")

    async def get_units(self) -> dict[str, Any]:
        return await self.get("units")

    async def get_groups(self) -> dict[str, Any]:
        return await self.get("groups")

    async def _raw_post(self, path: str, body: str) -> str:
        """POST without a strict HTTP parser.

        The panel's reply to /cmd is not valid HTTP (aiohttp fails with
        "Bad status line"), although the command is carried out. Send the
        request on a fresh connection and read whatever comes back.
        """
        host, _, port = self.host.partition(":")
        payload = body.encode()
        request = (
            f"POST /{path} HTTP/1.1\r\n"
            f"Host: {self.host}\r\n"
            "Content-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {len(payload)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode() + payload
        try:
            async with asyncio.timeout(10):
                reader, writer = await asyncio.open_connection(host, int(port or 80))
                try:
                    writer.write(request)
                    await writer.drain()
                    chunks: list[bytes] = []
                    while True:
                        try:
                            async with asyncio.timeout(3):
                                chunk = await reader.read(4096)
                        except TimeoutError:
                            break
                        if not chunk:
                            break
                        chunks.append(chunk)
                        if b"result" in b"".join(chunks) and b"}" in chunk:
                            break
                finally:
                    writer.close()
                    try:
                        await writer.wait_closed()
                    except OSError:
                        pass
        except (OSError, TimeoutError) as err:
            raise SabianetConnectionError(f"POST /{path}: {err}") from err
        return b"".join(chunks).decode("utf-8", errors="replace")

    async def send_command(
        self, add1: int, add2: int, add3: int, start: int, data: str
    ) -> None:
        body = f"add1={add1}&add2={add2}&add3={add3}&start={start}&data={data}"
        _LOGGER.debug("cmd %s.%s.%s start=%s data=%s", add1, add2, add3, start, data)
        text = await self._raw_post("cmd", body)
        if not command_accepted(text):
            raise SabianetError(f"command refused: {text[-200:]!r}")


def command_accepted(text: str) -> bool:
    """True unless the panel's (possibly malformed) reply is empty or refuses.

    Normally the reply holds {"result": true}; some firmware sends only a
    bare chunk terminator ("0"), which also means the command was taken.
    """
    if not text.strip():
        return False
    if _result_value(text) is False:
        return False
    return True


def _result_value(text: str) -> bool | None:
    """The "result" value found in the reply, or None if there is none."""
    start = text.find("{")
    while start != -1:
        end = text.find("}", start)
        if end == -1:
            break
        try:
            value = json.loads(text[start : end + 1]).get("result")
            if isinstance(value, bool):
                return value
        except (ValueError, AttributeError):
            pass
        start = text.find("{", start + 1)
    return None
