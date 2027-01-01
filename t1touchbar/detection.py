"""Is this a T1 Mac with T1Bridge installed? Needs no root."""

import glob
import os
import shutil

IBRIDGE = ("05ac", "8600")


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def stack_installed():
    chip = any(
        (_read(os.path.join(dev, "idVendor")),
         _read(os.path.join(dev, "idProduct"))) == IBRIDGE
        for dev in glob.glob("/sys/bus/usb/devices/*"))
    return chip and shutil.which("t1bridge") is not None
