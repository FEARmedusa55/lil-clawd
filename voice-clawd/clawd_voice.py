"""Clawd voice popup: Ctrl+Alt+Space, talk or type, Claude Haiku answers and can do a few safe things.

Speech is turned into text on this PC; only the text goes to Claude, through the signed-in `claude` CLI.
Run: pythonw clawd_voice.py      Self-check: python clawd_voice.py --test
"""
import ctypes
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import webbrowser
from ctypes import wintypes
from pathlib import Path
from urllib.parse import urlparse

MODEL = "claude-haiku-5-5"
SPRITES = Path(__file__).parent / "sprites"
RATE = 16000
MEDIA_KEYS = {"playpause": 0xB3, "next": 0xB0, "previous": 0xB1, "mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF}
NO_WINDOW = subprocess.CREATE_NO_WINDOW
PROMPT = Path(__file__).parent / "prompt.txt"  # a file: claude.cmd cuts an argument at a line break


def parse_reply(text):
    """Haiku's reply as (words, action); plain text counts as words."""
    found = re.search(r"\{.*\}", text, re.S)
    try:
        data = json.loads(found[0]) if found else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        return text.strip(), None
    action = data.get("action")
    return str(data.get("say") or ""), action if isinstance(action, dict) else None


def is_web_url(url):
    parts = urlparse(str(url))
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def find_app(name, apps):
    """The Start menu app id best matching a spoken name, or None."""
    names = {n.lower(): i for n, i in apps.items()}
    wanted = str(name).lower().strip()
    if not wanted:
        return None
    if wanted in names:
        return names[wanted]
    starts = sorted((n for n in names if n.startswith(wanted)), key=len)
    close = starts or difflib.get_close_matches(wanted, names, 1, 0.75)
    return names[close[0]] if close else None


def ask_haiku(history, text):
    lines = [f"{who}: {said}" for who, said in history] + [f"Person: {text}"]
    claude = shutil.which("claude")
    if not claude:
        raise RuntimeError("I can't find the claude command.")
    done = subprocess.run(
        [claude, "-p", "--model", MODEL, "--tools", "WebSearch", "--allowedTools", "WebSearch", "--safe-mode",
         "--strict-mcp-config", "--no-session-persistence", "--output-format", "json", "--system-prompt-file", str(PROMPT)],
        input="\n".join(lines), capture_output=True, text=True, encoding="utf-8", timeout=90,
        cwd=tempfile.gettempdir(), creationflags=NO_WINDOW)
    try:
        out = json.loads(done.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(done.stderr.strip()[:200] or "Claude didn't answer.") from None
    if out.get("is_error"):
        raise RuntimeError(str(out.get("result"))[:200])
    return parse_reply(out["result"])


def record(stop, on_level):
    """Microphone audio until the person stops talking; None if nothing was said.

    Calls on_level(loudness, whether speech has been heard) for every 50 ms.
    """
    import numpy as np
    import sounddevice as sd
    block = RATE // 20  # 50 ms
    chunks, noise, spoke, quiet = [], [], False, 0
    with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=block) as mic:
        for i in range(20 * 20):  # 20 s at most
            if stop.is_set():
                return None
            data = mic.read(block)[0][:, 0].copy()
            chunks.append(data)
            level = float(np.sqrt(np.mean(data ** 2)))
            if i < 5:
                noise.append(level)
                on_level(level, False)
                continue
            # shortcut: a loudness threshold, use a real voice detector if noisy rooms cut people off
            if level > max(0.01, 3 * min(noise)):
                spoke, quiet = True, 0
            else:
                quiet += 1
            on_level(level, spoke)
            if spoke and quiet > 24:  # 1.2 s of silence
                break
            if not spoke and i > 20 * 6:
                return None
    return np.concatenate(chunks) if spoke else None


def self_test():
    assert parse_reply('```json\n{"say": "Hi", "action": null}\n```') == ("Hi", None)
    assert parse_reply('{"say": "Ok", "action": {"type": "timer", "seconds": 5}}')[1]["seconds"] == 5
    assert parse_reply("just words") == ("just words", None)
    assert parse_reply('{"say": broken}') == ('{"say": broken}', None)
    assert is_web_url("https://a.com/x") and not is_web_url("file:///C:/x") and not is_web_url("javascript:1")
    apps = {"Spotify": "s", "Google Chrome": "g", "Calculator": "c"}
    assert find_app("spotify", apps) == "s" and find_app("calc", apps) == "c" and find_app("calculater", apps) == "c"
    assert find_app("rm -rf", apps) is None and find_app("", apps) is None
    print("ok")


def main():
    from PySide6.QtCore import QAbstractNativeEventFilter, QDir, QLockFile, QObject, QSize, Qt, QTimer, Signal
    from PySide6.QtGui import QAction, QCursor, QGuiApplication, QIcon, QMovie, QPixmap
    from PySide6.QtTextToSpeech import QTextToSpeech
    from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QProgressBar, QPushButton,
                                   QSystemTrayIcon, QVBoxLayout, QWidget)

    app = QApplication(sys.argv)
    app.setApplicationName("Clawd")
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(QDir.tempPath() + "/clawd-voice.lock")
    if not lock.tryLock(100):
        return print("Clawd is already running.")

    class Bridge(QObject):  # worker threads talk to the window through these
        level = Signal(int, float, bool)
        recorded = Signal(int)
        heard = Signal(int, str)
        answered = Signal(int, str, object)
        failed = Signal(int, str)

    class Popup(QWidget):
        def __init__(self):
            super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setWindowTitle("Clawd")
            self.bridge = Bridge()
            self.bridge.level.connect(self.on_level)
            self.bridge.recorded.connect(self.on_recorded)
            self.bridge.heard.connect(self.on_heard)
            self.bridge.answered.connect(self.on_answer)
            self.bridge.failed.connect(self.on_failed)
            self.job = 0  # results from an older job are dropped
            self.stop = threading.Event()
            self.history, self.apps, self.timers, self.whisper = [], {}, set(), None
            self.whisper_lock = threading.Lock()
            self.voice = QTextToSpeech(self)
            self.voice.stateChanged.connect(self.on_voice)

            card = QFrame(objectName="card")
            self.setStyleSheet("""
                #card { background: #262624; border: 1px solid #4a4a46; border-radius: 22px; }
                QLabel { color: #f0eee6; font: 11pt 'Segoe UI'; }
                QLineEdit { background: #30302e; color: #f0eee6; border: 1px solid #5e5d59; border-radius: 12px;
                            padding: 8px 12px; font: 11pt 'Segoe UI'; }
                QLineEdit:focus, QPushButton:focus { border: 1px solid #d97757; }
                QPushButton { background: #d97757; color: #141413; border: 1px solid #d97757; border-radius: 12px;
                              padding: 8px 14px; font: 600 10pt 'Segoe UI'; }
                #close { background: transparent; color: #b0aea5; border: 1px solid transparent; padding: 0;
                         font: 14pt 'Segoe UI'; }
                #close:hover { color: #f0eee6; background: #3d3d3a; }
                #close:focus { border: 1px solid #d97757; }
                QProgressBar { background: #3d3d3a; border: none; border-radius: 4px; }
                QProgressBar::chunk { background: #87867f; border-radius: 4px; }
                QProgressBar[hearing="true"]::chunk { background: #7fbf6a; }""")
            self.clawd = QLabel(alignment=Qt.AlignHCenter | Qt.AlignBottom)
            self.clawd.setFixedSize(150, 130)
            self.words = QLabel(wordWrap=True, textFormat=Qt.PlainText)
            self.words.setMinimumHeight(66)
            self.box = QLineEdit(placeholderText="Ask Clawd…")
            self.box.returnPressed.connect(lambda: self.ask(self.box.text()))
            self.box.textEdited.connect(self.on_typing)
            self.mic = QPushButton("Speak", clicked=self.toggle_mic)
            self.close_button = QPushButton("×", objectName="close", toolTip="Close (Esc)", clicked=self.dismiss)
            self.close_button.setAccessibleName("Close")
            self.close_button.setFixedSize(30, 30)
            self.meter = QProgressBar(textVisible=False, maximum=100)
            self.meter.setAccessibleName("Microphone level")
            self.meter.setFixedHeight(8)
            keep = self.meter.sizePolicy()
            keep.setRetainSizeWhenHidden(True)  # the window stays the same height
            self.meter.setSizePolicy(keep)
            self.meter.hide()
            top = QHBoxLayout()
            top.addWidget(self.words, 1)
            top.addWidget(self.close_button, 0, Qt.AlignTop)
            row = QHBoxLayout()
            row.addWidget(self.box, 1)
            row.addWidget(self.mic)
            side = QVBoxLayout()
            side.addLayout(top, 1)
            side.addWidget(self.meter)
            side.addLayout(row)
            inner = QHBoxLayout(card)
            inner.setContentsMargins(16, 14, 18, 16)
            inner.addWidget(self.clawd)
            inner.addLayout(side, 1)
            outer = QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.addWidget(card)
            self.setFixedWidth(620)
            self.act("Waving")
            threading.Thread(target=self.load, daemon=True).start()

        def load(self):
            """Slow start-up work: the app list and the speech model."""
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json"],
                capture_output=True, text=True, encoding="utf-8", creationflags=NO_WINDOW).stdout
            try:
                self.apps = {a["Name"]: a["AppID"] for a in json.loads(out)}
            except (json.JSONDecodeError, TypeError, KeyError):
                pass  # opening apps then says it can't find them
            try:
                self.get_whisper()
            except Exception:
                pass  # listening tries again and shows the reason

        def get_whisper(self):
            with self.whisper_lock:
                if self.whisper is None:
                    from faster_whisper import WhisperModel
                    self.whisper = WhisperModel("small", device="cpu", compute_type="int8")
                return self.whisper

        def act(self, name):
            movie = QMovie(str(SPRITES / f"{name}.gif"), parent=self)
            movie.jumpToFrame(0)
            size = movie.currentPixmap().size()  # the GIFs are 10 px to a sprite pixel
            scale = min(0.5, 146 / size.width(), 126 / size.height())
            movie.setScaledSize(QSize(round(size.width() * scale), round(size.height() * scale)))
            old = self.clawd.movie()
            self.clawd.setMovie(movie)
            movie.start()
            if old:
                old.deleteLater()

        def show_words(self, text, sprite):
            self.words.setText(text)
            self.act(sprite)
            self.adjustSize()
            self.place()

        def place(self):
            screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            area = screen.availableGeometry()
            self.move(area.center().x() - self.width() // 2, area.bottom() - self.height() - 40)

        def toggle(self):
            if self.isVisible():
                return self.dismiss()
            self.box.clear()
            self.show()
            self.raise_()
            self.activateWindow()
            self.box.setFocus()
            self.listen()

        def new_job(self):
            self.job += 1
            self.stop.set()  # end any recording still going
            self.stop = threading.Event()
            self.voice.stop()
            self.mic.setText("Speak")
            self.meter.hide()
            return self.job, self.stop

        def dismiss(self):
            self.new_job()
            self.hide()

        def keyPressEvent(self, event):
            if event.key() == Qt.Key_Escape:
                self.dismiss()

        def on_typing(self):
            if self.mic.text() == "Stop":
                self.new_job()
                self.show_words("Go ahead, I'm reading.", "LookingAround")

        def toggle_mic(self):
            if self.mic.text() == "Stop":
                self.new_job()
                self.show_words("Okay, not listening.", "LookingAround")
            else:
                self.listen()

        def listen(self):
            job, stop = self.new_job()
            self.mic.setText("Stop")
            self.silent = 0
            self.on_level(job, 0.0, False)
            self.meter.show()
            self.show_words("I'm listening…", "LookingAround")

            def work():
                try:
                    audio = record(stop, lambda level, spoke: self.bridge.level.emit(job, level, spoke))
                    text = ""
                    if audio is not None:
                        self.bridge.recorded.emit(job)
                        parts, _ = self.get_whisper().transcribe(audio, beam_size=1, vad_filter=True)
                        text = " ".join(p.text.strip() for p in parts)
                    self.bridge.heard.emit(job, text)
                except Exception as error:
                    self.bridge.failed.emit(job, f"I couldn't use the microphone: {error}")
            threading.Thread(target=work, daemon=True).start()

        def on_level(self, job, level, spoke):
            if job != self.job:
                return
            self.meter.setValue(int(min(1, level * 8) ** 0.5 * 100))
            if self.meter.property("hearing") != spoke:
                self.meter.setProperty("hearing", spoke)
                self.meter.style().polish(self.meter)
                if spoke:
                    self.show_words("I can hear you…", "Excited")
            self.silent = self.silent + 1 if level < 0.0005 else 0
            if self.silent == 40:  # 2 s of nothing at all: not a quiet room, a dead microphone
                import sounddevice as sd
                self.show_words(f"No sound at all from \"{sd.query_devices(kind='input')['name']}\". "
                                "Pick another input in Windows sound settings, or type.", "Disappointed")

        def on_recorded(self, job):
            if job == self.job:
                self.mic.setText("Speak")
                self.meter.hide()
                self.show_words("Got it, one moment…", "Thinking")

        def on_heard(self, job, text):
            if job != self.job:
                return
            self.mic.setText("Speak")
            self.meter.hide()
            if text:
                self.box.setText(text)
                self.ask(text)
            else:
                if self.silent < 40:  # else the words already say the microphone is silent
                    self.show_words("I didn't hear anything. Press Speak to try again, or type.", "Swaying")

        def ask(self, text):
            text = text.strip()
            if not text:
                return
            job, _ = self.new_job()
            self.show_words("Thinking…", "Thinking")
            history = list(self.history)

            def work():
                try:
                    say, action = ask_haiku(history, text)
                    self.history = (history + [("Person", text), ("Clawd", say)])[-12:]
                    self.bridge.answered.emit(job, say, action)
                except subprocess.TimeoutExpired:
                    self.bridge.failed.emit(job, "That took too long. Try again?")
                except Exception as error:
                    self.bridge.failed.emit(job, str(error))
            threading.Thread(target=work, daemon=True).start()

        def on_answer(self, job, say, action):
            if job != self.job:
                return
            problem = self.do(action) if action else None
            self.box.clear()
            self.speak(problem or say, "Disappointed" if problem else "Excited")

        def on_failed(self, job, why):
            if job == self.job:
                self.mic.setText("Speak")
                self.meter.hide()
                self.show_words(why, "Facepalm")

        def speak(self, text, sprite):
            self.show_words(text, sprite)
            self.voice.say(text)

        def on_voice(self, state):
            if state == QTextToSpeech.State.Ready and self.isVisible() and self.mic.text() == "Speak" \
                    and not self.words.text().endswith("…"):
                self.act("LookingAroundEyesOnly")

        def do(self, action):
            """Carry out one allowed action; returns what went wrong, if anything."""
            kind = action.get("type")
            if kind == "open_app":
                app_id = find_app(action.get("name", ""), self.apps)
                if not app_id:
                    return f"I couldn't find an app called {action.get('name')}."
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])
            elif kind == "open_url":
                if not is_web_url(action.get("url")):
                    return "That isn't a web address I can open."
                webbrowser.open(action["url"])
            elif kind == "timer":
                try:
                    seconds = float(action.get("seconds"))
                except (TypeError, ValueError):
                    seconds = 0
                if not 0 < seconds <= 86400:
                    return "I can only set timers of up to a day."
                timer = QTimer(self, singleShot=True, interval=int(seconds * 1000))
                timer.timeout.connect(lambda: self.ring(timer, str(action.get("label") or "timer")))
                self.timers.add(timer)
                timer.start()
            elif kind == "media" and action.get("key") in MEDIA_KEYS:
                key = MEDIA_KEYS[action["key"]]
                for _ in range(5 if action["key"].startswith("volume") else 1):  # each press is 2%
                    ctypes.windll.user32.keybd_event(key, 0, 0, 0)
                    ctypes.windll.user32.keybd_event(key, 0, 2, 0)
            else:
                return "I don't know how to do that yet."

        def ring(self, timer, label):
            self.timers.discard(timer)
            timer.deleteLater()
            self.new_job()
            self.show()
            self.speak(f"Time's up: {label}!", "JumpingHappy")

    popup = Popup()

    class Hotkey(QAbstractNativeEventFilter):
        def nativeEventFilter(self, kind, message):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312 and msg.wParam == 1:  # WM_HOTKEY
                popup.toggle()
                return True, 0
            return False, 0

    hotkey = Hotkey()
    app.installNativeEventFilter(hotkey)

    first = QMovie(str(SPRITES / "Waving.gif"))
    first.jumpToFrame(0)
    tray = QSystemTrayIcon(QIcon(QPixmap(first.currentPixmap())), app)
    menu = QMenu()
    menu.addAction(QAction("Ask Clawd", menu, triggered=popup.toggle))
    menu.addAction(QAction("Quit", menu, triggered=app.quit))
    tray.setContextMenu(menu)
    tray.activated.connect(lambda why: popup.toggle() if why == QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.show()

    told = False

    def claim():
        """Take Ctrl+Alt+Space; keep trying while another program (Claude's Quick Entry) holds it."""
        nonlocal told
        if ctypes.windll.user32.RegisterHotKey(None, 1, 0x0001 | 0x0002 | 0x4000, 0x20):
            tray.setToolTip("Clawd: Ctrl+Alt+Space")
            retry.stop()
            print("hotkey ready", flush=True)
        elif not told:
            told = True
            tray.setToolTip("Clawd: waiting for Ctrl+Alt+Space")
            tray.showMessage("Ctrl+Alt+Space is taken", "Turn off the Quick Entry shortcut in Claude's settings and "
                             "I'll take over. Until then, click me here.")
            print("hotkey taken", flush=True)

    retry = QTimer(interval=3000, timeout=claim)
    retry.start()
    claim()
    if "--show" in sys.argv:
        popup.toggle()
    sys.exit(app.exec())


if __name__ == "__main__":
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    self_test() if "--test" in sys.argv else main()
