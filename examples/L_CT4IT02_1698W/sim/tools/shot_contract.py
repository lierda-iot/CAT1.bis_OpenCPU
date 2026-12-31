#!/usr/bin/env python3
"""Check that the device's SHOT encoder and the host's decoder still agree.

ui_scrshot.c writes a frame as text; shot.py reads it back. Nothing between them is
checked by a compiler: the two sides are a C printf and a Python regex, in two
languages, in two directories. A change to either - a field, a hex width, the
checksum's mask - breaks the capture at the point where the only feedback is a real
board, which is the most expensive place to discover it.

So this compares the wire contract statically, key by key:

    C side (ui_scrshot.c)                  host side (shot.py)
    "SHOT v1 %d %d %d"          <->     HEADER_RE = SHOT v1 (\\d+) (\\d+) (\\d+)
    "SHOT %d %u %04x "          <->     ROW_RE = SHOT (\\d+) (\\d+) ([0-9a-fA-F]{4}) ...
    6 hex digits per run        <->     range(0, runs * 6, 6)
    put_hex(.., 2) / (.., 4)    <->     chunk[0:2] / chunk[2:6]
    sum of (run & 0xFFFF)       <->     total & 0xFFFF

A key that cannot be read from a side is a failure, not a pass: "the contract could not
be verified" and "the contract holds" are different claims.

    python tools/shot_contract.py            # table of both sides
    python tools/shot_contract.py --check    # exit 1 on any disagreement
    python tools/shot_contract.py --selftest

Exit codes: 0 the two sides agree, 1 a disagreement or an unreadable key, 2 argument
problem.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
PROJECT = SIM_DIR.parent
ROOT = PROJECT.parent.parent
ENCODER = PROJECT / "ui" / "ui_scrshot.c"
DECODER = ROOT / "tools" / "flashtools" / "flash_cli" / "shot.py"

KEY_ORDER = [
    "header_literal", "header_fields",
    "row_literal", "row_fields", "crc_digits",
    "trailer_literal", "trailer_fields",
    "stride", "prefix_digits", "color_digits",
    "checksum_mask",
]

FIELD_LABELS = {k: k.replace("_", " ") for k in KEY_ORDER}


def _mask(value: str) -> int:
    return int(value, 16)


def _emit_body(source: str) -> str:
    """The body of the function that writes the header - where the format lives."""
    hit = re.search(r"ui_scrshot_emit\s*\([^)]*\)\s*\{", source)
    if not hit:
        return ""
    start = hit.end()
    depth, index = 1, start
    while index < len(source) and depth:
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
        index += 1
    return source[start:index]


def _c_literal(body: str, prefix: str) -> str | None:
    hit = re.search(r'"(' + re.escape(prefix) + r'[^"]*)"', body)
    return hit.group(1) if hit else None


def _c_fields(literal: str | None) -> int | None:
    if literal is None:
        return None
    return len(re.findall(r"%[-0-9]*[duxXcs]", literal))


def _c_literal_end(literal: str | None) -> str | None:
    """The text before the first conversion: "SHOT %d ..." -> "SHOT"."""
    if literal is None:
        return None
    head = re.split(r"%[-0-9]*[duxXcs]", literal, maxsplit=1)[0]
    return head.rstrip()


def _c_crc_digits(literal: str | None) -> int | None:
    """Width of the checksum field; negative means padded with spaces, not zeros.

    "%04x" writes exactly four hex digits; "%4x" pads with spaces, so a checksum
    below 0x1000 would arrive with spaces where shot.py expects digits. The sign
    keeps the two distinguishable instead of both reading as "4".
    """
    if literal is None:
        return None
    hit = re.search(r"%0(\d+)[xX]", literal)
    if hit:
        return int(hit.group(1))
    hit = re.search(r"%(\d+)[xX]", literal)
    if hit:
        return -int(hit.group(1))
    return -1 if re.search(r"%[xX]", literal) else None


def encoder_contract(source: str) -> dict:
    body = _emit_body(source)
    header = _c_literal(body, "SHOT v1")
    row = _c_literal(body, "SHOT %")
    trailer = _c_literal(body, "SHOT END")
    contract: dict = {
        "header_literal": re.sub(r"%[-0-9]*[duxXcs]", "", header).strip() if header else None,
        "header_fields": _c_fields(header),
        "row_literal": _c_literal_end(row),
        # The payload is not a conversion: put_hex appends it to the same line, so
        # the wire has one more field than the format string states.
        "row_fields": (_c_fields(row) + 1) if _c_fields(row) else None,
        "crc_digits": _c_crc_digits(row),
        "trailer_literal": re.sub(r"%[-0-9]*[duxXcs]", "", trailer).strip() if trailer else None,
        "trailer_fields": _c_fields(trailer),
    }
    stride = re.search(r"\*\s*(\d+)u ?\)", body) or re.search(r"\*\s*(\d+)u", body)
    contract["stride"] = int(stride.group(1)) if stride else None
    calls = re.findall(
        r"ui_scrshot_put_hex\s*\(\s*out\s*(?:\+\s*(\d+))?\s*,[^,]+,\s*(\d+)\s*\)", body)
    if len(calls) >= 2:
        # Each run is written as put_hex(out, high, 2) then put_hex(out + 2, low, 4):
        # the offset names the digit position, so 2 + 4 digits make one 6-digit run.
        contract["prefix_digits"] = next(
            (int(width) for offset, width in calls if offset == ""), None)
        contract["color_digits"] = next(
            (int(width) for offset, width in calls if offset != ""), None)
    else:
        contract["prefix_digits"] = contract["color_digits"] = None
    mask = re.search(r"sum\s*=\s*\(uint16_t\)\s*\(sum\s*\+\s*\(uint16_t\)\s*\([^;]*&\s*(0[xX][0-9a-fA-F]+)u?\s*\)", body)
    contract["checksum_mask"] = _mask(mask.group(1)) if mask else None
    return contract


def _regex_contract(pattern: str) -> tuple[str, int, int | None]:
    """(literal prefix, field count, crc width) for one of shot.py's regexes."""
    literal = ""
    fields = 0
    crc = None
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "(":
            depth, end = 1, index + 1
            while end < len(pattern) and depth:
                if pattern[end] == "(":
                    depth += 1
                elif pattern[end] == ")":
                    depth -= 1
                end += 1
            body = pattern[index + 1:end - 1]
            fields += 1
            width = re.fullmatch(r"\[0-9a-fA-F\]\{(\d+)\}", body)
            if width and fields == 3:
                crc = int(width.group(1))
            index = end
            continue
        if char == "\\":
            index += 2
            continue
        if not fields:
            literal += char
        index += 1
    return literal.strip(), fields, crc


