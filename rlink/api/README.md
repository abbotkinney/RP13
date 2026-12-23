# R-LINK collector API schema

openapi.yaml describes the collector API contract. The API is retained as a
bounded R-LINK subsystem interface, not as a separate L-Web server.

In the RP13 system, these routes are to be mounted into the existing
lweb_server.py process. Do not start a second collector server or serve a
separate dashboard. The schema remains useful for route-level tests and
cross-client compatibility.
