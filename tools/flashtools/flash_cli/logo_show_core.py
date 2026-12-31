"""Hardware-free asset selection and display evidence for logo_show.py.

The boot splash has exactly one build switch and one mode:

    APP_BOOT_SPLASH_EN   = 1 | 0   (project default n)
    APP_BOOT_SPLASH_MODE = gif | static   (project default gif)
    BOOT_SPLASH_ASSET       = <gif or 360x360 RGB565 frame>  (empty = the mode default)
    BOOT_ASSET_TAG          = sha256 of the asset file actually embedded

There are no aliases: the old per-form switches and asset variables are gone,
so this module only knows the contract above.
"""
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import struct

import logo_asset

PROJECT = "L_CT4IT02_1698W"
APPS = Path("examples") / PROJECT / "app/src"
SPLASH_DIR = APPS / "app_boot_splash"
SPLASH_ASSETS = SPLASH_DIR / "assets"
DEFAULT_GIF = SPLASH_ASSETS / "lierda_boot_360x360_30f.gif"
DEFAULT_FRAME = SPLASH_ASSETS / "lierda_logo_360x360.rgb565"
NORDIC_GIF = SPLASH_ASSETS / "nordic_logo_360.gif"

ENABLE_SWITCH = "APP_BOOT_SPLASH_EN"
MODE_SWITCH = "APP_BOOT_SPLASH_MODE"
ASSET_SWITCH = "BOOT_SPLASH_ASSET"
TAG_SWITCH = "BOOT_ASSET_TAG"
MODES = ("gif", "static")
FRAME_BYTES = logo_asset.FRAME_BYTES        # 259200
MAX_MEDIA_BYTES = 16 * 1024 * 1024
LOG_PREFIX = "[boot-splash]"
STAGE_ID = "out/logo-assets"                # short, ASCII-only staging path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def relative(path, root):
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return "<outside-repo>"


def scrub(text, root):
    text = str(text)
    roots = [str(root), root.as_posix()]
    if root.drive:
        tail = root.as_posix()[2:]
        roots += ["/cygdrive/" + root.drive[0].lower() + tail,
                  "/" + root.drive[0].lower() + tail]
    for spelling in roots:
        text = text.replace(spelling, ".")
    text = re.sub(r"[A-Za-z]:[\\/][^\s\"'<>]*", "<outside-repo>", text)
    text = re.sub(r"/cygdrive/[a-z]/[^\s\"'<>]*", "<outside-repo>", text)
    return re.sub(r"\bCOM\d+\b", "COMx", text, flags=re.I)


def gif_info(data):
    """Validate GIF block boundaries/geometry without claiming LZW decoding."""
    if len(data) < 14 or data[:6] not in (b"GIF87a", b"GIF89a"):
        raise ValueError("invalid GIF header")
    width, height = struct.unpack_from("<HH", data, 6)
    if not (0 < width <= 360 and 0 < height <= 360):
        raise ValueError("GIF canvas must fit the 360x360 panel; resize explicitly")
    pos = 13
    packed = data[10]
    if packed & 0x80:
        pos += 3 * (2 << (packed & 7))
    frames = duration = delay = 0

    def take(count):
        nonlocal pos
        if pos + count > len(data):
            raise ValueError("truncated GIF block")
        chunk = data[pos:pos + count]
        pos += count
        return chunk

    def blocks():
        total = 0
        while True:
            size = take(1)[0]
            if not size:
                return total
            take(size)
            total += size

    take(0)  # also validates the global colour table boundary
    while pos < len(data):
        marker = take(1)[0]
        if marker == 0x3B:
            if not frames or pos != len(data):
                raise ValueError("GIF needs frames and a final trailer")
            return dict(width=width, height=height, frames=frames, duration_ms=duration)
        if marker == 0x21:
            label = take(1)[0]
            if label == 0xF9:
                if take(1)[0] != 4:
                    raise ValueError("invalid GIF graphic control extension")
                control = take(4)
                delay = struct.unpack_from("<H", control, 1)[0] * 10
                if take(1)[0] != 0:
                    raise ValueError("invalid GIF extension terminator")
            else:
                blocks()
        elif marker == 0x2C:
            x, y, w, h, flags = struct.unpack("<HHHHB", take(9))
            if not w or not h or x + w > width or y + h > height:
                raise ValueError("GIF frame exceeds its canvas")
            if flags & 0x80:
                take(3 * (2 << (flags & 7)))
            if not 2 <= take(1)[0] <= 8:
                raise ValueError("invalid GIF LZW code size")
            if not blocks():
                raise ValueError("empty GIF frame")
            frames += 1
            duration += delay
            delay = 0
        else:
            raise ValueError("invalid GIF block marker")
    raise ValueError("missing GIF trailer")