def _find_regexes(tree: ast.Module) -> dict[str, str]:
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name):
            continue
        value = node.value
        if (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
                and value.func.attr == "compile" and value.args
                and isinstance(value.args[0], ast.Constant)
                and isinstance(value.args[0].value, str)):
            found[target.id] = value.args[0].value
    return found


def decoder_contract(source: str) -> dict:
    tree = ast.parse(source)
    regexes = _find_regexes(tree)
    contract: dict = {}
    for key, name in (("header", "HEADER_RE"), ("row", "ROW_RE"), ("trailer", "TRAILER_RE")):
        pattern = regexes.get(name)
        if pattern is None:
            for suffix in ("header_literal", "header_fields", "row_literal", "row_fields",
                           "crc_digits", "trailer_literal", "trailer_fields"):
                contract.setdefault(suffix, None)
            continue
        literal, fields, crc = _regex_contract(pattern)
        if key == "header":
            contract["header_literal"] = literal
            contract["header_fields"] = fields
        elif key == "row":
            contract["row_literal"] = literal
            contract["row_fields"] = fields
            contract["crc_digits"] = crc
        else:
            contract["trailer_literal"] = literal
            contract["trailer_fields"] = fields

    stride = None
    slices = set()
    mask = None
    for node in ast.walk(tree):
        if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult)
                and isinstance(node.left, ast.Name) and node.left.id == "runs"
                and isinstance(node.right, ast.Constant) and isinstance(node.right.value, int)):
            stride = node.right.value
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
            low = node.slice.lower
            high = node.slice.upper
            if (isinstance(low, ast.Constant) and isinstance(high, ast.Constant)
                    and isinstance(low.value, int) and isinstance(high.value, int)):
                slices.add((low.value, high.value))
        if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitAnd)
                and isinstance(node.right, ast.Constant) and isinstance(node.right.value, int)
                and isinstance(node.left, ast.Name) and node.left.id == "total"):
            mask = node.right.value
    contract["stride"] = stride
    widths = sorted(high - low for low, high in slices if high - low > 0)
    contract["prefix_digits"] = 2 if widths and widths[0] == 2 else None
    contract["color_digits"] = 4 if 4 in widths else None
    contract["checksum_mask"] = mask
    return contract


