"""The other tools of the company, for the Ask box: the complaints agent, the AML agent and the company assistant.

Each one is read by a small process of its own (other_tool.py), which uses that tool's code on a temporary copy of its data. Nothing of it is
kept in the CRM. Where each tool is, stands in settings.json.
"""
import atexit
import json
import logging
import subprocess
import sys
import threading
from pathlib import Path

from app.model import ModelStopped, settings

HERE = Path(__file__).resolve().parent
ITS_FILE = {"complaints": "complaints.db", "aml": "", "documents": "library.db"}  # without it there is nothing to read. The AML agent has its ratings before its first start
LONGEST = 900  # seconds. After this, an answer will not come


class NotOpen(Exception):
    """The data of this tool cannot be opened now."""
    def __init__(self, tool):
        super().__init__(tool)
        self.tool = tool


class Neighbour:
    def __init__(self, tool):
        self.tool, self.process, self.lock = tool, None, threading.Lock()
        atexit.register(self.stop)

    def _place(self):
        """(folder with the code, folder with the data, Python) from settings.json. A path without a drive starts at the CRM's folder."""
        said = settings()["other_tools"][self.tool]
        code, data = (HERE.parent / said[key] for key in ("code", "data"))
        own = [code / ".venv" / "Scripts" / "python.exe", code / ".venv" / "bin" / "python"] if not said["python"] else [HERE.parent / said["python"]]
        return code, data, next((str(file) for file in own if file.exists()), sys.executable)

    def ask(self, **asked):
        code, data, python = self._place()
        if not (data / ITS_FILE[self.tool]).exists() and ITS_FILE[self.tool] or not (code / "app").exists():
            raise NotOpen(self.tool)
        with self.lock:
            place = [self.tool, str(code), str(data), settings()["address"], settings()["model"]]
            if not self.process or self.process.poll() is not None or self.process.args[3:] != place:
                self.stop()
                self.process = subprocess.Popen([python, "-B", str(HERE / "other_tool.py"), *place], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8",
                                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            too_long = threading.Timer(LONGEST, self.process.kill)
            too_long.start()
            try:
                self.process.stdin.write(json.dumps(asked) + "\n")
                self.process.stdin.flush()
                line = self.process.stdout.readline()
            except OSError:
                line = ""
            finally:
                too_long.cancel()
        reply = json.loads(line) if line else {"problem": "It stopped"}
        if "model_stopped" in reply:
            raise ModelStopped(reply["model_stopped"])
        if "problem" in reply:
            logging.warning("The CRM could not read %s: %s", self.tool, reply["problem"])
            raise NotOpen(self.tool)
        return reply["found"]

    def stop(self):
        """Closing its input ends the process, and it then throws its copy away."""
        if self.process and self.process.poll() is None:
            self.process.stdin.close()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        if self.process:
            self.process.stdout.close()
        self.process = None
