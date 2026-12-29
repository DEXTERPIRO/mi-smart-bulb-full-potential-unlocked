"""Single-instance application guard using Qt LocalServer/LocalSocket."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

DEFAULT_SERVER_NAME = "MiAmbientSingleInstanceV1"


class SingleInstanceGuard(QObject):
    """Ensures only one app instance runs and notifies the running instance to show itself."""

    activate_requested = Signal()

    def __init__(self, server_name: str = DEFAULT_SERVER_NAME, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._server_name = server_name
        self._server: QLocalServer | None = None

    def try_acquire(self) -> bool:
        """Return True if this process is primary; otherwise signal existing instance and return False."""
        probe = QLocalSocket()
        probe.connectToServer(self._server_name)
        if probe.waitForConnected(250):
            probe.write(b"SHOW\n")
            probe.flush()
            probe.waitForBytesWritten(250)
            probe.disconnectFromServer()
            return False

        # Remove stale socket if a previous process crashed.
        QLocalServer.removeServer(self._server_name)
        server = QLocalServer(self)
        if not server.listen(self._server_name):
            return False
        server.newConnection.connect(self._on_new_connection)
        self._server = server
        return True

    def _on_new_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            if sock is not None:
                sock.readyRead.connect(lambda s=sock: self._handle_socket(s))
                sock.disconnected.connect(sock.deleteLater)

    def _handle_socket(self, sock: QLocalSocket) -> None:
        data = bytes(sock.readAll()).decode("utf-8", errors="ignore").strip()
        if data == "SHOW":
            self.activate_requested.emit()
        sock.disconnectFromServer()

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            QLocalServer.removeServer(self._server_name)
            self._server = None
