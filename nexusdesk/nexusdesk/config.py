import json
import secrets
import string
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List


CONFIG_DIR = Path.home() / ".nexusdesk"
CONFIG_FILE = CONFIG_DIR / "config.json"


def generate_device_id() -> str:
    """Gera um ID numérico de 9 dígitos formatado como 'XXX XXX XXX'."""
    digits = "".join(secrets.choice(string.digits) for _ in range(9))
    if digits[0] == "0":
        digits = str(secrets.randbelow(9) + 1) + digits[1:]
    return f"{digits[:3]} {digits[3:6]} {digits[6:]}"


def normalize_device_id(raw: str) -> str:
    """Remove espaços/hífens de um ID de 9 dígitos."""
    return "".join(ch for ch in raw if ch.isdigit())


def is_device_id(raw: str) -> bool:
    """Retorna True se o texto informado for um ID numérico de 9 dígitos."""
    cleaned = raw.replace(" ", "").replace("-", "")
    return len(cleaned) == 9 and cleaned.isdigit()


def generate_temp_password(length: int = 8) -> str:
    """Gera uma senha temporária legível (sem caracteres ambíguos)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


@dataclass
class PeerRecord:
    address: str
    alias: str = ""
    last_connected: str = ""
    favorite: bool = False


@dataclass
class AppConfig:
    device_id: str = field(default_factory=generate_device_id)
    listen_port: int = 17070  # Evita colisão com a porta 7070 do AnyDesk
    relay_url: str = ""
    unattended_password: str = ""
    require_approval: bool = True
    default_quality: str = "balanced"
    recent_peers: List[PeerRecord] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path = CONFIG_FILE) -> "AppConfig":
        if not path.exists():
            cfg = cls()
            cfg.save(path)
            return cfg
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            peers = [PeerRecord(**p) for p in raw.get("recent_peers", [])]
            port = int(raw.get("listen_port", 17070))
            if port == 7070:
                port = 17070
            relay_url = raw.get("relay_url", "")
            if not relay_url and raw.get("relay_host"):
                relay_url = f"ws://{raw['relay_host']}:{raw.get('relay_port', 17071)}/ws"
            return cls(
                device_id=raw.get("device_id") or generate_device_id(),
                listen_port=port,
                relay_url=relay_url,
                unattended_password=raw.get("unattended_password", ""),
                require_approval=bool(raw.get("require_approval", True)),
                default_quality=raw.get("default_quality", "balanced"),
                recent_peers=peers,
            )
        except Exception:
            cfg = cls()
            cfg.save(path)
            return cfg

    def save(self, path: Path = CONFIG_FILE) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = asdict(self)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def record_peer(self, address: str, alias: str = "") -> None:
        now = datetime.now().strftime("%d/%m/%Y %H:%M")
        existing = next((p for p in self.recent_peers if p.address == address), None)
        if existing:
            existing.last_connected = now
            if alias:
                existing.alias = alias
            self.recent_peers.remove(existing)
            self.recent_peers.insert(0, existing)
        else:
            self.recent_peers.insert(
                0, PeerRecord(address=address, alias=alias or address, last_connected=now)
            )
        self.recent_peers = self.recent_peers[:12]
        self.save()

    def toggle_favorite(self, address: str) -> None:
        for peer in self.recent_peers:
            if peer.address == address:
                peer.favorite = not peer.favorite
                break
        self.save()
