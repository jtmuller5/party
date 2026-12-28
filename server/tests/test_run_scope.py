"""An unattended run in its own systemd scope (loops/host.py)."""
import shutil
import subprocess
import time

import pytest

from party_server import competition_control as cc
from party_server.loops import host


@pytest.mark.skipif(not (shutil.which("systemd-run") and cc._user_bus()), reason="needs a user systemd")
def test_the_peak_memory_is_read_in_whichever_slice_the_run_is_in():
    chat = f"test{time.time_ns()}"
    argv = host.capped(["sleep", "20"], "200M", chat)
    argv.insert(argv.index("--"), "--slice=partytest.slice")
    proc, peaks = subprocess.Popen(argv), {}
    try:
        host.watch_peak(proc, chat, peaks)
        end = time.time() + 15
        while chat not in peaks and time.time() < end:
            time.sleep(0.1)
        assert peaks.get(chat, 0) > 0
    finally:
        proc.kill()
        proc.wait()
