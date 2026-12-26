"""Limit report reads to local media without following remote links."""

import stat
import sys
from pathlib import Path

if sys.platform == "win32":
    from ctypes import windll

# Removable, fixed, optical or RAM drive. Reject remote and unknown devices.
_LOCAL_DRIVES = {2, 3, 5, 6}


def _local(path: Path) -> bool:
    absolute = path.absolute()
    if absolute.as_posix().startswith("//"):
        return False
    if sys.platform == "win32":
        if windll.kernel32.GetDriveTypeW(absolute.anchor) not in _LOCAL_DRIVES:
            return False
        for item in [*reversed(absolute.parents), absolute]:
            attrs = item.lstat().st_file_attributes
            if attrs & (
                stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE
            ):
                return False
    return not any(p.is_symlink() for p in (*absolute.parents, absolute))


def is_local_file(path: Path) -> bool:
    return _local(path) and path.is_file()


def is_local_folder(path: Path) -> bool:
    return _local(path) and path.is_dir()
