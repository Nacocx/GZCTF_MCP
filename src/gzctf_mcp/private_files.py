"""Owner-private application state and exclusive workspace downloads."""

import os
import stat
from contextlib import contextmanager
from pathlib import Path


def _windows_acl(path: Path, *, existing_private: bool):
    import ntsecuritycon
    import pywintypes
    import win32api
    import win32con
    import win32security as security

    try:
        token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        user, _ = security.GetTokenInformation(token, security.TokenUser)
        descriptor = security.GetNamedSecurityInfo(
            str(path),
            security.SE_FILE_OBJECT,
            security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION,
        )
        if descriptor.GetSecurityDescriptorOwner() != user:
            raise PermissionError("Private path must belong to the current user")
        if existing_private:
            # Never adopt state that could already have been edited by another account.
            acl = descriptor.GetSecurityDescriptorDacl()
            if (
                acl is None
                or not acl.GetAceCount()
                or any(acl.GetAce(i)[-1] != user for i in range(acl.GetAceCount()))
            ):
                raise PermissionError("Existing application state is not private")
            return
        acl = security.ACL()
        acl.AddAccessAllowedAceEx(
            security.ACL_REVISION_DS,
            win32con.OBJECT_INHERIT_ACE | win32con.CONTAINER_INHERIT_ACE,
            ntsecuritycon.FILE_ALL_ACCESS,
            user,
        )
        security.SetNamedSecurityInfo(
            str(path),
            security.SE_FILE_OBJECT,
            security.DACL_SECURITY_INFORMATION | security.PROTECTED_DACL_SECURITY_INFORMATION,
            None,
            None,
            acl,
            None,
        )
    except pywintypes.error as exc:
        raise PermissionError("Could not secure the private directory") from exc


@contextmanager
def _directory(path: Path, *, downloads=False):
    try:
        path.mkdir(mode=0o700)
        created = True
    except FileExistsError:
        created = False
    if os.name == "nt":
        info = path.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise PermissionError("Expected a local directory without links or junctions")
        # Replacing an inheritable Windows ACL also changes existing child files.
        # Verify previously existing directories without rewriting their contents.
        _windows_acl(path, existing_private=not created)
        yield None
        return

    # Keep the checked directory open through creation and any failed-download cleanup.
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid():
            raise PermissionError("Directory must belong to the current user")
        if stat.S_IMODE(info.st_mode) != 0o700:
            if not downloads:
                raise PermissionError("Existing application state is not private")
            os.fchmod(fd, 0o700)
        yield fd
    finally:
        os.close(fd)


def private_directory(path: Path) -> Path:
    with _directory(path):
        return path


def app_directory() -> Path:
    return Path.home().resolve(strict=True) / ".gzctf-mcp"


def check_private_file(path: Path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise PermissionError("Expected a private regular file without links")
    if os.name == "nt":
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise PermissionError("Unexpected reparse point in application state")
        _windows_acl(path, existing_private=True)
    elif info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise PermissionError("Application file is not private")


@contextmanager
def download_file(folder: Path, filename: str):
    with _directory(folder, downloads=True) as directory:
        target = folder / filename if directory is None else filename
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(target, flags, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb") as output:
                if os.name == "nt":
                    check_private_file(folder / filename)
                yield output
        except BaseException:
            try:
                os.unlink(target, dir_fd=directory)
            except FileNotFoundError:
                pass
            raise
