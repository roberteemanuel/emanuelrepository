import hashlib
import hmac
import json
import os
import struct
from enum import IntEnum
from typing import Any, Dict, Tuple

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


HEADER_STRUCT = struct.Struct("!BI")  # msg_type (1 byte) + payload_len (4 bytes)
MAX_PACKET_SIZE = 32 * 1024 * 1024  # 32 MB


class PacketType(IntEnum):
    HELLO = 1
    AUTH_CHALLENGE = 2
    AUTH_RESPONSE = 3
    AUTH_OK = 4
    AUTH_FAIL = 5
    FRAME = 10
    MOUSE_EVENT = 11
    KEY_EVENT = 12
    CLIPBOARD = 13
    QUALITY_SET = 14
    FILE_META = 20
    FILE_CHUNK = 21
    FILE_ACK = 22
    PING = 30
    PONG = 31
    DISCONNECT = 99


class SessionCrypto:
    """Cifragem autenticada AES-256-GCM derivada da senha da sessão e salt."""

    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("A chave AES-256 deve ter exatamente 32 bytes.")
        self._aesgcm = AESGCM(key)

    @classmethod
    def from_secret(cls, password: str, salt: bytes) -> "SessionCrypto":
        key = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            iterations=100_000,
            dklen=32,
        )
        return cls(key)

    def encrypt(self, plaintext: bytes) -> bytes:
        nonce = os.urandom(12)
        ciphertext = self._aesgcm.encrypt(nonce, plaintext, None)
        return nonce + ciphertext

    def decrypt(self, data: bytes) -> bytes:
        if len(data) < 28:  # 12 bytes nonce + 16 bytes tag mínimo
            raise ValueError("Pacote cifrado inválido ou truncado.")
        nonce = data[:12]
        ciphertext = data[12:]
        return self._aesgcm.decrypt(nonce, ciphertext, None)


def compute_auth_proof(password: str, nonce: bytes) -> str:
    """Calcula prova HMAC-SHA256 para autenticação sem enviar a senha em texto plano."""
    return hmac.new(password.encode("utf-8"), nonce, hashlib.sha256).hexdigest()


def verify_auth_proof(password: str, nonce: bytes, proof: str) -> bool:
    expected = compute_auth_proof(password, nonce)
    return hmac.compare_digest(expected, proof)


def encode_packet(
    msg_type: PacketType,
    payload: bytes,
    crypto: SessionCrypto | None = None,
) -> bytes:
    body = crypto.encrypt(payload) if crypto else payload
    if len(body) > MAX_PACKET_SIZE:
        raise ValueError(f"Pacote excede o limite de {MAX_PACKET_SIZE} bytes.")
    return HEADER_STRUCT.pack(int(msg_type), len(body)) + body


def encode_json_packet(
    msg_type: PacketType,
    data: Dict[str, Any],
    crypto: SessionCrypto | None = None,
) -> bytes:
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return encode_packet(msg_type, raw, crypto=crypto)


async def read_packet(reader: Any, crypto: SessionCrypto | None = None) -> Tuple[PacketType, bytes]:
    header = await reader.readexactly(HEADER_STRUCT.size)
    msg_type_raw, length = HEADER_STRUCT.unpack(header)
    if length > MAX_PACKET_SIZE:
        raise ValueError(f"Tamanho de pacote inválido: {length}")
    body = await reader.readexactly(length)
    payload = crypto.decrypt(body) if crypto else body
    return PacketType(msg_type_raw), payload
