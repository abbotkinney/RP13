"""Compile a JSON atom source file into the compact RP13ATOM binary format."""
from __future__ import annotations
import argparse
import json
from atom_dictionary import AtomDictionary

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", help="JSON source with an 'atoms' object")
    parser.add_argument("output", nargs="?", default="atoms.bin")
    args = parser.parse_args()
    source = json.loads(open(args.source, encoding="utf-8").read())
    dictionary = AtomDictionary.from_mapping({int(k): v for k, v in source["atoms"].items()})
    dictionary.write(args.output)
    print(f"wrote {len(dictionary.atoms)} atoms to {args.output}")
    print(f"sha256={dictionary.digest}")

if __name__ == "__main__":
    main()
