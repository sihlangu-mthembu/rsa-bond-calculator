import subprocess
import sys


def test_help_can_be_printed():
    """A bare % in a help text made --help crash."""
    r = subprocess.run([sys.executable, "-m", "rsabond.cli", "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "1% yield" in r.stdout
