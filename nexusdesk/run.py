import sys
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from nexusdesk.ui.styles import DARK_STYLESHEET
from nexusdesk.ui.main_window import MainWindow


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("NexusDesk")
    app.setOrganizationName("NexusDesk")
    app.setStyleSheet(DARK_STYLESHEET)

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
