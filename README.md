# windows-cloud-init

**cloud-init for Windows virtual machines.** It sets the password, SSH keys,
host name and IP addresses of a Windows guest, grows the disk and runs your scripts.

It is a fork of [Cloudbase-Init](https://github.com/cloudbase/cloudbase-init) and replaces it in
place: the service, the folders, the options and the defaults have the same names.

It has all metadata services of Cloudbase-Init: config drive, NoCloud, OpenStack, Amazon EC2, Azure,
Google Cloud, VMware and more.

## What is new

- **Change the IP address and restart. That is all.** A new address, gateway or DNS server on the
  Cloud-Init drive is applied on the next boot, for IPv4 and IPv6. If only the network changed, the
  scripts do not run again, and a password that you changed inside Windows is kept.
- **Change to DHCP the same way,** also from a static address: DHCP for IPv4, DHCPv6 or router
  advertisements for IPv6. With `network_config_update = on_change`, as in the sample, this change
  does not remove an address that you added by hand.
- **The address goes to the right adapter.** With two or more adapters, Windows can list them in
  another order than the hypervisor. The order of the virtual hardware is used now.
- **Nothing is changed that you did not fill in.** No password in the metadata means that the
  password stays as it is, instead of a random one.
- **Fewer restarts after Sysprep.** A clone of Windows Server is ready after one restart
  instead of two or three, a clone of Windows 11 after two instead of three.
- **A disabled Administrator is enabled again,** if the metadata has a password or an SSH key.
  Sysprep disables this user on Windows 11.
- **SSH keys work for administrators.**
- **Run everything again** with `cloudbase-init --reset`, for example before you make a template.
- **New disks online** with `san_policy = OnlineAll`, and **the result of the last run** for other
  programs with `status_file` and `cloudbase-init --status`.

The first six need options that are off by default and on in the
[sample configuration](etc/cloudbase-init/cloudbase-init-proxmox.conf.sample).

## What is fixed

| | Cloudbase-Init 1.1.8 | windows-cloud-init |
| --- | --- | --- |
| IP address changed on the Cloud-Init drive | ignored, or all scripts run again and the password is set again, depending on the platform | only the network changes, with `network_config_update = on_change` |
| SSH key for a user in the Administrators group | logon refused | works |
| Passwords of cloud-config users | up to 20 characters | up to 127 characters |
| IPv4 and IPv6 on one adapter | only the IPv6 address is set | both are set |
| IPv6 gateway `fe80::1` | the network setup fails | works |
| Script without a file name in multi-part user data | never executed | executed |
| Certificates of HTTPS metadata services | not checked | checked |
| Copies of the metadata, with the password | stayed in `%TEMP%` | removed |

The full list, with the issue numbers and the 16 open pull requests that are included, is in
[CHANGES.md](CHANGES.md).

## Install

1. In the Windows guest, install the MSI from the [releases](../../releases). An installed
   Cloudbase-Init is replaced, and its configuration is kept.
2. Add the lines of the
   [sample configuration](etc/cloudbase-init/cloudbase-init-proxmox.conf.sample) to
   `C:\Program Files\Cloudbase Solutions\Cloudbase-Init\conf\cloudbase-init.conf`, and the two
   that its header names also to `cloudbase-init-unattend.conf` in the same folder.
3. Run Sysprep with the `Unattend.xml` of the same folder, as an administrator in `cmd`. Then convert
   the virtual machine to a template:

       cd /d "C:\Program Files\Cloudbase Solutions\Cloudbase-Init\conf"
       ..\bin\SetSetupComplete.cmd
       C:\Windows\System32\Sysprep\sysprep.exe /generalize /oobe /shutdown /unattend:Unattend.xml

4. Give a clone a Cloud-Init drive with its settings. For example, on Proxmox VE:

       qm set 101 --ide2 local-lvm:cloudinit
       qm set 101 --cipassword --ipconfig0 ip=192.0.2.10/24,gw=192.0.2.1 --nameserver 192.0.2.53
       qm start 101

To change the address later, change it on the drive (here `ipconfig0`) and restart the guest. The OS type
of the virtual machine has to be a Windows type there, otherwise the password is not written to the drive.
The password on the drive is in clear text.

**Only a pure network change leaves everything else alone.** With a new password, SSH key or host name on
the drive, the guest is a new instance: everything runs again on the next boot, your scripts too.

On Windows 11, Sysprep disables the built-in Administrator. `enable_user_if_disabled = true` in the
sample enables this user again, after the password of the drive is set. If there is only an SSH
key, the user gets a random password. Without both, it stays disabled. The default is `false`,
because some people disable this account on purpose. `false` does not change the state of the account: an
enabled account stays enabled, a disabled one stays disabled. This program never disables an account
because of this option. If you do not want the option, run `SetSetupComplete.cmd` and then add this line
at the top of `C:\Windows\Setup\Scripts\SetupComplete.cmd`, before Sysprep:

    net user "Administrator" /active:yes

**Use this line only if every clone gets a password on the drive.** It enables the account in any
case, also without a new password:

- Windows 11 (26H2) then keeps the password of the image.
- On Windows Server 2022 and 2025, Sysprep removes that password. Administrator is then enabled with an
  empty password that must be changed at the first logon. Server 2016 and 2019 were not measured for this.

The option is the safer way, because it does not enable the account without a password or an SSH key.

## Upgrade from Cloudbase-Init

Some fixes change the behavior without a new option. For example, HTTPS certificates of metadata
services are checked now. See the list in [Before you upgrade](CHANGES.md#before-you-upgrade).

The upgrade itself does not run the scripts or set the password again.

To go back to Cloudbase-Init 1.1.8:

1. Save your own `cloudbase-init.conf` and `cloudbase-init-unattend.conf`. The MSI of Cloudbase-Init
   replaces both.
2. Uninstall windows-cloud-init. The MSI of Cloudbase-Init can not replace it, see
   [Known limits](CHANGES.md#known-limits).
3. Install Cloudbase-Init and put your own lines back before you restart.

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
