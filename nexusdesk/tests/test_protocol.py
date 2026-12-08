import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path

from nexusdesk.config import AppConfig, generate_device_id, generate_temp_password, is_device_id
from nexusdesk.protocol import (
    PacketType,
    SessionCrypto,
    compute_auth_proof,
    encode_json_packet,
    encode_packet,
    read_packet,
    verify_auth_proof,
)
from nexusdesk.relay_server import RelayServer
from nexusdesk.ws_transport import connect_ws, normalize_relay_url


class TestProtocolAndConfig(unittest.TestCase):
    def test_device_id_and_password(self) -> None:
        dev_id = generate_device_id()
        parts = dev_id.split(" ")
        self.assertEqual(len(parts), 3)
        self.assertTrue(all(len(p) == 3 and p.isdigit() for p in parts))
        self.assertTrue(is_device_id(dev_id))
        self.assertTrue(is_device_id("170274775"))
        self.assertFalse(is_device_id("192.168.0.1"))
        pwd = generate_temp_password(10)
        self.assertEqual(len(pwd), 10)

    def test_normalize_relay_url(self) -> None:
        self.assertEqual(
            normalize_relay_url("https://meu-relay.onrender.com"),
            "wss://meu-relay.onrender.com/ws",
        )
        self.assertEqual(
            normalize_relay_url("meu-relay.onrender.com"),
            "wss://meu-relay.onrender.com/ws",
        )
        self.assertEqual(
            normalize_relay_url("127.0.0.1:17071"),
            "ws://127.0.0.1:17071/ws",
        )

    def test_auth_proof_verification(self) -> None:
        nonce = os.urandom(24)
        proof = compute_auth_proof("Segredo123", nonce)
        self.assertTrue(verify_auth_proof("Segredo123", nonce, proof))
        self.assertFalse(verify_auth_proof("Errada", nonce, proof))

    def test_aes_gcm_roundtrip(self) -> None:
        salt = os.urandom(16)
        c1 = SessionCrypto.from_secret("MinhaSenha", salt)
        c2 = SessionCrypto.from_secret("MinhaSenha", salt)
        msg = b"dados confidenciais de tela"
        enc = c1.encrypt(msg)
        self.assertNotEqual(enc, msg)
        self.assertEqual(c2.decrypt(enc), msg)

    def test_packet_encoding_over_stream(self) -> None:
        salt = os.urandom(16)
        crypto = SessionCrypto.from_secret("SenhaSessao", salt)
        raw_pkt = encode_json_packet(PacketType.MOUSE_EVENT, {"x": 0.5, "y": 0.25}, crypto=crypto)

        async def run_read():
            reader = asyncio.StreamReader()
            reader.feed_data(raw_pkt)
            reader.feed_eof()
            return await read_packet(reader, crypto=crypto)

        ptype, payload = asyncio.run(run_read())
        self.assertEqual(ptype, PacketType.MOUSE_EVENT)
        self.assertIn(b'"x":0.5', payload)

        frame_pkt = encode_packet(PacketType.FRAME, b"\xff\xd8\xff\xe0", crypto=crypto)
        self.assertGreater(len(frame_pkt), 10)

    def test_config_save_and_load(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = AppConfig(
                listen_port=17070,
                require_approval=False,
                relay_url="wss://relay.exemplo.com/ws",
            )
            cfg.save(path)
            loaded = AppConfig.load(path)
            self.assertEqual(loaded.listen_port, 17070)
            self.assertEqual(loaded.relay_url, "wss://relay.exemplo.com/ws")
            self.assertFalse(loaded.require_approval)

    def test_ws_relay_server_pairing_and_bridge(self) -> None:
        async def run_relay_test():
            relay = RelayServer(host="127.0.0.1", port=0)
            srv = await relay.start()
            port = srv.sockets[0].getsockname()[1]
            url = f"ws://127.0.0.1:{port}/ws"

            try:
                h_ws = await connect_ws(url)
                h_ws.write(b'{"role":"host","id":"170274775"}\n')
                await h_ws.drain()
                reg = json.loads((await h_ws.readline()).decode())
                self.assertEqual(reg["status"], "registered")

                v_ws = await connect_ws(url)
                v_ws.write(b'{"role":"viewer","target_id":"170274775"}\n')
                await v_ws.drain()

                h_pair = json.loads((await h_ws.readline()).decode())
                v_pair = json.loads((await v_ws.readline()).decode())
                self.assertEqual(h_pair["status"], "paired")
                self.assertEqual(v_pair["status"], "paired")

                crypto = SessionCrypto.from_secret("Teste123", b"0123456789abcdef")
                v_ws.write(encode_json_packet(PacketType.HELLO, {"name": "PC-Cliente"}, crypto=crypto))
                await v_ws.drain()

                ptype, payload = await read_packet(h_ws, crypto=crypto)
                self.assertEqual(ptype, PacketType.HELLO)
                self.assertIn(b"PC-Cliente", payload)

                h_ws.close()
                v_ws.close()
            finally:
                srv.close()
                await srv.wait_closed()

        asyncio.run(run_relay_test())


if __name__ == "__main__":
    unittest.main()