@dataclass
class Asset:
    kind: str
    source: str
    path: Path
    payload: bytes
    info: dict

    @property
    def mode(self):
        return self.kind

    @property
    def tag(self):
        return digest(self.payload)

    def record(self, root):
        return dict(kind=self.kind, mode=self.kind, asset_source=self.source,
                    resource=relative(self.path, root), sha256=self.tag,
                    bytes=len(self.payload), **self.info)


def check_frame_size(payload, origin):
    if len(payload) != FRAME_BYTES:
        raise ValueError("static frame %s is %d B; the 360x360 RGB565 frame must be "
                         "exactly %d B" % (origin, len(payload), FRAME_BYTES))


def select(root, image=None, kind="auto"):
    """Pick the asset: default gif, default frame, or the user's own media."""
    if image is not None:
        path = Path(image).resolve()
        if not path.is_file():
            raise ValueError("supplied media does not exist; fix its path")
        if not 0 < path.stat().st_size <= MAX_MEDIA_BYTES:
            raise ValueError("media must be nonempty and at most 16 MiB")
        if kind == "auto":
            with open(path, "rb") as fh:
                kind = "gif" if fh.read(6) in (b"GIF87a", b"GIF89a") else "static"
        source = "user_provided"
        if kind == "gif":
            payload = path.read_bytes()
            info = gif_info(payload)
        else:
            payload = logo_asset.convert_frame(path)
            check_frame_size(payload, path.name)
            info = dict(width=logo_asset.PANEL_WIDTH, height=logo_asset.PANEL_HEIGHT)
    else:
        kind = "gif" if kind == "auto" else kind
        source = "demo_default"
        if kind == "static":
            path = root / DEFAULT_FRAME
            if not path.is_file():
                raise ValueError("the project default static frame is missing")
            payload = path.read_bytes()
            check_frame_size(payload, relative(path, root))
            info = dict(width=logo_asset.PANEL_WIDTH, height=logo_asset.PANEL_HEIGHT)
        else:
            path = root / DEFAULT_GIF
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError("default GIF must be inside the repository")
            payload = path.read_bytes()
            if not 0 < len(payload) <= MAX_MEDIA_BYTES:
                raise ValueError("default GIF must be nonempty and at most 16 MiB")
            info = gif_info(payload)
    if kind not in MODES:
        raise ValueError("mode must be gif or static")
    return Asset(kind, source, path, payload, info)


def staged_path(root, asset):
    """The short ASCII path the build embeds the asset from."""
    name = "asset.gif" if asset.kind == "gif" else "asset.rgb565"
    return root / STAGE_ID / asset.tag / name


def prepare(asset, root):
    """Materialize the asset at a short path; the default GIF needs no copy.

    Static frames are always staged: the firmware embeds BOOT_SPLASH_ASSET with
    .incbin, and a 64-hex-character directory name keeps every staged picture
    unique without ever being a whole user path. GIF assets are copied raw -
    never transcoded - so the embedded bytes hash to the requested tag.
    """
    if asset.source == "demo_default" and asset.kind == "gif":
        return None
    path = staged_path(root, asset)
    path.parent.mkdir(parents=True, exist_ok=True)
    if asset.kind == "gif":
        logo_asset.copy_gif_asset(asset.path, path)
    else:
        path.write_bytes(asset.payload)
    return relative(path, root)


