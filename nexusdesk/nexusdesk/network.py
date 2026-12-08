import asyncio
import json
import os
import platform
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from PySide6.QtCore import QObject, Signal

from nexusdesk.capture import FRAME_HEADER, ScreenCapturer
from nexusdesk.config import normalize_device_id
from nexusdesk.input_handler import InputInjector
from nexusdesk.protocol import (
    PacketType,
    SessionCrypto,
    compute_auth_proof,
    encode_json_packet,
    encode_packet,
    read_packet,
    verify_auth_proof,
)
from nexusdesk.ws_transport import connect_ws, normalize_relay_url


@dataclass
class AccessPermissions:
    allow_input: bool = True
    allow_clipboard: bool = True
    allow_files: bool = True


class HostServer(QObject):
    """Servidor assíncrono (LAN TCP + Relay WebSocket) que aceita conexões remotas."""

    status_changed = Signal(str)
    port_bound = Signal(int)
    relay_status_changed = Signal(str)
    approval_requested = Signal(str, str)  # peer_ip, peer_name
    client_connected = Signal(str)
    client_disconnected = Signal(str)
    clipboard_received = Signal(str)
    file_received = Signal(str, str)  # filename, saved_path

    def __init__(
        self,
        device_id: str = "",
        port: int = 17070,
        password: str = "",
        require_approval: bool = True,
        relay_url: str = "",
    ) -> None:
        super().__init__()
        self._device_id = device_id
        self._port = port
        self._password = password
        self._require_approval = require_approval
        self._relay_url = normalize_relay_url(relay_url)

        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._relay_reset_event: Optional[asyncio.Event] = None
        self._active_writer: Any = None
        self._active_crypto: Optional[SessionCrypto] = None
        self._permissions = AccessPermissions()

        self._approval_event = threading.Event()
        self._approval_granted = False

    def set_password(self, password: str) -> None:
        self._password = password

    def set_require_approval(self, require: bool) -> None:
        self._require_approval = require

    def set_relay(self, relay_url: str) -> None:
        self._relay_url = normalize_relay_url(relay_url)
        if self._loop and self._relay_reset_event:
            self._loop.call_soon_threadsafe(self._relay_reset_event.set)

    def resolve_approval(self, granted: bool, permissions: AccessPermissions) -> None:
        self._approval_granted = granted
        self._permissions = permissions
        self._approval_event.set()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._loop and self._stop_event:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._thread:
            self._thread.join(timeout=2.0)

    def disconnect_active(self) -> None:
        if self._loop and self._active_writer:
            writer = self._active_writer
            self._loop.call_soon_threadsafe(writer.close)

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._stop_event = asyncio.Event()
        self._relay_reset_event = asyncio.Event()
        try:
            self._loop.run_until_complete(self._serve())
        finally:
            self._loop.close()

    async def _serve(self) -> None:
        server = None
        bound_port = self._port
        last_exc: Optional[Exception] = None

        for candidate in range(self._port, self._port + 15):
            try:
                server = await asyncio.start_server(self._handle_client, "0.0.0.0", candidate)
                bound_port = candidate
                break
            except OSError as exc:
                last_exc = exc

        if server is None:
            self.status_changed.emit(f"Erro ao abrir porta {self._port}: {last_exc}")
            return

        self.port_bound.emit(bound_port)
        self.status_changed.emit(f"Pronto (porta {bound_port})")

        assert self._stop_event is not None
        relay_task = asyncio.create_task(self._relay_loop())
        try:
            async with server:
                await self._stop_event.wait()
        finally:
            relay_task.cancel()

    async def _relay_loop(self) -> None:
        assert self._stop_event is not None
        assert self._relay_reset_event is not None

        while not self._stop_event.is_set():
            if not self._relay_url:
                self.relay_status_changed.emit("Relay: não configurado (apenas rede local)")
                self._relay_reset_event.clear()
                done, _ = await asyncio.wait(
                    [
                        asyncio.create_task(self._stop_event.wait()),
                        asyncio.create_task(self._relay_reset_event.wait()),
                    ],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for t in done:
                    t.result()
                continue

            self._relay_reset_event.clear()
            ws = None
            try:
                self.relay_status_changed.emit("Conectando ao Relay...")
                ws = await connect_ws(self._relay_url, timeout=12.0)

                clean_id = normalize_device_id(self._device_id)
                reg_msg = json.dumps({"role": "host", "id": clean_id}) + "\n"
                ws.write(reg_msg.encode("utf-8"))
                await ws.drain()

                reg_line = await asyncio.wait_for(ws.readline(), timeout=10.0)
                reg_resp = json.loads(reg_line.decode("utf-8").strip())
                if reg_resp.get("status") != "registered":
                    raise RuntimeError(reg_resp.get("reason", "Falha no registro"))

                self.relay_status_changed.emit(f"Relay online • ID {self._device_id}")

                read_task = asyncio.create_task(ws.readline())
                stop_task = asyncio.create_task(self._stop_event.wait())
                reset_task = asyncio.create_task(self._relay_reset_event.wait())

                _, pending = await asyncio.wait(
                    [read_task, stop_task, reset_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for p in pending:
                    p.cancel()

                if self._stop_event.is_set() or self._relay_reset_event.is_set():
                    ws.close()
                    continue

                pair_line = read_task.result()
                if not pair_line:
                    ws.close()
                    await asyncio.sleep(2.0)
                    continue

                pair_resp = json.loads(pair_line.decode("utf-8").strip())
                if pair_resp.get("status") == "paired":
                    await self._handle_client(ws, ws, via_relay=True)
            except Exception as exc:
                self.relay_status_changed.emit(f"Relay offline ({exc})")
                if ws:
                    ws.close()
                await asyncio.sleep(4.0)

    async def _handle_client(
        self,
        reader: Any,
        writer: Any,
        via_relay: bool = False,
    ) -> None:
        peer = writer.get_extra_info("peername")
        peer_ip = "via Relay" if via_relay else (peer[0] if peer else "desconhecido")
        capturer: Optional[ScreenCapturer] = None
        crypto: Optional[SessionCrypto] = None
        incoming_files: Dict[str, Dict[str, Any]] = {}

        try:
            msg_type, raw = await asyncio.wait_for(read_packet(reader), timeout=10.0)
            if msg_type != PacketType.HELLO:
                writer.close()
                return
            hello = json.loads(raw.decode("utf-8"))
            peer_name = hello.get("name", peer_ip)

            nonce = os.urandom(24)
            salt = os.urandom(16)
            writer.write(
                encode_json_packet(
                    PacketType.AUTH_CHALLENGE,
                    {"nonce": nonce.hex(), "salt": salt.hex(), "host": platform.node()},
                )
            )
            await writer.drain()

            msg_type, raw = await asyncio.wait_for(read_packet(reader), timeout=15.0)
            if msg_type != PacketType.AUTH_RESPONSE:
                writer.close()
                return
            auth_resp = json.loads(raw.decode("utf-8"))
            if not verify_auth_proof(self._password, nonce, auth_resp.get("proof", "")):
                writer.write(
                    encode_json_packet(PacketType.AUTH_FAIL, {"reason": "Senha incorreta."})
                )
                await writer.drain()
                writer.close()
                return

            if self._require_approval:
                self._approval_event.clear()
                self._approval_granted = False
                self.approval_requested.emit(peer_ip, peer_name)
                loop = asyncio.get_running_loop()
                await loop.run_in_executor(None, self._approval_event.wait, 30.0)
                if not self._approval_granted:
                    writer.write(
                        encode_json_packet(
                            PacketType.AUTH_FAIL, {"reason": "Conexão recusada pelo host."}
                        )
                    )
                    await writer.drain()
                    writer.close()
                    return

            crypto = SessionCrypto.from_secret(self._password, salt)
            self._active_writer = writer
            self._active_crypto = crypto

            writer.write(
                encode_json_packet(
                    PacketType.AUTH_OK,
                    {
                        "host": platform.node(),
                        "allow_input": self._permissions.allow_input,
                        "allow_clipboard": self._permissions.allow_clipboard,
                        "allow_files": self._permissions.allow_files,
                    },
                )
            )
            await writer.drain()
            self.client_connected.emit(f"{peer_name} ({peer_ip})")

            capturer = ScreenCapturer()
            injector = InputInjector(capturer.get_monitor_bounds())

            async def stream_loop() -> None:
                assert capturer is not None
                first = True
                while not writer.is_closing():
                    t0 = time.monotonic()
                    frame = capturer.capture_frame(force=first)
                    first = False
                    if frame is not None:
                        writer.write(encode_packet(PacketType.FRAME, frame, crypto=crypto))
                        await writer.drain()
                    interval = 1.0 / max(1, capturer.profile.target_fps)
                    elapsed = time.monotonic() - t0
                    await asyncio.sleep(max(0.005, interval - elapsed))

            async def recv_loop() -> None:
                assert capturer is not None
                while not writer.is_closing():
                    ptype, payload = await read_packet(reader, crypto=crypto)
                    if ptype == PacketType.MOUSE_EVENT and self._permissions.allow_input:
                        injector.handle_mouse(json.loads(payload.decode("utf-8")))
                    elif ptype == PacketType.KEY_EVENT and self._permissions.allow_input:
                        injector.handle_key(json.loads(payload.decode("utf-8")))
                    elif ptype == PacketType.CLIPBOARD and self._permissions.allow_clipboard:
                        text = json.loads(payload.decode("utf-8")).get("text", "")
                        self.clipboard_received.emit(text)
                    elif ptype == PacketType.QUALITY_SET:
                        mode = json.loads(payload.decode("utf-8")).get("mode", "balanced")
                        capturer.set_quality(mode)
                    elif ptype == PacketType.PING:
                        writer.write(encode_packet(PacketType.PONG, payload, crypto=crypto))
                        await writer.drain()
                    elif ptype == PacketType.FILE_META and self._permissions.allow_files:
                        meta = json.loads(payload.decode("utf-8"))
                        fid = meta["id"]
                        incoming_files[fid] = {
                            "name": Path(meta["name"]).name,
                            "size": meta["size"],
                            "chunks": [],
                        }
                    elif ptype == PacketType.FILE_CHUNK and self._permissions.allow_files:
                        fid = payload[:36].decode("utf-8")
                        chunk = payload[36:]
                        info = incoming_files.get(fid)
                        if info:
                            info["chunks"].append(chunk)
                            received = sum(len(c) for c in info["chunks"])
                            if received >= info["size"]:
                                save_dir = Path.home() / "Downloads" / "NexusDesk"
                                save_dir.mkdir(parents=True, exist_ok=True)
                                dest = save_dir / info["name"]
                                dest.write_bytes(b"".join(info["chunks"]))
                                incoming_files.pop(fid, None)
                                writer.write(
                                    encode_json_packet(
                                        PacketType.FILE_ACK,
                                        {"id": fid, "name": info["name"]},
                                        crypto=crypto,
                                    )
                                )
                                await writer.drain()
                                self.file_received.emit(info["name"], str(dest))
                    elif ptype == PacketType.DISCONNECT:
                        break

            stream_task = asyncio.create_task(stream_loop())
            recv_task = asyncio.create_task(recv_loop())
            _, pending = await asyncio.wait(
                [stream_task, recv_task], return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
        except Exception:
            pass
        finally:
            if capturer:
                capturer.close()
            self._active_writer = None
            self._active_crypto = None
            writer.close()
            self.client_disconnected.emit(peer_ip)


class ViewerClient(QObject):
    """Cliente assíncrono que exibe e controla um host remoto (LAN TCP ou Relay WS)."""

    connected = Signal(str, dict)  # host_name, permissions
    connection_failed = Signal(str)
    disconnected = Signal(str)
    frame_received = Signal(bytes, int, int)  # jpeg_bytes, src_w, src_h
    telemetry_updated = Signal(float, float, float)  # fps, rtt_ms, kbps
    clipboard_received = Signal(str)
    file_ack_received = Signal(str)

    def __init__(
        self,
        host: str = "",
        port: int = 17070,
        password: str = "",
        target_id: str = "",
        relay_url: str = "",
    ) -> None:
        super().__init__()
        self._host = host
        self._port = port
        self._password = password
        self._target_id = normalize_device_id(target_id) if target_id else ""
        self._relay_url = normalize_relay_url(relay_url)
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._writer: Any = None
        self._crypto: Optional[SessionCrypto] = None
        self._running = False

    def connect(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def disconnect(self) -> None:
        self._running = False
        if self._loop and self._writer:
            self._send_packet(PacketType.DISCONNECT, b"")
            self._loop.call_soon_threadsafe(self._writer.close)

    def _send_packet(self, ptype: PacketType, payload: bytes) -> None:
        if not self._loop or not self._writer or not self._crypto:
            return
        pkt = encode_packet(ptype, payload, crypto=self._crypto)
        self._loop.call_soon_threadsafe(self._write_now, pkt)

    def _send_json(self, ptype: PacketType, data: Dict[str, Any]) -> None:
        if not self._loop or not self._writer or not self._crypto:
            return
        pkt = encode_json_packet(ptype, data, crypto=self._crypto)
        self._loop.call_soon_threadsafe(self._write_now, pkt)

    def _write_now(self, pkt: bytes) -> None:
        if self._writer and not self._writer.is_closing():
            self._writer.write(pkt)

    def send_mouse(self, action: str, x: float, y: float, button: str = "left", dx: int = 0, dy: int = 0) -> None:
        self._send_json(
            PacketType.MOUSE_EVENT,
            {"action": action, "x": round(x, 5), "y": round(y, 5), "button": button, "dx": dx, "dy": dy},
        )

    def send_key(self, action: str, key: str) -> None:
        self._send_json(PacketType.KEY_EVENT, {"action": action, "key": key})

    def send_clipboard(self, text: str) -> None:
        self._send_json(PacketType.CLIPBOARD, {"text": text})

    def send_quality(self, mode: str) -> None:
        self._send_json(PacketType.QUALITY_SET, {"mode": mode})

    def send_file(self, filepath: str) -> None:
        if not self._loop:
            return
        asyncio.run_coroutine_threadsafe(self._async_send_file(filepath), self._loop)

    async def _async_send_file(self, filepath: str) -> None:
        import uuid

        if not self._writer or not self._crypto:
            return
        path = Path(filepath)
        data = path.read_bytes()
        fid = str(uuid.uuid4())
        self._writer.write(
            encode_json_packet(
                PacketType.FILE_META,
                {"id": fid, "name": path.name, "size": len(data)},
                crypto=self._crypto,
            )
        )
        await self._writer.drain()
        chunk_size = 64 * 1024
        fid_bytes = fid.encode("utf-8")
        for i in range(0, len(data), chunk_size):
            chunk = fid_bytes + data[i : i + chunk_size]
            self._writer.write(encode_packet(PacketType.FILE_CHUNK, chunk, crypto=self._crypto))
            await self._writer.drain()

    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._session())
        finally:
            self._loop.close()

    async def _session(self) -> None:
        try:
            if self._target_id and self._relay_url:
                ws = await connect_ws(self._relay_url, timeout=12.0)
                reader = writer = ws
                self._writer = writer

                req = json.dumps({"role": "viewer", "target_id": self._target_id}) + "\n"
                writer.write(req.encode("utf-8"))
                await writer.drain()
                pair_line = await asyncio.wait_for(reader.readline(), timeout=10.0)
                if not pair_line:
                    self.connection_failed.emit("Servidor Relay encerrou a conexão.")
                    return
                pair_resp = json.loads(pair_line.decode("utf-8").strip())
                if pair_resp.get("status") != "paired":
                    self.connection_failed.emit(
                        pair_resp.get("reason", "Dispositivo não encontrado no Relay.")
                    )
                    return
            else:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(self._host, self._port), timeout=8.0
                )
                self._writer = writer
        except Exception as exc:
            target_desc = self._relay_url if self._target_id else f"{self._host}:{self._port}"
            self.connection_failed.emit(f"Não foi possível conectar a {target_desc} ({exc})")
            return

        try:
            writer.write(encode_json_packet(PacketType.HELLO, {"name": platform.node()}))
            await writer.drain()

            ptype, raw = await asyncio.wait_for(read_packet(reader), timeout=10.0)
            if ptype != PacketType.AUTH_CHALLENGE:
                self.connection_failed.emit("Resposta de handshake inválida.")
                return
            challenge = json.loads(raw.decode("utf-8"))
            nonce = bytes.fromhex(challenge["nonce"])
            salt = bytes.fromhex(challenge["salt"])
            proof = compute_auth_proof(self._password, nonce)

            writer.write(encode_json_packet(PacketType.AUTH_RESPONSE, {"proof": proof}))
            await writer.drain()

            ptype, raw = await asyncio.wait_for(read_packet(reader), timeout=35.0)
            if ptype == PacketType.AUTH_FAIL:
                reason = json.loads(raw.decode("utf-8")).get("reason", "Autenticação negada.")
                self.connection_failed.emit(reason)
                return
            if ptype != PacketType.AUTH_OK:
                self.connection_failed.emit("Falha inesperada na autenticação.")
                return

            ok_data = json.loads(raw.decode("utf-8"))
            self._crypto = SessionCrypto.from_secret(self._password, salt)
            self.connected.emit(ok_data.get("host", self._target_id or self._host), ok_data)

            frame_count = 0
            bytes_count = 0
            last_stat = time.monotonic()
            last_rtt_ms = 0.0

            async def ping_loop() -> None:
                while self._running and not writer.is_closing():
                    ts = json.dumps({"t": time.monotonic()}).encode("utf-8")
                    assert self._crypto is not None
                    writer.write(encode_packet(PacketType.PING, ts, crypto=self._crypto))
                    await writer.drain()
                    await asyncio.sleep(2.0)

            ping_task = asyncio.create_task(ping_loop())
            try:
                while self._running and not writer.is_closing():
                    ptype, payload = await read_packet(reader, crypto=self._crypto)
                    if ptype == PacketType.FRAME:
                        src_w, src_h = FRAME_HEADER.unpack(payload[: FRAME_HEADER.size])
                        jpeg_bytes = payload[FRAME_HEADER.size :]
                        frame_count += 1
                        bytes_count += len(payload)
                        self.frame_received.emit(jpeg_bytes, src_w, src_h)
                    elif ptype == PacketType.PONG:
                        t_sent = json.loads(payload.decode("utf-8"))["t"]
                        last_rtt_ms = (time.monotonic() - t_sent) * 1000.0
                    elif ptype == PacketType.CLIPBOARD:
                        text = json.loads(payload.decode("utf-8")).get("text", "")
                        self.clipboard_received.emit(text)
                    elif ptype == PacketType.FILE_ACK:
                        name = json.loads(payload.decode("utf-8")).get("name", "arquivo")
                        self.file_ack_received.emit(name)
                    elif ptype == PacketType.DISCONNECT:
                        break

                    now = time.monotonic()
                    dt = now - last_stat
                    if dt >= 1.0:
                        fps = frame_count / dt
                        kbps = (bytes_count / 1024.0) / dt
                        self.telemetry_updated.emit(fps, last_rtt_ms, kbps)
                        frame_count = 0
                        bytes_count = 0
                        last_stat = now
            finally:
                ping_task.cancel()
        except Exception as exc:
            if self._running:
                self.disconnected.emit(f"Conexão encerrada: {exc}")
                return
        finally:
            writer.close()
        self.disconnected.emit("Sessão encerrada.")
