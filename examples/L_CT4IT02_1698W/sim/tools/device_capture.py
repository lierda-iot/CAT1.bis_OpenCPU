#!/usr/bin/env python3
"""One command for the device side of P3: trigger, decode, compare.

The four steps existed as four commands (sim/README.md). This is the same chain in
the order that keeps a failure attributable:

    device --AT+SCRSHOT--> log lines --> shot.py --> PNG --> compare_device.py --> baseline

    python tools/device_capture.py --screen time
    python tools/device_capture.py --screen mp3 --full          # scale 1 (420 KB of log)
    python tools/device_capture.py --screen time --log out/captured.log   # replay
    python tools/device_capture.py --screen time --wait-marker "UI READY"  # wait first

Port selection follows the repository rule: match the description string
("Lierda At Port"), never a hard-coded COM number. On a machine with no board it
says so and exits 2 - a capture that never happened must not look like a pass.

On the device, the screen you want has to be on the panel before the capture: this
tool cannot navigate the watch. Tap/swipe to the page, then run it.  --wait-marker
TEXT makes that automatic: it captures passively until TEXT shows up and only then
sends AT+SCRSHOT, which is what a page that prints a ready line needs (a fixed window
races the boot).  Without the flag the sequence is exactly what it was.

The capture window depends on the resolution, because the frame leaves as text at
115200 8N1 (11520 bytes/s): a full frame is ~420 KB, so the bytes alone take ~37 s,
while a half frame is ~105 KB and fits in ~9 s. --seconds follows that instead of
using one number for both, and it is a ceiling rather than a wait: capture_log
stops as soon as the encoder's "SHOT END" line arrives, so a full capture returns at
~40 s. A log without that trailer is refused before decoding - a truncated capture
proves nothing about the panel, and comparing it would report "the device differs"
when the truth is "the capture was cut".
Exit codes: 0 same (or skipped with --skip-missing-port), 1 the capture could not be decoded or does not match, 2 no board, no log, no baseline, no simulator or a truncated capture.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
REPO = SIM_DIR.parents[2]
TOOLS = Path(__file__).resolve().parent
FLASH_CLI = REPO / "tools" / "flashtools" / "flash_cli"
SCREENS = ("time", "baji", "attuition", "salary", "positioning", "mp3")

#: The demo pages that have a host baseline under snapshots/demo/. They are captured the
#: same way - the board only has to be showing that page - but their baseline lives in a
#: different directory, which is the only reason they needed naming here.
DEMO_PAGES = ("pomodoro", "quiz", "tetris",
              "audio_meter", "battery_ui", "keymon")


#: How each screen is judged against its host baseline: "compare" (with a tolerance) or
#: "reference" (the device frame is the reference - the host cannot build the page's
#: content). Measured, not assumed; see scenarios/device_expect.json for the numbers.
POLICY = SIM_DIR / "scenarios" / "device_expect.json"


def policy_for(label: str) -> dict:
    """The judgement for one screen; unknown screens compare with zero tolerance."""
    try:
        document = json.loads(POLICY.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"mode": "compare", "tolerance_percent": 0.0}
    return document.get("screens", {}).get(label, {"mode": "compare",
                                                   "tolerance_percent": 0.0})


def frame_is_sane(png: Path) -> tuple[bool, str]:
    """A reference frame still has to be a picture, not a solid fill or a stub.

    "No baseline to compare against" must not become "anything passes": the failure this
    catches is a capture that decoded to one colour, which is what a truncated or empty
    frame looks like after the encoder.
    """
    try:
        from PIL import Image
    except ImportError:
        return True, "Pillow missing: the frame was not inspected"
    image = Image.open(png).convert("RGB")
    colours = image.getcolors(maxcolors=1 << 20) or []
    # Six is the floor: the MP3 page after e087756a is a deliberate six-band
    # gradient backdrop (the real widgets only exist on the board). A solid
    # fill or truncated capture still has one colour and remains rejected.
    if len(colours) < 6:
        return False, "%d colour(s) only: not a rendered page" % len(colours)
    total = image.size[0] * image.size[1]
    dominant = max(count for count, _ in colours)
    if total and dominant / total > 0.995:
        return False, "%.2f%% of the frame is one colour: a solid fill, not a page" % (
            100.0 * dominant / total)
    return True, "%d colours, largest %.1f%%" % (len(colours), 100.0 * dominant / total)


def baseline_for(label: str) -> Path | None:
    """The host baseline this capture is compared against, by label.

    App screens are snapshots/app-<name>.ppm, demo pages snapshots/demo/<name>.ppm.
    A label in neither family is a usage error rather than "no baseline".
    """
    app = SIM_DIR / "snapshots" / f"app-{label}.ppm"
    if app.is_file():
        return app
    demo = SIM_DIR / "snapshots" / "demo" / f"{label}.ppm"
    if demo.is_file():
        return demo
    return None

# The description string is the contract; the COM number is whatever Windows
# hands out this boot. "QDLoader" is the vendor's spelling and appears on the
# download port only.
AT_PORT_MARKER = "Lierda At Port"

# The encoder's last line. Waiting for it is what turns the capture window into a
# ceiling: the frame itself takes ~9 s (half) or ~37 s (full) on the wire, so a fixed
# window sleeps through the remainder every single time.
SCRSHOT_TRAILER = "SCRSHOT_V1 END"

# The frame leaves the device as text over the AT port. 115200 8N1 is 10 bits per
# byte, so the wire moves 11520 bytes/s; ui_scrshot.c reports ~420 KB at scale 1 and
# ~105 KB at scale 2. A window shorter than the payload is a guaranteed truncation.
BAUD = 115200
BYTES_PER_SECOND = BAUD // 10
FRAME_BYTES = {True: 420 * 1024, False: 105 * 1024}
DEFAULT_SECONDS = {True: 90.0, False: 30.0}


def wire_seconds(full: bool) -> float:
    """How long the frame alone takes on the wire, before any AT latency."""
    return FRAME_BYTES[full] / BYTES_PER_SECOND


def default_seconds(full: bool) -> float:
    """The capture window: at least twice the pure wire time of that resolution."""
    return DEFAULT_SECONDS[full]


class CaptureError(Exception):
    pass


def pick_port(ports: list[tuple[str, str]], marker: str = AT_PORT_MARKER) -> str | None:
    """The device whose description carries the marker, or None.

    ports is [(device, description), ...] so this is testable without hardware.
    """
    for device, description in ports:
        if marker.lower() in (description or "").lower():
            return device
    return None


def list_ports() -> list[tuple[str, str]]:
    try:
        from serial.tools import list_ports as serial_ports
    except ImportError as error:      # pragma: no cover - environment dependent
        raise CaptureError("pyserial is required (pip install pyserial)") from error
    return [(port.device, port.description) for port in serial_ports.comports()]


def capture_at(label: str) -> str:
    """Which AT command turns this page into a frame.

    Both modes register the same name now: app/src/app_scrshot_at.c, and a demo
    build either a page handler (ui/ui_control_at.c, sound meter, keymon) or the
    LVGL fallback. The handlers differ in what they accept: the generic/page
    ones take an explicit scale, while keymon parses only an argument, so
    sending the scale states the resolution instead of relying on a default.
    """
    return "AT+SCRSHOT=2"


def capture_command(port: str, log: Path, seconds: float, full: bool,
                    label: str = "time") -> list[str]:
    at = "AT+SCRSHOT=1" if full else capture_at(label)
    # --until, not --seconds: the encoder's last line says the frame is complete, so
    # a full capture returns at ~40 s instead of sleeping out the 90 s ceiling.
    return [sys.executable, str(FLASH_CLI / "capture_log.py"),
            "--port", port, "--seconds", f"{seconds:g}", "--at", at,
            "--until", SCRSHOT_TRAILER,
            "--out", str(log)]


def wait_command(port: str, log: Path, seconds: float, marker: str) -> list[str]:
    """Passive capture that stops at the marker: no AT command, no frame.

    The marker is the page's own ready line.  Waiting for it is the difference
    between "the capture raced the boot" and "the page never came up" - the two
    look identical in a log that only holds a truncated frame.
    """
    return [sys.executable, str(FLASH_CLI / "capture_log.py"),
            "--port", port, "--seconds", f"{seconds:g}",
            "--until", marker, "--out", str(log)]


def marker_arrived(text: str, marker: str) -> bool:
    return marker in text


def decode_command(log: Path, png: Path) -> list[str]:
    return [sys.executable, str(FLASH_CLI / "shot.py"),
            "--log", str(log), "--out", str(png)]


def compare_command(png: Path, baseline: Path, tolerance: float = 0.0) -> list[str]:
    return [sys.executable, str(TOOLS / "compare_device.py"),
            "--device", str(png), "--baseline", str(baseline)]
    if tolerance > 0.0:
        command += ["--tolerance-percent", "%.2f" % tolerance]


def run(command: list[str], stage: str, seconds: float = 60.0) -> str:
    # A wedged board makes capture_log sit past its own window - it did for ten minutes
    # on 2026-12-07 and left two processes holding COM10. The caller must not inherit
    # that: give every child a deadline it cannot exceed.
    completed = subprocess.run(command, capture_output=True, text=True,
                               timeout=max(60.0, seconds + 120.0))
    text = (completed.stdout or "") + (completed.stderr or "")
    if completed.returncode != 0:
        lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
        # compare_device prints the verdict line before its detail lines; the verdict
        # is what the reader needs ("DIFFERS 32400 pixel(s)"), not "first at (0,0)".
        verdict = next((line for line in lines if "DIFFERS" in line), None)
        raise CaptureError(f"{stage} failed (exit {completed.returncode}): "
                           f"{verdict or (lines[-1] if lines else '(no output)')}")
    return text


def log_complete(text: str) -> tuple[bool, str]:
    """Is this a whole capture? Refuse a partial one before anyone compares it.

    The regexes are shot.py's own, imported rather than retyped: two readings of the
    same wire format would be a drift surface, and tools/shot_contract.py keeps
    shot.py honest against ui_scrshot.c for both of us.
    """
    sys.path.insert(0, str(FLASH_CLI))
    import shot                                        # noqa: E402 - path set above
    header = shot.HEADER_RE.search(text)
    if header is None:
        return False, "no SHOT v1 header"
    rows = int(header.group(2))
    trailer = shot.TRAILER_RE.search(text)
    if trailer is None:
        return False, f"no SHOT END: the capture stopped before row {rows}"
    announced = int(trailer.group(1))
    if announced != rows:
        return False, f"SHOT END says {announced} rows, the header says {rows}"
    return True, f"{rows} rows announced and closed"


def selftest() -> int:
    ports = [("COM9", "STMicroelectronics STLink Virtual COM Port"),
             ("COM75", "Silicon Labs CP210x USB to UART Bridge")]
    assert pick_port(ports) is None, "no Lierda port must match nothing"
    assert pick_port(ports + [("COM3", "Lierda At Port")]) == "COM3"
    # Case and vendor spelling must not decide whether a board is found.
    assert pick_port([("COM4", "lierda at port")]) == "COM4"
    assert pick_port([("COM5", "Lierda QDLoade Port")]) is None, \
        "the download port is not the AT port"

    log, png = Path("out/x.log"), Path("out/x.png")
    first = capture_command("COM3", log, 30, False)
    assert "AT+SCRSHOT=2" in first and "AT+SCRSHOT=1" not in first, first
    assert capture_at("tetris") == "AT+SCRSHOT=2"
    assert capture_command("COM3", log, 30, True).count("AT+SCRSHOT=1") == 1
    assert "--port" in first and "COM3" in first
    assert "--until" in first and SCRSHOT_TRAILER in first, first
    waited = wait_command("COM3", log, 30, "UI READY")
    assert "--until" in waited and "UI READY" in waited, waited
    assert "--at" not in waited, waited
    assert marker_arrived("boot\nUI READY\n", "UI READY")
    assert not marker_arrived("boot\n", "UI READY")
    assert decode_command(log, png)[1].endswith("shot.py")
    assert compare_command(png, Path("b.ppm"))[1].endswith("compare_device.py")
    assert "time" in SCREENS and "mp3" in SCREENS

    # The window has to cover the wire time of the resolution it is used for. A full
    # frame is ~420 KB at 11520 bytes/s, so the old single default of 30 s could not
    # finish one: it would truncate every --full capture.
    assert round(wire_seconds(True)) == 37, wire_seconds(True)
    assert round(wire_seconds(False)) == 9, wire_seconds(False)
    for full in (False, True):
        assert default_seconds(full) > wire_seconds(full) * 2, (full, default_seconds(full))
    assert wire_seconds(True) > 30.0, "the full frame cannot fit in a 30 s window"

    complete = ("SHOT v1 2 3 4\n"
                "SHOT 0 2 0000 0000000000\n"
                "SHOT 1 2 0000 0000000000\n"
                "SHOT 2 2 0000 0000000000\n"
                "SHOT END 3\n")
    ok, detail = log_complete(complete)
    assert ok, detail
    ok, detail = log_complete(complete.replace("SHOT END 3\n", ""))
    assert not ok and "no SHOT END" in detail, detail
    ok, detail = log_complete(complete.replace("SHOT END 3", "SHOT END 9"))
    assert not ok and "header says" in detail, detail
    ok, detail = log_complete("boot log only\n")
    assert not ok and "no SHOT v1" in detail, detail

    # --all replays nothing: one log is one capture, so the combination is refused
    # before a port is looked for (this must not touch the machine).
    quiet = io.StringIO()
    with contextlib.redirect_stderr(quiet), contextlib.redirect_stdout(quiet):
        assert main(["--all", "--log", "x.log"]) == 2
    assert "cannot serve --all" in quiet.getvalue(), quiet.getvalue()

    # --wait-marker is a serial thing: a replay or a rehearsal has no port to wait on,
    # and pretending to wait there would be a silent no-op.
    quiet = io.StringIO()
    with contextlib.redirect_stderr(quiet), contextlib.redirect_stdout(quiet):
        assert main(["--screen", "time", "--log", "x.log", "--wait-marker", "X"]) == 2
    assert "--wait-marker needs a live serial capture" in quiet.getvalue(), quiet.getvalue()
    quiet = io.StringIO()
    with contextlib.redirect_stderr(quiet), contextlib.redirect_stdout(quiet):
        assert main(["--screen", "time", "--rehearse", "--wait-marker", "X"]) == 2
    assert "--wait-marker needs a live serial capture" in quiet.getvalue(), quiet.getvalue()

    print("[device-capture] selftest ok")
    return 0


def verdict_line(text: str) -> str:
    """The comparison's own words, without its prefix."""
    detail = [line for line in text.splitlines() if line.startswith("[compare]")]
    return "; ".join(line.removeprefix("[compare] ").strip() for line in detail)


