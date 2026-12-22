import sys
import os
import platform
import time

# os.replace() on Windows fails with PermissionError while another program has the target open: virus
# scanner, indexer, and OneDrive/Dropbox when PoPT lies in a synced folder (Desktop, Documents). Such locks
# are short (same rule as cfg.cfg_fnc.write_file_atomic).
REPLACE_ATTEMPTS = 5
REPLACE_DELAY = 0.1     # seconds between attempts


def is_linux():
    return 'linux' in sys.platform


def is_windows():
    # startswith: 'darwin' (macOS) contains 'win' too (P5: macOS was taken for Windows)
    return sys.platform.startswith('win')

def is_macos():
    return platform.system() == 'Darwin'

"""
def is_raspberry():
    if is_windows():
        return False
    if os.uname()[1] == 'raspberrypi':
        return True
    return False
"""

def get_root_dir():
    return os.getcwd()


def path_exists(path):
    return os.path.exists(path)


def replace_retry(src, dst, attempts=REPLACE_ATTEMPTS, delay=REPLACE_DELAY, sleep=time.sleep):
    """ os.replace(), repeated on PermissionError; the last error is raised (stdlib only, no log) """
    for attempt in range(1, max(1, attempts) + 1):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt >= attempts:
                raise
            sleep(delay)

