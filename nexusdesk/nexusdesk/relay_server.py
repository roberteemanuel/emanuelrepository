import argparse
import asyncio
import json
import os
from typing import Dict

from nexusdesk.ws_transport import WebSocketStream, accept_http_or_ws


class RelayServer:
    """Servidor Relay WebSocket (HTTP/WS) compatível com Render, Railway, Koyeb e VPS."""

    def __init__(self, host: str = "0.0.0.0", port: int = 17071) -> None:
        self.host = host
        self.port = port
        self._hosts: Dict[str, WebSocketStream] = {}

    async def start(self) -> asyncio.AbstractServer:
        return await asyncio.start_server(self._handle_raw_conn, self.host, self.port)

    async def _pipe(self, src: WebSocketStream, dst: WebSocketStream) -> None:
        try:
            while not src.is_closing() and not dst.is_closing():
                # Lê em blocos disponíveis após ao menos 1 quadro
                if not src._buf:
                    ok = await src._read_next_frame()
                    if not ok:
                        break
                chunk = bytes(src._buf)
                src._buf.clear()
                if chunk:
                    dst.write(chunk)
                    await dst.drain()
        except Exception:
            pass
        finally:
            dst.close()

    async def _handle_raw_conn(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        ws = await accept_http_or_ws(reader, writer)
        if ws is None:
            return
        await self._handle_ws(ws)

    async def _handle_ws(self, ws: WebSocketStream) -> None:
        registered_id = ""
        paired = False
        try:
            line = await asyncio.wait_for(ws.readline(), timeout=10.0)
            if not line:
                ws.close()
                return
            msg = json.loads(line.decode("utf-8").strip())
            role = msg.get("role")

            if role == "host":
                dev_id = str(msg.get("id", "")).strip()
                if not dev_id:
                    ws.write(b'{"status":"error","reason":"ID invalido"}\n')
                    await ws.drain()
                    ws.close()
                    return

                old = self._hosts.pop(dev_id, None)
                if old:
                    old.close()

                registered_id = dev_id
                self._hosts[dev_id] = ws
                ws.write(b'{"status":"registered"}\n')
                await ws.drain()

                while dev_id in self._hosts and not ws.is_closing():
                    await asyncio.sleep(1.0)
                return

            if role == "viewer":
                target_id = str(msg.get("target_id", "")).strip()
                host_ws = self._hosts.pop(target_id, None)
                if not host_ws or host_ws.is_closing():
                    ws.write(
                        b'{"status":"error","reason":"Dispositivo offline ou ID nao registrado no Relay."}\n'
                    )
                    await ws.drain()
                    ws.close()
                    return

                paired = True
                host_ws.write(b'{"status":"paired"}\n')
                ws.write(b'{"status":"paired"}\n')
                await asyncio.gather(host_ws.drain(), ws.drain())

                await asyncio.gather(
                    self._pipe(host_ws, ws),
                    self._pipe(ws, host_ws),
                )
                return

            ws.close()
        except Exception:
            if not paired:
                ws.close()
        finally:
            if registered_id and self._hosts.get(registered_id) is ws:
                self._hosts.pop(registered_id, None)


async def run_forever(host: str, port: int) -> None:
    relay = RelayServer(host=host, port=port)
    server = await relay.start()
    addrs = ", ".join(str(s.getsockname()) for s in server.sockets)
    print(f"[NexusDesk Relay WS] Escutando em {addrs}")
    async with server:
        await server.serve_forever()


def main() -> None:
    default_port = int(os.environ.get("PORT", "17071"))
    parser = argparse.ArgumentParser(description="NexusDesk WebSocket Relay Server")
    parser.add_argument("--host", default="0.0.0.0", help="Endereço de escuta")
    parser.add_argument("--port", type=int, default=default_port, help="Porta HTTP/WebSocket")
    args = parser.parse_args()
    asyncio.run(run_forever(args.host, args.port))


if __name__ == "__main__":
    main()