def make_parameters(root, asset, override, modem, modempkg):
    """Build variables for one display choice; every other demo is disabled."""
    if not all(re.fullmatch(r"[A-Za-z0-9_-]+", value or "") for value in (modem, modempkg)):
        raise ValueError("build/flash requires --modem and --modempkg from the board context")
    mapping = (root / "rules/Makefile.modem").read_text(encoding="utf-8")
    match = re.search(r"^" + re.escape(modempkg) + r"_SUPPORT_MODEMS\s*:=([^\n]+)", mapping, re.M)
    if not match or modem not in match[1].split():
        raise ValueError("MODEM/MODEMPKG is not a supported pair in rules/Makefile.modem")
    config = (root / "examples" / PROJECT / "config").read_text(encoding="utf-8")
    switches = sorted(set(re.findall(r"^\s*((?:HWDEMO|APP)_\w+_EN)\s*\?=", config, re.M)))
    if ENABLE_SWITCH not in switches:
        raise ValueError("the boot splash switch is missing from project config")
    if not re.search(r"^\s*" + MODE_SWITCH + r"\s*\?=", config, re.M):
        raise ValueError("the boot splash mode is missing from project config")
    params = ["PROJECT=" + PROJECT, "MODEM=" + modem, "MODEMPKG=" + modempkg,
              "BUILD_MODE=app",
              ENABLE_SWITCH + "=1", MODE_SWITCH + "=" + asset.kind,
              TAG_SWITCH + "=" + asset.tag]
    # Explicit values keep the caller's environment or a previous asset out.
    params += [name + "=n" for name in switches if name != ENABLE_SWITCH]
    params += [ASSET_SWITCH + "=" + (override or "")]
    return params


def check_binary(asset, data):
    """The .bin must carry the complete asset and the tag of this request."""
    if not asset.payload or asset.payload not in data:
        raise ValueError("complete %d B asset payload is absent from firmware; "
                         "rebuild before flashing" % len(asset.payload))
    if ("tag=" + asset.tag).encode() not in data:
        raise ValueError("firmware asset tag is absent; rebuild the boot splash module")
    return dict(payload_verified=True, payload_bytes=len(asset.payload),
                binary_sha256=digest(data))


def _log_lines(text):
    lines = [line.split(LOG_PREFIX, 1)[1] for line in text.splitlines()
             if LOG_PREFIX in line]
    if not lines:
        raise ValueError("no " + LOG_PREFIX + " line in the boot log; the splash "
                         "module is not in this firmware or the port carries no log")
    return lines


def check_boot(asset, text):
    """File-only evidence: caller must separately establish live device identity."""
    low = text.lower()
    without_reason = re.sub(r"powerup reason=\d+ ret=\d+ \(wdg=\d+ panic=\d+\)", "", low)
    if re.search(r"\bpanic\b", without_reason):
        raise ValueError("boot crash marker: panic")
    for phrase in ("assert failed", "fault handler", "exception handler", "stack overflow",
                   "watchdog reset", "hardfault", "core dumped", "reboot reason"):
        if phrase in low:
            raise ValueError("boot crash marker: " + phrase)
    lines = _log_lines(text)
    active = False
    loops = []
    frame_ok = False
    painted = False
    for line in lines:
        if re.search(r"failed|rejected|stopped|overflows|does not fit|asset size=", line, re.I):
            raise ValueError("display failure in boot log")
        if re.search(r"write_err=[1-9]", line):
            raise ValueError("display write error in boot log")
        tag = re.search(r"\btag=([a-zA-Z0-9_-]+)", line)
        if tag:
            if tag[1] != asset.tag:
                raise ValueError("boot asset tag does not match this request")
            active = True
        if asset.kind == "static":
            frame = re.search(r"mode=static frame=(\d+)x(\d+) bytes=(\d+)", line)
            if frame:
                if tuple(map(int, frame.groups())) != (360, 360, FRAME_BYTES):
                    raise ValueError("firmware painted an unexpected frame geometry")
                frame_ok = True
            paint = re.search(r"painted=(\d+) bytes=(\d+) err=(\d+)", line)
            if paint:
                if tuple(map(int, paint.groups())) != (1, FRAME_BYTES, 0):
                    raise ValueError("static paint failed or wrote incomplete pixels")
                painted = True
        else:
            loop = re.search(r"loop=(\d+) frames=(\d+) elapsed=(\d+)ms write_err=(\d+)", line)
            if loop:
                number, frames, elapsed, errors = map(int, loop.groups())
                if errors or not frames or not elapsed:
                    raise ValueError("GIF playback/write evidence failed")
                if active:
                    loops.append(number)
    if not active:
        raise ValueError("no boot log line carries this asset's tag")
    if asset.kind == "static":
        if not frame_ok:
            raise ValueError("missing 'mode=static frame=360x360 bytes=%d' evidence"
                             % FRAME_BYTES)
        if not painted:
            raise ValueError("missing 'painted=1 bytes=%d err=0' evidence" % FRAME_BYTES)
    elif len(loops) < 2 or any(b <= a for a, b in zip(loops, loops[1:])):
        raise ValueError("need at least two increasing completed GIF loops")
    return dict(display_log_verified=True, mode=asset.mode,
                completed_loops=len(loops), visual_confirmation="pending")
