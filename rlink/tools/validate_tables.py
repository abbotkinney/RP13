#!/usr/bin/env python3
"""Validate R-LINK registry consistency using only the Python standard library."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TABLES = ROOT / "rlink" / "tables"

def load(name):
    return json.loads((TABLES / name).read_text(encoding="utf-8"))

def unique(values, label):
    if len(values) != len(set(values)):
        raise SystemExit(f"duplicate {label}")

def main():
    for table_file in TABLES.glob("*.json"):
        json.loads(table_file.read_text(encoding="utf-8"))

    transports = load("transport_registry.json")["transports"]
    unique([x["id"] for x in transports], "transport ID")
    transport_ids = {x["id"] for x in transports}

    caps = load("adapter_capabilities.json")["adapters"]
    unique([x["transport_id"] for x in caps], "adapter transport ID")
    if not {x["transport_id"] for x in caps} <= transport_ids:
        raise SystemExit("adapter references unknown transport")

    interfaces = load("interface_registry.json")["interfaces"]
    unique([x["interface_id"] for x in interfaces], "interface ID")
    if not {x["transport_id"] for x in interfaces} <= transport_ids:
        raise SystemExit("interface references unknown transport")

    mac = load("mac_ownership.json")
    unique([x["transport_id"] for x in mac["bindings"]], "MAC binding transport ID")
    if not {x["transport_id"] for x in mac["bindings"]} <= transport_ids:
        raise SystemExit("MAC binding references unknown transport")

    routes = load("route_policy.json")
    if sum(routes["weights"].values()) != 1000:
        raise SystemExit("route weights must sum to 1000")

    services = load("gateway_services.json")["services"]
    unique([x["id"] for x in services], "gateway service ID")

    mappings = load("chirp_message_mapping.json")["mappings"]
    unique([x["chirp_kind"] for x in mappings], "Chirp message kind")
    if any(x["gateway_service"] not in {s["name"] for s in services} for x in mappings):
        raise SystemExit("Chirp mapping references unknown gateway service")

    dictionaries = load("dictionary_registry.json")["dictionaries"]
    unique([x["dictionary_id"] for x in dictionaries], "dictionary ID")

    profiles = load("compression_profiles.json")["profiles"]
    unique([x["id"] for x in profiles], "compression profile ID")
    if load("spectrum_policy.json")["default_state"] != "receive_only_until_authorized":
        raise SystemExit("spectrum default must fail closed")

    print(
        "R-LINK tables OK:",
        len(transports), "transports,",
        len(services), "services,",
        len(mappings), "Chirp mappings,",
        len(profiles), "compression profiles",
    )

if __name__ == "__main__":
    main()
