from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from nexusdesk.network import ViewerClient


QT_KEY_MAP = {
    Qt.Key.Key_Return: "enter",
    Qt.Key.Key_Enter: "enter",
    Qt.Key.Key_Tab: "tab",
    Qt.Key.Key_Backspace: "backspace",
    Qt.Key.Key_Escape: "esc",
    Qt.Key.Key_Space: "space",
    Qt.Key.Key_Delete: "delete",
    Qt.Key.Key_Insert: "insert",
    Qt.Key.Key_Home: "home",
    Qt.Key.Key_End: "end",
    Qt.Key.Key_PageUp: "page_up",
    Qt.Key.Key_PageDown: "page_down",
    Qt.Key.Key_Up: "up",
    Qt.Key.Key_Down: "down",
    Qt.Key.Key_Left: "left",
    Qt.Key.Key_Right: "right",
    Qt.Key.Key_Shift: "shift",
    Qt.Key.Key_Control: "ctrl",
    Qt.Key.Key_Alt: "alt",
    Qt.Key.Key_Meta: "meta",
    Qt.Key.Key_CapsLock: "caps_lock",
    Qt.Key.Key_F1: "f1",
    Qt.Key.Key_F2: "f2",
    Qt.Key.Key_F3: "f3",
    Qt.Key.Key_F4: "f4",
    Qt.Key.Key_F5: "f5",
    Qt.Key.Key_F6: "f6",
    Qt.Key.Key_F7: "f7",
    Qt.Key.Key_F8: "f8",
    Qt.Key.Key_F9: "f9",
    Qt.Key.Key_F10: "f10",
    Qt.Key.Key_F11: "f11",
    Qt.Key.Key_F12: "f12",
}


class RemoteCanvas(QWidget):
    """Área de renderização da tela remota com mapeamento preciso de mouse e teclado."""

    def __init__(self, client: ViewerClient, allow_input: bool = True) -> None:
        super().__init__()
        self._client = client
        self._allow_input = allow_input
        self._pixmap: Optional[QPixmap] = None
        self._target_rect = QRect()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def update_frame(self, jpeg_bytes: bytes) -> None:
        img = QImage.fromData(jpeg_bytes, "JPEG")
        if not img.isNull():
            self._pixmap = QPixmap.fromImage(img)
            self.update()

    def current_pixmap(self) -> Optional[QPixmap]:
        return self._pixmap

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)

        if self._pixmap is None or self._pixmap.isNull():
            painter.setPen(Qt.GlobalColor.gray)
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Aguardando primeiro quadro da tela remota...",
            )
            return

        scaled = self._pixmap.size()
        scaled.scale(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        x = (self.width() - scaled.width()) // 2
        y = (self.height() - scaled.height()) // 2
        self._target_rect = QRect(x, y, scaled.width(), scaled.height())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(self._target_rect, self._pixmap)

    def _to_normalized(self, pos) -> Optional[tuple[float, float]]:
        if self._target_rect.width() <= 0 or self._target_rect.height() <= 0:
            return None
        nx = (pos.x() - self._target_rect.x()) / self._target_rect.width()
        ny = (pos.y() - self._target_rect.y()) / self._target_rect.height()
        return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))

    def _button_name(self, btn: Qt.MouseButton) -> str:
        if btn == Qt.MouseButton.RightButton:
            return "right"
        if btn == Qt.MouseButton.MiddleButton:
            return "middle"
        return "left"

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._allow_input:
            return
        coords = self._to_normalized(event.position())
        if coords:
            self._client.send_mouse("move", coords[0], coords[1])

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus()
        if not self._allow_input:
            return
        coords = self._to_normalized(event.position())
        if coords:
            self._client.send_mouse(
                "press", coords[0], coords[1], button=self._button_name(event.button())
            )

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if not self._allow_input:
            return
        coords = self._to_normalized(event.position())
        if coords:
            self._client.send_mouse(
                "release", coords[0], coords[1], button=self._button_name(event.button())
            )

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self._allow_input:
            return
        coords = self._to_normalized(event.position())
        if coords:
            delta = event.angleDelta()
            dx = int(delta.x() / 120)
            dy = int(delta.y() / 120)
            if dx != 0 or dy != 0:
                self._client.send_mouse("scroll", coords[0], coords[1], dx=dx, dy=dy)

    def _resolve_key(self, event: QKeyEvent) -> str:
        mapped = QT_KEY_MAP.get(Qt.Key(event.key()))
        if mapped:
            return mapped
        text = event.text()
        if text:
            return text
        return ""

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._allow_input or event.isAutoRepeat():
            return
        key = self._resolve_key(event)
        if key:
            self._client.send_key("press", key)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if not self._allow_input or event.isAutoRepeat():
            return
        key = self._resolve_key(event)
        if key:
            self._client.send_key("release", key)


