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

    async def send_command(
        self, add1: int, add2: int, add3: int, start: int, data: str
    ) -> None:
        body = f"add1={add1}&add2={add2}&add3={add3}&start={start}&data={data}"
        _LOGGER.debug("cmd %s.%s.%s start=%s data=%s", add1, add2, add3, start, data)
        text = await self._request("POST", "cmd", body)
        try:
            ok = json.loads(text).get("result") is True
        except (ValueError, AttributeError):
            ok = False
        if not ok:
            raise SabianetError(f"command refused: {text[:200]}")
