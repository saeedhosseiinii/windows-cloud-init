# windows-cloud-init

**cloud-init for Windows guests on Proxmox VE.** It sets the password, SSH keys,
host name and IP addresses of a Windows virtual machine, grows the disk and runs your scripts.

It is a fork of [Cloudbase-Init](https://github.com/cloudbase/cloudbase-init) and replaces it in
place: the service, the folders, the options and the defaults have the same names.

> The other platforms of Cloudbase-Init, for example OpenStack, are still in the code but were not
> tested.

## What is new

- **Change the IP address and restart. That is all.** A new address, gateway or DNS server from the
  Cloud-Init tab is applied on the next boot, for IPv4 and IPv6. The scripts do not run again, and
  a password that you changed inside Windows is kept.
- **The address goes to the right adapter.** With two or more adapters, Windows can list them in
  another order than Proxmox VE. The order of the virtual hardware is used now.
- **Nothing is changed that you did not fill in.** No password on the Cloud-Init tab means that the
  password stays as it is, instead of a random one.
- **Fewer restarts after Sysprep.** A clone of Windows Server on Proxmox VE is ready after one restart
  instead of two or three, a clone of Windows 11 after two instead of three.
- **SSH keys work for administrators.**
- **Run everything again** with `cloudbase-init --reset`, for example before you make a template.

The first four need options that are off by default and on in the
[Proxmox VE sample](etc/cloudbase-init/cloudbase-init-proxmox.conf.sample).

## What is fixed

| | Cloudbase-Init 1.1.8 | windows-cloud-init |
| --- | --- | --- |
| IP address changed in Proxmox VE | all scripts run again, the password is set again | only the network changes |
| SSH key for a user in the Administrators group | logon refused | works |
| Passwords of cloud-config users | up to 20 characters | up to 127 characters |
| IPv4 and IPv6 on one adapter | only the IPv6 address is set | both are set |
| IPv6 gateway `fe80::1` | the network setup fails | works |
| Script without a file name in multi-part user data | never executed | executed |
| Certificates of HTTPS metadata services | not checked | checked |
| Copies of the metadata, with the password | stayed in `%TEMP%` | removed |

The full list, with the issue numbers and the 16 open pull requests that are included, is in
[CHANGES.md](CHANGES.md).

## Install on Proxmox VE

1. In the Windows guest, install the MSI from the [releases](../../releases). An installed
   Cloudbase-Init is replaced, and its configuration is kept.
2. Add the lines of the
   [Proxmox VE sample](etc/cloudbase-init/cloudbase-init-proxmox.conf.sample) to
   `C:\Program Files\Cloudbase Solutions\Cloudbase-Init\conf\cloudbase-init.conf`, and the three
   that its header names also to `cloudbase-init-unattend.conf` in the same folder.
3. Run Sysprep with the `Unattend.xml` of the same folder, as an administrator in `cmd`. Then convert
   the virtual machine to a template:

       cd /d "C:\Program Files\Cloudbase Solutions\Cloudbase-Init\conf"
       ..\bin\SetSetupComplete.cmd
       C:\Windows\System32\Sysprep\sysprep.exe /generalize /oobe /shutdown /unattend:Unattend.xml

4. Add a Cloud-Init drive to a clone and fill in the Cloud-Init tab:

       qm set 101 --ide2 local-lvm:cloudinit
       qm set 101 --cipassword --ipconfig0 ip=192.0.2.10/24,gw=192.0.2.1 --nameserver 192.0.2.53
       qm start 101

To change the address later, change `ipconfig0` and restart the guest.

On Windows 11, Sysprep disables the built-in Administrator. `enable_user_if_disabled = true` in the
sample enables this user again, after the password of the Cloud-Init tab is set. If there is only an SSH
key, the user gets a random password. Without both, it stays disabled. The default is `false`,
because some people disable this account on purpose. `false` does not change the state of the account: an
enabled account stays enabled, a disabled one stays disabled. This program never disables an account
because of this option. If you do not want the option, run `SetSetupComplete.cmd` and then add this line
at the top of `C:\Windows\Setup\Scripts\SetupComplete.cmd`, before Sysprep:

    net user "Administrator" /active:yes

This enables the account before the new password is set. If the Cloud-Init tab has no password, it stays
enabled with the password of the image.

The OS type of the virtual machine has to be a Windows type, otherwise Proxmox VE does not write
the password to the drive. The password on the drive is in clear text.

## Upgrade from Cloudbase-Init

Read [Before you upgrade](CHANGES.md#before-you-upgrade) first. Scripts and passwords are not
executed or set again by the upgrade itself.

To go back, uninstall windows-cloud-init first. The MSI of Cloudbase-Init 1.1.8 can not replace it.
Cloudbase-Init can execute the scripts and set the password once more after that.

## Documentation

All options, metadata services, plugins and user data formats of Cloudbase-Init work as in its
[documentation](https://cloudbase-init.readthedocs.io/). The new options are in
[CHANGES.md](CHANGES.md#new-options).

To build the MSI, see [installer/README.md](installer/README.md).

## License and names

Apache License 2.0, see [LICENSE](LICENSE). Most of this code was written by Cloudbase Solutions
and the contributors of Cloudbase-Init. This project is not made, supported or endorsed by
Cloudbase Solutions, by Canonical (cloud-init) or by Proxmox Server Solutions. The names belong to
their owners.
