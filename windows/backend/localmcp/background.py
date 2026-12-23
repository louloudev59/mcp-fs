"""Surveille le gestionnaire et le relance s'il s'interrompt anormalement."""

from __future__ import annotations

import subprocess
import time
from collections import deque

from .paths import START_SCRIPT, Paths, python_executable
from .win32 import CREATE_NO_WINDOW, SingleInstance

ALREADY_RUNNING = 3  # code de sortie du gestionnaire quand un autre est actif
MAX_LOG = 1024 * 1024
MAX_FAILURES = 5
FAILURE_WINDOW = 60


def main() -> int:
    paths = Paths.from_env()
    paths.prepare()
    instance = SingleInstance(f"{paths.scope}-background")
    if not instance.acquired:
        return 0
    failures: deque[float] = deque(maxlen=MAX_FAILURES)
    command = [python_executable(console=True), "-X", "utf8", "-u", str(START_SCRIPT), "manager"]
    while True:
        log = paths.manager_log
        mode = "wb" if log.exists() and log.stat().st_size > MAX_LOG else "ab"
        with log.open(mode) as output:
            code = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=output,
                creationflags=CREATE_NO_WINDOW,
            ).returncode
        if code in (0, ALREADY_RUNNING):
            return 0
        failures.append(time.monotonic())
        if len(failures) == MAX_FAILURES and failures[-1] - failures[0] < FAILURE_WINDOW:
            return 1
        time.sleep(3)
