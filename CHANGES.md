# Changes compared with Cloudbase-Init

This is a modified version of [Cloudbase-Init](https://github.com/cloudbase/cloudbase-init).
It starts from upstream commit `4d665ca` (four commits after version 1.1.9). It is not made or
supported by Cloudbase Solutions. The license is still Apache 2.0, and the git history shows
the author of every change.

The options, paths and defaults of Cloudbase-Init are kept, except for the section
"Before you upgrade". Everything in "New options" is off by default.

## What was tested

The MSI of version 1.2.0 on virtual machines with the evaluation versions of Windows:

| | Proxmox VE | Tested |
| --- | --- | --- |
| Server 2016, 2019 | 8.4 | everything in the list below |
| Server 2022, 2025, Windows 11 26H2 | 9.3 | everything in the list below |
| Server 2022, German | 8.4 | clean install, address change, clone, two adapters, `LocalSystem`, disabled user |
| Windows 11 25H2 | 8.4 | only a clone made with Sysprep, with `enable_user_if_disabled` |

- Clean install, upgrade from Cloudbase-Init 1.1.8, the same version again, a newer version, removal, and
  the service as `LocalSystem`
- First boot, change of the address, clone made with Sysprep
- Two adapters with IPv4 and IPv6, all addresses changed at once
- `enable_user_if_disabled` with a password, with only a key, with neither, and with a refused password

Only on some versions:

- A real SSH logon as Administrator with a key from the Cloud-Init tab: Server 2025 with its own OpenSSH
  server, and Windows 11 26H2 with OpenSSH 10.4 from its MSI
- Power cuts during a change of the address, with IPv4 and one adapter: 14 cuts each on Server 2019, 2022
  and 2025. In 25 of the 42 the change was not finished yet. The next boot always ended with the right
  address
- A shutdown in the first seconds of the service: Server 2022

The other options and the kinds of user data were tested with earlier builds of this code, many of them only
on Server 2022.

**Version 1.3.0** on the same five versions of Windows, in English. Server 2016, 2019 and 2022 on Proxmox VE
8.4, Server 2025 and Windows 11 on 9.3:

- Clean install, upgrade from Cloudbase-Init 1.1.8 and from 1.2.0, with the new options off and then on, removal
- Static address to DHCP, DHCPv6 and automatic IPv6, and back, also only one IP version. With a DHCP server
  that gives the old address again, without any DHCP server, and with the network cable of the virtual
  machine disconnected
- The same change if the static IPv6 gateway is the link-local address of the router
- First boot of an image with a static address: DHCP, automatic IPv6 and a guest with only IPv6
- IPv6 disabled on the adapter, on the first boot and after a change, and enabled again later
- A first boot that fails for one IP version or one adapter, and the next starts: with the same metadata, with
  other metadata, and with an adapter that is added later
- Addresses that were added by hand stay, also after a new password in the metadata and after a first boot
  that failed
- A static address that another machine uses
- A static IPv6 address without a gateway
- Own DNS servers next to DHCP, `citype: nocloud` with and without the `[nocloud]` file names
- `san_policy`, `timezone`, a wrong `kms_host`, `status_file` and `--status`
- Two adapters, one with IPv4 and IPv6 and one with IPv4, two adapters on DHCP, and a clone made with Sysprep
- 80 power cuts on each version, with one adapter, most of them with IPv4 and IPv6: 30 around a change
  between a static address and DHCP, and 50 around a first boot and its second try. In many of them the change
  was not finished yet. The next start ended with the right addresses. After 3 of the cuts on Server 2025 the
  next start could not be read, and the start after it was right

Only on some versions:

- Power cuts in the first seconds after the first use of the disk plugins, on Server 2022 and 2025. All plugins
  worked on the next start
- `enable_user_if_disabled` with a password and a disabled Administrator, on Windows 11
- The end of a DHCP lease without a server, on Server 2022 and 2025

**Not tested:** other languages with 1.3.0, a logon with Remote Desktop, other hypervisors, physical computers,
and the other platforms of Cloudbase-Init, for example OpenStack, Amazon EC2 and Azure. `network_apply_dhcp`
was tested with the drives of Proxmox VE, not with the `network_data.json` of OpenStack. The passwords were
checked with the logon function of Windows.

**Power cuts, not tested:** two adapters, a second cut on purpose before the next boot is finished, and a real
disk that loses its write cache.

## New in 1.3.0

The options are off by default. Without them the network code works as in 1.2.0, except for two
points in "Before you upgrade".

- **DHCP from the metadata**, with `network_apply_dhcp`: also from a static address to DHCP, for IPv4 and
  IPv6 (DHCPv6 and router announcements), and with your own DNS servers next to DHCP.
- **An image with a static address for a guest that has only the other IP version**, with
  `network_remove_missing_ip_version`.
- **New disks online** with one line, `san_policy = OnlineAll`. The plugin for it was not in the default
  list before.
- **The result of the last run** for other programs, with `status_file` and `cloudbase-init --status`.
- **`citype: nocloud` of Proxmox VE** works without the three file names in the `[nocloud]` section.
  Proxmox VE 8.4 writes this drive without long names, so Windows shows `META_DATA` and not `meta-data`.
  Proxmox VE 9.3 writes it with them. If a configured name is not on the drive, the other form is tried
  too. So a configuration with the three lines works with both.
- **`timezone`** in a cloud-config, with names like `Europe/Berlin`. This worked before, but it was not
  documented.

## Before you upgrade

These changes have an effect without any new option. The first four are new in 1.3.0:

- **`san_policy`** works without a change of `plugins`. If the option is already in your configuration
  and had no effect, it is applied on the first start after the upgrade.
- **A NoCloud drive of Proxmox VE** that was not found before, because the `[nocloud]` file names were
  not set or had the other form, is found now if `NoCloudConfigDriveService` is in `metadata_services`.
  The first start after the upgrade is then a first boot: the network and the password are set and the
  scripts are executed. If only some of the three names were set, the other files are found now too.
  If the user data is found for the first time this way, then with `on_change` the next change of the
  network is a new instance: the password is set again and the scripts are executed.
- **DHCP that is enabled again** with `on_change`, after a refused static address or after a change to one
  that was interrupted and then reverted, asks the DHCP server at once. In 1.2.0 this could take two
  minutes.
- **What the user set by hand stays in more cases**, with `on_change`: the DNS servers of an IP version that
  did not change in the metadata, and an address that was set after a refused one. 1.2.0 replaced them.
- **HTTPS certificates of metadata services are checked now.** `https_allow_insecure` worked
  the wrong way round. With a private certificate, set `https_ca_bundle`, or
  `https_allow_insecure = true`.
- **SSH keys of administrators** are also added to
  `%ProgramData%\ssh\administrators_authorized_keys`, the file that Windows OpenSSH reads for
  them. A key in this file is valid for every member of the group.
- **`check_latest_version`** has no effect. It asked cloudbase.it for a new version of the official
  package.
- **`runcmd` exit codes** work as documented. `exit 1001` restarts once and not at every boot,
  and `exit 1002` runs the user data again on the next boot.
- **Multi-part user data and EC2 sections** keep the exit codes of all the parts. Two EC2
  sections that both exit with 1001 now restart the system.
- **DNS servers of an `inet6` block** are set too.
- **Two gateways for one adapter and IP version:** the first one is used, not the last one.
- **Cloud-config groups:** members are also added if the groups are written as a map.
- **`runcmd` written as one text** is an error in the log. It was executed letter by letter.
- **Passwords of cloud-config users** can have up to 127 characters. The limit was 20.

## New options

| Option | Default | What it does |
| --- | --- | --- |
| `network_config_update` | `once` | `on_change` applies a changed IP address, gateway or DNS server on the next boot. If only the network changed, the password and the scripts are left alone, also on Proxmox VE, where every change gives a new instance id. A new password, SSH key or host name is still a new instance, so the scripts are executed again |
| `network_apply_dhcp` | `false` | Applies the DHCP and IPv6 autoconfiguration entries of the metadata, with their DNS servers. On the first boot, the static address of the image is removed for that IP version. With `on_change`, a change from a static address to DHCP is applied later too |
| `network_remove_missing_ip_version` | `false` | On the first boot, removes the static addresses, gateway and DNS servers of the image for an IP version that the metadata does not have |
| `status_file` | empty | A JSON file with the result of the last run. `cloudbase-init --status` prints it |
| `change_only_provided_settings` | `false` | Keeps the password, the user and WinRM as they are if the metadata does not provide them |
| `enable_user_if_disabled` | `false` | `true` enables the user of the configuration if its account is disabled and the metadata has a password or public keys. The new password is set first, a random one if there are only keys. `false`: the state of the account is not changed. An enabled account stays enabled, a disabled one stays disabled. This program never disables an account because of this option |
| `plugins_per_boot` | empty | Plugins that run at every boot |
| `retry_interrupted_scripts` | `false` | Runs the scripts once more if a shutdown interrupted them |
| `network_adapter_order` | `name` | `pci_location` matches `eth0`, `eth1` in metadata without MAC addresses by the place of the virtual hardware, not by the names in Windows. For the config drive of Proxmox VE |
| `host_name_from_user_data` | `false` | Takes the host name from `hostname` in the cloud-config user data if the metadata has none. With this option in `cloudbase-init-unattend.conf`, a clone made with Sysprep gets its name without a restart of its own (Windows Server). For the config drive of Proxmox VE |
| `powershell_path` | empty | Another PowerShell, for example PowerShell 7 |

The command `cloudbase-init --reset` removes the saved state, so everything runs again.
NoCloud metadata can have `admin-username` and `admin-password`.

A sample for Proxmox VE is in `etc/cloudbase-init/cloudbase-init-proxmox.conf.sample`.

## Fixed

The numbers are issues of the upstream project.

Network:

- An adapter with IPv4 and IPv6 got only its IPv6 address (config drive of Proxmox VE)
- Dual stack with two gateways (#179, the DNS part is not confirmed)
- Several addresses on one adapter: only the last one stayed
- An address set on the wrong one of two adapters (config drive of Proxmox VE, with
  `network_adapter_order = pci_location`)
- A gateway outside the subnet, for example with a /32 address (#166)
- Proxmox DNS servers written on the loopback interface (#56)
- NoCloud: `ip=dhcp` and `ip6=auto` stopped the network plugin
- MAC addresses and names that YAML reads as numbers (#133, #152)
- A network configuration without a MAC address (#154, needs the exact name of the adapter)
- Crashes with an adapter that has only IPv6, or DHCP without an IPv4 address
- An adapter that is not ready when DHCP is enabled is tried again
- An IPv6 link-local gateway, for example `fe80::1`, failed with "DefaultGateway is not on the
  same network segment"

Users and passwords:

- SSH keys of administrators (#162, #128 partly)
- `plain_text_passwd`, and groups, members and keys written as text in a cloud-config
- A logon session with the domain name "True" for new users

Scripts and user data:

- A script part without a file name was never executed (#46)
- Exit codes of multi-part user data and `runcmd` (#91, #106)
- Scripts interrupted by a restart (#204, with `retry_interrupted_scripts`, not confirmed)
- An empty `runcmd` item stopped all the commands
- The content of multi-part user data is not written to the log any more (#87)

Other:

- HTTPS certificates of metadata services (#219)
- Copies of the metadata, which can hold the password, stayed in `%TEMP%` (#221)
- Quotes in the NTP server list (#222)
- Windows 11 kept a random name (`DESKTOP-...`) after Sysprep if the host name was only in the
  metadata, not in the user data

## The installer

- The MSI replaces an installed Cloudbase-Init. The service, the folders and the installer
  properties have the same names. The entry in "Apps" is `windows-cloud-init`.
- An existing `cloudbase-init.conf` is kept. `OVERWRITE_CONFIG=1` writes a new one.
- A service that runs as `LocalSystem` keeps this account.
- `Unattend.xml` does not ask Windows for a restart after the host name was set. Windows restarts
  after this phase of the setup anyway. `host_name_from_user_data` saves another restart on Windows
  Server. Restarts of a clone made with Sysprep on Proxmox VE, from its first start until it is ready:

  | | Server 2016 | Server 2019 | Server 2022 | Server 2025 | Windows 11 |
  | --- | --- | --- | --- | --- | --- |
  | `Unattend.xml` of Cloudbase-Init, without the option | 2 | 2 | 3 | 3 | 3 |
  | `Unattend.xml` of this version, with the option | 1 | 1 | 1 | 1 | 2 |

  Windows 11 needs the second one because the end of its setup gives the computer a random name
  (`DESKTOP-...`) and makes it active. The right name needs a restart after that. A `ComputerName` in
  `Unattend.xml` does not help: Windows applies it after the command of Cloudbase-Init, so the name is
  wrong then too, also on Windows Server.

- The shared code of the custom actions is not written to `%WINDIR%\Temp` any more.
- A power cut in the first seconds of the first start can not damage a file of the disk plugins any more.
  After that they failed at every start.
- Python 3.15, without its HTML manual.

## Pull requests included

These open pull requests of the upstream project are included, some with corrections:
[#96](https://github.com/cloudbase/cloudbase-init/pull/96),
[#105](https://github.com/cloudbase/cloudbase-init/pull/105),
[#126](https://github.com/cloudbase/cloudbase-init/pull/126),
[#187](https://github.com/cloudbase/cloudbase-init/pull/187),
[#188](https://github.com/cloudbase/cloudbase-init/pull/188),
[#189](https://github.com/cloudbase/cloudbase-init/pull/189),
[#191](https://github.com/cloudbase/cloudbase-init/pull/191),
[#211](https://github.com/cloudbase/cloudbase-init/pull/211),
[#223](https://github.com/cloudbase/cloudbase-init/pull/223),
[#224](https://github.com/cloudbase/cloudbase-init/pull/224),
[#225](https://github.com/cloudbase/cloudbase-init/pull/225),
[#230](https://github.com/cloudbase/cloudbase-init/pull/230),
[#231](https://github.com/cloudbase/cloudbase-init/pull/231),
[#233](https://github.com/cloudbase/cloudbase-init/pull/233),
[#234](https://github.com/cloudbase/cloudbase-init/pull/234) and
[#235](https://github.com/cloudbase/cloudbase-init/pull/235).
Thanks to their authors.

## Known limits

- The MSI of Cloudbase-Init 1.1.8 can not replace windows-cloud-init. It fails. After that the service
  can not log on, and both configuration files are the ones of Cloudbase-Init, so your own lines are
  lost. Save `cloudbase-init.conf` and `cloudbase-init-unattend.conf` first, and uninstall
  windows-cloud-init before you install Cloudbase-Init. Save them for the normal way back too, because
  the MSI of Cloudbase-Init also writes both files new then.
- If it happened, uninstall windows-cloud-init, install it again, and put your saved files back
  before the restart. Without them the configuration of Cloudbase-Init is used, and a later change on
  the drive can create the user `Admin` and execute the scripts again. Installing the same MSI over it
  is not enough.
- With `on_change`, NIC teams and VLANs are not updated. A change from a static address to DHCP
  changes nothing without `network_apply_dhcp`.
- With `network_apply_dhcp`, a guest without an answer of a DHCP server has no address after the next
  restart. Until then, Windows can keep the old IPv4 address, without its gateway. It is not set again,
  because it can already belong to another machine. After a change on a later boot it is in the log. Set a
  static address in the metadata and restart to go back.
- With `network_apply_dhcp`, an IP version with an address that was added by hand is not changed to DHCP
  on a later boot, because Windows can remove this address. There is a warning in the log at every
  boot until you remove the address. Until then, a change of the DNS servers of this adapter is not
  applied for the other IP version either, and if an earlier change of the adapter was not finished,
  the other IP version is not changed at all.
- With `network_apply_dhcp`, an IP version that is disabled on the adapter is not changed to DHCP, and there
  is a warning in the log. On the first boot this is not tried again. After a later change with
  `on_change` it is: every start takes 5 seconds longer until you enable the IP version or remove the entry
  from the metadata. The static configuration of the image is removed for a disabled IPv6, but not for a
  disabled IPv4.
- With `network_apply_dhcp` or `network_remove_missing_ip_version`, a first boot that failed for one adapter
  or IP version is an error at every boot until it works. The others are configured. If the metadata changes
  before that, it is a new first boot, so addresses that were added by hand are removed. If you add an IPv4
  address while DHCP could not be enabled, the address of the image stays too, in rare cases without its
  gateway.
- Without an instance id in the metadata, `network_apply_dhcp` and `network_remove_missing_ip_version`
  have no effect, because this program can not tell which boot is the first one. There is a warning in
  the log.
- `on_change` needs a valid UUID of the machine (SMBIOS). Without it, every new instance id is a first
  boot, so the two options remove addresses that were added by hand then.
- With `on_change`, a change of the DNS servers in the metadata replaces the whole list of that IP
  version on the adapter, also a server that was added by hand. A server that is removed from the metadata
  and added again later is not a change, so a server that was set by hand in between stays.
- With `on_change`, a change from automatic IPv6 to a static address with the link-local address of the router
  as the gateway, which is interrupted and then reverted, leaves the guest without an IPv6 default route
  until the next advertisement or restart.
- With `network_config_update = once`, every change on the Cloud-Init tab of Proxmox VE is a first boot
  for `network_apply_dhcp` and `network_remove_missing_ip_version`, so they remove addresses that were
  added by hand. Use them with `on_change`.
- The config drive of Proxmox VE (`configdrive2`) has the DNS servers of a Windows guest only next to a
  static address. With DHCP for all IP versions they are not on the drive. `citype: nocloud` has them.
- DHCP entries are read from the config drive, NoCloud, the OpenStack HTTP service, MaaS and VMware, not
  from OpenNebula.
- Windows Server 2016 and 2022 do not use a DNS server that only the router announces (RDNSS), also without
  this program. Server 2019, 2025 and Windows 11 do. If there is no DHCPv6 server with a DNS server, set
  one in the metadata.
- If a DHCPv6 server gave addresses before and now gives only the DNS server, Windows can keep the adapter
  without an IPv6 DNS server, also without this program. Set one in the metadata.
- Windows Server 2016 can need one more restart before it gets an address from a DHCPv6 server that was not
  there at its start. This program is not involved in it.
- After the first boot with a static IPv6 address and no IPv6 gateway, the default route of the router is
  missing until its next advertisement. This can take some minutes.
- A static IPv6 gateway of the image with a link-local address, for example `fe80::1`, is not removed by
  the two options, because Windows does not show if it came from the router.
- `san_policy` does not bring a disk online that is already offline.
- After a restart, `status_file` has the result of the previous run until the service starts. A script
  that fails is only in the log.
- With `on_change`, a new address that is already in use is refused. The old address stays, and
  the next boot tries again.
- With `on_change`, the update stops with an error if Windows still has an old route that is equal
  to the new one. This was seen once, on Server 2016, and could not be repeated.
- A config drive of Proxmox VE has no MAC addresses. Without `network_adapter_order = pci_location`,
  an address can be set on the wrong one of two or more adapters, as in the official version.
- With this option, the adapter `net0` has to exist. If a virtual machine has only `net1` and `net2`,
  the address of `net1` is set on `net2`.
- This option does not move addresses that are already on the wrong adapter, so set it before the
  first boot. To repair a virtual machine, remove the old address and gateway from the wrong adapter
  with `Remove-NetIPAddress` and `Remove-NetRoute`, and restart.
- On Windows 11, Sysprep disables the built-in Administrator. Without `enable_user_if_disabled` the
  password of this user is set, but the logon is refused. The option is off by default, because some
  people disable this account on purpose. The other way is `net user "Administrator" /active:yes` in
  `SetupComplete.cmd`, but only if every clone gets a password, see the
  [README](README.md#install).
- If the user is disabled and there is an SSH key, but `enable_user_if_disabled` is off, the SSH key plugin
  writes an error with a traceback to the log at every boot. A disabled user has no profile for the key. The
  other plugins still run.
- On Windows Server 2022 and 2025, Sysprep removes the password of Administrator, but the account stays
  enabled. With `change_only_provided_settings` and no password on the Cloud-Init tab, it has an empty
  password that must be changed at the first logon. Windows does this without this program too. So always
  give a clone a password. Server 2016 and 2019 were not measured for this.
- An SSH key that you remove or replace on the Cloud-Init tab stays valid for administrators. Remove it from
  `%ProgramData%\ssh\administrators_authorized_keys` by hand.
- The disk is only grown if the free space follows directly after the partition. The setup of
  Windows Server 2025 and Windows 11 can put a recovery partition behind drive C:, and then C: keeps
  its size.
- A config drive with two `iface` blocks for one adapter and IP version: only the last address
  is set.
- After `on_change` is enabled, the service has to run once before the network changes. Without that,
  `network_apply_dhcp` and `network_remove_missing_ip_version` take the next change on the Cloud-Init tab
  of Proxmox VE as a first boot, and remove addresses that were added by hand.
- With `change_only_provided_settings`, a first boot that is stopped between creating the user
  and setting the password can leave a user with an unknown password.
- With `on_change`, a salted hash of the metadata is saved in the registry. A short password
  could be guessed from it by a local user.
