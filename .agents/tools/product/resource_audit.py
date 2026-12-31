#!/usr/bin/env python3
"""Read-only preflight using the existing asset registry and font tools.

API: audit(request, root) -> dict. No commands from documents/manifests,
installers, builds or hardware are executed. Imports use the trusted tools
beside this module, never Python code from the root being audited.

Input schema: lsdk-resource-request/1; optional manifest/assets/fonts/pages/
layout/memory. File references are {path: normalized root-relative POSIX path,
sha256: 64 lowercase hex digits}. request_sha256 hashes UTF-8 JSON with
sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False.

assets: [{manifest_id, file, inputs?: [file refs], producer?: [tokens],
image?: {format, width, height}}]. This selects the existing lsdk-assets/1
manifest, not a second registry. fonts use the same fields plus id, symbol,
fallbacks?: [{symbol, file}], summary?: <gen_font_subset --report file ref>.
The supported reproducibility adapter calls the existing gen_font_subset
parser/Subset.report/_emit_c in memory for its --font/--chars recipe.
Other producers are recorded but never executed; their freshness is NOT RUN.

pages: [{id, widgets: [{id, font: <font id>, texts?: [strings],
dynamic?: {mode: none|finite|unknown, texts?: [...], codepoints?: ["U+4E00"],
ranges?: [["U+0030", "U+0039"]]}, binding?: {kind: direct|shared|unknown,
widget?: <C identifier>, source?: <file ref>, accessor?: <ui_font.c file ref>},
rect?: {x, y, width, height, dynamic?: bool}}]}]. Only finite dynamic text
accepts a repertoire. Coverage follows actual parsed .fallback pointers.
Direct bindings require literal lv_obj_set_style_text_font(widget, &symbol, 0).
Shared bindings also inspect ui_font_zh()/ui_font_zh_apply() implementations.
Conditional, inherited, theme and variable bindings remain unknown. This is
bounded source inspection, not C evaluation or proof of an effective live style.

layout: {diameter, inset?: 0}. Geometry uses continuous CLOSED rectangle bounds
[x,x+width] x [y,y+height] inside the closed disk centred at (diameter/2,diameter/2),
radius diameter/2-inset. All four corners must fit. Unknown/dynamic positions
remain NOT RUN. Declared geometry does not prove shaping, overflow or pixels.

memory.static: {map?: <file ref>, match?: [object name substrings],
limits?: {flash_bytes, ram_bytes}}. Limits apply ONLY to asset.parse_map object
attribution: padding/headers are excluded; initialized .data counts in both
flash and RAM, using the existing parser's per-object section summary.
This is not a whole-image/whole-RAM limit or a runtime measurement.
memory.runtime: {evidence?: <file ref>, run_id?: <id>, firmware?: <file ref>,
limits?: {font_peak_bytes, decoder_peak_bytes, task_stack_peak_bytes,
heap_peak_bytes, largest_free_block_bytes}}. Largest block is a LOWER bound on
the observed minimum; others are upper bounds. Evidence JSON: schema
lsdk-resource-runtime/1, matching run_id/firmware_sha256, timezone-qualified
measured_at, scenario, source: <device measurement record file ref>, and metrics.
The source JSON record must independently contain run_id, firmware_sha256 and
metrics; each budget value is compared with that hashed record. Unsupported raw
record formats remain NOT RUN. This checks recorded measurement identity and
consistency, not authenticity, instrumentation accuracy or other scenarios.
Missing observations stay null / NOT RUN, never zero.

Output lsdk-resource-audit/1: request_sha256, status, exit_code, counts, checks
[{id, status, message, evidence}]. FAIL takes precedence over NOT RUN over PASS.
Exit codes: 0 PASS, 1 failed assertion, 2 malformed request/CLI input, 3 incomplete
evidence. Only selected categories are audited. A request with pages always has
live rendering NOT RUN; static success cannot claim visibility. A request with
memory always checks runtime independently, even if only a MAP was supplied.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import importlib.util
import json
import math
import ntpath
from pathlib import Path, PurePosixPath
import re
import sys
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[3]
REQUEST_SCHEMA = "lsdk-resource-request/1"
AUDIT_SCHEMA = "lsdk-resource-audit/1"
RUNTIME_SCHEMA = "lsdk-resource-runtime/1"
STATUSES = ("PASS", "FAIL", "NOT RUN")
RUNTIME_METRICS = ("font_peak_bytes", "decoder_peak_bytes",
                   "task_stack_peak_bytes", "heap_peak_bytes",
                   "largest_free_block_bytes")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
ITEM_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}\Z")
CODEPOINT = re.compile(r"U\+([0-9A-F]{4,6})\Z")


class RequestError(ValueError):
    """The caller has not supplied the normalized versioned contract."""


def request_digest(request):
    """Hash the complete request, including unknown fields before validation."""
    json.dumps(request, allow_nan=False)
    return evidence.canonical_digest(request)


def _module(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


evidence = _module("resource_audit_evidence", ".agents/tools/product/evidence.py")
SHA256 = evidence.SHA256


def _object(value, allowed, required=()):
    if (not isinstance(value, dict) or set(value) - set(allowed)
            or set(required) - set(value)):
        raise RequestError("object has missing, unknown or invalid fields")


def _list(value):
    if not isinstance(value, list):
        raise RequestError("expected a JSON array")
    return value


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise RequestError("duplicate JSON object key")
        result[key] = value
    return result


def _json(text):
    def invalid_constant(value):
        raise RequestError("non-finite JSON constant")
    return json.loads(text, object_pairs_hook=_json_object, parse_constant=invalid_constant)


def _string(value, pattern=None):
    if not isinstance(value, str) or not value or (pattern and not pattern.fullmatch(value)):
        raise RequestError("invalid string or identifier")


def _number(value, positive=False):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or (positive and value <= 0)):
        raise RequestError("expected a finite number with the declared bounds")


def _bytes(value):
    if type(value) is not int or value < 0:
        raise RequestError("byte limits must be nonnegative integers")


def _ref(value):
    _object(value, ("path", "sha256"), ("path", "sha256"))
    _string(value["path"])
    _string(value["sha256"], SHA256)


def _cp(value):
    _string(value, CODEPOINT)
    point = int(value[2:], 16)
    if point > 0x10FFFF or 0xD800 <= point <= 0xDFFF:
        raise RequestError("codepoint must be a Unicode scalar value")
    return point


def _text_set(value):
    points = set()
    for text in _list(value.get("texts", [])):
        if not isinstance(text, str):
            raise RequestError("texts must contain strings")
        points.update(ord(character) for character in text)
    points.update(_cp(point) for point in _list(value.get("codepoints", [])))
    for span in _list(value.get("ranges", [])):
        if not isinstance(span, list) or len(span) != 2:
            raise RequestError("ranges must contain inclusive endpoint pairs")
        first, last = map(_cp, span)
        if first > last or first <= 0xDFFF and last >= 0xD800:
            raise RequestError("invalid Unicode scalar range")
        if last - first > 65535:
            raise RequestError("explicit repertoire exceeds 65536 codepoints")
        points.update(range(first, last + 1))
    if len(points) > 65536 or 0 in points or any(0xD800 <= point <= 0xDFFF for point in points):
        raise RequestError("invalid or excessively large text repertoire")
    return points - {10, 13}


def _validate(request):
    _object(request, ("schema", "manifest", "assets", "fonts", "pages", "layout", "memory"),
            ("schema",))
    if request["schema"] != REQUEST_SCHEMA:
        raise RequestError("unsupported request schema")
    if "manifest" in request:
        _ref(request["manifest"])
    for category in ("assets", "fonts"):
        seen = set()
        for entry in _list(request.get(category, [])):
            fields = ("manifest_id", "file", "inputs", "producer", "image")
            required = ("manifest_id", "file")
            if category == "fonts":
                fields += ("id", "symbol", "fallbacks", "summary")
                required += ("id", "symbol")
            _object(entry, fields, required)
            _string(entry["manifest_id"], ITEM_ID)
            key = entry.get("id", entry["manifest_id"])
            _string(key, ITEM_ID)
            if key in seen:
                raise RequestError("duplicate resource id")
            seen.add(key)
            _ref(entry["file"])
            paths = set()
            for reference in _list(entry.get("inputs", [])):
                _ref(reference)
                if reference["path"] in paths:
                    raise RequestError("duplicate input path")
                paths.add(reference["path"])
            if "producer" in entry:
                for token in _list(entry["producer"]):
                    _string(token)
            if "image" in entry:
                image = entry["image"]
                _object(image, ("format", "width", "height"), ("format", "width", "height"))
                _string(image["format"])
                for dimension in ("width", "height"):
                    if type(image[dimension]) is not int or image[dimension] <= 0:
                        raise RequestError("image dimensions must be positive integers")
            if category == "fonts":
                _string(entry["symbol"], IDENTIFIER)
                for fallback in _list(entry.get("fallbacks", [])):
                    _object(fallback, ("file", "symbol"), ("file", "symbol"))
                    _ref(fallback["file"])
                    _string(fallback["symbol"], IDENTIFIER)
                if "summary" in entry:
                    _ref(entry["summary"])
    page_ids = set()
    for page in _list(request.get("pages", [])):
        _object(page, ("id", "widgets"), ("id", "widgets"))
        _string(page["id"], ITEM_ID)
        if page["id"] in page_ids:
            raise RequestError("duplicate page id")
        page_ids.add(page["id"])
        widget_ids = set()
        for widget in _list(page["widgets"]):
            _object(widget, ("id", "font", "texts", "dynamic", "binding", "rect"), ("id", "font"))
            _string(widget["id"], ITEM_ID)
            _string(widget["font"], ITEM_ID)
            if widget["id"] in widget_ids:
                raise RequestError("duplicate widget id")
            widget_ids.add(widget["id"])
            _text_set({"texts": widget.get("texts", [])})
            dynamic = widget.get("dynamic")
            if dynamic is not None:
                _object(dynamic, ("mode", "texts", "codepoints", "ranges"), ("mode",))
                if dynamic["mode"] not in ("none", "finite", "unknown"):
                    raise RequestError("unsupported dynamic text mode")
                points = _text_set(dynamic)
                if dynamic["mode"] == "finite" and not points:
                    raise RequestError("finite text needs an explicit repertoire")
                if dynamic["mode"] != "finite" and len(dynamic) != 1:
                    raise RequestError("only finite text accepts a repertoire")
            binding = widget.get("binding")
            if binding is not None:
                _object(binding, ("kind", "widget", "source", "accessor"), ("kind",))
                if binding["kind"] not in ("direct", "shared", "unknown"):
                    raise RequestError("unsupported binding kind")
                for field in ("source", "accessor"):
                    if field in binding:
                        _ref(binding[field])
                if binding["kind"] != "unknown":
                    _string(binding.get("widget"), IDENTIFIER)
                    if "source" not in binding:
                        raise RequestError("a static binding needs its source")
                if binding["kind"] == "shared" and "accessor" not in binding:
                    raise RequestError("a shared binding needs accessor evidence")
            rect = widget.get("rect")
            if rect is not None:
                _object(rect, ("x", "y", "width", "height", "dynamic"))
                if "dynamic" in rect and type(rect["dynamic"]) is not bool:
                    raise RequestError("rect.dynamic must be boolean")
                for field in ("x", "y", "width", "height"):
                    if field in rect:
                        _number(rect[field], positive=field in ("width", "height"))
    if "layout" in request:
        layout = request["layout"]
        _object(layout, ("diameter", "inset"), ("diameter",))
        _number(layout["diameter"], positive=True)
        _number(layout.get("inset", 0))
        if not 0 <= layout.get("inset", 0) < layout["diameter"] / 2:
            raise RequestError("circle inset must leave a positive radius")
    if "memory" in request:
        _object(request["memory"], ("static", "runtime"))
        for kind, memory in request["memory"].items():
            fields = ("map", "match", "limits") if kind == "static" else (
                "evidence", "firmware", "run_id", "limits")
            _object(memory, fields)
            for field in ("map", "evidence", "firmware"):
                if field in memory:
                    _ref(memory[field])
            limits = memory.get("limits", {})
            _object(limits, ("flash_bytes", "ram_bytes") if kind == "static" else RUNTIME_METRICS)
            for limit in limits.values():
                _bytes(limit)
            if "match" in memory:
                for pattern in _list(memory["match"]):
                    _string(pattern)
            if "run_id" in memory:
                _string(memory["run_id"], ITEM_ID)


def _safe_path(root, value):
    path = PurePosixPath(value)
    if ("\\" in value or ":" in value or "\x00" in value or path.is_absolute()
            or ntpath.splitdrive(value)[0] or path.as_posix() != value
            or any(part in (".", "..") for part in value.split("/"))):
        raise ValueError("path must be normalized and root-relative")
    return evidence.inside(value, root, must_exist=False)


def _c_code(text):
    tokens = r'/\*.*?\*/|//[^\n]*|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\''
    return re.sub(tokens, lambda match: "\n" * match[0].count("\n") or " ", text, flags=re.S)


def _function_body(code, signature):
    match = re.search(signature + r"\s*\{", code)
    if match is None:
        return None
    depth = 1
    for offset in range(match.end(), len(code)):
        if code[offset] == "{":
            depth += 1
        elif code[offset] == "}":
            depth -= 1
            if depth == 0:
                return code[match.end():offset]
    return None


def _glyph(font, point):
    """Apply vendored lv_font_fmt_txt.c lookup rules to the existing parser."""
    for cmap in font.cmaps:
        offset = point - cmap["range_start"]
        if not 0 <= offset <= cmap["range_length"]:
            continue
        kind = cmap["type"]
        if kind == "FORMAT0_TINY":
            extra = offset
        elif kind == "FORMAT0_FULL":
            extra = (cmap["glyph_id_ofs_list"] or [])[offset]
        else:
            table = (cmap["unicode_list"] or [])[:cmap["list_length"]]
            if offset not in table:
                return False
            slot = table.index(offset)
            extra = slot if kind == "SPARSE_TINY" else (cmap["glyph_id_ofs_list"] or [])[slot]
        glyph_id = cmap["glyph_id_start"] + extra
        if not 0 < glyph_id < len(font.glyph_dsc):
            return False
        glyph = font.glyph_dsc[glyph_id]
        start = glyph["bitmap_index"]
        end = (font.glyph_dsc[glyph_id + 1]["bitmap_index"]
               if glyph_id + 1 < len(font.glyph_dsc) else len(font.bitmap))
        if chr(point).isspace() and glyph["adv_w"] > 0:
            return True
        return (glyph["box_w"] > 0 and glyph["box_h"] > 0
                and 0 <= start < end <= len(font.bitmap))
    return False


class _Audit:
    def __init__(self, request, root):
        self.request = request
        self.root = Path(root).resolve()
        self.checks = []
        self.manifest = {}
        self.manifest_verified = False
        self.fonts = {}
        self.gfs = None
        self.asset_tool = None

    def check(self, key, status, message, **evidence):
        self.checks.append({"id": key, "status": status, "message": message,
                            "evidence": evidence})

    def file(self, reference, key):
        try:
            path = _safe_path(self.root, reference["path"])
        except (ValueError, OSError, RuntimeError):
            self.check(key, "FAIL", "path is unsafe, non-normalized or outside root")
            return None
        try:
            data = path.read_bytes()
        except OSError:
            self.check(key, "FAIL", "required file is missing or unreadable", path=reference["path"])
            return None
        actual = hashlib.sha256(data).hexdigest()
        matched = actual == reference["sha256"]
        self.check(key, "PASS" if matched else "FAIL", "file digest verified" if matched
                   else "file digest drift", path=reference["path"], sha256=actual,
                   expected_sha256=reference["sha256"], bytes=len(data))
        return (path, data) if matched else None

    def json_file(self, reference, key):
        loaded = self.file(reference, key + ".file")
        if loaded is None:
            return None
        try:
            value = _json(loaded[1].decode("utf-8-sig"))
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (UnicodeError, ValueError):
            self.check(key, "FAIL", "evidence must be a UTF-8 JSON object")
            return None

    def load_manifest(self):
        reference = self.request.get("manifest")
        if reference is None:
            self.check("manifest", "NOT RUN", "no existing manifest snapshot supplied")
            return
        manifest = self.json_file(reference, "manifest")
        if manifest is None:
            return
        entries = manifest.get("assets")
        if manifest.get("schema") != "lsdk-assets/1" or not isinstance(entries, list):
            self.check("manifest", "FAIL", "unsupported existing asset manifest schema")
            return
        paths = set()
        for entry in entries:
            if (not isinstance(entry, dict) or not isinstance(entry.get("id"), str)
                    or not isinstance(entry.get("path"), str)
                    or entry["id"] in self.manifest or entry["path"] in paths):
                self.manifest = {}
                self.check("manifest", "FAIL", "malformed or duplicate manifest entry")
                return
            paths.add(entry["path"])
            self.manifest[entry["id"]] = entry
        self.manifest_verified = True
        self.check("manifest", "PASS", "existing asset manifest snapshot verified",
                   path=reference["path"], sha256=reference["sha256"])

    def resource(self, resource, key):
        loaded = self.file(resource["file"], key + ".file")
        inputs = {}
        for slot, reference in enumerate(resource.get("inputs", [])):
            item = self.file(reference, key + ".input.%d" % slot)
            if item is not None:
                inputs[reference["path"]] = item
        entry = self.manifest.get(resource["manifest_id"])
        summary = None
        if entry is None:
            status = "FAIL" if self.manifest_verified else "NOT RUN"
            self.check(key + ".manifest", status, "resource is not in a verified manifest")
        elif loaded is not None:
            valid = (entry["path"] == resource["file"]["path"]
                     and entry.get("sha256") == resource["file"]["sha256"]
                     and type(entry.get("bytes")) is int and entry["bytes"] == len(loaded[1])
                     and entry.get("kind") in ("source", "payload", "pinned", "generated"))
            self.check(key + ".manifest", "PASS" if valid else "FAIL",
                       "resource matches registry entry" if valid else "registry output drift",
                       manifest_id=resource["manifest_id"])
            if valid:
                summary = self.freshness(resource, entry, inputs, loaded[1], key)
        if "image" in resource and loaded is not None:
            self.image(resource["image"], loaded[1], key + ".image")
        return loaded, summary

    def freshness(self, resource, entry, inputs, output, key):
        if "source" in entry and not isinstance(entry["source"], str):
            self.check(key + ".freshness", "FAIL", "manifest source must be a relative path")
            return None
        if entry.get("source") and entry["source"] not in inputs:
            self.check(key + ".freshness", "NOT RUN", "source digest is not pinned and verified")
            return None
        if entry["kind"] in ("source", "payload"):
            self.check(key + ".freshness", "PASS", "shipped bytes match the selected registry snapshot")
            return None
        if entry["kind"] == "pinned":
            self.check(key + ".freshness", "NOT RUN", "pinned asset has no reproducible local producer")
            return None
        producer = entry.get("producer")
        if not isinstance(producer, list) or not producer or not all(isinstance(token, str) for token in producer):
            self.check(key + ".freshness", "FAIL", "generated asset has no valid producer")
            return None
        if resource.get("producer") != producer:
            self.check(key + ".freshness", "FAIL" if "producer" in resource else "NOT RUN",
                       "conversion parameters differ or were not pinned")
            return None
        if producer[0] != ".agents/tools/fonts/gen_font_subset.py":
            self.check(key + ".freshness", "NOT RUN", "producer is recorded; no arbitrary commands are executed",
                       producer_sha256=request_digest(producer))
            return None
        options = {}
        for offset in range(1, len(producer), 2):
            flag = producer[offset]
            if (offset + 1 >= len(producer) or flag in options or flag not in
                    ("--font", "--chars", "--name", "--fallback", "--out")):
                self.check(key + ".freshness", "NOT RUN", "font recipe is outside the supported in-memory adapter")
                return None
            options[flag] = producer[offset + 1]
        if set(options) != {"--font", "--chars", "--name", "--fallback", "--out"} or options["--out"] != "{tmp}":
            self.check(key + ".freshness", "NOT RUN", "font recipe is not the pinned subset recipe")
            return None
        if options["--font"] not in inputs or options["--chars"] not in inputs:
            self.check(key + ".freshness", "NOT RUN", "font source and character-list digests are required")
            return None
        try:
            source = self.gfs.Font(str(inputs[options["--font"]][0]))
            points = [ord(character) for character in self.gfs.read_chars(str(inputs[options["--chars"]][0]))]
            subset = self.gfs.Subset(source, points)
            args = SimpleNamespace(name=options["--name"], fallback=options["--fallback"],
                                   guard=re.sub(r"\W", "_", options["--name"]).upper())
            fresh = self.gfs._emit_c(subset, args).encode("utf-8")
            summary = subset.report()
            summary["codepoints"] = ["U+%04X" % point for point in subset.codepoints]
            self.check(key + ".freshness", "PASS" if fresh == output else "FAIL",
                       "existing generator reproduced bytes in memory" if fresh == output
                       else "generated font is stale against its current inputs",
                       summary=summary, regenerated_sha256=hashlib.sha256(fresh).hexdigest())
            return summary
        except (SystemExit, ValueError, OSError, IndexError, KeyError):
            self.check(key + ".freshness", "FAIL", "existing subset generator rejected the pinned inputs")
            return None

    def image(self, expected, data, key):
        actual = None
        if len(data) >= 24 and data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
            actual = {"format": "PNG", "width": int.from_bytes(data[16:20], "big"),
                      "height": int.from_bytes(data[20:24], "big")}
        elif len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
            actual = {"format": "GIF", "width": int.from_bytes(data[6:8], "little"),
                      "height": int.from_bytes(data[8:10], "little")}
        elif len(data) >= 26 and data[:2] == b"BM" and int.from_bytes(data[14:18], "little") >= 40:
            actual = {"format": "BMP", "width": int.from_bytes(data[18:22], "little", signed=True),
                      "height": abs(int.from_bytes(data[22:26], "little", signed=True))}
        else:
            text = data.decode("utf-8", errors="replace")
            fields = [re.findall(pattern, _c_code(text)) for pattern in
                      (r"\.cf\s*=\s*(LV_IMG_CF_\w+)", r"\.w\s*=\s*(\d+)", r"\.h\s*=\s*(\d+)")]
            if all(len(field) == 1 for field in fields):
                actual = {"format": fields[0][0], "width": int(fields[1][0]), "height": int(fields[2][0])}
        if actual is None:
            self.check(key, "NOT RUN", "unsupported metadata; payload existence does not prove image dimensions",
                       expected=expected, observed=None)
        else:
            self.check(key, "PASS" if actual == expected else "FAIL",
                       "encoded image header compared; decoding and rendering remain unproved",
                       expected=expected, observed=actual)

    def parse_font(self, loaded, symbol, key):
        if loaded is None:
            return None
        try:
            text = _c_code(loaded[1].decode("utf-8"))
            if not re.search(r"\blv_font_t\s+" + re.escape(symbol) + r"\s*=\s*\{", text):
                self.check(key, "FAIL", "declared font symbol is absent from the actual font")
                return None
            parsed = self.gfs.Font(str(loaded[0]))
            self.check(key, "PASS", "actual LVGL font parsed with existing font tool",
                       symbol=symbol, bitmap_bytes=len(parsed.bitmap), descriptors=len(parsed.glyph_dsc))
            return parsed
        except (SystemExit, UnicodeError, ValueError, OSError, IndexError, KeyError):
            self.check(key, "FAIL", "actual font is malformed or unsupported by the existing parser")
            return None

    def font(self, resource):
        key = "fonts." + resource["id"]
        loaded, summary = self.resource(resource, key)
        parsed = self.parse_font(loaded, resource["symbol"], key + ".parsed")
        chain = [] if parsed is None else [parsed]
        previous = parsed
        for slot, fallback in enumerate(resource.get("fallbacks", [])):
            fallback_key = key + ".fallback.%d" % slot
            item = self.file(fallback["file"], fallback_key + ".file")
            font = self.parse_font(item, fallback["symbol"], fallback_key + ".parsed")
            linked = previous is not None and previous.fallback == fallback["symbol"]
            self.check(fallback_key + ".link", "PASS" if linked else "FAIL",
                       "actual fallback pointer compared with declared chain")
            if linked and font is not None and previous in chain:
                chain.append(font)
            previous = font
        if "summary" in resource:
            report = self.json_file(resource["summary"], key + ".summary")
            if report is not None:
                if summary is None:
                    self.check(key + ".summary", "NOT RUN", "no independently reproduced generator summary")
                else:
                    valid = all(report.get(field) == value for field, value in summary.items())
                    self.check(key + ".summary", "PASS" if valid else "FAIL",
                               "existing generator report compared with reproduced summary")
        self.fonts[resource["id"]] = (resource["symbol"], chain)

    def coverage(self, font_id, points, key):
        record = self.fonts.get(font_id)
        if not points or not record or not record[1]:
            self.check(key, "NOT RUN", "no actual font or renderable repertoire to inspect", missing=None)
            return
        chain = record[1]
        missing, unknown = [], []
        try:
            for point in sorted(points):
                if any(_glyph(font, point) for font in chain):
                    continue
                (unknown if chain[-1].fallback else missing).append("U+%04X" % point)
        except (IndexError, KeyError, ValueError, TypeError):
            self.check(key, "FAIL", "invalid glyph descriptor or cmap data")
            return
        status = "FAIL" if missing else "NOT RUN" if unknown else "PASS"
        self.check(key, status, "actual glyph coverage including verified fallback links",
                   codepoints=len(points), missing=missing, unresolved_fallback=unknown)

    def binding(self, widget, key):
        binding = widget.get("binding")
        record = self.fonts.get(widget["font"])
        if not binding or binding["kind"] == "unknown" or not record or not record[1]:
            self.check(key, "NOT RUN", "effective font binding is unknown")
            return
        loaded = self.file(binding["source"], key + ".source")
        if loaded is None:
            self.check(key, "NOT RUN", "binding source was not verified")
            return
        try:
            code = _c_code(loaded[1].decode("utf-8"))
        except UnicodeError:
            self.check(key, "FAIL", "binding source is not UTF-8")
            return
        target = re.escape(binding["widget"])
        calls = re.findall(r"\blv_obj_set_style_text_font\s*\(\s*" + target
                           + r"\s*,\s*([^,;]+)\s*,\s*([^);]+)\s*\)", code)
        expected = "&" + record[0]
        if binding["kind"] == "shared":
            accessor = self.file(binding["accessor"], key + ".accessor")
            if accessor is None:
                self.check(key, "NOT RUN", "shared accessor implementation was not verified")
                return
            try:
                helper = _c_code(accessor[1].decode("utf-8"))
            except UnicodeError:
                self.check(key, "FAIL", "accessor source is not UTF-8")
                return
            returns = re.findall(r"\bui_font_zh\s*\(\s*void\s*\)\s*\{\s*return\s*&\s*(\w+)\s*;\s*\}", helper)
            if returns and returns != [record[0]]:
                self.check(key, "FAIL", "shared accessor still returns a different font")
                return
            apply_signature = r"\bui_font_zh_apply\s*\(\s*lv_obj_t\s*\*\s*(\w+)\s*\)"
            apply = re.search(apply_signature, helper)
            body = _function_body(helper, apply_signature)
            verified = False
            if apply is not None and body is not None:
                parameter = apply[1]
                setter = "lv_obj_set_style_text_font(%s,ui_font_zh(),0);" % parameter
                compact = re.sub(r"\s+", "", body)
                verified = returns == [record[0]] and compact in (
                    setter, "if(%s!=NULL){%s}" % (parameter, setter))
            applied = re.search(r"\bui_font_zh_apply\s*\(\s*" + target + r"\s*\)", code)
            if not verified or re.search(r"^\s*#\s*(?!include\b)\w+", helper, re.M):
                self.check(key, "NOT RUN", "shared helper cannot be resolved by bounded static inspection")
                return
            expected = "ui_font_zh()"
            if applied:
                calls.append((expected, "0"))
        normalized = [(re.sub(r"\s+", "", font), selector.strip()) for font, selector in calls]
        conditional = re.search(r"^\s*#\s*(?!include\b)\w+|\b(if|switch|for|while)\s*\(", code, re.M)
        styled = re.search(r"\blv_obj_(?:add|remove)_style\s*\(\s*" + target + r"\b", code)
        if not normalized or conditional or styled or any(selector != "0" for _, selector in normalized):
            self.check(key, "NOT RUN", "binding depends on control flow, styles, selectors or unresolved code")
        elif all(font == expected for font, _ in normalized):
            self.check(key, "PASS", "literal default font binding found in pinned source; live style remains unproved",
                       symbol=record[0], widget=binding["widget"])
        elif all(re.fullmatch(r"&[A-Za-z_]\w*|ui_font_zh\(\)", font) for font, _ in normalized):
            self.check(key, "FAIL", "widget references an old or conflicting font", expected_symbol=record[0])
        else:
            self.check(key, "NOT RUN", "font is selected dynamically or through an unresolved expression")

    def geometry(self, rect, key):
        layout = self.request.get("layout")
        if (not layout or not rect or rect.get("dynamic")
                or any(field not in rect for field in ("x", "y", "width", "height"))):
            self.check(key, "NOT RUN", "circle or static rectangle position is unknown", observed=None)
            return
        center = layout["diameter"] / 2
        radius = center - layout.get("inset", 0)
        corners = [(horizontal, vertical) for horizontal in (rect["x"], rect["x"] + rect["width"])
                   for vertical in (rect["y"], rect["y"] + rect["height"])]
        furthest = max(math.hypot(horizontal - center, vertical - center) for horizontal, vertical in corners)
        if not math.isfinite(furthest):
            self.check(key, "FAIL", "declared geometry exceeds finite coordinate arithmetic", observed=None)
            return
        self.check(key, "PASS" if furthest <= radius else "FAIL",
                   "declared continuous rectangle checked against the closed circular visible area",
                   center=[center, center], radius=radius, max_corner_distance=furthest)

    def pages(self):
        pages = self.request.get("pages", [])
        if not pages:
            self.check("pages", "NOT RUN", "no explicit page requirements supplied")
        for page in pages:
            prefix = "pages." + page["id"]
            if not page["widgets"]:
                self.check(prefix + ".widgets", "NOT RUN", "no explicit widget requirements supplied")
            for widget in page["widgets"]:
                key = prefix + "." + widget["id"]
                if "texts" in widget and any(widget["texts"]):
                    self.coverage(widget["font"], _text_set({"texts": widget["texts"]}), key + ".text")
                else:
                    self.check(key + ".text", "NOT RUN", "no fixed text repertoire supplied", missing=None)
                dynamic = widget.get("dynamic")
                if not dynamic or dynamic["mode"] == "unknown":
                    self.check(key + ".dynamic", "NOT RUN", "dynamic text repertoire is unknown", missing=None)
                elif dynamic["mode"] == "none":
                    self.check(key + ".dynamic", "PASS", "request explicitly declares no dynamic text")
                else:
                    self.coverage(widget["font"], _text_set(dynamic), key + ".dynamic")
                self.binding(widget, key + ".binding")
                self.geometry(widget.get("rect"), key + ".layout")
            self.check(prefix + ".visibility", "NOT RUN",
                       "live pixels, effective theme, text overflow and touch require current device observation")

    def static_memory(self):
        spec = self.request.get("memory", {}).get("static", {})
        if "map" not in spec:
            self.check("memory.static", "NOT RUN", "no MAP snapshot supplied", observed=None)
            return
        loaded = self.file(spec["map"], "memory.static.map")
        if loaded is None:
            return
        try:
            objects, sections = self.asset_tool.parse_map(str(loaded[0]))
        except self.asset_tool.ToolError as exc:
            if str(exc).startswith("no sized sections found in the memory map of "):
                self.check("memory.static", "NOT RUN", "no attributed MAP objects; usage is unknown", observed=None)
            else:
                self.check("memory.static", "FAIL", "existing asset tool rejected the MAP")
            return
        except (ValueError, OSError):
            self.check("memory.static", "FAIL", "existing asset tool rejected the MAP")
            return
        if spec.get("match"):
            objects = {name: value for name, value in objects.items()
                       if any(pattern.lower() in name.lower() for pattern in spec["match"])}
        if not objects or not sections:
            self.check("memory.static", "NOT RUN", "no attributed MAP objects; usage is unknown", observed=None)
            return
        for metric in ("flash_bytes", "ram_bytes"):
            observed = sum(value[metric.split("_")[0]] for value in objects.values())
            if metric == "ram_bytes":
                observed += sum(size for value in objects.values() for section, size in value["sections"].items()
                                if section == ".data" or section.startswith(".data."))
            limit = spec.get("limits", {}).get(metric)
            status = "NOT RUN" if limit is None else "PASS" if observed <= limit else "FAIL"
            self.check("memory.static." + metric, status,
                       "object attribution (.data in flash and RAM); padding, headers, full RAM and runtime are outside this check",
                       observed=observed, limit=limit, map_sha256=spec["map"]["sha256"])

    def runtime_memory(self):
        spec = self.request.get("memory", {}).get("runtime", {})
        report = None
        source_metrics = {}
        if "evidence" in spec:
            report = self.json_file(spec["evidence"], "memory.runtime.evidence")
        if report is not None:
            if "run_id" not in spec or "firmware" not in spec:
                self.check("memory.runtime.identity", "NOT RUN", "expected current run and firmware identity are missing")
                report = None
            else:
                firmware = self.file(spec["firmware"], "memory.runtime.firmware")
                valid = (firmware is not None and report.get("schema") == RUNTIME_SCHEMA
                         and report.get("run_id") == spec["run_id"]
                         and report.get("firmware_sha256") == spec["firmware"]["sha256"])
                try:
                    measured = datetime.fromisoformat(report.get("measured_at", "").replace("Z", "+00:00"))
                    valid = valid and measured.utcoffset() is not None and bool(report.get("scenario"))
                    _ref(report.get("source"))
                    source = self.file(report["source"], "memory.runtime.source")
                    valid = valid and source is not None and bool(source[1])
                except (ValueError, TypeError, AttributeError):
                    valid = False
                self.check("memory.runtime.identity", "PASS" if valid else "FAIL",
                           "recorded device measurements bound to expected run and firmware")
                if not valid:
                    report = None
                else:
                    try:
                        record = _json(source[1].decode("utf-8-sig"))
                    except (UnicodeError, ValueError):
                        record = None
                    if not isinstance(record, dict):
                        self.check("memory.runtime.source_identity", "NOT RUN",
                                   "raw measurement record format is unsupported; numeric assertions are unproved")
                    elif record.get("run_id") != spec["run_id"] or record.get("firmware_sha256") != spec["firmware"]["sha256"]:
                        self.check("memory.runtime.source_identity", "FAIL", "raw measurements belong to another run or firmware")
                    elif not isinstance(record.get("metrics"), dict):
                        self.check("memory.runtime.source_identity", "NOT RUN", "raw measurement record has no numeric metric object")
                    else:
                        self.check("memory.runtime.source_identity", "PASS", "raw device record identity verified")
                        source_metrics = record["metrics"]
        metrics = report.get("metrics", {}) if report is not None else {}
        if not isinstance(metrics, dict):
            self.check("memory.runtime.metrics", "FAIL", "runtime metrics must be an object")
            metrics = {}
        for metric in RUNTIME_METRICS:
            observed = metrics.get(metric)
            limit = spec.get("limits", {}).get(metric)
            if observed is not None and (type(observed) is not int or observed < 0):
                self.check("memory.runtime." + metric, "FAIL", "invalid recorded byte measurement", observed=None, limit=limit)
                continue
            raw = source_metrics.get(metric)
            if raw is not None and (type(raw) is not int or raw < 0):
                self.check("memory.runtime." + metric, "FAIL", "invalid raw byte measurement", observed=None, limit=limit)
                continue
            if observed is not None and raw is not None and observed != raw:
                self.check("memory.runtime." + metric, "FAIL", "measurement summary differs from raw device record",
                           observed=raw, declared=observed, limit=limit)
                continue
            if raw is None:
                self.check("memory.runtime." + metric, "NOT RUN", "numeric measurement is absent from the verified raw record",
                           observed=None, declared=observed, limit=limit)
                continue
            if observed is None or limit is None:
                self.check("memory.runtime." + metric, "NOT RUN", "device measurement or explicit budget is missing",
                           observed=observed, limit=limit)
                continue
            within = observed >= limit if metric == "largest_free_block_bytes" else observed <= limit
            self.check("memory.runtime." + metric, "PASS" if within else "FAIL",
                       "recorded scenario measurement compared with budget; largest block uses a lower bound",
                       observed=observed, limit=limit)

    def run(self):
        self.gfs = _module("resource_audit_font_subset", ".agents/tools/fonts/gen_font_subset.py")
        self.asset_tool = _module("resource_audit_asset", ".agents/tools/assets/asset.py")
        if any(field in self.request for field in ("manifest", "assets", "fonts")):
            self.load_manifest()
        for asset in self.request.get("assets", []):
            self.resource(asset, "assets." + asset["manifest_id"])
        for font in self.request.get("fonts", []):
            self.font(font)
        if (any(field in self.request for field in ("assets", "fonts"))
                and not self.request.get("assets") and not self.request.get("fonts")):
            self.check("resources", "NOT RUN", "no explicit assets or font requirements supplied")
        if "pages" in self.request or "layout" in self.request:
            self.pages()
        if "memory" in self.request:
            self.static_memory()
            self.runtime_memory()
        if not any(field in self.request for field in ("assets", "fonts", "pages", "layout", "memory")):
            self.check("resources", "NOT RUN", "no explicit resource requirements supplied")


def _result(digest, checks, invalid=False):
    counts = {status: sum(item["status"] == status for item in checks) for status in STATUSES}
    status = "FAIL" if counts["FAIL"] else "NOT RUN" if counts["NOT RUN"] else "PASS"
    code = 2 if invalid else {"PASS": 0, "FAIL": 1, "NOT RUN": 3}[status]
    return {"schema": AUDIT_SCHEMA, "request_schema": REQUEST_SCHEMA,
            "request_sha256": digest, "status": status, "exit_code": code,
            "counts": counts, "checks": checks}


def audit(request, root=ROOT):
    """Audit explicit normalized requirements without mutating them or the tree."""
    digest = None
    try:
        digest = request_digest(request)
        _validate(request)
    except RequestError as exc:
        return _result(digest, [{"id": "request", "status": "FAIL",
                                "message": "invalid " + REQUEST_SCHEMA + ": " + str(exc),
                                "evidence": {}}], invalid=True)
    except (ValueError, TypeError, UnicodeError, OverflowError):
        return _result(digest, [{"id": "request", "status": "FAIL",
                                "message": "malformed request; expected " + REQUEST_SCHEMA,
                                "evidence": {}}], invalid=True)
    runner = _Audit(request, root)
    runner.check("request", "PASS", "versioned explicit resource request validated")
    runner.run()
    return _result(digest, runner.checks)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Audit normalized resource requirements without executing producers.")
    parser.add_argument("request", help="root-relative UTF-8 request JSON")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--json", action="store_true", help="emit the reusable audit result")
    args = parser.parse_args(argv)
    try:
        path = _safe_path(args.root.resolve(), args.request)
        request = _json(path.read_text(encoding="utf-8-sig"))
        result = audit(request, args.root)
    except (ValueError, OSError, UnicodeError, RuntimeError):
        result = _result(None, [{"id": "request", "status": "FAIL",
                                 "message": "request must be readable UTF-8 JSON at a safe relative path",
                                 "evidence": {}}], invalid=True)
    if args.json:
        print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))
    else:
        for item in result["checks"]:
            print("[%s] %s: %s" % (item["status"], item["id"], item["message"]))
        print("resource audit: %s (exit %d)" % (result["status"], result["exit_code"]))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
