#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a reproducible internal handoff manifest from a signed-off expert run.

The output is an evidence index, not a public release archive. It re-hashes the
spec, declared source set, certified firmware package, phase receipts and checklist
evidence, then clearly leaves third-party licensing as not assessed.
"""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path
import sys

TOOLS_ROOT = Path(__file__).resolve().parents[1]
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))
import evidence
import expert_flow

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = "lsdk-expert-delivery/1"
MAX_SOURCE_FILES = 20000


class DeliveryError(ValueError):
    pass


def _iso_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _checked_ref(root, reference):
    if not isinstance(reference, dict) or not isinstance(reference.get("path"), str):
        raise DeliveryError("delivery evidence reference is malformed")
    role = reference.get("role", "evidence")
    current = evidence.artifact(reference["path"], root, role)
    if any(reference.get(key) != current.get(key) for key in ("path", "sha256", "size", "role")
           if key in reference):
        raise DeliveryError("delivery evidence changed: " + reference["path"])
    return current


def _collect_refs(root, state):
    refs = {}

    def add(reference):
        if reference is None:
            return
        current = _checked_ref(root, reference)
        refs[(current["path"], current["sha256"])] = current

    spec = state.get("spec") or {}
    if not spec.get("file") or not spec.get("sha256"):
        raise DeliveryError("signed-off run has no pinned spec file")
    spec_artifact = evidence.artifact(spec["file"], root, "product-spec")
    if spec_artifact["sha256"] != spec["sha256"]:
        raise DeliveryError("product spec changed after sign-off")
    add(spec_artifact)
    license_artifact = evidence.artifact("LICENSE", root, "repository-license")
    add(license_artifact)

    for phase in expert_flow.PHASES:
        record = (state.get("phases") or {}).get(phase) or {}
        for key in ("report", "evidence", "vibe_receipt", "sim_receipt"):
            add(record.get(key))
        bundle = record.get("bundle") or {}
        add(bundle.get("manifest"))
        add(bundle.get("package"))
        if bundle.get("path"):
            add(evidence.artifact((Path(bundle["path"]) / "inputs.json").as_posix(),
                                  root, "build-input-snapshot"))

    checklist = expert_flow.effective_checklist(state, root)
    for item in checklist.get("items", []):
        add(item.get("evidence"))

    source_files = []
    for kind, paths in sorted((state.get("inputs") or {}).items()):
        for relative, path in expert_flow._input_files(root, paths):
            item = evidence.artifact(path, root, "source")
            item["kind"] = kind
            source_files.append(item)
            refs[(item["path"], item["sha256"])] = {key: value for key, value in item.items() if key != "kind"}
            if len(source_files) > MAX_SOURCE_FILES:
                raise DeliveryError("declared source set exceeds %d files" % MAX_SOURCE_FILES)
    return (spec_artifact, license_artifact,
            sorted(refs.values(), key=lambda item: (item["path"], item["role"])), source_files, checklist)


def build_manifest(root, slug, now=None, manuals=()):
    root = Path(root).resolve()
    status = expert_flow.status(root, slug)
    if status.get("signed_off") is not True:
        raise DeliveryError("internal delivery handoff requires current expert signed_off")
    state = expert_flow.load_state(root, slug)
    spec_artifact, license_artifact, artifacts, sources, checklist = _collect_refs(root, state)
    manual_refs = []
    for path in manuals:
        reference = evidence.artifact(path, root, "manual")
        manual_refs.append(reference)
        if not any(item["path"] == reference["path"] and item["sha256"] == reference["sha256"]
                   for item in artifacts):
            artifacts.append(reference)
    build = state["phases"]["build"]
    bundle = build["bundle"]
    phase_summary = {}
    for phase, item in status["phases"].items():
        phase_summary[phase] = {"status": item["status"], "build_id": item.get("build_id"),
                                "build_kind": item.get("build_kind", "unknown"),
                                "evidence_scope": item.get("evidence_scope", {})}
    manifest = {"schema": SCHEMA, "run": slug, "title": state.get("title", slug),
                "created_at": (now or datetime.datetime.now(datetime.timezone.utc)).isoformat(timespec="seconds"),
                "sign_off": {"status": "signed_off", "profile": status.get("profile"),
                             "routing": status.get("routing")},
                "spec": {"path": spec_artifact["path"], "sha256": spec_artifact["sha256"]},
                "build": {"build_id": build["build_id"], "build_kind": build["build_kind"],
                          "bundle_path": bundle["path"], "bundle_manifest_sha256": bundle["manifest"]["sha256"],
                          "package_path": bundle["package"]["path"], "package_sha256": bundle["package"]["sha256"]},
                "revisions": status.get("revisions", {}), "phases": phase_summary,
                "checklist": {"status": checklist.get("status"), "summary": checklist.get("summary", {}),
                              "items": [{"id": item["id"], "status": item["status"],
                                         "evidence": item.get("evidence")}
                                        for item in checklist.get("items", [])]},
                "manuals": manual_refs, "source_files": sources, "artifacts": artifacts,
                "licensing": {"repository_license": license_artifact, "third_party_review": "not_assessed",
                              "release_eligible": False,
                              "blockers": ["third-party code and asset license provenance needs maintainer review"]},
                "publication": "local_handoff_only"}
    manifest["delivery_id"] = evidence.canonical_digest(
        {key: value for key, value in manifest.items() if key != "created_at"})
    return manifest


def render_page(manifest):
    lines = ["# Internal delivery handoff: %s" % manifest["title"], "",
             "- Run: `%s`" % manifest["run"],
             "- Delivery ID: `%s`" % manifest["delivery_id"],
             "- Recheck: `python -B .agents/tools/product/expert_delivery.py --check out/expert/%s/delivery/manifest.json`" % manifest["run"],
             "- Spec: `%s` (`%s`)" % (manifest["spec"]["path"], manifest["spec"]["sha256"]),
             "- Build: `%s` (%s)" % (manifest["build"]["build_id"], manifest["build"]["build_kind"]),
             "- Package SHA256: `%s`" % manifest["build"]["package_sha256"],
             "- Release eligibility: **NOT ASSESSED / NOT ELIGIBLE**", "",
             "## Evidence stages", ""]
    for phase, item in manifest["phases"].items():
        lines.append("- **%s: %s** — proves %s; does not prove %s" % (
            phase, item["status"], item.get("evidence_scope", {}).get("proves", "unspecified"),
            item.get("evidence_scope", {}).get("does_not_prove", "unspecified")))
    lines += ["", "## Evidence files", ""]
    lines += ["- `%s` — %s — sha256 `%s`" % (item["path"], item.get("role", "source"), item["sha256"])
              for item in manifest["artifacts"]]
    lines += ["", "## Licensing and publication", "",
              "This manifest is an internal handoff index. It is not a release archive or publication approval.",
              "Third-party code, bundled resources and asset licensing remain unassessed.", ""]
    return "\n".join(lines)


def write(root, slug, output_dir=None, manuals=(), now=None):
    root = Path(root).resolve()
    target_dir = Path(output_dir) if output_dir else Path("out/expert") / slug / "delivery"
    target_dir = expert_flow._inside(root, target_dir, must_exist=False, allow_dir=True)
    expected = (root / "out" / "expert" / slug / "delivery").resolve()
    if target_dir != expected:
        raise DeliveryError("delivery output must be out/expert/<run>/delivery/")
    manifest = build_manifest(root, slug, now=now, manuals=manuals)
    json_path, page_path = target_dir / "manifest.json", target_dir / "README.md"
    evidence.atomic_json(json_path, manifest)
    text = render_page(manifest)
    temporary = page_path.with_name(page_path.name + ".tmp")
    try:
        temporary.write_text(text + "\n", encoding="utf-8")
        temporary.replace(page_path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"manifest": evidence.artifact(json_path, root, "internal-delivery-manifest"),
            "page": evidence.artifact(page_path, root, "internal-delivery-page"),
            "delivery_id": manifest["delivery_id"], "release_eligible": False}


def validate_manifest(root, manifest_path):
    root = Path(root).resolve()
    path, document = expert_flow._read_unique_document(
        root, manifest_path, "expert delivery manifest", 32 * 1024 * 1024)
    if document.get("schema") != SCHEMA or not isinstance(document.get("run"), str):
        raise DeliveryError("unsupported expert delivery manifest")
    if (document.get("publication") != "local_handoff_only" or
            document.get("licensing", {}).get("release_eligible") is not False):
        raise DeliveryError("delivery manifest cannot assert public release eligibility")
    expected_id = evidence.canonical_digest(
        {key: value for key, value in document.items() if key not in {"created_at", "delivery_id"}})
    if document.get("delivery_id") != expected_id:
        raise DeliveryError("delivery manifest digest does not match its contents")
    raw_manuals = document.get("manuals", [])
    if not isinstance(raw_manuals, list) or not all(
            isinstance(item, dict) and isinstance(item.get("path"), str) for item in raw_manuals):
        raise DeliveryError("delivery manifest manuals are malformed")
    manuals = [item["path"] for item in raw_manuals]
    current = build_manifest(root, document["run"], manuals=manuals)
    if current["delivery_id"] != document["delivery_id"]:
        raise DeliveryError("delivery evidence changed; regenerate the internal handoff manifest")
    return {"ok": True, "delivery_id": document["delivery_id"],
            "manifest": evidence.artifact(path, root, "internal-delivery-manifest"),
            "release_eligible": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--slug", default=None)
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--check", metavar="MANIFEST", default=None,
                        help="revalidate a previously generated internal delivery manifest")
    parser.add_argument("--manual", action="append", default=[],
                        help="repository-relative handoff manual to hash; repeatable")
    args = parser.parse_args(argv)
    try:
        if args.check:
            if args.slug or args.output_dir or args.manual:
                raise DeliveryError("--check cannot be combined with --slug, --output-dir or --manual")
            result = validate_manifest(ROOT, args.check)
        else:
            if not args.slug:
                raise DeliveryError("--slug is required when generating a delivery manifest")
            result = write(ROOT, args.slug, args.output_dir, manuals=args.manual)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (DeliveryError, expert_flow.FlowError, evidence.EvidenceError, OSError, ValueError) as exc:
        print("expert_delivery: %s" % evidence.scrub(exc, ROOT), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
