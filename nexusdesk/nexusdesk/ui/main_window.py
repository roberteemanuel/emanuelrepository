import socket
from typing import List, Optional

from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nexusdesk.config import AppConfig, PeerRecord, generate_temp_password, is_device_id
from nexusdesk.network import AccessPermissions, HostServer, ViewerClient
from nexusdesk.ui.session_window import SessionWindow
from nexusdesk.ws_transport import normalize_relay_url


def get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


class ApprovalDialog(QDialog):
    """Diálogo no host para autorizar ou recusar uma conexão recebida."""

    def __init__(self, peer_ip: str, peer_name: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Solicitação de Acesso Remoto")
        self.setModal(True)
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(20, 20, 20, 20)

        title = QLabel("Nova conexão recebida")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        desc = QLabel(
            f"O dispositivo <b>{peer_name}</b> ({peer_ip}) deseja acessar este computador."
        )
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self.chk_input = QCheckBox("Permitir controle de mouse e teclado")
        self.chk_input.setChecked(True)
        self.chk_clip = QCheckBox("Permitir sincronização de área de transferência")
        self.chk_clip.setChecked(True)
        self.chk_files = QCheckBox("Permitir recebimento de arquivos")
        self.chk_files.setChecked(True)

        layout.addWidget(self.chk_input)
        layout.addWidget(self.chk_clip)
        layout.addWidget(self.chk_files)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        reject_btn = QPushButton("Recusar")
        reject_btn.setObjectName("DangerBtn")
        reject_btn.clicked.connect(self.reject)
        btn_row.addWidget(reject_btn)

        accept_btn = QPushButton("Aceitar Acesso")
        accept_btn.setObjectName("PrimaryBtn")
        accept_btn.clicked.connect(self.accept)
        btn_row.addWidget(accept_btn)

        layout.addLayout(btn_row)

    def permissions(self) -> AccessPermissions:
        return AccessPermissions(
            allow_input=self.chk_input.isChecked(),
            allow_clipboard=self.chk_clip.isChecked(),
            allow_files=self.chk_files.isChecked(),
        )


class MainWindow(QMainWindow):
    """Dashboard principal unificado (Host + Cliente, LAN + Relay WebSocket)."""

    def __init__(self) -> None:
        super().__init__()
        self._config = AppConfig.load()
        self._active_port = self._config.listen_port
        self._session_password = self._config.unattended_password or generate_temp_password()
        self._password_visible = False
        self._active_sessions: List[SessionWindow] = []
        self._pending_client: Optional[ViewerClient] = None

        self.setWindowTitle("NexusDesk — Acesso Remoto")
        self.resize(1020, 720)

        self._host = HostServer(
            device_id=self._config.device_id,
            port=self._config.listen_port,
            password=self._session_password,
            require_approval=self._config.require_approval,
            relay_url=self._config.relay_url,
        )
        self._host.status_changed.connect(self._on_host_status)
        self._host.port_bound.connect(self._on_port_bound)
        self._host.relay_status_changed.connect(self._on_relay_status)
        self._host.approval_requested.connect(self._on_approval_requested)
        self._host.client_connected.connect(self._on_host_client_connected)
        self._host.client_disconnected.connect(self._on_host_client_disconnected)
        self._host.clipboard_received.connect(self._on_host_clipboard)
        self._host.file_received.connect(self._on_host_file_received)

        self._build_ui()
        self._refresh_peers_grid()
        self._host.start()

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Barra superior
        topbar = QFrame()
        topbar.setObjectName("TopBar")
        topbar.setFixedHeight(60)
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(24, 10, 24, 10)
        top_layout.setSpacing(12)

        brand = QLabel("NexusDesk")
        brand.setObjectName("BrandTitle")
        top_layout.addWidget(brand)

        subtitle = QLabel("Acesso Remoto Criptografado")
        subtitle.setObjectName("MutedText")
        top_layout.addWidget(subtitle)
        top_layout.addStretch(1)

        self._relay_badge = QLabel("Relay: offline")
        self._relay_badge.setObjectName("StatusBadgeWarn")
        top_layout.addWidget(self._relay_badge)

        self._status_badge = QLabel("Iniciando serviço...")
        self._status_badge.setObjectName("StatusBadgeWarn")
        top_layout.addWidget(self._status_badge)
        root.addWidget(topbar)

        # Conteúdo principal
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(24, 20, 24, 20)
        body_layout.setSpacing(16)

        # Banner de sessão ativa recebida
        self._incoming_banner = QFrame()
        self._incoming_banner.setObjectName("Card")
        self._incoming_banner.setVisible(False)
        banner_layout = QHBoxLayout(self._incoming_banner)
        banner_layout.setContentsMargins(16, 12, 16, 12)
        self._incoming_label = QLabel("")
        banner_layout.addWidget(self._incoming_label)
        banner_layout.addStretch(1)
        stop_session_btn = QPushButton("Encerrar Sessão Recebida")
        stop_session_btn.setObjectName("DangerBtn")
        stop_session_btn.clicked.connect(self._host.disconnect_active)
        banner_layout.addWidget(stop_session_btn)
        body_layout.addWidget(self._incoming_banner)

        # Cards principais lado a lado
        cards_row = QHBoxLayout()
        cards_row.setSpacing(18)

        # Card 1: Este Dispositivo
        host_card = QFrame()
        host_card.setObjectName("Card")
        host_layout = QVBoxLayout(host_card)
        host_layout.setContentsMargins(22, 18, 22, 18)
        host_layout.setSpacing(10)

        host_title = QLabel("Este Dispositivo")
        host_title.setObjectName("SectionTitle")
        host_layout.addWidget(host_title)

        id_caption = QLabel("Seu endereço NexusDesk (use este ID via Relay ou o IP na rede local)")
        id_caption.setObjectName("MutedText")
        id_caption.setWordWrap(True)
        host_layout.addWidget(id_caption)

        id_row = QHBoxLayout()
        self._id_label = QLabel(self._config.device_id)
        self._id_label.setObjectName("DeviceIdLabel")
        id_row.addWidget(self._id_label)
        id_row.addStretch(1)

        copy_id_btn = QPushButton("Copiar ID")
        copy_id_btn.setObjectName("SecondaryBtn")
        copy_id_btn.clicked.connect(self._copy_device_id)
        id_row.addWidget(copy_id_btn)

        copy_ip_btn = QPushButton("Copiar IP")
        copy_ip_btn.setObjectName("SecondaryBtn")
        copy_ip_btn.clicked.connect(self._copy_local_address)
        id_row.addWidget(copy_ip_btn)
        host_layout.addLayout(id_row)

        self._local_ip_label = QLabel(
            f"Endereço na rede local: {get_local_ip()}:{self._active_port}"
        )
        self._local_ip_label.setObjectName("MutedText")
        host_layout.addWidget(self._local_ip_label)

        pwd_row = QHBoxLayout()
        pwd_caption = QLabel("Senha da sessão:")
        pwd_caption.setObjectName("MutedText")
        pwd_row.addWidget(pwd_caption)

        self._pwd_label = QLabel("••••••••")
        self._pwd_label.setObjectName("PasswordLabel")
        pwd_row.addWidget(self._pwd_label)
        pwd_row.addStretch(1)

        self._toggle_pwd_btn = QPushButton("Mostrar")
        self._toggle_pwd_btn.setObjectName("SecondaryBtn")
        self._toggle_pwd_btn.clicked.connect(self._toggle_password_visibility)
        pwd_row.addWidget(self._toggle_pwd_btn)

        regen_pwd_btn = QPushButton("Nova")
        regen_pwd_btn.setObjectName("SecondaryBtn")
        regen_pwd_btn.clicked.connect(self._regenerate_password)
        pwd_row.addWidget(regen_pwd_btn)
        host_layout.addLayout(pwd_row)

        self._approval_chk = QCheckBox("Exigir aprovação manual ao receber conexão")
        self._approval_chk.setChecked(self._config.require_approval)
        self._approval_chk.toggled.connect(self._on_approval_toggled)
        host_layout.addWidget(self._approval_chk)
        host_layout.addStretch(1)

        cards_row.addWidget(host_card, stretch=1)

        # Card 2: Acesso Remoto (Cliente)
        client_card = QFrame()
        client_card.setObjectName("Card")
        client_layout = QVBoxLayout(client_card)
        client_layout.setContentsMargins(22, 18, 22, 18)
        client_layout.setSpacing(10)

        client_title = QLabel("Acesso Remoto")
        client_title.setObjectName("SectionTitle")
        client_layout.addWidget(client_title)

        client_desc = QLabel(
            "Digite o ID de 9 dígitos (via Internet/Relay) ou o IP:porta (rede local/VPN)."
        )
        client_desc.setObjectName("MutedText")
        client_desc.setWordWrap(True)
        client_layout.addWidget(client_desc)

        self._target_input = QLineEdit()
        self._target_input.setPlaceholderText("Ex.: 170 274 775 ou 192.168.1.50:17070")
        client_layout.addWidget(self._target_input)

        self._target_pwd = QLineEdit()
        self._target_pwd.setPlaceholderText("Senha da sessão remota")
        self._target_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self._target_pwd.returnPressed.connect(self._start_connection)
        client_layout.addWidget(self._target_pwd)

        action_row = QHBoxLayout()
        self._connect_status = QLabel("")
        self._connect_status.setObjectName("MutedText")
        action_row.addWidget(self._connect_status, stretch=1)

        self._connect_btn = QPushButton("Conectar")
        self._connect_btn.setObjectName("PrimaryBtn")
        self._connect_btn.clicked.connect(self._start_connection)
        action_row.addWidget(self._connect_btn)
        client_layout.addLayout(action_row)
        client_layout.addStretch(1)

        cards_row.addWidget(client_card, stretch=1)
        body_layout.addLayout(cards_row)

        # Card 3: Servidor Relay WebSocket (Acesso fora da rede local)
        relay_card = QFrame()
        relay_card.setObjectName("Card")
        relay_layout = QHBoxLayout(relay_card)
        relay_layout.setContentsMargins(20, 12, 20, 12)
        relay_layout.setSpacing(12)

        relay_lbl = QLabel("Servidor Relay (Internet):")
        relay_lbl.setObjectName("SectionTitle")
        relay_layout.addWidget(relay_lbl)

        self._relay_input = QLineEdit()
        self._relay_input.setPlaceholderText(
            "URL do Relay (ex.: https://meu-relay.onrender.com ou ws://127.0.0.1:17071)"
        )
        if self._config.relay_url:
            self._relay_input.setText(self._config.relay_url)
        relay_layout.addWidget(self._relay_input, stretch=1)

        save_relay_btn = QPushButton("Aplicar Relay")
        save_relay_btn.setObjectName("SecondaryBtn")
        save_relay_btn.clicked.connect(self._apply_relay_settings)
        relay_layout.addWidget(save_relay_btn)
        body_layout.addWidget(relay_card)

        # Seção: Sessões Recentes e Favoritos
        recent_title = QLabel("Sessões Recentes e Favoritos")
        recent_title.setObjectName("SectionTitle")
        body_layout.addWidget(recent_title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._peers_container = QWidget()
        self._peers_grid = QGridLayout(self._peers_container)
        self._peers_grid.setContentsMargins(0, 0, 0, 0)
        self._peers_grid.setSpacing(12)
        scroll.setWidget(self._peers_container)
        body_layout.addWidget(scroll, stretch=1)

        root.addWidget(body, stretch=1)
        self.setCentralWidget(central)

    def _copy_device_id(self) -> None:
        QApplication.clipboard().setText(self._config.device_id)
        self.statusBar().showMessage(f"ID {self._config.device_id} copiado!", 3000)

    def _copy_local_address(self) -> None:
        addr = f"{get_local_ip()}:{self._active_port}"
        QApplication.clipboard().setText(addr)
        self.statusBar().showMessage(f"Endereço {addr} copiado!", 3000)

    def _toggle_password_visibility(self) -> None:
        self._password_visible = not self._password_visible
        if self._password_visible:
            self._pwd_label.setText(self._session_password)
            self._toggle_pwd_btn.setText("Ocultar")
        else:
            self._pwd_label.setText("••••••••")
            self._toggle_pwd_btn.setText("Mostrar")

    def _regenerate_password(self) -> None:
        self._session_password = generate_temp_password()
        self._host.set_password(self._session_password)
        if self._password_visible:
            self._pwd_label.setText(self._session_password)
        self.statusBar().showMessage("Nova senha temporária gerada.", 3000)

    def _on_approval_toggled(self, checked: bool) -> None:
        self._config.require_approval = checked
        self._config.save()
        self._host.set_require_approval(checked)

    def _on_port_bound(self, port: int) -> None:
        self._active_port = port
        self._local_ip_label.setText(f"Endereço na rede local: {get_local_ip()}:{port}")

    def _on_host_status(self, msg: str) -> None:
        self._status_badge.setText(msg)
        self._status_badge.setObjectName(
            "StatusBadgeWarn" if msg.startswith("Erro") else "StatusBadgeOnline"
        )
        self._status_badge.style().unpolish(self._status_badge)
        self._status_badge.style().polish(self._status_badge)

    def _on_relay_status(self, msg: str) -> None:
        self._relay_badge.setText(msg)
        online = msg.startswith("Relay online")
        self._relay_badge.setObjectName("StatusBadgeOnline" if online else "StatusBadgeWarn")
        self._relay_badge.style().unpolish(self._relay_badge)
        self._relay_badge.style().polish(self._relay_badge)

    def _apply_relay_settings(self) -> None:
        raw = self._relay_input.text().strip()
        if not raw:
            self._config.relay_url = ""
            self._config.save()
            self._host.set_relay("")
            self.statusBar().showMessage("Relay desativado.", 3000)
            return

        normalized = normalize_relay_url(raw)
        self._relay_input.setText(normalized)
        self._config.relay_url = normalized
        self._config.save()
        self._host.set_relay(normalized)
        self.statusBar().showMessage(f"Conectando ao Relay {normalized}...", 4000)

    def _on_approval_requested(self, peer_ip: str, peer_name: str) -> None:
        dlg = ApprovalDialog(peer_ip, peer_name, self)
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        self._host.resolve_approval(accepted, dlg.permissions())

    def _on_host_client_connected(self, info: str) -> None:
        self._incoming_label.setText(f"Sessão recebida ativa: {info}")
        self._incoming_banner.setVisible(True)

    def _on_host_client_disconnected(self, _ip: str) -> None:
        self._incoming_banner.setVisible(False)

    def _on_host_clipboard(self, text: str) -> None:
        QApplication.clipboard().setText(text)

    def _on_host_file_received(self, name: str, path: str) -> None:
        self.statusBar().showMessage(f"Arquivo recebido: {name} -> {path}", 6000)

    def _parse_host_port(self, raw: str, default_port: int) -> tuple[str, int]:
        text = raw.strip()
        if ":" in text:
            host, port_str = text.rsplit(":", 1)
            return host.strip(), int(port_str)
        return text, default_port

    def _start_connection(self) -> None:
        target = self._target_input.text().strip()
        pwd = self._target_pwd.text()
        if not target or not pwd:
            self._connect_status.setText("Preencha o endereço/ID e a senha.")
            return

        if is_device_id(target):
            if not self._config.relay_url:
                QMessageBox.warning(
                    self,
                    "Servidor Relay necessário",
                    "Para conectar usando um ID de 9 dígitos pela internet, configure a URL do Servidor Relay abaixo (ou informe o IP direto na rede local).",
                )
                return
            client = ViewerClient(
                password=pwd,
                target_id=target,
                relay_url=self._config.relay_url,
            )
        else:
            try:
                host, port = self._parse_host_port(target, default_port=17070)
            except ValueError:
                self._connect_status.setText("Porta inválida no endereço.")
                return
            client = ViewerClient(host=host, port=port, password=pwd)

        self._connect_btn.setEnabled(False)
        self._connect_status.setText("Conectando e autenticando...")

        self._pending_client = client
        client.connected.connect(lambda h, perms, c=client, addr=target: self._open_session(c, h, perms, addr))
        client.connection_failed.connect(self._on_connect_failed)
        client.connect()

    def _open_session(self, client: ViewerClient, host_name: str, perms: dict, addr: str) -> None:
        self._connect_btn.setEnabled(True)
        self._connect_status.setText("")
        self._config.record_peer(addr, alias=host_name)
        self._refresh_peers_grid()

        win = SessionWindow(client, host_name, perms)
        self._active_sessions.append(win)
        win.show()

    def _on_connect_failed(self, reason: str) -> None:
        self._connect_btn.setEnabled(True)
        self._connect_status.setText("")
        QMessageBox.warning(self, "Falha na Conexão", reason)

    def _refresh_peers_grid(self) -> None:
        while self._peers_grid.count():
            item = self._peers_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        peers = sorted(self._config.recent_peers, key=lambda p: not p.favorite)
        if not peers:
            empty = QLabel("Nenhuma conexão recente ainda. Conecte-se a um dispositivo acima.")
            empty.setObjectName("MutedText")
            self._peers_grid.addWidget(empty, 0, 0)
            return

        for idx, peer in enumerate(peers):
            card = self._make_peer_card(peer)
            self._peers_grid.addWidget(card, idx // 3, idx % 3)

    def _make_peer_card(self, peer: PeerRecord) -> QFrame:
        card = QFrame()
        card.setObjectName("PeerCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        top = QHBoxLayout()
        alias = QLabel(peer.alias or peer.address)
        alias.setObjectName("SectionTitle")
        top.addWidget(alias)
        top.addStretch(1)

        star_btn = QPushButton("★" if peer.favorite else "☆")
        star_btn.setObjectName("SecondaryBtn")
        star_btn.setFixedWidth(34)
        star_btn.clicked.connect(lambda _=False, a=peer.address: self._toggle_fav(a))
        top.addWidget(star_btn)
        layout.addLayout(top)

        addr_lbl = QLabel(peer.address)
        addr_lbl.setObjectName("MutedText")
        layout.addWidget(addr_lbl)

        time_lbl = QLabel(f"Último acesso: {peer.last_connected}")
        time_lbl.setObjectName("MutedText")
        layout.addWidget(time_lbl)

        use_btn = QPushButton("Preencher Conexão")
        use_btn.setObjectName("SecondaryBtn")
        use_btn.clicked.connect(lambda _=False, a=peer.address: self._fill_target(a))
        layout.addWidget(use_btn)
        return card

    def _toggle_fav(self, address: str) -> None:
        self._config.toggle_favorite(address)
        self._refresh_peers_grid()

    def _fill_target(self, address: str) -> None:
        self._target_input.setText(address)
        self._target_pwd.setFocus()

    def closeEvent(self, event) -> None:
        self._host.stop()
        for win in list(self._active_sessions):
            win.close()
        super().closeEvent(event)
