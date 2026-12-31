#!/usr/bin/env python3
"""Canonical L_CT4IT02_1698W hardware variant policy for packing and releases.

`hardware-variants.mk` is the single source. The Makefile includes it and this
module parses the same simple assignments, so a build and the tools that collect
or publish it cannot drift independently.

V02 / NT26F8D0 / F8D_A is the default and the only variant allowed in external
release. V01 / NT26F9D0 / F9D_A exists for explicit internal hardware work only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

POLICY_FILE = Path(__file__).resolve().parent / "hardware-variants.mk"
HW_SWITCH = "LIOT_BOARD_EC718_L_CT4IT02_HW_V02"
_ASSIGNMENT = re.compile(r"^\s*([A-Z0-9_]+)\s*:=\s*(.*?)\s*$")


@dataclass(frozen=True)
class HardwareVariant:
    label: str
    switch: int
    modem: str
    modem_pkg: str
    identity_anchor: bytes
    external_release: bool

    @property
    def build_args(self) -> tuple[str, ...]:
        """Arguments that make a build command explicitly select this variant."""
        return (
            "MODEM=%s" % self.modem,
            "MODEMPKG=%s" % self.modem_pkg,
            "%s=%d" % (HW_SWITCH, self.switch),
        )


def _load() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in POLICY_FILE.read_text(encoding="utf-8").splitlines():
        match = _ASSIGNMENT.match(line)
        if match:
            values[match.group(1)] = match.group(2).strip()
    return values


def _build_variants() -> tuple[str, dict[str, HardwareVariant], dict[int, HardwareVariant]]:
    values = _load()
    try:
        default_label = values["LSDK_HARDWARE_DEFAULT_VARIANT"]
        by_label: dict[str, HardwareVariant] = {}
        by_switch: dict[int, HardwareVariant] = {}
        for label in ("V01", "V02"):
            prefix = "LSDK_HARDWARE_%s_" % label
            item = HardwareVariant(
                label=label,
                switch=int(values[prefix + "SWITCH"]),
                modem=values[prefix + "MODEM"],
                modem_pkg=values[prefix + "MODEMPKG"],
                identity_anchor=values[prefix + "ANCHOR"].encode("ascii"),
                external_release=values[prefix + "EXTERNAL_RELEASE"] == "1",
            )
            if item.switch not in (0, 1):
                raise ValueError("%s SWITCH must be 0 or 1" % label)
            if item.switch in by_switch:
                raise ValueError("hardware switch %d is assigned twice" % item.switch)
            by_label[label] = item
            by_switch[item.switch] = item
        if default_label not in by_label:
            raise ValueError("unknown default hardware variant %r" % default_label)
        external = [item.label for item in by_label.values() if item.external_release]
        if external != [default_label]:
            raise ValueError("exactly the default variant may be marked externalRelease")
        return default_label, by_label, by_switch
    except (KeyError, ValueError) as exc:
        raise ValueError("invalid %s: %s" % (POLICY_FILE.name, exc)) from exc


DEFAULT_LABEL, VARIANTS_BY_LABEL, VARIANTS_BY_SWITCH = _build_variants()
DEFAULT = VARIANTS_BY_LABEL[DEFAULT_LABEL]


def variant_for_switch(value: object = None) -> HardwareVariant:
    """Resolve an omitted/None/empty switch to the default; otherwise 0 or 1."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return DEFAULT
    if isinstance(value, bool):
        return VARIANTS_BY_SWITCH[int(value)]
    if isinstance(value, int):
        if value in VARIANTS_BY_SWITCH:
            return VARIANTS_BY_SWITCH[value]
        raise ValueError("hardware switch must be 0 or 1 (got %r)" % (value,))
    if isinstance(value, str):
        text = value.strip()
        if text in ("0", "1"):
            return VARIANTS_BY_SWITCH[int(text)]
        if text.upper() in VARIANTS_BY_LABEL:
            return VARIANTS_BY_LABEL[text.upper()]
    raise ValueError("hardware switch must be 0 or 1 (got %r)" % (value,))


def variant_for_label(label: str) -> HardwareVariant:
    key = str(label or "").strip().upper()
    if key not in VARIANTS_BY_LABEL:
        raise ValueError("unknown hardware variant %r" % (label,))
    return VARIANTS_BY_LABEL[key]


def variant_for_row(row: dict) -> HardwareVariant:
    """Pick the explicit row variant, or the default when the row does not say."""
    if row.get("hwVariant") is not None:
        return variant_for_label(row["hwVariant"])
    if row.get("hwV02") is not None:
        return variant_for_switch(row["hwV02"])
    return DEFAULT


def mismatch(modem: object, modem_pkg: object, switch: object = None) -> str | None:
    """Return a human-readable mismatch, or None when the triple is coherent."""
    variant = variant_for_switch(switch)
    if str(modem or "") != variant.modem:
        return "variant %s requires MODEM=%s (got %r)" % (
            variant.label, variant.modem, modem)
    if str(modem_pkg or "") != variant.modem_pkg:
        return "variant %s requires MODEMPKG=%s (got %r)" % (
            variant.label, variant.modem_pkg, modem_pkg)
    return None
