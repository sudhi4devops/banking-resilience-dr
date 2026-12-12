"""TCP relay that adds one-way latency to the replication link (standard library only).

On one machine the primary and standby are microseconds apart, so an asynchronous standby is almost never
behind when the primary dies and the drill can't show what async replication puts at risk. This relay sits
between them and holds the primary -> standby stream (the WAL) for --delay-ms before forwarding it, the
way a link to a second site would.

When the primary's side of a connection closes, bytes still held in the relay are dropped: the drill
models losing the primary site together with its outbound link, so WAL that hadn't reached the standby
is gone.

    python drill/lag_proxy.py --listen 127.0.0.1:5435 --target 127.0.0.1:5433 --delay-ms 20
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import time


def split(addr: str) -> tuple[str, int]:
    host, port = addr.rsplit(":", 1)
    return host, int(port)


async def pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter, delay: float) -> None:
    """Copy src to dst, holding each chunk until `delay` seconds after it was read."""
    queue: asyncio.Queue[tuple[float, bytes] | None] = asyncio.Queue()

    async def deliver() -> None:
        while (item := await queue.get()) is not None:
            due, chunk = item
            if (wait := due - time.monotonic()) > 0:
                await asyncio.sleep(wait)
            dst.write(chunk)
            await dst.drain()

    sender = asyncio.create_task(deliver())
    try:
        while chunk := await src.read(65536):
            queue.put_nowait((time.monotonic() + delay, chunk))
    finally:
        if delay:
            sender.cancel()  # source gone: whatever is still in flight never arrives
        else:
            queue.put_nowait(None)
        with contextlib.suppress(asyncio.CancelledError, ConnectionError):
            await sender
        dst.close()


async def serve(listen: str, target: str, delay_ms: float) -> None:
    delay = delay_ms / 1000

    async def handle(client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
        try:
            upstream_r, upstream_w = await asyncio.open_connection(*split(target))
        except OSError:
            client_w.close()
            return
        await asyncio.gather(
            pump(client_r, upstream_w, 0),  # standby -> primary: feedback, no added latency
            pump(upstream_r, client_w, delay),  # primary -> standby: WAL, delayed
            return_exceptions=True,
        )

    server = await asyncio.start_server(handle, *split(listen))
    async with server:
        await server.serve_forever()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--listen", required=True, help="host:port the standby connects to")
    ap.add_argument("--target", required=True, help="host:port of the primary")
    ap.add_argument("--delay-ms", type=float, default=20)
    args = ap.parse_args(argv)
    asyncio.run(serve(args.listen, args.target, args.delay_ms))


if __name__ == "__main__":
    main()
