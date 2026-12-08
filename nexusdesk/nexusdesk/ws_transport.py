import asyncio
import base64
import hashlib
import os
import ssl
import struct
from typing import Optional, Tuple
from urllib.parse import urlparse


WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _xor_mask(data: bytes, mask: bytes) -> bytes:
    out = bytearray(len(data))
    for i, b in enumerate(data):
        out[i] = b ^ mask[i & 3]
    return bytes(out)


def encode_ws_frame(payload: bytes, opcode: int = 0x2, mask: bool = False) -> bytes:
    header = bytearray()
    header.append(0x80 | (opcode & 0x0F))  # FIN=1 + opcode
    length = len(payload)
    mask_bit = 0x80 if mask else 0x00

    if length < 126:
        header.append(mask_bit | length)
    elif length < 65536:
        header.append(mask_bit | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(mask_bit | 127)
        header.extend(struct.pack("!Q", length))

    if mask:
        mask_key = os.urandom(4)
        header.extend(mask_key)
        return bytes(header) + _xor_mask(payload, mask_key)
    return bytes(header) + payload


class WebSocketStream:
    """Adaptador RFC 6455 compatível com a interface StreamReader/StreamWriter do asyncio."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        is_client: bool,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._is_client = is_client
        self._buf = bytearray()
        self._closed = False

    def is_closing(self) -> bool:
        return self._closed or self._writer.is_closing()

    def get_extra_info(self, name: str, default=None):
        return self._writer.get_extra_info(name, default)

    def write(self, data: bytes) -> None:
        if not self.is_closing() and data:
            self._writer.write(encode_ws_frame(data, opcode=0x2, mask=self._is_client))

    async def drain(self) -> None:
        if not self.is_closing():
            await self._writer.drain()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                if not self._writer.is_closing():
                    self._writer.write(encode_ws_frame(b"", opcode=0x8, mask=self._is_client))
                self._writer.close()
            except Exception:
                pass

    async def _read_next_frame(self) -> bool:
        try:
            hdr = await self._reader.readexactly(2)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            self._closed = True
            return False

        opcode = hdr[0] & 0x0F
        masked = bool(hdr[1] & 0x80)
        length = hdr[1] & 0x7F

        if length == 126:
            length = struct.unpack("!H", await self._reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", await self._reader.readexactly(8))[0]

        mask_key = await self._reader.readexactly(4) if masked else b""
        payload = await self._reader.readexactly(length) if length > 0 else b""
        if masked and payload:
            payload = _xor_mask(payload, mask_key)

        if opcode == 0x8:  # Close
            self._closed = True
            return False
        if opcode == 0x9:  # Ping -> responde Pong
            if not self._writer.is_closing():
                self._writer.write(encode_ws_frame(payload, opcode=0xA, mask=self._is_client))
            return await self._read_next_frame()
        if opcode == 0xA:  # Pong
            return await self._read_next_frame()

        self._buf.extend(payload)
        return True

    async def readexactly(self, n: int) -> bytes:
        while len(self._buf) < n:
            ok = await self._read_next_frame()
            if not ok:
                partial = bytes(self._buf)
                self._buf.clear()
                raise asyncio.IncompleteReadError(partial, n)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    async def readline(self) -> bytes:
        while True:
            idx = self._buf.find(b"\n")
            if idx != -1:
                out = bytes(self._buf[: idx + 1])
                del self._buf[: idx + 1]
                return out
            ok = await self._read_next_frame()
            if not ok:
                out = bytes(self._buf)
                self._buf.clear()
                return out


def normalize_relay_url(raw: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    if not text.startswith(("ws://", "wss://")):
        if text.startswith("http://"):
            text = "ws://" + text[7:]
        elif text.startswith("https://"):
            text = "wss://" + text[8:]
        elif text.startswith(("127.0.0.1", "localhost")):
            text = "ws://" + text
        else:
            text = "wss://" + text
    parsed = urlparse(text)
    path = parsed.path or "/ws"
    if path == "/":
        path = "/ws"
    return f"{parsed.scheme}://{parsed.netloc}{path}"


async def connect_ws(url: str, timeout: float = 10.0) -> WebSocketStream:
    parsed = urlparse(normalize_relay_url(url))
    use_ssl = parsed.scheme == "wss"
    host = parsed.hostname or ""
    port = parsed.port or (443 if use_ssl else 80)
    path = parsed.path or "/ws"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    ssl_ctx: Optional[ssl.SSLContext] = ssl.create_default_context() if use_ssl else None
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(host, port, ssl=ssl_ctx),
        timeout=timeout,
    )

    ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
    host_header = parsed.netloc
    req = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host_header}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {ws_key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n"
        f"\r\n"
    )
    writer.write(req.encode("ascii"))
    await writer.drain()

    raw_headers = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=timeout)
    status_line = raw_headers.split(b"\r\n", 1)[0].decode("ascii", errors="ignore")
    if "101" not in status_line:
        writer.close()
        raise ConnectionError(f"Handshake WebSocket falhou: {status_line}")

    return WebSocketStream(reader, writer, is_client=True)


async def accept_http_or_ws(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> Optional[WebSocketStream]:
    """Aceita upgrade WebSocket ou responde 200 OK para healthchecks HTTP (Render/Railway)."""
    try:
        raw_headers = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10.0)
    except Exception:
        writer.close()
        return None

    lines = raw_headers.decode("ascii", errors="ignore").split("\r\n")
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()

    if headers.get("upgrade", "").lower() != "websocket":
        body = b"NexusDesk Relay Server OK"
        resp = (
            f"HTTP/1.1 200 OK\r\n"
            f"Content-Type: text/plain\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii") + body
        writer.write(resp)
        await writer.drain()
        writer.close()
        return None

    ws_key = headers.get("sec-websocket-key", "")
    accept_raw = hashlib.sha1((ws_key + WS_GUID).encode("ascii")).digest()
    accept_b64 = base64.b64encode(accept_raw).decode("ascii")

    resp = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept_b64}\r\n\r\n"
    )
    writer.write(resp.encode("ascii"))
    await writer.drain()
    return WebSocketStream(reader, writer, is_client=False)