def rehearse_command(screen: str, log: Path, full: bool) -> list[str]:
    """The simulator runs the device's own encoder, so the log has the device format."""
    if screen in DEMO_PAGES:
        # The demo scene has no --emit-shot (it renders to --snapshot), so there is no
        # encoder to rehearse with. Say that instead of failing on a missing scene.
        return None
    else:
        command = [str(SIM_DIR / "build" / "sim.exe"), "--headless", "--scene", "app",
                   "--screen", screen, "--frames", "20", "--emit-shot", str(log)]
    command += ["--shot-scale", "1" if full else "2"]
    return command


def rehearse_unavailable(screen: str) -> str:
    return ("rehearsal is not available for a demo page: the demo scene renders to "
            "--snapshot and has no --emit-shot, so there is no device encoder to replay. "
            "%s needs a board." % screen)


def at_answers(port: str, seconds: float) -> bool:
    """True when the board replies to a plain AT inside a short window."""
    probe = tempfile.mktemp(suffix=".log")
    try:
        completed = subprocess.run(
            [sys.executable, str(FLASH_CLI / "capture_log.py"), "--port", port,
             "--at", "AT", "--seconds", "%.0f" % max(6.0, min(seconds, 12.0)),
             "--out", probe],
            capture_output=True, text=True)
        text = Path(probe).read_text(encoding="utf-8", errors="replace") if Path(probe).is_file() else ""
        return ("OK" in text) or ("AT" in text and completed.returncode == 0)
    finally:
        Path(probe).unlink(missing_ok=True)


