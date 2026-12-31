#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""烧录 + 串口日志抓取 —— 命令行一键脚本。

启动后：先下载 `.binpkg` 到模组（复用 flash.py，抗 QDLoader 窗口期），
烧录完成后自动打开 AT 串口持续抓取，并把日志保存为 `yymmddhhmmss_<测试主题>.log`。
按 Ctrl+C（CLI 结束）即停止抓取并收尾。

默认固件包
----------
若未用 `--pkg` 指定，自动取 `gccout/` 下**最新**编译输出的 `.binpkg`（排除
`*_base.binpkg` 底包）；用 `--pkg` 可覆盖默认选择。

`--pkg` 的路径解析
------------------
`--pkg` 可以是**任意位置**的 `.binpkg`（不必在仓库内），支持绝对路径、相对路径、
`~` 与 `%VAR%`/`$VAR`。相对路径先按**当前目录**解析；当前目录没有时再按**仓库根**
解析，因此在任意子目录里都能写 `--pkg gccout/<工程>/<...>.binpkg`。
脚本内只解析一次，交给 `flash.py` 的始终是折叠过 `..` 的绝对路径
（它还以 `cwd=<仓库根>` 运行，见 `pkgpath.py` 的说明）。

日志文件名
----------
`yymmddhhmmss_<主题>.log`，`yymmddhhmmss` 为两位年+月+日+时+分+秒（如 `261015123903`）。
主题优先取 `--topic`，缺省时从固件包文件名推导（去掉 `_01` 等版本后缀）。

用法
----
    python tools/flashtools/flash_cli/flash_log_cli.py [--pkg FILE] [--topic 主题]
        [--type app|full] [--erase] [--skip-burn] [--port COMx] [--at-port COMx]
        [--baud 115200] [--seconds 0] [--out-dir logs] [--reset]

    # 指定任意位置的固件包（绝对路径 / 相对路径 / ~ 与 %VAR% 均可）
    python tools/flashtools/flash_cli/flash_log_cli.py --pkg %USERPROFILE%/build/my_fw.binpkg
    python tools/flashtools/flash_cli/flash_log_cli.py --pkg ../out/new.binpkg
    python tools/flashtools/flash_cli/flash_log_cli.py --pkg gccout/<工程>/<...>.binpkg

    # 只抓日志（已烧录过）：加 --skip-burn
    python tools/flashtools/flash_cli/flash_log_cli.py --skip-burn --seconds 30

    # 抓完整开机日志：加 --reset（先发 AT+ECRST=delay,650 让模组复位，
    # 等 USB 重枚举后自动重开口继续抓，可拿到从启动到应用跑起来的过程）
    python tools/flashtools/flash_cli/flash_log_cli.py --skip-burn --reset --seconds 30

