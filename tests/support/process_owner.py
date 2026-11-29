"""Exit a disposable worker if its owning fixture is killed, including on Windows."""
import os
import threading
import time

import psutil


def watch_owner(owner_pid: int):
    # psutil retains process identity (PID + creation time), avoiding PID-reuse mistakes.
    if owner_pid <= 0 or owner_pid == os.getpid():
        raise ValueError("Expected a separate fixture owner")
    try:
        owner = psutil.Process(owner_pid)
    except psutil.NoSuchProcess:
        os._exit(0)

    def watch():
        while True:
            try:
                alive = owner.is_running() and owner.status() != psutil.STATUS_ZOMBIE
            except psutil.NoSuchProcess:
                alive = False
            if not alive:
                for child in psutil.Process().children(recursive=True):
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                os._exit(0)
            time.sleep(.25)

    threading.Thread(target=watch, name="isolated-fixture-owner", daemon=True).start()
