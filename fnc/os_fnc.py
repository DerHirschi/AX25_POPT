import sys
import os
import platform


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