def capture_screen(args, screen: str, port: str | None) -> tuple[int, str]:
    """One screen through the whole chain. Returns (exit code, one-line detail).

    Nothing is printed here except failures: --all needs a clean table, and a single
    screen wants exactly one line of verdict.
    """
    baseline = baseline_for(screen)
    policy = policy_for(screen)
    if baseline is None and policy.get("mode") != "reference":
        return 2, (f"no baseline for {screen!r}: known app screens are "
                   f"{', '.join(SCREENS)} and demo pages are {', '.join(DEMO_PAGES)}")
    args.work.mkdir(parents=True, exist_ok=True)
    log = args.work / f"{screen}.log"
    png = args.work / f"{screen}.png"

    try:
        if args.log is not None:
            source = args.log
            if not source.is_file():
                return 2, f"no log at {source}"
        elif args.rehearse:
            command = rehearse_command(screen, log, args.full)
            if command is None:
                return 2, rehearse_unavailable(screen)
            run(command, "rehearse")
            source = log
        else:
            if args.wait_marker is not None:
                # Attribution: a marker that never showed means the page was not up,
                # so no frame is asked for.  Reading the log rather than the exit code
                # is deliberate - capture_log returns non-zero on its own window
                # timeout, and the marker in the file is the fact that matters.
                wait_log = args.work / f"{screen}.wait.log"
                completed = subprocess.run(
                    wait_command(port, wait_log, args.seconds, args.wait_marker),
                    capture_output=True, text=True, timeout=args.seconds + 120.0)
                arrived = (wait_log.read_text(encoding="utf-8", errors="replace")
                           if wait_log.is_file() else "")
                if not marker_arrived(arrived, args.wait_marker):
                    return 2, (f"waited for '{args.wait_marker}' and did not see it "
                               f"(capture exited {completed.returncode}, "
                               f"{len(arrived)} bytes): the page was not up, so no "
                               f"frame was requested")
            # Before asking for a frame, prove the port answers plain AT. AT+SCRSHOT makes
            # the firmware draw and then emit ~105 KB synchronously from the AT task, so
            # sending it to a port that is already wedged pushes the board further in and
            # costs a physical replug (2026-12-07, twice). A wedged port answers nothing,
            # and that is the case to refuse.
            if not at_answers(port, args.seconds):
                return 2, ("the AT port does not answer a plain AT within the window: it is "
                           "wedged, not busy. Replug the board, then retry - AT+SCRSHOT was "
                           "not sent")
            # capture_log appends: a second capture into the same work directory produced
            # a log holding two frames (2026-12-07), which decodes as one garbled picture.
            log.unlink(missing_ok=True)
            run(capture_command(port, log, args.seconds, args.full, screen), "capture",
                args.seconds)
            if not log.is_file() or log.stat().st_size == 0:
                # A zero-byte log is a failed capture, never evidence (lsdk-serial-log).
                return 2, "capture wrote no bytes: failed, not passed"
            source = log

        # A truncated capture is not evidence. shot.py tolerates a missing SHOT END
        # (it warns and writes what it has), which is right for a human looking at
        # a picture and wrong here: the comparison would report a device difference
        # that is really a capture window that closed too early.
        complete, detail = log_complete(source.read_text(encoding="utf-8", errors="replace"))
        if not complete:
            return 2, (f"{source.name} ({source.stat().st_size} bytes): {detail}: "
                       f"truncated capture, not compared")

        run(decode_command(source, png), "decode")

        if policy.get("mode") == "reference":
            sane, detail = frame_is_sane(png)
            if not sane:
                return 2, ("reference frame is not a picture: %s" % detail)
            return 0, ("reference (no host baseline comparison: %s) - frame %s"
                       % (policy.get("why", "host cannot build this page"), detail))

        verdict = run(compare_command(
            png, baseline, float(policy.get("tolerance_percent", 0.0))), "compare")
    except CaptureError as error:
        return 1, str(error)
    return 0, verdict_line(verdict)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="capture a device frame and compare it")
    parser.add_argument("--screen", default="time",
                        help="an app screen (%s) or a demo page (%s)"
                             % (", ".join(SCREENS), ", ".join(DEMO_PAGES)))
    parser.add_argument("--all", action="store_true",
                        help="every screen in one run, with a summary table")
    parser.add_argument("--port", default=None,
                        help="override the port; by default the one described as "
                             "'Lierda At Port' is used")
    parser.add_argument("--seconds", type=float, default=None,
                        help="capture window; default 30 s for a half frame and 90 s "
                             "for a full one, because the frame alone takes ~9 s and "
                             "~37 s on the wire at 115200")
    parser.add_argument("--full", action="store_true",
                        help="AT+SCRSHOT=1: full resolution, about 420 KB of log")
    parser.add_argument("--log", type=Path, default=None,
                        help="replay an existing capture: skip the serial step")
    parser.add_argument("--rehearse", action="store_true",
                        help="produce the log with the simulator's own encoder and "
                             "run the rest of the chain on it (no board needed)")
    parser.add_argument("--work", type=Path, default=SIM_DIR / "out" / "device")
    parser.add_argument("--wait-marker", default=None, metavar="TEXT",
                        help="capture passively until this text appears (the page's "
                             "ready line), then send AT+SCRSHOT; live serial only")
    parser.add_argument("--skip-missing-port", action="store_true",
                        help="exit 0 with an explicit note when no board is attached")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()

    if args.all and args.log is not None:
        # One log holds one capture; six screens cannot come out of it.
        print("[device-capture] --log replays a single capture: it cannot serve --all",
              file=sys.stderr)
        return 2

    if args.wait_marker is not None and (args.log is not None or args.rehearse):
        print("[device-capture] --wait-marker needs a live serial capture: --log and "
              "--rehearse have no port to wait on", file=sys.stderr)
        return 2

    if args.seconds is None:
        args.seconds = default_seconds(args.full)

    # Port discovery happens once, before any capture: six screens must not each
    # rediscover that the board is absent.
    port = None
    if args.log is None and not args.rehearse:
        port = args.port or pick_port(list_ports())
        if port is None:
            message = (f"no port described as '{AT_PORT_MARKER}': the board is not attached")
            if args.skip_missing_port:
                print(f"[device-capture] {message}: SKIPPED, no frame captured")
                return 0
            print(f"[device-capture] {message}", file=sys.stderr)
            return 2

    screens = SCREENS if args.all else (args.screen,)
    results: list[tuple[str, int, str]] = []
    for screen in screens:
        code, detail = capture_screen(args, screen, port)
        if code == 2:
            # An environment problem is not worth spending the other five captures on.
            print(f"[device-capture] {screen}: {detail}", file=sys.stderr)
            return 2
        results.append((screen, code, detail))

    if not args.all:
        _screen, code, detail = results[0]
        stream = sys.stdout if code == 0 else sys.stderr
        print(f"[device-capture] {results[0][0]}: {detail}", file=stream)
        return code

    width = max(len(screen) for screen in screens)
    print(f"[device-capture] {'screen'.ljust(width)}  verdict")
    for screen, code, detail in results:
        print(f"[device-capture] {screen.ljust(width)}  {detail}")
    failed = [screen for screen, code, _detail in results if code]
    if failed:
        print(f"[device-capture] {len(failed)} of {len(results)} screen(s) did not match: "
              f"{', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"[device-capture] {len(results)} screen(s): same")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
