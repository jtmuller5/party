"""Loaders: run in name order in the run directory, output and exit codes reported, the
non-scripts skipped, a missing load/ folder silent. Run: .venv/bin/python3 test_loaders.py"""
import os
import subprocess
import tempfile

from party_server.loops import loaders

LOCAL = {"target": "local", "name": "chonky"}


def repo() -> str:
    d = tempfile.mkdtemp()
    subprocess.run(["git", "init", "-q", d], check=True)
    return d


def write(path: str, text: str, mode: int = 0o644) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def test_none():
    d = repo()
    assert loaders.run(LOCAL, d, "x") == []
    assert loaders.block("x", []) == ""
    # Not a git repo: no folder, no loaders.
    assert loaders.run(LOCAL, tempfile.mkdtemp(), "x") == []


def test_runs():
    d = repo()
    load = os.path.join(d, ".party/loops/feed/load")
    write(load + "/20-second.py", "import os\nprint('py', os.getcwd() == os.environ['GUS_RUN_DIR'])\n")
    write(load + "/10-first.sh", "echo first $GUS_LOOP_NAME; echo oops >&2; exit 3\n")
    write(load + "/30-exec", "#!/bin/sh\nprintf '%s' \"$GUS_LOOP_DIR\" | tail -c 18\n", 0o755)
    write(load + "/README.md", "not a loader\n")
    write(load + "/40-big.sh", "head -c 9000 /dev/zero | tr '\\0' a\n")
    got = loaders.run(LOCAL, d, "feed", "id1", "Feed")
    assert [r["name"] for r in got] == ["10-first.sh", "20-second.py", "30-exec", "40-big.sh"], got
    assert got[0]["code"] == 3 and "first Feed" in got[0]["output"] and "oops" in got[0]["output"]
    assert got[1]["code"] == 0 and got[1]["output"] == "py True", got[1]
    assert got[2]["output"] == "/.party/loops/feed", got[2]
    assert got[3]["size"] == 9000 and len(got[3]["output"]) == loaders.OUT_MAX
    text = loaders.block("feed", got)
    assert "### 10-first.sh (exit 3," in text
    assert "[cut: 9,000 characters" in text
    assert text.startswith("--- " + loaders.HEAD)


if __name__ == "__main__":
    test_none()
    test_runs()
    print("ok")
