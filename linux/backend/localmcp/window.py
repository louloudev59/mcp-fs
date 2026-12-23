"""Fenêtre GTK de l'interface. La fermer n'arrête ni le gestionnaire ni les services."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2  # noqa: E402

from . import APP_ID  # noqa: E402
from .desktop import UNIT  # noqa: E402
from .paths import Paths  # noqa: E402

START_ATTEMPTS = 60


def read_session(paths: Paths) -> dict[str, Any] | None:
    """Adresse et jeton du gestionnaire, si son processus existe encore."""
    try:
        session = json.loads(paths.session_file.read_text(encoding="utf-8"))
        if not Path(f"/proc/{int(session['pid'])}").exists():
            return None
        return session
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Window(Gtk.ApplicationWindow):
    def __init__(self, application: Gtk.Application, paths: Paths):
        super().__init__(application=application, title="LocalMCP Connector")
        self.set_default_size(1280, 820)
        self.set_icon_name(APP_ID)
        self._paths = paths
        self._session: dict[str, Any] | None = None
        self._attempts = 0

        self._view = WebKit2.WebView()
        self._view.set_background_color(Gdk.RGBA(0.035, 0.043, 0.071, 1))
        self._view.connect("decide-policy", self._on_policy)
        self._view.connect("context-menu", lambda *_: True)
        self._view.get_context().connect("download-started", self._on_download)
        self.add(self._view)
        self.show_all()

        if not read_session(paths):
            self._start_manager()
        self._refresh()
        GLib.timeout_add(500, self._refresh)

    def _start_manager(self) -> None:
        subprocess.Popen(
            ["systemctl", "--user", "start", UNIT],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _refresh(self) -> bool:
        """Charge l'interface, puis la recharge si le gestionnaire a redémarré."""
        session = read_session(self._paths)
        if session and session != self._session:
            self._session = session
            self._view.load_uri(f"http://127.0.0.1:{session['port']}/#token={session['token']}")
        elif not session and not self._session:
            self._attempts += 1
            if self._attempts == START_ATTEMPTS:
                self._show_failure()
        return True

    def _show_failure(self) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.CLOSE,
            text="Le gestionnaire ne démarre pas",
        )
        dialog.format_secondary_text(f"Consulte son journal : journalctl --user -u {UNIT}")
        dialog.connect("response", lambda widget, _: widget.destroy())
        dialog.show()

    def _on_policy(self, _view: Any, decision: Any, kind: Any) -> bool:
        if kind == WebKit2.PolicyDecisionType.RESPONSE:
            return False
        uri = decision.get_navigation_action().get_request().get_uri()
        port = self._session["port"] if self._session else 0
        if uri.startswith((f"http://127.0.0.1:{port}/", "blob:", "about:")):
            return False
        decision.ignore()
        if uri.startswith("https://"):
            Gtk.show_uri_on_window(self, uri, Gdk.CURRENT_TIME)
        return True

    def _on_download(self, _context: Any, download: Any) -> None:
        download.connect("decide-destination", self._on_destination)

    def _on_destination(self, download: Any, suggested: str) -> bool:
        chooser = Gtk.FileChooserNative.new(
            "Enregistrer", self, Gtk.FileChooserAction.SAVE, "Enregistrer", "Annuler"
        )
        chooser.set_do_overwrite_confirmation(True)
        chooser.set_current_name(suggested)
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            download.set_allow_overwrite(True)
            download.set_destination(chooser.get_uri())
        else:
            download.cancel()
        chooser.destroy()
        return True


class Application(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)

    def do_activate(self) -> None:
        window = self.get_active_window() or Window(self, Paths.from_env())
        window.present()


def main() -> None:
    GLib.set_prgname(APP_ID)
    sys.exit(Application().run(sys.argv[:1]))


if __name__ == "__main__":
    main()
