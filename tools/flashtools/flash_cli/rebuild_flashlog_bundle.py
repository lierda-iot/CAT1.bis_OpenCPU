"""Refresh the standalone flash-log scripts while preserving its payload."""

from copy import copy
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


HERE = Path(__file__).resolve().parent
ARCHIVE = HERE / "flashlog_standalone_20261016.zip"
PREFIX = "flashlog_standalone/tools/flashtools/"
GUIDE = "flashlog_standalone/使用说明.md"
SCRIPTS = (
    "flash.py", "flash_command.py", "flash_log_cli.py", "flash_log_gui.py",
    "pkgpath.py", "pkgversion.py", "qdport.py", "capture_log.py", "line_until.py",
)
RETIRED = (PREFIX + "burn_sequence.py", "flash_log_cli.py")


def main():
    replacements = {
        PREFIX + name: (HERE / name).read_text(encoding="utf-8").encode("utf-8")
        for name in SCRIPTS
    }
    replacements[GUIDE] = (HERE / "FLASHLOG_STANDALONE.md").read_text(
        encoding="utf-8").encode("utf-8")
    with TemporaryDirectory(prefix="flashlog-", dir=HERE) as temp:
        candidate = Path(temp) / ARCHIVE.name
        with ZipFile(ARCHIVE) as source, ZipFile(candidate, "w", ZIP_DEFLATED) as target:
            preserved = [item for item in source.infolist()
                         if item.filename not in replacements and item.filename not in RETIRED]
            if not any(item.filename.startswith(PREFIX + "FlashToolCLI_V")
                       and PurePosixPath(item.filename).name == "FlashToolCLI.exe"
                       for item in preserved):
                raise RuntimeError("standalone archive is missing FlashToolCLI.exe")
            for item in preserved:
                target.writestr(copy(item), source.read(item))
            for name, data in replacements.items():
                entry = ZipInfo(name)
                entry.compress_type = ZIP_DEFLATED
                target.writestr(entry, data)

        with ZipFile(ARCHIVE) as source, ZipFile(candidate) as target:
            if len(set(target.namelist())) != len(target.namelist()):
                raise RuntimeError("standalone archive contains duplicate entries")
            for item in preserved:
                if source.read(item) != target.read(item.filename):
                    raise RuntimeError("standalone payload changed: " + item.filename)
        candidate.replace(ARCHIVE)
    print("Refreshed " + ARCHIVE.name)


if __name__ == "__main__":
    main()
