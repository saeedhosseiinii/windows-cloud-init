# The installer

`Build.ps1` builds the MSI on a 64-bit Windows with the C++ build tools of Visual Studio:

    .\installer\Build.ps1 -Version 1.2.0

This folder comes from [cloudbase-init-installer](https://github.com/cloudbase/cloudbase-init-installer),
commit `514d5ac` (Apache 2.0). It keeps the service name, the folders and the installer properties of
the official MSI, and replaces an installed official version. The other direction does not work, see
"Known limits" in [CHANGES.md](../CHANGES.md#known-limits). The changes:

- An existing `cloudbase-init.conf` is kept. `OVERWRITE_CONFIG=1` writes a new one.
- A service that runs as `LocalSystem` keeps this account.
- The shared code of the custom actions is not written to `%WINDIR%\Temp` any more.
- `Unattend.xml` does not ask for a restart after the host name was set.
- The HTML manual of Python is not in the MSI.
- New name, pictures and upgrade code. The check for a new version on cloudbase.it is off.
- One build script, without Visual Studio project files and without 32-bit files.

`Binaries` has the files of the original repository. The source of `UtilsActions.dll` is in
`UtilsActions`, and `OpenStackService.exe` comes from
[OpenStackService](https://github.com/cloudbase/OpenStackService). `mtools` (GPL 3) and `bsdtar` are
separate programs with their own licenses next to them.
