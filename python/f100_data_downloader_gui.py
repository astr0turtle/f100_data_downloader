#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
F100 Data Downloader - GUI

A Windows (or Linux/macOS) program that drives the "F100 Data Downloader"
Arduino sketch through its USB serial port, exactly as the Arduino serial
monitor does, but with buttons, tables and file export.

The Arduino still talks to the camera. This program only sends the sketch's
commands (g, d, m, s, e, r, f and the GUI helper commands b and w) and turns the
text it prints into tables and drop-downs.

Needs:  Python 3.10+, pyserial.   Build an .exe with build.bat (PyInstaller).

*
* SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
* Required Notice: Copyright (c) 2026 Luis Esteves (https://astroturtle.com)
*
* This software is licensed under the PolyForm Noncommercial License 1.0.0.
* You may use, copy, modify, and distribute this software for noncommercial
* purposes only. Commercial use is strictly prohibited.
*
* Full license text: https://polyformproject.org/licenses/noncommercial/1.0.0
*
"""

import csv
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

import serial
from serial.tools import list_ports

APP_TITLE = "F100 Data Downloader"
BAUD = 115200
MENU_MARK = "F100 Data Downloader Commands:"

# text the sketch prints when it waits for an answer
PROMPT_GET = "Any other input to cancels."
PROMPT_DELETE = "Type y and press Enter to confirm."
PROMPT_CHOICE = "Select 1 or 2 and press Enter."
PROMPT_CSM = "Enter the four custom settings bytes"

ROLL_RE = re.compile(r"^Roll (\d+)\tISO (.*)$")
ISO_AFTER_RE = re.compile(r"^\(ISO for roll (\d+): (\d+)\)$")
ROW_RE = re.compile(r"^\d+\t")
DONE_RE = re.compile(r"^Downloaded (\d+) rolls?, (\d+) frames?$")
COUNTER_RE = re.compile(r"^Camera Roll Counter: (\d+) rolls?$")
MEMORY_RE = re.compile(r"^Camera memory contains: (\d+) rolls? (\d+) frames?$")
SETTING_RE = re.compile(r"^(Record Shooting Data|Recording Mode|Memory Full Action)\.*:\s*(.+)$",
                        re.IGNORECASE)
SETTING_KEYS = {"record shooting data": "record", "recording mode": "recording",
                "memory full action": "memfull"}
# part of the sketch's error when a command needs Record Shooting Data
DISABLED_MARK = "because Record Shooting Data is disabled"
DISABLED_HINT = "Enable it under Shooting data settings on the Camera and memory tab."
CSM_BYTES_RE = re.compile(r"^Camera settings bytes: ([0-9A-Fa-f]{2}) ([0-9A-Fa-f]{2}) "
                          r"([0-9A-Fa-f]{2}) ([0-9A-Fa-f]{2})$")


# Lines the Log tab does not repeat: the command menu, the questions the program
# answers itself, and the roll data (it is shown in the Roll data table).
LOG_HIDE_PREFIXES = ("F100 Data Downloader Commands:", "Type s to", "Type t to", "Any other input",
                     "This will permanently delete", "Type y and press", "Set Recording Mode:",
                     "Set Memory Full Action:", "Record Shooting Data:", "Select 1 or 2",
                     "Enter the four custom settings bytes",
                     "Anything else cancels")
MENU_ITEM_RE = re.compile(r"^\s+[gdmserfc12]\s\s\S")      # menu items and the 1 / 2 choices


def log_worthy(line):
    """True if an Arduino line is an event worth showing in the Log tab."""
    text = line.strip()
    if not text or text.startswith(LOG_HIDE_PREFIXES) or MENU_ITEM_RE.match(line):
        return False
    return not (ROW_RE.match(line) or ISO_AFTER_RE.match(text) or text == "(no frames)")


class LogView:
    """Turns log events into the lines shown on the Log tab.

    Concise (the default): the program's own notes (they start with GUI) and the
    messages the Arduino prints. The commands sent, the menu, the questions the
    program answers itself and the roll data are left out.

    Full ("show everything"): all traffic with prefixes - TX for what was sent,
    RX for what was received, >> for the program's notes - and blank spacer
    lines that start with RX or TX. The ? the program sends to check that the
    sketch is there is never shown."""

    def __init__(self, full=False):
        self.full = full
        self.skip_header = False     # concise: the next Arduino line is a roll's column header
        self.last = None             # full: kind of the last line (RX, TX or >>)

    def lines(self, direction, text):
        """The [(line, tag)] to add for one event (direction: RX, TX or GUI)."""
        if direction == "TX" and text == "?":    # the connection check is not logged
            return []
        return self._full(direction, text) if self.full else self._concise(direction, text)

    def _concise(self, direction, text):
        if direction == "TX":
            return []
        if direction == "GUI":
            return [("GUI " + text, "GUI")]
        if ROLL_RE.match(text):
            self.skip_header = True
            return []
        if self.skip_header:
            self.skip_header = False
            return []
        if not log_worthy(text):
            return []
        return [(text, "ERR" if text.startswith(("ERROR", "WARNING")) else "")]

    def _full(self, direction, text):
        kind = ">>" if direction == "GUI" else direction
        if kind == ">>":
            text = "GUI " + text
        spacer = None
        if kind == ">>" and self.last in ("RX", "TX"):
            spacer = self.last
        elif kind == "TX" and text != "" and self.last in ("RX", ">>"):
            spacer = "RX" if self.last == "RX" else "TX"
        tag = {"TX": "TX", ">>": "GUI"}.get(kind, "ERR" if text.startswith(("ERROR", "WARNING")) else "")
        out = []
        if spacer:
            out.append(("%-3s " % spacer, "TX" if spacer == "TX" else ""))
        out.append(("%-3s %s" % (kind, text), tag))
        self.last = kind
        return out


ABOUT_TITLE = "F100 Data Downloader"
ABOUT_BODY = """This is a Windows/Linux/macOS program written in Python that provides an easy to use graphical interface for the f100_data_downloader_arduino.ino.
The Arduino sketch available here:
https://github.com/astr0turtle/f100_data_downloader/tree/main/arduino
Complete details on how to build a data cable, and create the Arduino circuit is available on my web page here:
https://www.astroturtle.com/arduino-data-downloader-for-the-nikon-f100-camera/
The Arduino sketch was written for the Arduino Pro Micro and must be loaded on to the device using the Arduino IDE for this program to function.
This Python program does not talk directly to the camera. It opens the Arduino’s USB serial port at 115200 baud (as the Arduino IDE Serial Monitor does), sends the sketch’s text commands, and turns the sketch outputs into tables, drop-downs and files.\n"""
ABOUT_LICENSE = """* SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
* Required Notice: Copyright (c) 2026 Luis Esteves (https://astroturtle.com)
*
* This software is licensed under the PolyForm Noncommercial License 1.0.0.
* You may use, copy, modify, and distribute this software for noncommercial
* purposes only. Commercial use is strictly prohibited.
*
* Full license text: https://polyformproject.org/licenses/noncommercial/1.0.0"""
URL_RE = re.compile(r"https://[^\s)]+")


def resource_path(name):
    """Path of a file shipped with the program (also inside the built .exe)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


# --------------------------------------------------------------------------
# The 22 custom settings: labels, options, and where they live in the 4 bytes.
# Everything here matches the Arduino sketch (and was checked on a real camera).
# --------------------------------------------------------------------------
ONOFF = [(0, "Disabled (initial setting)"), (1, "Enabled")]
ENABLED_FIRST = [(0, "Enabled (initial setting)"), (1, "Disabled")]

CSM_DEFS = {
    1: ("Automatic film rewind at the end of film roll", ONOFF),
    2: ("Change of steps of the exposure values",
        [(3, "1/3 steps (initial setting)"), (2, "1/2 steps"), (1, "1 steps")]),
    3: ("Bracketing order",
        [(0, "Center, Down, Up (initial setting)"), (1, "From negative value to positive value")]),
    4: ("Autofocus activated when shutter release button lightly pressed", ENABLED_FIRST),
    5: ("Warning indications with non-DX-coded film",
        [(0, "After film is advanced to the first frame (initial setting)"),
         (1, "When the power switch is on")]),
    6: ("Focus area selection changed to continuously in the same direction", ONOFF),
    7: ("Auto Exposure Lock when shutter release button is lightly pressed", ONOFF),
    8: ("Film advance with closing the camera back (when power switch is on)", ONOFF),
    9: ("Dynamic AF Mode with Closest Subject Priority in Single Servo AF", ENABLED_FIRST),
    10: ("Dynamic AF Mode with Closest Subject Priority in Continuous Servo AF", ONOFF),
    11: ("Auto Exposure/Flash Exposure Bracketing options",
         [(0, "Simultaneous activation of Auto Exposure/Flash Exposure Bracketing (initial setting)"),
          (1, "Only Auto Exposure Bracketing activated"),
          (2, "Only Flash Exposure Bracketing activated")]),
    12: ("Switching Command Dial operations", ONOFF),
    13: ("Easy Exposure Compensation", ONOFF),
    14: ("Film advance in multiple exposure",
         [(0, "Single frame shooting (initial setting)"), (1, "Continuous shooting")]),
    15: ("Delay time for auto meter-switch off",
         [(4, "4 sec."), (6, "6 sec. (initial setting)"), (8, "8 sec."), (16, "16 sec.")]),
    16: ("Delay time for self-timer operation",
         [(2, "2 sec."), (5, "5 sec."), (10, "10 sec. (initial setting)"), (20, "20 sec.")]),
    17: ("LCD illuminator activated by pressing any button", ONOFF),
    18: ("Data imprint (year/month/day/hour/minute) on frame #0", ONOFF),
    19: ("Aperture control",
         [(0, "Aperture value remains (initial setting)"),
          (1, "Aperture step from the lens' maximum remains unchanged")]),
    20: ("Shutter release confirmation with self-timer LED", ONOFF),
    21: ("AE-L/AF-L button options",
         [(0, "Simultaneous Auto Exposure/autofocus lock operation (initial setting)"),
          (1, "Auto Exposure lock only"),
          (2, "Autofocus lock only"),
          (3, "Auto Exposure lock remains after removing finger from the button")]),
    22: ("Aperture setting with lens' aperture ring", ONOFF),
}

# the settings that use a single bit (bit number counted from the lowest bit of byte 1)
CSM_BIT = {1: 8, 3: 11, 4: 12, 5: 20, 6: 14, 7: 15, 8: 0, 9: 21, 10: 13, 12: 7,
           13: 24, 14: 30, 17: 31, 18: 16, 19: 18, 20: 19, 22: 4}


def _bit(b, pos):
    return (b[pos >> 3] >> (pos & 7)) & 1


def _set_bit(b, pos, on):
    if on:
        b[pos >> 3] |= 1 << (pos & 7)
    else:
        b[pos >> 3] &= ~(1 << (pos & 7)) & 0xFF


def csm_decode(b):
    """The four settings bytes -> {csm number: option value}."""
    v = {n: _bit(b, pos) for n, pos in CSM_BIT.items()}
    v[2] = (1 if _bit(b, 10) else 2) if _bit(b, 9) else 3
    v[11] = 1 if _bit(b, 5) else (2 if _bit(b, 6) else 0)
    v[15] = [6, 8, 16, 4][_bit(b, 25) + 2 * _bit(b, 26)]
    if not _bit(b, 27):
        v[16] = 10
    elif _bit(b, 28):
        v[16] = 5
    elif _bit(b, 29):
        v[16] = 20
    else:
        v[16] = 2
    v[21] = 1 if _bit(b, 1) else (2 if _bit(b, 2) else (3 if _bit(b, 3) else 0))
    return v


def csm_encode(b, n, value):
    """Return a copy of the four bytes with setting n changed to value.

    Only the bits that belong to that setting are touched, so every other
    bit (including bits nobody has identified) stays exactly as read."""
    out = list(b)
    if n in CSM_BIT:
        _set_bit(out, CSM_BIT[n], value)
    elif n == 2:
        _set_bit(out, 9, value in (2, 1))
        _set_bit(out, 10, value == 1)
    elif n == 11:
        _set_bit(out, 5, value == 1)
        _set_bit(out, 6, value == 2)
    elif n == 15:
        code = {6: 0, 8: 1, 16: 2, 4: 3}[value]
        _set_bit(out, 25, code & 1)
        _set_bit(out, 26, code >> 1)
    elif n == 16:
        _set_bit(out, 27, value != 10)
        _set_bit(out, 28, value == 5)
        _set_bit(out, 29, value == 20)
    elif n == 21:
        for pos in (1, 2, 3):
            _set_bit(out, pos, False)
        if value:
            _set_bit(out, value, True)
    return out


def csm_text(n, value):
    return dict(CSM_DEFS[n][1])[value]


def csm_option(n, value):
    """The text shown in a drop-down: the option number and its text."""
    return "%d: %s" % (value, csm_text(n, value))


def csm_line(n, value):
    """One line in the same format the sketch's c command prints."""
    pre = "CSM%02d %s" % (n, CSM_DEFS[n][0])
    return pre + "." * max(0, 75 - len(pre)) + ": " + ("%-2d" % value) + " - " + csm_text(n, value)


# --------------------------------------------------------------------------
# Parsing the sketch's text output (no GUI code here, easy to test)
# --------------------------------------------------------------------------
def parse_rolls(lines):
    """Turn the tab-delimited output of the g command into tables."""
    columns = []
    rolls = []
    cur = None
    expect_header = False
    result = {"columns": columns, "rolls": rolls, "downloaded_rolls": None,
              "downloaded_frames": None, "counter": None, "errors": []}
    for line in lines:
        m = ROLL_RE.match(line)
        if m:
            cur = {"roll": int(m.group(1)), "iso": m.group(2).strip(), "rows": []}
            rolls.append(cur)
            expect_header = True
            continue
        if expect_header:
            expect_header = False
            if not columns:
                columns.extend(line.split("\t"))
            continue
        m = ISO_AFTER_RE.match(line)
        if m:
            for r in rolls:
                if r["roll"] == int(m.group(1)):
                    r["iso"] = m.group(2)
            continue
        if cur is not None and ROW_RE.match(line):
            cells = line.split("\t")
            n = len(columns)
            cells = (cells + [""] * n)[:n] if n else cells
            cur["rows"].append(cells)
            continue
        m = DONE_RE.match(line)
        if m:
            result["downloaded_rolls"] = int(m.group(1))
            result["downloaded_frames"] = int(m.group(2))
            continue
        m = COUNTER_RE.match(line)
        if m:
            result["counter"] = int(m.group(1))
            continue
        if line.startswith("ERROR") or line.startswith("WARNING"):
            result["errors"].append(line)
    return result


def parse_csm_bytes(lines):
    for line in lines:
        m = CSM_BYTES_RE.match(line.strip())
        if m:
            return [int(g, 16) for g in m.groups()]
    return None


def parse_memory(lines):
    for line in lines:
        m = MEMORY_RE.match(line)
        if m:
            return int(m.group(1)), int(m.group(2))
    return None


def parse_shooting(lines):
    """The s command's lines -> {"record": ..., "recording": ..., "memfull": ...}."""
    info = {}
    for line in lines:
        m = SETTING_RE.match(line.strip())
        if m:
            info[SETTING_KEYS[m.group(1).lower()]] = m.group(2).strip().upper()
    return info


def disabled_message(lines):
    """The lines to show if a command was refused because Record Shooting Data
    is disabled, otherwise None. The sketch's hint names its e command, so it
    is replaced by one that fits this program."""
    for line in lines:
        if DISABLED_MARK in line:
            return [line.strip(), DISABLED_HINT]
    return None


PROMPT_PREFIXES = ("Connecting to camera", "Type s to", "Type t to", "Any other input",
                   "This will permanently delete", "Type y and press", "Set Recording Mode:",
                   "Set Memory Full Action:", "Record Shooting Data:", "1  ", "2  ", "Select 1 or 2",
                   "Enter the four custom settings bytes", "Anything else cancels")


def message_lines(lines):
    """The camera's own messages, without blank lines, the connect notice and
    the question text the program answers itself."""
    return [l.strip() for l in lines
            if l.strip() and not l.strip().startswith(PROMPT_PREFIXES)]


# --------------------------------------------------------------------------
# The serial link to the Arduino
# --------------------------------------------------------------------------
class DeviceError(Exception):
    pass


class Device:
    def __init__(self, log=None):
        self.ser = None
        self.buf = bytearray()
        self.log = log or (lambda direction, text: None)

    def open(self, port):
        self.close()
        self.ser = serial.Serial(port, BAUD, timeout=0.1, write_timeout=3)
        self.buf.clear()
        time.sleep(0.5)                      # let the board settle
        self.ser.reset_input_buffer()

    def close(self):
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None

    def write_line(self, text):
        self.log("TX", text)
        self.ser.write((text + "\n").encode("ascii"))
        self.ser.flush()

    def read_line(self, timeout):
        """One line without CR/LF (tabs are kept), or None on timeout."""
        deadline = time.monotonic() + timeout
        while True:
            i = self.buf.find(b"\n")
            if i >= 0:
                raw = bytes(self.buf[:i])
                del self.buf[:i + 1]
                line = raw.decode("latin-1").rstrip("\r")
                self.log("RX", line)
                return line
            if time.monotonic() >= deadline:
                return None
            chunk = self.ser.read(max(1, self.ser.in_waiting))
            if chunk:
                self.buf.extend(chunk)

    def drain(self, quiet=0.3):
        while self.read_line(quiet) is not None:
            pass
        self.buf.clear()

    def handshake(self, attempts=5):
        """Check that the F100 sketch answers; also cancels any open question.

        The sketch cannot answer while it is busy waking the camera (up to 10 s),
        so the question mark is sent several times before giving up."""
        self.log("GUI", "Checking that the Arduino is active.")
        self.write_line("")                  # an empty line cancels a pending question
        time.sleep(0.4)
        self.drain(0.3)
        for attempt in range(1, attempts + 1):
            self.write_line("?")             # unknown command: the sketch prints its menu
            end = time.monotonic() + 2.5
            while time.monotonic() < end:
                line = self.read_line(0.3)
                if line is not None and MENU_MARK in line:
                    self.drain(1.0 if attempt > 1 else 0.3)
                    return True
            if attempt < attempts:
                self.log("GUI", "No answer from the Arduino yet (%d of %d). It may be busy "
                         "waiting for the camera (up to 10 s). Trying again..." % (attempt, attempts))
        if self.buf:
            self.log("GUI", "Received text without a line ending: %r" % bytes(self.buf[:80]))
        self.log("GUI", "The Arduino did not answer. Check the sketch, the USB cable "
                 "and that no other program uses the port.")
        return False

    def run(self, cmd, timeout, emit, prompt=None, answer=None):
        """Send one menu command, answer its question, return the output lines.

        The sketch always ends an operation by printing its menu again."""
        lines = []
        self.write_line(cmd)
        answered = False
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            line = self.read_line(0.5)
            if line is None:
                continue
            if MENU_MARK in line:
                self.drain(0.3)
                return lines
            lines.append(line)
            emit(line)
            if prompt and not answered and prompt in line:
                answered = True
                self.write_line(answer)
        raise DeviceError("The Arduino did not finish the command in time.")


# --------------------------------------------------------------------------
# The window
# --------------------------------------------------------------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1100x825")
        self.minsize(1100, 500)
        self._set_icon()
        self.q = queue.Queue()
        self.dev = Device(lambda d, t: self.q.put(("log", d, t)))
        self.busy = False
        self.connected = False
        self.cur_op = ""
        self.rx_frames = 0
        self.roll_columns = []
        self.roll_rows = []
        self.rec_enabled = None      # Record Shooting Data on the camera (None = not known)
        self.csm_raw = None          # the four bytes as last read from the camera
        self.csm_cur = {}            # setting -> option value on the camera
        self.csm_w = {}              # setting -> widgets of its row
        self.log_events = []          # every (direction, text) event, so the view can be switched
        self.log_view = LogView(False)
        self.port_map = {}
        self.action_widgets = []
        self._build()
        self.refresh_ports()
        self.update_buttons()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(40, self.poll)

    def _set_icon(self):
        ico, png = resource_path("app.ico"), resource_path("app_logo.png")
        try:
            if sys.platform.startswith("win") and os.path.exists(ico):
                self.iconbitmap(default=ico)           # title bar and taskbar
            elif os.path.exists(png):
                self._icon_img = tk.PhotoImage(file=png)
                self.iconphoto(True, self._icon_img)
        except Exception:
            pass

    # ---- layout ----------------------------------------------------------
    def _build(self):
        style = ttk.Style(self)
        for theme in ("vista", "clam"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break
        style.configure("Treeview", rowheight=22)

        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        small = resource_path("app_logo_small.png")
        if os.path.exists(small):
            try:
                self._logo_small = tk.PhotoImage(file=small)
                ttk.Label(top, image=self._logo_small).pack(side="right", padx=(8, 0))
            except Exception:
                pass
        ttk.Label(top, text="Arduino port:").pack(side="left")
        self.port_var = tk.StringVar()
        self.port_box = ttk.Combobox(top, textvariable=self.port_var, width=38)
        self.port_box.pack(side="left", padx=6)
        self.refresh_btn = ttk.Button(top, text="Refresh", command=self.refresh_ports)
        self.refresh_btn.pack(side="left")
        self.connect_btn = ttk.Button(top, text="Connect", command=self.toggle_connect)
        self.connect_btn.pack(side="left", padx=(12, 6))
        self.conn_label = ttk.Label(top, text="Not connected", foreground="#a00000")
        self.conn_label.pack(side="left", padx=6)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        self._build_rolls_tab()
        self._build_camera_tab()
        self._build_csm_tab()
        self._build_log_tab()
        self._build_about_tab()

        bar = ttk.Frame(self, padding=(10, 2, 10, 8))
        bar.pack(fill="x")
        self.status_var = tk.StringVar(value="Choose the Arduino's port and press Connect.")
        ttk.Label(bar, textvariable=self.status_var).pack(side="left")
        # the bar stays in place; it only fills while something is happening
        self.progress = ttk.Progressbar(bar, mode="determinate", length=140, value=0)
        self.progress.pack(side="right")

    def _tree(self, parent, columns, height=12):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=height)
        vs = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        hs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return frame, tree

    def _action(self, widget):
        self.action_widgets.append(widget)
        return widget

    def _build_rolls_tab(self):
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="Roll data")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        self._action(ttk.Button(bar, text="Download roll data", command=self.start_download)).pack(side="left")
        self.save_csv_btn = ttk.Button(bar, text="Save as CSV...", command=self.save_csv)
        self.save_csv_btn.pack(side="left", padx=(12, 4))
        self.copy_btn = ttk.Button(bar, text="Copy for spreadsheet", command=self.copy_rolls)
        self.copy_btn.pack(side="left", padx=4)
        self.rolls_summary = tk.StringVar(value="No data downloaded yet.")
        ttk.Label(bar, textvariable=self.rolls_summary).pack(side="left", padx=14)
        frame, self.rolls_tree = self._tree(tab, ("Roll", "ISO"), height=18)
        frame.pack(fill="both", expand=True)
        self.rolls_tree.tag_configure("a", background="#ffffff")
        self.rolls_tree.tag_configure("b", background="#eef3fa")
        # covers the table while Record Shooting Data is disabled
        self.rolls_disabled = tk.Label(frame, foreground="#b00000", background="#ffffff",
                                       font=("TkDefaultFont", 11, "bold"), justify="center",
                                       wraplength=800)

    def _build_camera_tab(self):
        tab = ttk.Frame(self.nb, padding=12)
        self.nb.add(tab, text="Camera and memory")

        mem = ttk.LabelFrame(tab, text="Stored shooting data", padding=10)
        mem.pack(fill="x", pady=(0, 10))
        self._action(ttk.Button(mem, text="Check memory", command=self.start_memory)).pack(side="left")
        self.memory_var = tk.StringVar(value="Not checked yet.")
        ttk.Label(mem, textvariable=self.memory_var).pack(side="left", padx=14)

        sett = ttk.LabelFrame(tab, text="Shooting data settings", padding=10)
        sett.pack(fill="x", pady=(0, 10))
        row = ttk.Frame(sett)
        row.pack(fill="x")
        self._action(ttk.Button(row, text="Read settings", command=self.start_read_settings)).pack(side="left")
        self.record_var = tk.StringVar(value="Record Shooting Data: Not checked yet.")
        self.recording_var = tk.StringVar(value="Recording mode: Not checked yet.")
        self.memfull_var = tk.StringVar(value="Memory full action: Not checked yet.")
        ttk.Label(row, textvariable=self.record_var).pack(side="left", padx=(16, 8))
        ttk.Label(row, textvariable=self.recording_var).pack(side="left", padx=8)
        ttk.Label(row, textvariable=self.memfull_var).pack(side="left", padx=8)
        ttk.Label(sett, text="Reading the settings fills the drop-downs with what the camera has. "
                  "A change only takes effect when you press Apply. Recording mode and memory full "
                  "action need Record Shooting Data enabled and an empty camera memory (download "
                  "and delete the data first).",
                  wraplength=860, justify="left").pack(anchor="w", pady=(8, 4))
        r0 = ttk.Frame(sett)
        r0.pack(fill="x", pady=2)
        ttk.Label(r0, text="Record Shooting Data:", width=22).pack(side="left")
        self.record_choice = tk.StringVar(value="Enabled")
        record_box = ttk.Combobox(r0, textvariable=self.record_choice, values=("Enabled", "Disabled"),
                                  state="readonly", width=18)
        record_box.pack(side="left", padx=6)
        record_box.bind("<<ComboboxSelected>>", lambda e: self.on_record_select())
        self._action(ttk.Button(r0, text="Apply", command=self.start_set_record)).pack(side="left")
        r1 = ttk.Frame(sett)
        r1.pack(fill="x", pady=2)
        ttk.Label(r1, text="Recording mode:", width=22).pack(side="left")
        self.rec_choice = tk.StringVar(value="Detailed")
        self.rec_box = ttk.Combobox(r1, textvariable=self.rec_choice, values=("Simple", "Detailed"),
                                    state="readonly", width=18)
        self.rec_box.pack(side="left", padx=6)
        self.rec_apply_btn = self._action(ttk.Button(r1, text="Apply", command=self.start_set_recording))
        self.rec_apply_btn.pack(side="left")
        r2 = ttk.Frame(sett)
        r2.pack(fill="x", pady=2)
        ttk.Label(r2, text="Memory full action:", width=22).pack(side="left")
        self.full_choice = tk.StringVar(value="Delete Old Data")
        self.cam_rec, self.cam_full = "Detailed", "Delete Old Data"
        self.full_box = ttk.Combobox(r2, textvariable=self.full_choice,
                                     values=("Delete Old Data", "Stop Shooting"),
                                     state="readonly", width=18)
        self.full_box.pack(side="left", padx=6)
        self.full_apply_btn = self._action(ttk.Button(r2, text="Apply", command=self.start_set_memfull))
        self.full_apply_btn.pack(side="left")

        dele = ttk.LabelFrame(tab, text="Delete", padding=10)
        dele.pack(fill="x", pady=(0, 10))
        self._action(ttk.Button(dele, text="Delete all roll data...", command=self.start_delete)).pack(side="left")
        ttk.Label(dele, text="Permanently erases the shooting data in the camera. "
                  "(Will not work if film is loaded)").pack(side="left", padx=14)

        msg = ttk.LabelFrame(tab, text="Messages from the camera", padding=6)
        msg.pack(fill="both", expand=True)
        self.msg_text = tk.Text(msg, height=4, wrap="word", state="disabled")
        self.msg_text.pack(fill="both", expand=True)
        self.msg_text.tag_configure("error", foreground="#b00000")
        self.msg_text.tag_configure("disabled", foreground="#b00000",
                                    font=("TkDefaultFont", 10, "bold"))

    def _build_csm_tab(self):
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="Custom settings")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 4))
        self._action(ttk.Button(bar, text="Read custom settings", command=self.start_custom)).pack(side="left")
        self.csm_apply_btn = ttk.Button(bar, text="Apply changes", command=self.start_apply_csm)
        self.csm_apply_btn.pack(side="left", padx=(12, 4))
        self.csm_undo_btn = ttk.Button(bar, text="Undo changes", command=self.undo_csm)
        self.csm_undo_btn.pack(side="left", padx=4)
        self.only_changed = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Show only settings that differ from the initial setting",
                        variable=self.only_changed, command=self.apply_csm_filter).pack(side="left", padx=14)
        self.save_csm_btn = ttk.Button(bar, text="Save as text...", command=self.save_csm)
        self.save_csm_btn.pack(side="right")
        self.csm_msg = tk.StringVar(value="Press Read custom settings to load the camera's settings.")
        self.csm_msg_label = ttk.Label(tab, textvariable=self.csm_msg, foreground="#444444")
        self.csm_msg_label.pack(fill="x", pady=(0, 4))

        head = tk.Frame(tab)
        head.pack(fill="x")
        for text, width in (("", 2), ("CSM", 6), ("Setting", 8)):
            tk.Label(head, text=text, width=width, anchor="w", font=("TkDefaultFont", 9, "bold")
                     ).pack(side="left", padx=(2, 0))

        box = ttk.Frame(tab)
        box.pack(fill="both", expand=True)
        canvas = tk.Canvas(box, highlightthickness=0, background="#ffffff")
        vs = ttk.Scrollbar(box, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, background="#ffffff")
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.bind("<Configure>", lambda e: (canvas.itemconfigure(win, width=e.width),
                                              self.layout_csm(e.width)))
        canvas.configure(yscrollcommand=vs.set)
        canvas.pack(side="left", fill="both", expand=True)
        vs.pack(side="right", fill="y")
        inner.columnconfigure(0, weight=1)
        self.csm_canvas = canvas

        def wheel(event):
            if event.num == 4:
                canvas.yview_scroll(-3, "units")
            elif event.num == 5:
                canvas.yview_scroll(3, "units")
            else:
                canvas.yview_scroll(int(-event.delta / 120) * 3, "units")
        canvas.bind("<Enter>", lambda e: (canvas.bind_all("<MouseWheel>", wheel),
                                          canvas.bind_all("<Button-4>", wheel),
                                          canvas.bind_all("<Button-5>", wheel)))
        canvas.bind("<Leave>", lambda e: (canvas.unbind_all("<MouseWheel>"),
                                          canvas.unbind_all("<Button-4>"),
                                          canvas.unbind_all("<Button-5>")))

        for i, n in enumerate(range(1, 23)):
            label, options = CSM_DEFS[n]
            bg = "#f3f6fb" if i % 2 else "#ffffff"
            row = tk.Frame(inner, background=bg)
            row.grid(row=i, column=0, sticky="ew")
            marker = tk.Label(row, text="", width=2, background=bg, foreground="#d00000")
            marker.grid(row=0, column=0)
            number = tk.Label(row, text="CSM%02d" % n, width=6, anchor="w", background=bg)
            number.grid(row=0, column=1)
            # the wrap width and the column widths are set by layout_csm
            name = tk.Label(row, text=label, anchor="w", justify="left", background=bg)
            name.grid(row=0, column=2, sticky="w", padx=2)
            var = tk.StringVar()
            combo = ttk.Combobox(row, textvariable=var, values=[csm_option(n, v) for v, _ in options],
                                 state="disabled", width=1)
            combo.grid(row=0, column=3, sticky="ew", padx=(4, 8), pady=3)
            combo.bind("<<ComboboxSelected>>", lambda e, n=n: self.on_csm_select(n))
            self.csm_w[n] = {"row": row, "marker": marker, "name": name,
                             "combo": combo, "var": var, "bg": bg}
        self.csm_fixed = (marker, number)

    def layout_csm(self, width):
        """Shares the width of a row between the setting's name and its drop-down.

        The drop-downs get the room their longest option needs and the names get
        the rest. In a narrow window the names wrap; they are never cut off."""
        label_font = tkfont.nametofont("TkDefaultFont")
        combo_font = tkfont.nametofont("TkTextFont")
        name_need = max(label_font.measure(d[0]) for d in CSM_DEFS.values()) + 16
        combo_need = max(combo_font.measure(csm_option(n, v))
                         for n, d in CSM_DEFS.items() for v, _t in d[1]) + 40
        # marker and number columns, the name's padding and the drop-down's padding
        room = width - sum(w.winfo_reqwidth() for w in self.csm_fixed) - 16
        # names keep at least this much before the drop-downs start to shrink
        name_min = min(name_need, label_font.measure("x" * 36))
        name_width = max(name_min, min(name_need, room - combo_need))
        combo_width = max(1, room - name_width)
        for w in self.csm_w.values():
            w["row"].columnconfigure(2, minsize=name_width + 4)
            w["row"].columnconfigure(3, minsize=combo_width + 12)
            w["name"].configure(wraplength=name_width - 8)

    def _build_log_tab(self):
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="Log")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Clear", command=self.clear_log).pack(side="left")
        ttk.Button(bar, text="Save log...", command=self.save_log).pack(side="left", padx=8)
        self.log_full = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Show everything (commands sent, menu, all output)",
                        variable=self.log_full, command=self.rebuild_log).pack(side="left", padx=(16, 8))
        box = ttk.Frame(tab)
        box.pack(fill="both", expand=True)
        self.log_text = tk.Text(box, wrap="none", state="disabled", font=("Consolas", 9))
        vs = ttk.Scrollbar(box, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=vs.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        vs.pack(side="right", fill="y")
        self.log_text.tag_configure("TX", foreground="#0a4fa3")
        self.log_text.tag_configure("GUI", foreground="#777777")
        self.log_text.tag_configure("ERR", foreground="#b00000")

    def _build_about_tab(self):
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="About")
        text = tk.Text(tab, wrap="word", relief="flat", borderwidth=0, highlightthickness=0,
                       background=self.cget("background"), padx=24, pady=18, cursor="arrow")
        text.pack(fill="both", expand=True)
        text.tag_configure("title", font=("TkDefaultFont", 17, "bold"), spacing3=12)
        text.tag_configure("body", font=("TkDefaultFont", 11), spacing3=18, lmargin1=0, lmargin2=0)
        text.tag_configure("license", font=("Consolas", 10))
        text.tag_configure("link", foreground="#0b57d0", underline=True)
        text.insert("end", ABOUT_TITLE + "\n", "title")
        # the web addresses in the text and the license open in the browser
        for block, tag in ((ABOUT_BODY + "\n", "body"), (ABOUT_LICENSE, "license")):
            start = text.index("end-1c")
            text.insert("end", block, tag)
            for m in URL_RE.finditer(block):
                text.tag_add("link", "%s+%dc" % (start, m.start()), "%s+%dc" % (start, m.end()))
        text.tag_bind("link", "<Button-1>", lambda e: self._open_link(text, e))
        text.tag_bind("link", "<Enter>", lambda e: text.configure(cursor="hand2"))
        text.tag_bind("link", "<Leave>", lambda e: text.configure(cursor="arrow"))
        text.configure(state="disabled")
        self.about_text = text

    def _open_link(self, text, event):
        index = text.index("@%d,%d" % (event.x, event.y))
        rng = text.tag_prevrange("link", index + "+1c")
        if rng:
            webbrowser.open(text.get(*rng))

    # ---- small helpers ---------------------------------------------------
    def set_status(self, text):
        self.status_var.set(text)

    def set_busy(self, flag, text=""):
        self.busy = flag
        if text:
            self.set_status(text)
        if flag:
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.configure(mode="determinate", value=0)   # empty bar
        self.update_buttons()

    def update_buttons(self):
        can_act = self.connected and not self.busy
        for w in self.action_widgets:
            w.configure(state="normal" if can_act else "disabled")
        self.update_record_options()
        self.connect_btn.configure(state="disabled" if self.busy else "normal",
                                   text="Disconnect" if self.connected else "Connect")
        free = (not self.connected) and (not self.busy)
        self.refresh_btn.configure(state="normal" if free else "disabled")
        self.port_box.configure(state="normal" if free else "disabled")
        self.save_csv_btn.configure(state="normal" if self.roll_rows else "disabled")
        self.copy_btn.configure(state="normal" if self.roll_rows else "disabled")
        self.save_csm_btn.configure(state="normal" if self.csm_raw is not None else "disabled")
        csm_ready = can_act and self.csm_raw is not None
        self.csm_apply_btn.configure(state="normal" if csm_ready else "disabled")
        self.csm_undo_btn.configure(state="normal" if csm_ready else "disabled")
        for w in self.csm_w.values():
            w["combo"].configure(state="readonly" if csm_ready else "disabled")

    def record_options_locked(self):
        """Recording mode and memory full action cannot be chosen while Record
        Shooting Data is disabled on the camera or in its drop-down."""
        return self.rec_enabled is False or self.record_choice.get() == "Disabled"

    def update_record_options(self):
        """Blanks and locks the two dependent drop-downs, or brings them back."""
        locked = self.record_options_locked()
        if locked:
            self.rec_choice.set("")
            self.full_choice.set("")
        else:
            if not self.rec_choice.get():
                self.rec_choice.set(self.cam_rec)
            if not self.full_choice.get():
                self.full_choice.set(self.cam_full)
        for box in (self.rec_box, self.full_box):
            box.configure(state="disabled" if locked else "readonly")
        ready = self.connected and not self.busy and not locked
        for button in (self.rec_apply_btn, self.full_apply_btn):
            button.configure(state="normal" if ready else "disabled")

    def on_record_select(self):
        self.update_record_options()

    def set_record_state(self, enabled):
        """Records what the camera said about Record Shooting Data."""
        self.rec_enabled = enabled
        self.record_choice.set("Enabled" if enabled else "Disabled")
        self.record_var.set("Record Shooting Data: " + ("ENABLED" if enabled else "DISABLED"))
        if enabled:
            self.rolls_disabled.place_forget()
        else:
            self.recording_var.set("Recording mode: -")
            self.memfull_var.set("Memory full action: -")
        self.update_record_options()

    def show_messages(self, lines):
        self.msg_text.configure(state="normal")
        self.msg_text.delete("1.0", "end")
        for line in lines:
            if DISABLED_MARK in line or line == DISABLED_HINT:
                tag = ("disabled",)
            else:
                tag = ("error",) if line.startswith(("ERROR", "WARNING")) else ()
            self.msg_text.insert("end", line + "\n", tag)
        self.msg_text.configure(state="disabled")

    # ---- ports and connection ---------------------------------------------
    def refresh_ports(self):
        ports = list(list_ports.comports())
        ports.sort(key=lambda p: p.device)
        self.port_map = {}
        values = []
        guess = None
        for p in ports:
            label = "%s - %s" % (p.device, p.description or "serial port")
            values.append(label)
            self.port_map[label] = p.device
            text = ((p.description or "") + " " + (p.manufacturer or "")).lower()
            if guess is None and (p.vid in (0x2341, 0x1B4F, 0x2A03, 0x239A) or
                                  "arduino" in text or "pro micro" in text or "sparkfun" in text):
                guess = label
        self.port_box["values"] = values
        if guess:
            self.port_var.set(guess)
        elif values and not self.port_var.get():
            self.port_var.set(values[0])

    def chosen_port(self):
        text = self.port_var.get().strip()
        if text in self.port_map:
            return self.port_map[text]
        return text.split(" ")[0] if text else ""

    def toggle_connect(self):
        if self.busy:
            return
        if self.connected:
            self.dev.close()
            self.connected = False
            self.conn_label.configure(text="Not connected", foreground="#a00000")
            self.set_status("Disconnected.")
            self.on_log("GUI", "Disconnected.")
            self.update_buttons()
            return
        port = self.chosen_port()
        if not port:
            messagebox.showinfo(APP_TITLE, "Choose the Arduino's serial port first.")
            return
        self.run_async("Connecting to the Arduino...", self.op_connect, port)

    def op_connect(self, port):
        self.q.put(("log", "GUI", "Opening %s at %d baud" % (port, BAUD)))
        try:
            self.dev.open(port)
        except Exception as exc:
            raise DeviceError("Could not open %s.\n\n%s\n\nClose the Arduino Serial Monitor "
                              "(or any other program using the port) and try again." % (port, exc))
        if not self.dev.handshake():
            self.dev.close()
            raise DeviceError("%s opened, but the F100 sketch did not answer.\n\n"
                              "The sketch cannot answer while it is busy trying to reach the camera "
                              "(up to 10 seconds), so wait a moment and try again. Otherwise check "
                              "that the F100 Data Downloader sketch is uploaded to the Arduino "
                              "and that no other program is using the port.\n\n"
                              "The Log tab shows the details." % port)
        self.q.put(("connected", port))

    # ---- running operations in a worker thread -------------------------------
    def run_async(self, title, func, *args):
        if self.busy:
            return
        self.set_busy(True, title)

        def work():
            try:
                func(*args)
            except (serial.SerialException, OSError) as exc:
                self.q.put(("error", "Lost the connection to the Arduino:\n%s" % exc))
                self.q.put(("lost",))
            except Exception as exc:
                self.q.put(("error", str(exc)))
            finally:
                self.q.put(("done",))

        threading.Thread(target=work, daemon=True).start()

    def emit(self, line):
        self.q.put(("line", line))

    def poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                getattr(self, "on_" + item[0])(*item[1:])
        except queue.Empty:
            pass
        self.after(40, self.poll)

    # ---- messages coming back from the worker ---------------------------------
    def on_log(self, direction, text):
        """Records one event and adds its lines to the Log tab (concise or full view)."""
        self.log_events.append((direction, text))
        if len(self.log_events) > 20000:
            del self.log_events[:2000]
        self._add_log_lines(self.log_view.lines(direction, text))

    def _add_log_lines(self, items):
        if not items:
            return
        self.log_text.configure(state="normal")
        for line, tag in items:
            self.log_text.insert("end", line + "\n", (tag,) if tag else ())
        if int(self.log_text.index("end-1c").split(".")[0]) > 12000:
            self.log_text.delete("1.0", "2000.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def rebuild_log(self):
        """Redraws the whole log for the chosen view (the Show everything checkbox)."""
        self.log_view = LogView(self.log_full.get())
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        items = []
        for direction, text in self.log_events:
            items.extend(self.log_view.lines(direction, text))
        self._add_log_lines(items)

    def on_line(self, line):
        if self.cur_op == "download" and ROW_RE.match(line):
            self.rx_frames += 1
            if self.rx_frames % 10 == 0:
                self.set_status("Downloading... %d frames received" % self.rx_frames)

    def on_connected(self, port):
        self.connected = True
        self.conn_label.configure(text="Connected (%s)" % port, foreground="#0a7a2f")
        self.set_status("Connected. The camera is only contacted when you use a command.")
        self.on_log("GUI", "Connected to the F100 sketch on %s." % port)

    def on_lost(self):
        self.dev.close()
        self.connected = False
        self.conn_label.configure(text="Not connected", foreground="#a00000")

    def on_error(self, text):
        self.set_status("Error.")
        self.on_log("GUI", "Error: " + text.replace("\n", " "))
        messagebox.showerror(APP_TITLE, text)

    def on_done(self):
        self.cur_op = ""
        self.set_busy(False)

    def on_notice(self, title, lines, is_error):
        text = "\n".join(lines) if lines else "No message."
        self.show_messages(lines)
        (messagebox.showerror if is_error else messagebox.showinfo)(title, text)

    def on_disabled(self, messages):
        """A command was refused: Record Shooting Data is disabled (no popup)."""
        self.set_record_state(False)
        self.show_messages(messages)
        self.set_status(messages[0])

    # ---- g: roll data ----------------------------------------------------------
    def start_download(self):
        self.cur_op = "download"
        self.rx_frames = 0
        self.run_async("Downloading... the camera needs to wake up first.", self.op_download)

    def op_download(self):
        lines = self.dev.run("g", 300, self.emit, prompt=PROMPT_GET, answer="t")
        refused = disabled_message(lines)
        if refused:
            self.q.put(("rolls_disabled", refused))
        else:
            self.q.put(("rolls", parse_rolls(lines), message_lines(lines)))

    def on_rolls_disabled(self, messages):
        """Shows the refusal where the roll data normally appears. Data from an
        earlier download is kept and can still be saved or copied."""
        self.on_disabled(messages)
        text = "\n".join(messages)
        if self.roll_rows:
            text += "\n\nThe roll data downloaded earlier is kept. It can still be saved or copied."
        else:
            self.rolls_summary.set("No data downloaded.")
        self.rolls_disabled.configure(text=text)
        self.rolls_disabled.place(in_=self.rolls_tree, x=0, y=0, relwidth=1, relheight=1)

    def on_rolls(self, data, messages):
        self.rolls_disabled.place_forget()
        if data["downloaded_rolls"] is not None and self.rec_enabled is False:
            self.set_record_state(True)
        self.roll_columns = data["columns"]
        rows = []
        for r in data["rolls"]:
            for cells in r["rows"]:
                rows.append([str(r["roll"]), r["iso"]] + cells)
        self.roll_rows = rows
        cols = ["Roll", "ISO"] + self.roll_columns
        tree = self.rolls_tree
        tree.delete(*tree.get_children())
        tree["columns"] = cols
        for i, c in enumerate(cols):
            width = max(len(c), max((len(r[i]) for r in rows if i < len(r)), default=0))
            tree.heading(c, text=c)
            tree.column(c, width=max(48, width * 8 + 22), stretch=False, anchor="w")
        for r in rows:
            tree.insert("", "end", values=r, tags=("a" if int(r[0]) % 2 else "b",))
        n_rolls, n_frames = len(data["rolls"]), len(rows)
        if data["downloaded_rolls"] is None and not rows:
            self.rolls_summary.set("No data received.")
        elif n_frames == 0:
            self.rolls_summary.set("The camera holds no shooting data.")
        else:
            text = "%d roll%s, %d frame%s" % (n_rolls, "" if n_rolls == 1 else "s",
                                             n_frames, "" if n_frames == 1 else "s")
            if data["counter"] is not None:
                text += " - camera roll counter: %d" % data["counter"]
            self.rolls_summary.set(text)
        self.show_messages(messages)
        self.set_status(self.rolls_summary.get())
        self.update_buttons()
        if data["errors"]:
            messagebox.showwarning(APP_TITLE, "The Arduino reported a problem:\n\n" + "\n".join(data["errors"]))
        elif n_frames == 0 and data["downloaded_rolls"] is None:
            messagebox.showwarning(APP_TITLE, "No roll data was received.\n\n" + "\n".join(messages))

    def roll_text(self, sep):
        cols = ["Roll", "ISO"] + self.roll_columns
        return "\n".join(sep.join(row) for row in [cols] + self.roll_rows) + "\n"

    def copy_rolls(self):
        self.clipboard_clear()
        self.clipboard_append(self.roll_text("\t"))
        self.set_status("Copied %d rows. Paste them into a spreadsheet." % len(self.roll_rows))

    def save_csv(self):
        path = filedialog.asksaveasfilename(title="Save roll data", defaultextension=".csv",
                                            filetypes=[("CSV file", "*.csv"), ("All files", "*.*")],
                                            initialfile="f100_roll_data.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["Roll", "ISO"] + self.roll_columns)
            w.writerows(self.roll_rows)
        self.set_status("Saved %s" % path)

    # ---- m: memory ----------------------------------------------------------------
    def start_memory(self):
        self.run_async("Checking the camera memory...", self.op_memory)

    def op_memory(self):
        lines = self.dev.run("m", 300, self.emit)
        refused = disabled_message(lines)
        if refused:
            self.q.put(("memory_disabled", refused))
        else:
            self.q.put(("memory", parse_memory(lines), message_lines(lines), True))

    def on_memory_disabled(self, messages):
        self.memory_var.set("Not available.")
        self.on_disabled(messages)

    def on_memory(self, result, messages, popup):
        self.show_messages(messages)
        if result is None:
            self.memory_var.set("No answer from the camera.")
            self.set_status("Could not check the camera memory.")
            if popup:
                messagebox.showerror("Check memory", "\n".join(messages) or "No answer from the camera.")
        else:
            rolls, frames = result
            if self.rec_enabled is False:
                self.set_record_state(True)
            self.memory_var.set("%d roll%s, %d frame%s stored" % (
                rolls, "" if rolls == 1 else "s", frames, "" if frames == 1 else "s"))
            self.set_status("Camera memory: " + self.memory_var.get())

    # ---- s, r, f: shooting data settings ----------------------------------------------
    def start_read_settings(self):
        self.run_async("Reading the shooting data settings...", self.op_read_settings)

    def op_read_settings(self):
        lines = self.dev.run("s", 90, self.emit)
        self.q.put(("shooting", parse_shooting(lines), message_lines(lines)))

    def on_shooting(self, info, messages):
        """Shows the settings read from the camera; never opens a popup."""
        self.show_messages(messages)
        if "recording" not in info:
            self.set_status("Could not read the shooting data settings - see the messages.")
            return
        enabled = info.get("record", "ENABLED") != "DISABLED"
        if enabled:
            # the drop-downs follow the camera until the user changes them
            self.cam_rec = "Simple" if info["recording"] == "SIMPLE" else "Detailed"
            if "memfull" in info:
                self.cam_full = ("Delete Old Data" if info["memfull"].startswith("DELETE")
                                 else "Stop Shooting")
            self.rec_choice.set(self.cam_rec)
            self.full_choice.set(self.cam_full)
        self.set_record_state(enabled)
        if enabled:
            self.recording_var.set("Recording mode: " + info["recording"])
            self.memfull_var.set("Memory full action: " + info.get("memfull", "-"))
        self.set_status("Shooting data settings read.")

    def start_set_record(self):
        choice = "1" if self.record_choice.get() == "Enabled" else "2"
        self.run_async("Changing Record Shooting Data...", self.op_set,
                       choice, "e", "Record Shooting Data set to:")

    def start_set_recording(self):
        choice = "1" if self.rec_choice.get() == "Simple" else "2"
        self.run_async("Changing the recording mode...", self.op_set,
                       choice, "r", "Recording Mode set to:")

    def start_set_memfull(self):
        choice = "1" if self.full_choice.get() == "Delete Old Data" else "2"
        self.run_async("Changing the memory full action...", self.op_set,
                       choice, "f", "Memory full action set to:")

    def op_set(self, choice, cmd, success_text):
        lines = self.dev.run(cmd, 90, self.emit, prompt=PROMPT_CHOICE, answer=choice)
        messages = message_lines(lines)
        refused = disabled_message(lines)
        if refused:
            self.q.put(("disabled", refused))
            return
        ok = any(l.startswith(success_text) for l in messages)
        if ok:   # refresh the settings quietly, then tell the user once
            lines2 = self.dev.run("s", 90, self.emit)
            self.q.put(("shooting", parse_shooting(lines2), message_lines(lines2)))
        if not messages:
            messages = ["No answer. Make sure the newest sketch is uploaded to the Arduino."]
        self.q.put(("notice", "Camera settings", messages, not ok))

    # ---- d: delete ------------------------------------------------------------------------
    def start_delete(self):
        if self.rec_enabled is False:
            # do not ask to confirm a delete that will be refused; check the camera first
            self.run_async("Reading the shooting data settings...", self.op_delete_check)
            return
        if not messagebox.askyesno(
                "Delete all roll data",
                "This permanently deletes ALL shooting data stored in the camera.\n\n"
                "Download it first if you still need it. The camera refuses to delete "
                "while film is loaded.\n\nDelete now?", icon="warning", default="no"):
            return
        self.run_async("Deleting the roll data...", self.op_delete)

    def op_delete_check(self):
        lines = self.dev.run("s", 90, self.emit)
        info = parse_shooting(lines)
        if info.get("record") == "DISABLED":
            self.q.put(("disabled", ["ERROR: This command does not work " + DISABLED_MARK + ".",
                                     DISABLED_HINT]))
        else:
            self.q.put(("shooting", info, message_lines(lines)))
            if "recording" in info:
                self.q.put(("notice", "Delete roll data", ["Record Shooting Data is now enabled. "
                            "Press Delete all roll data again to delete."], False))

    def op_delete(self):
        lines = self.dev.run("d", 90, self.emit, prompt=PROMPT_DELETE, answer="y")
        messages = message_lines(lines)
        refused = disabled_message(lines)
        if refused:
            self.q.put(("disabled", refused))
            return
        ok = any(l.startswith("Roll data deleted") for l in messages)
        if ok:   # check the memory again so the Stored shooting data section is current
            lines2 = self.dev.run("m", 300, self.emit)
            self.q.put(("memory", parse_memory(lines2), message_lines(lines2), False))
            messages = messages + message_lines(lines2)
        self.q.put(("notice", "Delete roll data", messages, not ok))

    # ---- custom settings: read, change, apply ----------------------------------------------
    def start_custom(self):
        self.run_async("Reading the custom settings...", self.op_custom)

    def op_custom(self):
        lines = self.dev.run("b", 90, self.emit)
        self.q.put(("csm_bytes", parse_csm_bytes(lines), message_lines(lines)))

    def on_csm_bytes(self, data, messages):
        if data is None:
            self.csm_msg.set("Could not read the custom settings: " +
                             (" ".join(messages) if messages else
                              "no answer. Make sure the newest sketch (with the b and w commands) "
                              "is uploaded to the Arduino."))
            self.csm_msg_label.configure(foreground="#b00000")
            self.set_status("Could not read the custom settings.")
            return
        self.load_csm(data)
        changed = sum(1 for n, v in self.csm_cur.items()
                      if "(initial setting)" not in csm_text(n, v))
        self.csm_msg.set("Read from the camera: %d setting%s differ%s from the initial setting. "
                         "Choose new values in the drop-downs, then press Apply changes."
                         % (changed, "" if changed == 1 else "s", "s" if changed == 1 else ""))
        self.csm_msg_label.configure(foreground="#444444")
        self.set_status("Custom settings read.")

    def load_csm(self, raw):
        """Show the settings in the four bytes as the camera's current state."""
        self.csm_raw = list(raw)
        self.csm_cur = csm_decode(self.csm_raw)
        for n, w in self.csm_w.items():
            value = self.csm_cur[n]
            text = csm_text(n, value)
            w["var"].set(csm_option(n, value))
            w["marker"].configure(text="")
            initial = "(initial setting)" in text
            bg = w["bg"] if initial else "#fff1c2"
            for child in w["row"].winfo_children():
                if isinstance(child, tk.Label):
                    child.configure(background=bg)
            w["row"].configure(background=bg)
        self.apply_csm_filter()
        self.update_buttons()

    def csm_changes(self):
        """[(setting, old value, new value)] for drop-downs that differ from the camera."""
        out = []
        if self.csm_raw is None:
            return out
        for n, w in self.csm_w.items():
            lookup = {csm_option(n, v): v for v, _t in CSM_DEFS[n][1]}
            new_text = w["var"].get()
            if new_text in lookup and lookup[new_text] != self.csm_cur[n]:
                out.append((n, self.csm_cur[n], lookup[new_text]))
        return out

    def on_csm_select(self, n):
        pending = any(c[0] == n for c in self.csm_changes())
        self.csm_w[n]["marker"].configure(text="\u25CF" if pending else "")
        count = len(self.csm_changes())
        if count:
            self.csm_msg.set("%d change%s not applied yet. Press Apply changes to write %s to the camera."
                             % (count, "" if count == 1 else "s", "it" if count == 1 else "them"))
            self.csm_msg_label.configure(foreground="#a05000")
        else:
            self.csm_msg.set("No pending changes.")
            self.csm_msg_label.configure(foreground="#444444")

    def undo_csm(self):
        if self.csm_raw is None:
            return
        for n, w in self.csm_w.items():
            w["var"].set(csm_option(n, self.csm_cur[n]))
            w["marker"].configure(text="")
        self.csm_msg.set("Changes undone. The drop-downs show what the camera has.")
        self.csm_msg_label.configure(foreground="#444444")

    def apply_csm_filter(self):
        only = self.only_changed.get()
        pending = {c[0] for c in self.csm_changes()}
        for n, w in self.csm_w.items():
            initial = n in self.csm_cur and "(initial setting)" in csm_text(n, self.csm_cur[n])
            if (not only) or (not initial) or (n in pending):
                w["row"].grid()
            else:
                w["row"].grid_remove()

    def start_apply_csm(self):
        changes = self.csm_changes()
        if not changes:
            self.set_status("No changes to apply.")
            self.csm_msg.set("No pending changes.")
            return
        lines = ["CSM%02d  %s\n        %s  ->  %s" % (n, CSM_DEFS[n][0], csm_option(n, old), csm_option(n, new))
                 for n, old, new in changes]
        if not messagebox.askyesno("Apply custom settings",
                                   "These settings will be written to the camera:\n\n" + "\n\n".join(lines) +
                                   "\n\nWrite them now?", default="no"):
            return
        raw = list(self.csm_raw)
        for n, _old, new in changes:
            raw = csm_encode(raw, n, new)
        self.run_async("Writing the custom settings...", self.op_write_csm, raw)

    def op_write_csm(self, raw):
        answer = " ".join("%02X" % x for x in raw)
        lines = self.dev.run("w", 90, self.emit, prompt=PROMPT_CSM, answer=answer)
        messages = message_lines(lines)
        ok = any(l.startswith("Custom settings written.") for l in messages)
        self.q.put(("csm_written", ok, messages, parse_csm_bytes(lines)))

    def on_csm_written(self, ok, messages, new_bytes):
        if ok and new_bytes is not None:
            self.load_csm(new_bytes)
            self.csm_msg.set("The camera now has the settings shown.")
            self.csm_msg_label.configure(foreground="#0a7a2f")
            self.set_status("Custom settings written to the camera.")
            self.on_notice("Custom settings", ["Custom settings written."], False)
        else:
            self.csm_msg.set("The settings were not written: " + " ".join(messages))
            self.csm_msg_label.configure(foreground="#b00000")
            self.set_status("The custom settings were not written.")
            self.on_notice("Custom settings", messages or ["No answer from the camera."], True)

    def save_csm(self):
        if self.csm_raw is None:
            return
        path = filedialog.asksaveasfilename(title="Save custom settings", defaultextension=".txt",
                                            filetypes=[("Text file", "*.txt"), ("All files", "*.*")],
                                            initialfile="f100_custom_settings.txt")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(csm_line(n, self.csm_cur[n]) for n in range(1, 23)) + "\n")
        self.set_status("Saved %s" % path)

    # ---- log -----------------------------------------------------------------------------
    def clear_log(self):
        self.log_events.clear()
        self.log_view = LogView(self.log_full.get())
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def save_log(self):
        path = filedialog.asksaveasfilename(title="Save log", defaultextension=".txt",
                                            filetypes=[("Text file", "*.txt")], initialfile="f100_log.txt")
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self.log_text.get("1.0", "end"))

    def on_close(self):
        self.dev.close()
        self.destroy()


def main():
    try:                                   # sharp text and the program's own taskbar icon on Windows
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("F100.DataDownloader")
    except Exception:
        pass
    App().mainloop()


if __name__ == "__main__":
    main()
