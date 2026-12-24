"""JSON-RPC calls for the live WebSocket tests."""

import asyncio
import json


async def call(ws, request_id, method, params, timeout=5):
    """Send a request and return the answer to it.

    Moonraker sends notifications at any time, so the next message can be one of those.
    """
    await ws.send(json.dumps({
        "jsonrpc": "2.0", "method": method, "params": params, "id": request_id
    }))

    async def answer():
        while True:
            message = json.loads(await ws.recv())
            if message.get("id") == request_id:
                return message

    return await asyncio.wait_for(answer(), timeout)
