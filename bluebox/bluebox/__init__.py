"""BlueBox: one engine that decides how to say things in RP-13, a headless operator
that maps who is out there, and a browser that shows it.

Built on the canonical RP-13 v1 contract (RFC0001) vendored from abbotkinney/RP13.
Nothing here changes the 13-byte frame or adds opcodes.
"""
import pathlib, sys

_VENDOR = pathlib.Path(__file__).resolve().parent.parent / "vendor"
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

__version__ = "0.1.0"
