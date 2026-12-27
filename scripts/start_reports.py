"""Windows launcher for the optional read-only edition."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from keydash.application.connections import connected_tracker
from keydash.presentation.reports import ReportsWindow
from keydash.presentation.window import QApplication, Qt, launch


def probe() -> int:
    app = QApplication([])
    with TemporaryDirectory() as folder:
        window = ReportsWindow(connected_tracker(Path(folder) / "sample.db"))
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.open_providers()
        dialog = window.provider_dialog
        valid = (
            window.job is None
            and dialog.provider.currentText() == "Gemini"
            and "Google AI Studio" in dialog.info.text()
            and dialog.form.isHidden()
        )
        dialog.reject()
        window.close()
        app.processEvents()
        return 0 if valid else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify-frozen"]:
        raise SystemExit(probe())
    raise SystemExit(launch(connected_tracker, ReportsWindow))