class SessionWindow(QMainWindow):
    """Janela dedicada para visualização e controle de sessão remota."""

    def __init__(self, client: ViewerClient, host_name: str, permissions: dict) -> None:
        super().__init__()
        self._client = client
        self._host_name = host_name
        self._permissions = permissions
        self._is_fullscreen = False

        self.setWindowTitle(f"NexusDesk — Sessão: {host_name}")
        self.resize(1180, 740)

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("TopBar")
        topbar.setFixedHeight(54)
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(16, 8, 16, 8)
        top_layout.setSpacing(10)

        title = QLabel(f"Conectado a {host_name}")
        title.setObjectName("SectionTitle")
        top_layout.addWidget(title)

        self._fps_pill = QLabel("0 FPS")
        self._fps_pill.setObjectName("TelemetryPill")
        self._rtt_pill = QLabel("-- ms")
        self._rtt_pill.setObjectName("TelemetryPill")
        self._bw_pill = QLabel("0 KB/s")
        self._bw_pill.setObjectName("TelemetryPill")
        top_layout.addWidget(self._fps_pill)
        top_layout.addWidget(self._rtt_pill)
        top_layout.addWidget(self._bw_pill)
        top_layout.addStretch(1)

        self._quality_box = QComboBox()
        self._quality_box.addItem("Qualidade: Balanceada", "balanced")
        self._quality_box.addItem("Qualidade: Alta", "high")
        self._quality_box.addItem("Qualidade: Econômica", "eco")
        self._quality_box.currentIndexChanged.connect(self._on_quality_changed)
        top_layout.addWidget(self._quality_box)

        clip_btn = QPushButton("Enviar Clipboard")
        clip_btn.setObjectName("SecondaryBtn")
        clip_btn.setEnabled(bool(permissions.get("allow_clipboard", True)))
        clip_btn.clicked.connect(self._send_clipboard)
        top_layout.addWidget(clip_btn)

        file_btn = QPushButton("Enviar Arquivo")
        file_btn.setObjectName("SecondaryBtn")
        file_btn.setEnabled(bool(permissions.get("allow_files", True)))
        file_btn.clicked.connect(self._send_file)
        top_layout.addWidget(file_btn)

        shot_btn = QPushButton("Screenshot")
        shot_btn.setObjectName("SecondaryBtn")
        shot_btn.clicked.connect(self._save_screenshot)
        top_layout.addWidget(shot_btn)

        self._fs_btn = QPushButton("Tela Cheia")
        self._fs_btn.setObjectName("SecondaryBtn")
        self._fs_btn.clicked.connect(self._toggle_fullscreen)
        top_layout.addWidget(self._fs_btn)

        disc_btn = QPushButton("Desconectar")
        disc_btn.setObjectName("DangerBtn")
        disc_btn.clicked.connect(self.close)
        top_layout.addWidget(disc_btn)

        root.addWidget(topbar)

        self._canvas = RemoteCanvas(
            client, allow_input=bool(permissions.get("allow_input", True))
        )
        root.addWidget(self._canvas, stretch=1)
        self.setCentralWidget(central)
        self.statusBar().showMessage("Sessão criptografada (AES-256-GCM) ativa.")

        client.frame_received.connect(self._on_frame)
        client.telemetry_updated.connect(self._on_telemetry)
        client.clipboard_received.connect(self._on_clipboard)
        client.file_ack_received.connect(self._on_file_ack)
        client.disconnected.connect(self._on_disconnected)

    def _on_frame(self, jpeg_bytes: bytes, _w: int, _h: int) -> None:
        self._canvas.update_frame(jpeg_bytes)

    def _on_telemetry(self, fps: float, rtt_ms: float, kbps: float) -> None:
        self._fps_pill.setText(f"{fps:.0f} FPS")
        self._rtt_pill.setText(f"{rtt_ms:.0f} ms")
        self._bw_pill.setText(f"{kbps:.0f} KB/s")

    def _on_quality_changed(self) -> None:
        mode = self._quality_box.currentData()
        if mode:
            self._client.send_quality(mode)
            self.statusBar().showMessage(f"Perfil de qualidade alterado para {mode}.", 3000)

    def _send_clipboard(self) -> None:
        text = QApplication.clipboard().text()
        if text:
            self._client.send_clipboard(text)
            self.statusBar().showMessage("Área de transferência enviada ao host.", 3000)

    def _on_clipboard(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage("Área de transferência atualizada pelo host.", 3000)

    def _send_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Selecionar arquivo para enviar")
        if path:
            self._client.send_file(path)
            self.statusBar().showMessage(f"Enviando {Path(path).name}...", 4000)

    def _on_file_ack(self, filename: str) -> None:
        self.statusBar().showMessage(f"Arquivo '{filename}' recebido pelo host!", 5000)

    def _save_screenshot(self) -> None:
        pix = self._canvas.current_pixmap()
        if pix is None:
            return
        default_dir = Path.home() / "Pictures"
        default_dir.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Salvar Screenshot",
            str(default_dir / f"nexusdesk_{self._host_name}.png"),
            "PNG (*.png)",
        )
        if path:
            pix.save(path, "PNG")
            self.statusBar().showMessage(f"Screenshot salva em {path}", 4000)

    def _toggle_fullscreen(self) -> None:
        if self._is_fullscreen:
            self.showNormal()
            self._fs_btn.setText("Tela Cheia")
        else:
            self.showFullScreen()
            self._fs_btn.setText("Sair Tela Cheia")
        self._is_fullscreen = not self._is_fullscreen

    def _on_disconnected(self, reason: str) -> None:
        QMessageBox.information(self, "Sessão Encerrada", reason)
        self.close()

    def closeEvent(self, event) -> None:
        self._client.disconnect()
        super().closeEvent(event)
