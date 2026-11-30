"""Postbox: a small GTK app for Enzo to drive in tests and live checks (ADR 0035).

A To field, a Message field, a Password field and a Send button. Every send is written to the
log file named on the command line, as JSON lines, so a test sees what really happened.

Run with a system Python that has PyGObject (python3-gi, gir1.2-gtk-3.0), on an X display with
the accessibility bus running: ``python3 postbox.py events.jsonl``.
"""

import json
import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

LOG = sys.argv[1] if len(sys.argv) > 1 else "/dev/null"


def log(**event: object) -> None:
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(event) + "\n")


def main() -> None:
    GLib.set_prgname("postbox")
    GLib.set_application_name("Postbox")
    window = Gtk.Window(title="Postbox")
    window.set_wmclass("postbox", "Postbox")
    window.set_default_size(520, 300)
    grid = Gtk.Grid(row_spacing=8, column_spacing=8, margin=16)
    window.add(grid)
    fields: dict[str, Gtk.Entry] = {}
    for row, name in enumerate(["To", "Message", "Password"]):
        label = Gtk.Label(label=name, xalign=0)
        entry = Gtk.Entry(hexpand=True)
        entry.set_visibility(name != "Password")
        label.set_mnemonic_widget(entry)
        grid.attach(label, 0, row, 1, 1)
        grid.attach(entry, 1, row, 1, 1)
        fields[name] = entry
    send = Gtk.Button(label="Send")
    status = Gtk.Label(label="Nothing sent yet", xalign=0)

    def on_send(_button: Gtk.Button) -> None:
        to, text = fields["To"].get_text(), fields["Message"].get_text()
        status.set_text(f"Sent to {to}")
        log(event="send", to=to, message=text, password=bool(fields["Password"].get_text()))

    send.connect("clicked", on_send)
    grid.attach(send, 1, 3, 1, 1)
    grid.attach(status, 1, 4, 1, 1)
    window.connect("destroy", Gtk.main_quit)
    window.show_all()

    def ready() -> bool:
        log(event="ready")
        return False  # once

    GLib.idle_add(ready)
    Gtk.main()


if __name__ == "__main__":
    main()