def compare(encoder: dict, decoder: dict) -> list[str]:
    problems = []
    for key in KEY_ORDER:
        left, right = encoder.get(key), decoder.get(key)
        if left is None:
            problems.append(f"{FIELD_LABELS[key]}: ui_scrshot.c does not state it")
        elif right is None:
            problems.append(f"{FIELD_LABELS[key]}: shot.py does not state it")
        elif left != right:
            problems.append(f"{FIELD_LABELS[key]}: ui_scrshot.c says {left!r}, shot.py says {right!r}")
    return problems


def table(lines: list[tuple[str, object, object]]) -> str:
    width = max(len(key) for key, _, _ in lines)
    out = [f"{'contract key'.ljust(width)}  {'ui_scrshot.c':<28} shot.py"]
    for key, left, right in lines:
        out.append(f"{key.ljust(width)}  {str(left):<28} {right}")
    return "\n".join(out)


def selftest() -> int:
    encoder = """
static int32_t ui_scrshot_emit(uint32_t scale)
{
    written += snprintf(s_line, s_line_len, "SHOT v1 %d %d %d", scale, (int)rows,
                        (int)cols);
    for (row = 0; row < rows; ++row)
    {
        while (offset < runs)
        {
            sum = (uint16_t)(sum + (uint16_t)(s_runs[offset + i] & 0xFFFFu));
            head = snprintf(s_line, UI_SCRESHOT_PREFIX_MAX, "SHOT %d %u %04x ", (int)row,
                            (unsigned int)chunk, (unsigned int)sum);
                char *out = &s_line[head + (i * 6u)];
                ui_scrshot_put_hex(out, (s_runs[offset + i] >> 16) & 0xFFu, 2);
                ui_scrshot_put_hex(out + 2, s_runs[offset + i] & 0xFFFFu, 4);
        }
    }
    (void)snprintf(s_line, s_line_len, "SHOT END %d", (int)rows);
    return written;
}
"""
    decoder = """
import re
HEADER_RE = re.compile(r"SHOT v1 (\\d+) (\\d+) (\\d+)")
ROW_RE = re.compile(r"SHOT (\\d+) (\\d+) ([0-9a-fA-F]{4}) ([0-9a-fA-F]+)")
TRAILER_RE = re.compile(r"SHOT END (\\d+)")

def parse_block(text):
    for offset in range(0, runs * 6, 6):
        chunk = payload[offset : offset + 6]
        decoded.append((int(chunk[0:2], 16), int(chunk[2:6], 16)))
    total = 0
    if (total & 0xFFFF) != checksum:
        pass
"""
    left = encoder_contract(encoder)
    right = decoder_contract(decoder)
    problems = compare(left, right)
    assert not problems, problems
    assert left["header_literal"] == "SHOT v1", left
    assert left["row_fields"] == 4 and left["crc_digits"] == 4, left
    assert left["stride"] == 6 and left["prefix_digits"] == 2, left
    assert left["color_digits"] == 4 and left["checksum_mask"] == 0xFFFF, left

    # A one-character change on either side has to show up as a finding.
    broken = decoder.replace(r"(\d+) (\d+) (\d+)", r"(\d+) (\d+)")
    problems = compare(left, decoder_contract(broken))
    assert any("header fields" in p for p in problems), problems

    broken = encoder.replace("%04x", "%4x")
    problems = compare(encoder_contract(broken), right)
    assert any("crc digits" in p for p in problems), problems

    # An encoder that no longer states the stride is a failure, not a pass.
    problems = compare(encoder_contract(encoder.replace("i * 6u", "i * step")), right)
    assert any("stride" in p for p in problems), problems

    print("[shot-contract] selftest ok")
    return 0


def contract_key_count() -> int:
    """How many keys the wire contract has, counted from the table itself.

    The plan states this number ("11 个契约键"); a count that lives in two places has two
    answers, so it is counted here and read from here.
    """
    return len(encoder_contract(ENCODER.read_text(encoding="utf-8")))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail on disagreement")
    parser.add_argument("--encoder", type=Path, default=ENCODER)
    parser.add_argument("--decoder", type=Path, default=DECODER)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()

    left = encoder_contract(args.encoder.read_text(encoding="utf-8"))
    right = decoder_contract(args.decoder.read_text(encoding="utf-8"))
    print(table([(key, left.get(key), right.get(key)) for key in KEY_ORDER]))
    problems = compare(left, right)
    if problems:
        for problem in problems:
            print(f"  {problem}")
        print(f"[shot-contract] {len(problems)} disagreement(s)", file=sys.stderr)
        if args.check:
            return 1
    else:
        print(f"[shot-contract] {len(KEY_ORDER)} key(s): the encoder and the decoder agree")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
