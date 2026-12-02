"""Application entry point: start the Tkinter GUI."""

import ctypes
import sys


def _enable_sharp_text() -> None:
    """Ask Windows not to blur the window on high-DPI (scaled) screens."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # system DPI aware
        except (AttributeError, OSError):
            pass  # older Windows: the window is just slightly blurry


def main() -> None:
    """Start the application."""
    _enable_sharp_text()
    import gui  # imported here so the DPI setting applies before Tk starts

    gui.main()


if __name__ == "__main__":
    main()
