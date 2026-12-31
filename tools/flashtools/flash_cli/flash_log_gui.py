#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lierda 烧录 + 串口日志抓取 —— 图形界面工具。

点「开始」：下载用户选择的 .binpkg（调用 flash.py，抗 QDLoader 窗口期），
烧录完成后自动打开 AT 串口，持续抓取并**保存**日志到 logs/ 目录；点「结束」：
停止抓取并收尾。

设计要点
--------
- 烧录与抓日志都在后台线程执行，Tk 主线程只负责刷新界面，界面不卡死。
- 烧录复用 tools/flashtools/flash_cli/flash.py（pkg2img 先行，规避下载窗口期）；
  输出实时流到界面与 burn 日志文件。
- 抓日志复用 capture_log 的重连策略：模块复位后 USB 会重新枚举，串口短暂消失，
  抓取循环会自动重开；抓到的字节实时写盘并显示。
- 「仅抓日志（跳过烧录）」勾选后不烧录，直接进入抓日志阶段，方便重复看日志。

用法
----
    python tools/flashtools/flash_cli/flash_log_gui.py

依赖：pyserial（烧录与串口均需要）、tkinter（Python 自带）。
"""

import os
import queue
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

try:
    import serial
    import serial.tools.list_ports as list_ports
except ImportError:  # pragma: no cover - reported in the GUI on start
    serial = None
    list_ports = None

AT_PORT_NAME = "Lierda At Port"
LOG_PORT_NAME = "Lierda Log Port"
AUTO = "<自动检测>"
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
try:
    import qdport
except ImportError:  # 独立打包时容易漏带这个文件
    sys.exit("ERROR: 缺少同目录的 qdport.py（下载口描述匹配模块），"
             "请确认它与本脚本在同一目录。")

REPO_ROOT = flash_log_root(SCRIPT_DIR)
DEFAULT_PKG = (REPO_ROOT / "gccout" / "L_CT4IT02_1698W" /
               "L_CT4IT02_1698W_NT26F9D0_01.binpkg")
LOGS_DIR = REPO_ROOT / "logs"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text):
    return ANSI_RE.sub("", text)


def list_ports_with_desc():
    if list_ports is None:
        return []
    result = []
    for port in sorted(list_ports.comports(), key=lambda p: p.device):
        result.append((port.device, port.description or ""))
    return result


def find_port(name):
    if list_ports is None:
        return None
    for port in list_ports.comports():
        if name in (port.description or ""):
            return port.device
    return None


class SessionThread(threading.Thread):
    """Runs one burn-then-capture session; pushes messages to `q`."""

    def __init__(self, q, pkg, burn_type, erase, skip_burn, at_port,
                 baud, auto_stop):
        super().__init__(daemon=True)
        self.q = q
        self.pkg = pkg
        self.burn_type = burn_type
        self.erase = erase
        self.skip_burn = skip_burn
        self.at_port = at_port
        self.baud = baud
        self.auto_stop = auto_stop
        self._stop = threading.Event()
        self._at_queue = queue.Queue()
        self._proc = None
        self._ser = None

    # ---- helpers ---------------------------------------------------------
    def _emit(self, text):
        self.q.put(("log", text))

    def _phase(self, name):
        self.q.put(("phase", name))

    def _run_burn(self):
        if self._stop.is_set():
            self._emit("\n[burn] cancelled before flash.py started\n")
            return False
        at_port = self.at_port if self.at_port and self.at_port != AUTO else None
        cmd = build_flash_command(
            sys.executable, FLASH_PY, self.pkg, self.burn_type,
            erase=self.erase, at_port=at_port)

        self._emit(f"[burn] $ {' '.join(cmd)}\n")
        try:
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except OSError as exc:
            self._emit(f"[burn] cannot start flash.py: {exc}\n")
            return False
        for raw in self._proc.stdout:
            if self._stop.is_set():
                self._proc.terminate()
                break
            line = strip_ansi(raw)
            self._emit(line)
        rc = self._proc.wait()
        if self._stop.is_set():
            self._emit("\n[burn] 已由用户中断\n")
            return False
        self._emit(f"\n[burn] exit code: {rc}\n")
        return rc == 0

    def _open_serial(self):
        """Open the AT port; tolerate USB re-enumeration after burn."""
        deadline = time.time() + 40
        port = self.at_port if self.at_port and self.at_port != AUTO else None
        while time.time() < deadline and not self._stop.is_set():
            if not port:
                port = find_port(AT_PORT_NAME)
            if port:
                try:
                    ser = serial.Serial(port, self.baud, timeout=0.1)
                    self.q.put(("log", f"[serial] opened {port} @ {self.baud}\n"))
                    return ser, port
                except serial.SerialException:
                    port = None
            time.sleep(REOPEN_DELAY)
        return None, port

    def _run_capture(self):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        out_path = LOGS_DIR / f"serial_{stamp}.log"
        out = open(out_path, "ab", buffering=0)
        header = (f"# session {stamp}  port=self.at_port={self.at_port} "
                  f"baud={self.baud}\n").encode()
        out.write(header)
        self.q.put(("log", f"[serial] 保存到 {out_path}\n"))

        ser, port = self._open_serial()
        if ser is None:
            out.close()
            self.q.put(("log", "[serial] 未找到 AT 串口（Lierda At Port）\n"))
            return out_path, 0
        self._ser = ser

        start = time.time()
        bytes_written = 0
        while not self._stop.is_set():
            if self.auto_stop > 0 and time.time() - start >= self.auto_stop:
                break
            # pending AT commands
            try:
                while True:
                    cmd = self._at_queue.get_nowait()
                    ser.write((cmd + "\r\n").encode())
                    self.q.put(("log", f"[serial] AT> {cmd}\n"))
            except queue.Empty:
                pass
            try:
                chunk = ser.read(ser.in_waiting or 1)
                if chunk:
                    out.write(chunk)
                    bytes_written += len(chunk)
                    self.q.put(("serial", chunk.decode("utf-8", "replace")))
            except serial.SerialException:
                # port vanished (re-enumeration); reopen
                self.q.put(("log", "[serial] port lost, reopening...\n"))
                try:
                    ser.close()
                except Exception:
                    pass
                self._ser = None
                ser, port = self._open_serial()
                if ser is None:
                    self.q.put(("log", "[serial] reopen failed, stopping\n"))
                    break
                self._ser = ser
                start = time.time()

        try:
            ser.close()
        except Exception:
            pass
        self._ser = None
        out.close()
        self.q.put(("log", f"[serial] 已停止，本次共 {bytes_written} 字节，保存于 {out_path}\n"))
        return out_path, bytes_written

    # ---- main ------------------------------------------------------------
    def run(self):
        burn_ok = True
        if not self.skip_burn:
            self._phase("burning")
            self._emit(f"[burn] 开始烧录: {self.pkg}\n")
            burn_ok = self._run_burn()
            if not burn_ok:
                self._phase("idle")
                self.q.put(("done", "烧录失败，未进入抓日志阶段"))
                return

        self._phase("capturing")
        out_path, nbytes = self._run_capture()
        self._phase("idle")
        self.q.put(("done", f"结束：抓取 {nbytes} 字节 -> {out_path}"))

    def stop(self):
        self._stop.set()
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
        # give the read loop a nudge so it exits quickly
        self._at_queue.put("")

    def send_at(self, cmd):
        self._at_queue.put(cmd)


class FlashLogApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Lierda 烧录 + 串口日志抓取")
        self.geometry("880x680")
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._q = queue.Queue()
        self._session = None
        self._pick_dir = None          # 记住上次选包所在目录

        self._build_ui()
        self._refresh_ports()
        self.after(100, self._poll_queue)

    # ---- UI --------------------------------------------------------------
    def _build_ui(self):
        pad = dict(padx=6, pady=4)

        # Row 0: package picker. 可直接填任意路径（绝对/相对、~ 与 %VAR%），
        # 也可用「浏览…」选择；提交时统一按 pkgpath 解析。
        frm = ttk.LabelFrame(self, text="固件包 (.binpkg) —— 可填任意路径")
        frm.pack(fill="x", **pad)
        self.pkg_var = tk.StringVar(
            value=str(DEFAULT_PKG) if DEFAULT_PKG.is_file() else "")
        ttk.Entry(frm, textvariable=self.pkg_var).pack(
            side="left", fill="x", expand=True, **pad)
        ttk.Button(frm, text="浏览…", command=self._pick_pkg).pack(
            side="left", **pad)

        # Row 1: burn options
        frm = ttk.LabelFrame(self, text="烧录选项")
        frm.pack(fill="x", **pad)
        self.burn_type = tk.StringVar(value="app")
        ttk.Radiobutton(frm, text="仅应用 (app)", value="app",
                        variable=self.burn_type).pack(side="left", **pad)
        ttk.Radiobutton(frm, text="全量 (full)", value="full",
                        variable=self.burn_type).pack(side="left", **pad)
        self.erase_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(frm, text="擦除分区 (erase)",
                        variable=self.erase_var).pack(side="left", **pad)
        self.skip_burn_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(frm, text="仅抓日志（跳过烧录）",
                        variable=self.skip_burn_var).pack(side="left", **pad)

        # Row 2: serial options
        frm = ttk.LabelFrame(self, text="串口")
        frm.pack(fill="x", **pad)
        ttk.Label(frm, text="AT 串口:").pack(side="left", **pad)
        self.port_var = tk.StringVar(value=AUTO)
        self.port_combo = ttk.Combobox(frm, textvariable=self.port_var,
                                       width=28, state="readonly")
        self.port_combo.pack(side="left", **pad)
        ttk.Button(frm, text="刷新", command=self._refresh_ports).pack(
            side="left", **pad)
        ttk.Label(frm, text="波特率:").pack(side="left", **pad)
        self.baud_var = tk.StringVar(value="115200")
        ttk.Combobox(frm, textvariable=self.baud_var, width=8,
                     values=("115200", "921600", "3000000"),
                     state="readonly").pack(side="left", **pad)
        ttk.Label(frm, text="自动停止(秒,0=手动):").pack(side="left", **pad)
        self.auto_stop_var = tk.StringVar(value="0")
        ttk.Entry(frm, textvariable=self.auto_stop_var,
                  width=6).pack(side="left", **pad)

        # Row 3: control buttons
        frm = ttk.Frame(self)
        frm.pack(fill="x", **pad)
        self.start_btn = ttk.Button(frm, text="开始", command=self._on_start)
        self.start_btn.pack(side="left", **pad)
        self.stop_btn = ttk.Button(frm, text="结束", command=self._on_stop,
                                   state="disabled")
        self.stop_btn.pack(side="left", **pad)
        self.status_var = tk.StringVar(value="空闲")
        ttk.Label(frm, textvariable=self.status_var).pack(
            side="left", **pad)
        self.progress = ttk.Progressbar(frm, mode="indeterminate", length=160)
        self.progress.pack(side="right", **pad)

        # Row 4: log view
        frm = ttk.LabelFrame(self, text="日志输出（烧录过程 + 串口数据）")
        frm.pack(fill="both", expand=True, **pad)
        self.log_view = scrolledtext.ScrolledText(frm, wrap="none", height=20)
        self.log_view.pack(fill="both", expand=True)

        # Row 5: AT command input
        frm = ttk.Frame(self)
        frm.pack(fill="x", **pad)
        ttk.Label(frm, text="AT 命令:").pack(side="left", **pad)
        self.at_cmd_var = tk.StringVar()
        self.at_entry = ttk.Entry(frm, textvariable=self.at_cmd_var)
        self.at_entry.pack(side="left", fill="x", expand=True, **pad)
        self.at_entry.bind("<Return>", lambda e: self._on_send_at())
        ttk.Button(frm, text="发送", command=self._on_send_at).pack(
            side="left", **pad)

    def _append_log(self, text):
        self.log_view.insert("end", text)
        self.log_view.see("end")

    def _refresh_ports(self):
        ports = list_ports_with_desc()
        options = [AUTO]
        for dev, desc in ports:
            tag = ""
            if AT_PORT_NAME in desc:
                tag = "  <- AT"
            elif LOG_PORT_NAME in desc:
                tag = "  <- Log"
            elif qdport.matches(desc):
                tag = "  <- QDLoader"
            options.append(f"{dev} | {desc}{tag}")
        self.port_combo["values"] = options
        if self.port_var.get() == "":
            self.port_var.set(AUTO)

    # ---- callbacks -------------------------------------------------------
    def _pick_pkg(self):
        # 起始目录：优先上次选择的位置，其次仓库 gccout/，最后用户主目录。
        start = self._pick_dir or REPO_ROOT / "gccout"
        if not Path(start).is_dir():
            start = Path.home()
        path = filedialog.askopenfilename(
            title="选择 .binpkg",
            initialdir=str(start),
            filetypes=[("binpkg", "*.binpkg"), ("all", "*.*")])
        if path:
            self.pkg_var.set(path)
            self._pick_dir = str(Path(path).parent)

    def _selected_port(self):
        val = self.port_var.get()
        if val == AUTO:
            return AUTO
        # value looks like "COM34 | Lierda At Port (COM34)"
        return val.split()[0]

    def _on_start(self):
        if self._session and self._session.is_alive():
            return
        pkg = self.pkg_var.get().strip()
        skip = self.skip_burn_var.get()
        if not skip:
            if not pkg:
                messagebox.showerror("错误", "请先选择 .binpkg 文件")
                return
            try:
                pkg, src = resolve_pkg_path(pkg, cwd=Path.cwd(), repo_root=REPO_ROOT)
            except PkgPathError as exc:
                messagebox.showerror("错误", str(exc))
                return
            self.pkg_var.set(str(pkg))       # 回填解析后的绝对路径，便于复核
            self._append_log(f"[gui] 固件包: {pkg}  (来源: {SOURCE_LABEL.get(src, src)})\n")
        try:
            baud = int(self.baud_var.get())
        except ValueError:
            messagebox.showerror("错误", "波特率必须是数字")
            return
        try:
            auto_stop = float(self.auto_stop_var.get())
        except ValueError:
            messagebox.showerror("错误", "自动停止秒数必须是数字")
            return
        if serial is None:
            messagebox.showerror("错误", "未安装 pyserial，请先: python -m pip install pyserial")
            return

        self._append_log("=" * 70 + "\n")
        self._append_log(f"[gui] 开始会话  pkg={pkg or '(跳过烧录)'} "
                         f"type={self.burn_type.get()} erase={self.erase_var.get()}\n")

        self._session = SessionThread(
            self._q, pkg, self.burn_type.get(), self.erase_var.get(), skip,
            self._selected_port(), baud, auto_stop)
        self._session.start()
        self._set_running(True)

    def _on_stop(self):
        if self._session and self._session.is_alive():
            self._append_log("[gui] 收到结束请求，正在停止…\n")
            self._session.stop()
        else:
            self._set_running(False)

    def _on_send_at(self):
        cmd = self.at_cmd_var.get().strip()
        if not cmd:
            return
        if self._session and self._session.is_alive():
            self._session.send_at(cmd)
            self._append_log(f"[gui] AT> {cmd}\n")
        self.at_cmd_var.set("")

    def _set_running(self, running):
        self.start_btn.config(state="disabled" if running else "normal")
        self.stop_btn.config(state="normal" if running else "disabled")
        if running:
            self.progress.start(12)
        else:
            self.progress.stop()

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self._q.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                elif kind == "serial":
                    self._append_log(payload)
                elif kind == "phase":
                    self.status_var.set(
                        {"burning": "正在烧录…",
                         "capturing": "正在抓日志…",
                         "idle": "空闲"}.get(payload, payload))
                elif kind == "done":
                    self._append_log(f"[gui] {payload}\n")
                    self._set_running(False)
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def _on_close(self):
        if self._session and self._session.is_alive():
            self._session.stop()
        self.destroy()


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Lierda 烧录 + 日志抓取 GUI")
    parser.add_argument("--selftest", action="store_true",
                        help="创建窗口后立即退出（用于验证环境）")
    args = parser.parse_args()

    if serial is None:
        print("ERROR: pyserial not found, please run: python -m pip install pyserial")
        sys.exit(1)

    app = FlashLogApp()
    if args.selftest:
        app.after(200, app.destroy)
    app.mainloop()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
