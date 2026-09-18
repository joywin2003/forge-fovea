r"""Console logging for the optimizer: sections, aligned tables, and small meters.

A tuning run measures dozens of configurations over several minutes, and the useful
questions while it runs are "what is it measuring", "is recall moving", and "is the
model any good yet". A flat stream of dict reprs answers none of them, so this module
provides just enough structure to read a run at a glance: rules to separate stages,
fixed-width tables so numbers line up between rows measured minutes apart, and meters so
a recall column can be scanned as a shape instead of read digit by digit.

Colour carries meaning only -- green for something that met its target, yellow for a
caveat, red for a failure -- and is dropped when the stream is not a terminal, so piping
a run to a file leaves no escape codes behind.
"""

import os
import sys
from datetime import datetime

RESET = "\033[0m"
STYLES = {
    "dim": "\033[90m",
    "bold": "\033[1m",
    "accent": "\033[36m",
    "good": "\033[32m",
    "warn": "\033[33m",
    "bad": "\033[31m",
    "value": "\033[97m",
}

BLOCKS = "░▒▓█"


def enable_ansi(stream):
    """Turn on virtual-terminal processing so Windows consoles render escape codes."""
    if os.name != "nt":
        return True
    try:
        import ctypes

        handle = ctypes.windll.kernel32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        if not ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(ctypes.windll.kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except Exception:  # noqa: BLE001 - colour is cosmetic; never fail a run over it
        return False


class Log:
    """A console log with sections, tables and meters."""

    def __init__(self, service="", stream=None, colour=None, width=96):
        self.service = service
        self.stream = stream or sys.stdout
        self.width = width
        if colour is None:
            colour = bool(getattr(self.stream, "isatty", lambda: False)()) and enable_ansi(self.stream)
        self.colour = colour

    def paint(self, text, style=None):
        if not self.colour or not style:
            return str(text)
        return f"{STYLES.get(style, '')}{text}{RESET}"

    def write(self, text=""):
        print(text, file=self.stream, flush=True)

    def stamp(self):
        return self.paint(f"{datetime.now():%H:%M:%S}", "dim")

    def line(self, message, style=None, indent=2):
        self.write(f"{self.stamp()} {' ' * indent}{self.paint(message, style)}")

    def __call__(self, message):
        """So anything expecting a ``progress(str)`` callback can take a Log."""
        self.line(message)

    def rule(self, title="", style="accent"):
        """A section separator, so stages stay visually distinct in a long run."""
        if not title:
            self.write(self.paint("─" * self.width, "dim"))
            return
        label = f" {title} "
        dashes = max(4, self.width - len(label) - 12)
        self.write(f"\n{self.stamp()} {self.paint('──' + label + '─' * dashes, style)}")

    def banner(self, title, subtitle=None):
        self.write("")
        self.write(self.paint("═" * self.width, "accent"))
        self.write(self.paint(f"  {title}", "bold"))
        if subtitle:
            self.write(self.paint(f"  {subtitle}", "dim"))
        self.write(self.paint("═" * self.width, "accent"))

    def field(self, label, value, style="value", width=16):
        self.write(f"{self.stamp()}   {self.paint(str(label).ljust(width), 'dim')} {self.paint(value, style)}")

    def fields(self, mapping, style="value"):
        width = max((len(key) for key in mapping), default=8) + 1
        for key, value in mapping.items():
            self.field(key, value, style=style, width=width)

    def good(self, message):
        self.line(f"[ok] {message}", "good")

    def warn(self, message):
        self.line(f"[!]  {message}", "warn")

    def bad(self, message):
        self.line(f"[x]  {message}", "bad")

    def meter(self, value, maximum=1.0, width=10):
        """A coarse bar, so a column of numbers can be scanned as a shape."""
        if maximum <= 0 or value is None:
            return " " * width
        filled = max(0.0, min(1.0, value / maximum)) * width
        whole = int(filled)
        bar = BLOCKS[-1] * whole
        remainder = filled - whole
        if whole < width and remainder > 0.25:
            bar += BLOCKS[min(len(BLOCKS) - 1, int(remainder * len(BLOCKS)))]
        return bar.ljust(width, "·")

    def table(self, columns):
        return Table(self, columns)

    def bullets(self, items, style=None, limit=None, indent=4):
        shown = items if limit is None else items[:limit]
        for position, item in enumerate(shown, 1):
            self.write(
                f"{self.stamp()}{' ' * indent}{self.paint(f'{position:>3}.', 'dim')} {self.paint(item, style)}"
            )
        if limit is not None and len(items) > limit:
            self.line(f"... and {len(items) - limit} more", "dim", indent=indent + 4)


class Table:
    """Fixed-width columns, so rows emitted minutes apart still line up."""

    def __init__(self, log, columns):
        # columns: sequence of (header, width, align) with align in "<^>"
        self.log = log
        self.columns = [(header, width, align) for header, width, align in columns]
        self.started = False

    def _format(self, values):
        cells = []
        for (_, width, align), value in zip(self.columns, values):
            text = "" if value is None else str(value)
            cells.append(f"{text:{align}{width}}"[:width] if width else text)
        return "  ".join(cells)

    def header(self):
        titles = self._format([header for header, _, _ in self.columns])
        self.log.write(f"{self.log.stamp()}   {self.log.paint(titles, 'dim')}")
        self.log.write(
            f"{self.log.stamp()}   " + self.log.paint("  ".join("-" * width for _, width, _ in self.columns), "dim")
        )
        self.started = True

    def row(self, values, style=None):
        if not self.started:
            self.header()
        self.log.write(f"{self.log.stamp()}   {self.log.paint(self._format(values), style)}")


class NullLog:
    """No-op log, so the engine can be imported and driven without any console."""

    def __call__(self, message):
        pass

    def table(self, columns=None):
        return _NullTable()

    def meter(self, *args, **kwargs):
        return ""

    def paint(self, text, style=None):
        return str(text)

    def __getattr__(self, name):
        def noop(*args, **kwargs):
            return None

        return noop


class _NullTable:
    def header(self):
        pass

    def row(self, values, style=None):
        pass
