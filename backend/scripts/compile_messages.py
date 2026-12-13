"""Compile ``locale/*/LC_MESSAGES/django.po`` into ``django.mo``.

Django normally relies on GNU gettext's ``msgfmt`` for this, which is not
installed on every machine that builds or tests the project (it is not on
Windows by default). The format is small, so this does the same job with no
dependency. Run it after editing a ``.po`` file::

    python scripts/compile_messages.py

A test (``tests/test_locale.py``) fails when a ``.mo`` is older than its
``.po``, so a stale catalogue cannot ship.
"""

from __future__ import annotations

import ast
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "locale"


def parse_po(text: str) -> dict[str, str]:
    """Read a .po file into ``{msgid: msgstr}``; plurals are NUL-joined."""
    entries: dict[str, str] = {}
    msgid = msgid_plural = None
    msgstrs: dict[int, str] = {}
    field: tuple[str, int] | None = None
    fuzzy = False

    def flush() -> None:
        nonlocal msgid, msgid_plural, msgstrs, field, fuzzy
        if msgid is not None and not fuzzy:
            if msgid_plural is not None:
                forms = [msgstrs[i] for i in sorted(msgstrs)]
                if any(forms):
                    entries[msgid + "\0" + msgid_plural] = "\0".join(forms)
            elif msgstrs.get(0) or msgid == "":
                entries[msgid] = msgstrs.get(0, "")
        msgid = msgid_plural = None
        msgstrs = {}
        field = None
        fuzzy = False

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        if line.startswith("#"):
            if line.startswith("#,") and "fuzzy" in line:
                fuzzy = True
            continue
        if line.startswith("msgid_plural "):
            msgid_plural = ast.literal_eval(line[len("msgid_plural ") :])
            field = ("plural", 0)
        elif line.startswith("msgid "):
            if msgid is not None:
                flush()
            msgid = ast.literal_eval(line[len("msgid ") :])
            field = ("id", 0)
        elif line.startswith("msgstr["):
            index = int(line[len("msgstr[") : line.index("]")])
            msgstrs[index] = ast.literal_eval(line[line.index("]") + 1 :].strip())
            field = ("str", index)
        elif line.startswith("msgstr "):
            msgstrs[0] = ast.literal_eval(line[len("msgstr ") :])
            field = ("str", 0)
        elif line.startswith('"') and field:
            piece = ast.literal_eval(line)
            kind, index = field
            if kind == "id":
                msgid = (msgid or "") + piece
            elif kind == "plural":
                msgid_plural = (msgid_plural or "") + piece
            else:
                msgstrs[index] = msgstrs.get(index, "") + piece
    flush()
    return entries


def write_mo(entries: dict[str, str], target: Path) -> None:
    keys = sorted(entries)
    ids = b""
    strs = b""
    offsets = []
    for key in keys:
        k, v = key.encode("utf-8"), entries[key].encode("utf-8")
        offsets.append((len(ids), len(k), len(strs), len(v)))
        ids += k + b"\0"
        strs += v + b"\0"
    count = len(keys)
    keystart = 7 * 4 + 16 * count
    valuestart = keystart + len(ids)
    table = b""
    for ioff, ilen, _soff, _slen in offsets:
        table += struct.pack("II", ilen, keystart + ioff)
    for _ioff, _ilen, soff, slen in offsets:
        table += struct.pack("II", slen, valuestart + soff)
    header = struct.pack("Iiiiiii", 0x950412DE, 0, count, 7 * 4, 7 * 4 + 8 * count, 0, 0)
    target.write_bytes(header + table + ids + strs)


def main() -> int:
    compiled = 0
    for po in sorted(ROOT.glob("*/LC_MESSAGES/django.po")):
        write_mo(parse_po(po.read_text(encoding="utf-8")), po.with_suffix(".mo"))
        compiled += 1
        print(f"compiled {po.relative_to(ROOT.parent)}")
    if not compiled:
        print("no .po files found", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
