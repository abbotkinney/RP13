"""Generate checked-in C and browser atom dictionary assets from atoms.txt."""
from __future__ import annotations
import argparse
from pathlib import Path
from atom_dictionary import AtomDictionary


def render_header(blob: bytes, version: int) -> str:
    rows = []
    for i in range(0, len(blob), 12):
        rows.append("  " + ",".join(f"0x{b:02X}" for b in blob[i:i + 12]) + ",")
    body = "\n".join(rows)
    return (
        "#ifndef RP13_ATOMS_DEFAULT_H\n"
        "#define RP13_ATOMS_DEFAULT_H\n"
        "#include <stdint.h>\n\n"
        "/* Generated from atoms.txt by gen_atoms_header.py.\n"
        " * Replace this generated header when provisioning a different immutable dictionary.\n"
        " */\n"
        "static const uint8_t RP13_ATOMS_DEFAULT_BIN[] = {\n"
        f"{body}\n"
        "};\n"
        f"#define RP13_ATOMS_DEFAULT_VERSION {version}u\n"
        "#define RP13_ATOMS_DEFAULT_SIZE (sizeof(RP13_ATOMS_DEFAULT_BIN))\n"
        "#endif\n"
    )


def render_js(blob: bytes, version: int) -> str:
    rows = []
    for i in range(0, len(blob), 16):
        rows.append("  " + ",".join(f"0x{b:02X}" for b in blob[i:i + 16]) + ",")
    return (
        "// Generated from atoms.txt by gen_atoms_header.py. Do not edit by hand.\n"
        "export const RP13_ATOMS_DEFAULT_BIN = new Uint8Array([\n"
        + "\n".join(rows) + "\n"
        + "]);\n"
        + f"export const RP13_ATOMS_DEFAULT_VERSION = {version};\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", nargs="?", default="atoms.txt")
    parser.add_argument("output", nargs="?", default="src/rp13_atoms_default.h")
    parser.add_argument("--version", type=int, default=1)
    parser.add_argument("--js-output", default="atoms.js")
    args = parser.parse_args()
    phrases = Path(args.source).read_text(encoding="utf-8").splitlines()
    dictionary, blob = AtomDictionary.compile(phrases, version=args.version)
    Path(args.output).write_text(render_header(blob, dictionary.version), encoding="utf-8")
    Path(args.js_output).write_text(render_js(blob, dictionary.version), encoding="utf-8")
    print(f"wrote {args.output} and {args.js_output}: {len(dictionary.atoms)} atoms, {len(blob)} bytes, CRC32={dictionary.crc32:08X}")


if __name__ == "__main__":
    main()