依赖：pyserial（烧录与串口均需要）。
"""

import argparse
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    import serial
    import serial.tools.list_ports as list_ports
except ImportError:
    sys.exit("ERROR: pyserial not found, please run: python -m pip install pyserial")

AT_PORT_NAME = "Lierda At Port"
REOPEN_DELAY = 0.3

SCRIPT_DIR = Path(__file__).resolve().parent
FLASH_PY = SCRIPT_DIR / "flash.py"

sys.path.insert(0, str(SCRIPT_DIR))
try:
    from pkgpath import PkgPathError, SOURCE_LABEL, resolve_pkg_path
except ImportError:  # 独立打包时容易漏带这个文件
    sys.exit("ERROR: 缺少同目录的 pkgpath.py（固件包路径解析模块），"
             "请确认它与本脚本在同一目录。")
try:
    from flash_command import build_flash_command, flash_log_root
except ImportError:  # 独立打包时容易漏带这个文件
    sys.exit("ERROR: 缺少同目录的 flash_command.py（烧录命令映射模块），"
             "请确认它与本脚本在同一目录。")

REPO_ROOT = flash_log_root(SCRIPT_DIR)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
INVALID_FILENAME = re.compile(r'[\\/:*?"<>|\s]+')


def strip_ansi(text):
    return ANSI_RE.sub("", text)


def find_port(name):
    for port in list_ports.comports():
        if name in (port.description or ""):
            return port.device
    return None


def discover_pkg():
    """Return the newest non-base .binpkg under <REPO_ROOT>/gccout."""
    d = REPO_ROOT / "gccout"
    if not d.is_dir():
        return None, []
    pkgs = [p for p in d.rglob("*.binpkg")
            if not p.name.endswith("_base.binpkg")]
    pkgs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return (pkgs[0], pkgs) if pkgs else (None, pkgs)


def default_topic(pkg):
    stem = Path(pkg).stem
    stem = re.sub(r"_\d{2}$", "", stem)  # strip _01 style version suffix
    return stem or "test"


def sanitize_topic(topic):
    return INVALID_FILENAME.sub("_", topic).strip("_") or "test"


def log_filename(topic):
    stamp = datetime.now().strftime("%y%m%d%H%M%S")
    return f"{stamp}_{sanitize_topic(topic)}.log"


def run_burn(pkg, burn_type, erase, at_port):
    """Run the canonical flash.py CLI, streaming its output."""
    cmd = build_flash_command(sys.executable, FLASH_PY, pkg, burn_type,
                              erase=erase, at_port=at_port)

    print(f"[flash] $ {' '.join(cmd)}", flush=True)
    proc = subprocess.Popen(
        cmd, cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1)
    for raw in proc.stdout:
        sys.stdout.write(strip_ansi(raw))
        sys.stdout.flush()
    return proc.wait()


def open_serial(port, baud, deadline):
    """Open the AT port, tolerating USB re-enumeration after burn."""
    if port:
        try:
            ser = serial.Serial(port, baud, timeout=0.1)
            print(f"[flash] serial opened {port} @ {baud}", flush=True)
            return ser
        except serial.SerialException:
            print(f"[flash] 指定串口 {port} 打开失败，转入自动探测", flush=True)
    while time.time() < deadline:
        detected = find_port(AT_PORT_NAME)
        if detected:
            try:
                ser = serial.Serial(detected, baud, timeout=0.1)
                print(f"[flash] serial opened {detected} @ {baud}", flush=True)
                return ser
            except serial.SerialException:
                pass
        time.sleep(REOPEN_DELAY)
    return None


def capture_until_stop(ser, out, port, baud, seconds):
    """Read the port, write to `out`, until Ctrl+C / timeout / port loss."""
    deadline = None if seconds <= 0 else time.time() + seconds
    bytes_written = 0
    while deadline is None or time.time() < deadline:
        try:
            chunk = ser.read(ser.in_waiting or 1)
        except serial.SerialException:
            print("\n[flash] port lost (USB re-enumeration), reopening...", flush=True)
            try:
                ser.close()
            except Exception:
                pass
            ser = open_serial(port, baud, time.time() + 40)
            if ser is None:
                print("[flash] reopen failed, stopping", flush=True)
                break
            deadline = None if seconds <= 0 else time.time() + seconds
            continue
        if chunk:
            out.write(chunk)
            bytes_written += len(chunk)
            sys.stdout.write(chunk.decode("utf-8", "replace"))
            sys.stdout.flush()
    return bytes_written


def main(argv=None):
    parser = argparse.ArgumentParser(description="烧录 + 串口日志抓取（CLI）")
    parser.add_argument("--pkg",
                        help="固件包路径，可指向任意目录（默认: gccout/ 下最新编译"
                             "输出的 .binpkg）。支持绝对/相对路径与 ~、%%VAR%%；"
                             "相对路径先按当前目录解析，再按仓库根解析")
    parser.add_argument("--topic", help="测试主题，写入日志文件名 yymmddhhmmss_<topic>.log")
    parser.add_argument("--type", choices=("app", "full"), default="app",
                        help="烧录类型（默认 app）")
    parser.add_argument("--erase", action="store_true", help="烧录前擦除分区")
    parser.add_argument("--skip-burn", action="store_true",
                        help="跳过烧录，直接抓日志")
    parser.add_argument("--port", help="旧参数，烧录仍自动选下载口；"
                                      "指定 QDL 恢复请用 flash.py --resume-qdl")
    parser.add_argument("--at-port", help="AT 串口（默认自动探测 Lierda At Port）")
    parser.add_argument("--baud", type=int, default=115200, help="波特率（默认 115200）")
    parser.add_argument("--seconds", type=float, default=0.0,
                        help="自动停止秒数，0 表示直到 Ctrl+C（默认 0）")
    parser.add_argument("--out-dir", default="logs", help="日志输出目录（默认 logs）")
    parser.add_argument("--reset", action="store_true",
                        help="抓日志前先发 AT+ECRST=delay,650 让模组复位，"
                             " 用于获取完整开机日志（口会重枚举，"
                             " 自动等口重现后继续）")
    args = parser.parse_args(argv)

    pkg = None
    pkg_source = None
    if args.pkg:
        try:
            pkg, pkg_source = resolve_pkg_path(args.pkg, cwd=Path.cwd(),
                                               repo_root=REPO_ROOT)
        except PkgPathError as exc:
            sys.exit(f"ERROR: {exc}")
    elif not args.skip_burn:
        pkg, _ = discover_pkg()
        if pkg is None:
            sys.exit("ERROR: 未指定 --pkg，且 gccout/ 下没有可用的 .binpkg。\n"
                     "请先编译，或用 --pkg 指定固件包路径。")
        pkg_source = "gccout"

    topic = args.topic or (default_topic(pkg) if pkg else "capture")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / log_filename(topic)

    print(f"[flash] 固件包 : {pkg or '(跳过烧录)'}"
          + (f"   (来源: {SOURCE_LABEL.get(pkg_source, pkg_source)})"
             if pkg and pkg_source else ""), flush=True)
    print(f"[flash] 主题   : {topic}", flush=True)
    print(f"[flash] 日志文件: {out_path.resolve()}", flush=True)

    # ---- burn ---------------------------------------------------------------
    if not args.skip_burn:
        if args.port:
            print("[flash] --port 不改变自动烧录流程；"
                  "如需指定下载口恢复，请用 flash.py --port COMx --resume-qdl",
                  flush=True)
        print(f"[flash] 开始烧录 ({args.type})...", flush=True)
        try:
            rc = run_burn(pkg, args.type, args.erase, args.at_port)
        except KeyboardInterrupt:
            print("\n[flash] 烧录已由用户中断", flush=True)
            sys.exit(130)
        except OSError as exc:
            print(f"[flash] cannot start flash.py: {exc}", flush=True)
            sys.exit(2)
        if rc != 0:
            sys.exit(f"ERROR: 烧录失败，exit code {rc}，未进入抓日志阶段")

    # ---- capture ------------------------------------------------------------
    out = open(out_path, "ab", buffering=0)
    out.write((f"# flash_log_cli  {datetime.now().isoformat()}\n"
               f"# pkg={pkg or '(skip-burn)'}  topic={topic}  "
               f"type={args.type}  baud={args.baud}\n").encode())

    # ---- optional reset (boot-log capture) --------------------------------
    if args.reset:
        ser = open_serial(args.at_port, args.baud, time.time() + 40)
        if ser is None:
            out.close()
            sys.exit("ERROR: 未找到 AT 串口（Lierda At Port），"
                     "无法发送复位命令")
        try:
            ser.write(b"AT+ECRST=delay,650\r\n")
            time.sleep(0.4)
            ser.read(4096)  # drain the OK / echo
            print("[flash] 复位命令已发送，等待模组重启"
                  "（USB 重枚举，口一般几秒后重现）...",
                  flush=True)
        except serial.SerialException as exc:
            print(f"[flash] 复位命令发送失败: {exc}（继续抓日志）",
                  flush=True)
        finally:
            try:
                ser.close()
            except Exception:
                pass

    print("[flash] 开始抓日志，Ctrl+C 结束…", flush=True)
    deadline = time.time() + 40
    ser = open_serial(args.at_port, args.baud, deadline)
    if ser is None:
        out.close()
        sys.exit("ERROR: 未找到 AT 串口（Lierda At Port）")

    try:
        bytes_written = capture_until_stop(ser, out, args.at_port, args.baud, args.seconds)
    except KeyboardInterrupt:
        bytes_written = 0
        print("\n[flash] 收到结束信号，正在停止…", flush=True)
    finally:
        try:
            ser.close()
        except Exception:
            pass
        out.close()

    print(f"[flash] 已停止，本次约 {bytes_written} 字节，保存于 {out_path.resolve()}",
          flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
