"""Canonical L-Web server entrypoint.

RPJ/1 is the current authenticated HTTP ingress adapter; the process owns the
unified RP13 engine, resource engine/library, LSI dispatcher and Nozzle v2.
"""
from rp13_rpj_server import main


if __name__ == "__main__":
    main()
