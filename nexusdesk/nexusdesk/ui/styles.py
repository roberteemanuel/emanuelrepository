DARK_STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background-color: #0F1117;
    color: #E6EAF2;
    font-family: "Segoe UI", "Inter", "SF Pro Text", sans-serif;
    font-size: 13px;
}

QLabel, QCheckBox {
    background-color: transparent;
}

QFrame#Card {
    background-color: #171A23;
    border: 1px solid #252A38;
    border-radius: 14px;
}

QFrame#PeerCard {
    background-color: #1B1F2B;
    border: 1px solid #282E3F;
    border-radius: 12px;
}

QFrame#PeerCard:hover {
    border: 1px solid #E63946;
    background-color: #202534;
}

QFrame#TopBar {
    background-color: #141720;
    border-bottom: 1px solid #232836;
}

QLabel#BrandTitle {
    font-size: 20px;
    font-weight: 700;
    color: #FFFFFF;
    letter-spacing: 0.4px;
}

QLabel#SectionTitle {
    font-size: 15px;
    font-weight: 600;
    color: #F3F5FA;
}

QLabel#MutedText {
    color: #8E97AB;
    font-size: 12px;
}

QLabel#DeviceIdLabel {
    font-size: 28px;
    font-weight: 700;
    color: #FFFFFF;
    letter-spacing: 2px;
    font-family: "Consolas", "JetBrains Mono", monospace;
}

QLabel#PasswordLabel {
    font-size: 16px;
    font-weight: 600;
    color: #93C5FD;
    font-family: "Consolas", "JetBrains Mono", monospace;
}

QLabel#StatusBadgeOnline {
    background-color: rgba(16, 185, 129, 0.16);
    color: #34D399;
    border: 1px solid rgba(16, 185, 129, 0.35);
    border-radius: 10px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}

QLabel#StatusBadgeWarn {
    background-color: rgba(245, 158, 11, 0.16);
    color: #FBBF24;
    border: 1px solid rgba(245, 158, 11, 0.35);
    border-radius: 10px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}

QLabel#TelemetryPill {
    background-color: #1E2330;
    color: #CBD5E1;
    border: 1px solid #2D3446;
    border-radius: 8px;
    padding: 4px 10px;
    font-family: "Consolas", "JetBrains Mono", monospace;
    font-size: 12px;
}

QLineEdit {
    background-color: #12151E;
    border: 1px solid #2A3040;
    border-radius: 10px;
    padding: 10px 14px;
    color: #FFFFFF;
    font-size: 14px;
    selection-background-color: #E63946;
}

QLineEdit:focus {
    border: 1px solid #E63946;
}

QPushButton#PrimaryBtn {
    background-color: #E63946;
    color: #FFFFFF;
    border: none;
    border-radius: 10px;
    padding: 10px 20px;
    font-size: 14px;
    font-weight: 600;
}

QPushButton#PrimaryBtn:hover {
    background-color: #F04754;
}

QPushButton#PrimaryBtn:pressed {
    background-color: #C92B37;
}

QPushButton#SecondaryBtn {
    background-color: #212634;
    color: #E2E8F0;
    border: 1px solid #30374A;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 500;
}

QPushButton#SecondaryBtn:hover {
    background-color: #2A3142;
    border-color: #424B63;
}

QPushButton#DangerBtn {
    background-color: rgba(230, 57, 70, 0.18);
    color: #FF6B76;
    border: 1px solid rgba(230, 57, 70, 0.4);
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}

QPushButton#DangerBtn:hover {
    background-color: #E63946;
    color: #FFFFFF;
}

QComboBox {
    background-color: #1E2330;
    color: #E2E8F0;
    border: 1px solid #30374A;
    border-radius: 8px;
    padding: 5px 10px;
}

QCheckBox {
    spacing: 8px;
    color: #CBD5E1;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #3E465C;
    background-color: #12151E;
}

QCheckBox::indicator:checked {
    background-color: #E63946;
    border-color: #E63946;
}
"""
