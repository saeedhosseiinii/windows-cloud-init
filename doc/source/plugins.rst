Plugins
=======

Plugins execute actions based on the metadata obtained by the loaded service.
They are intended to configure the instance using data provided by the underlying cloud and
by the user who created the instance. There are three stages for the plugins' execution:

1. The **PRE_NETWORKING** stage (for setting up the network, before doing any
valid web request.

2. The **PRE_METADATA_DISCOVERY** stage (additional configuration before the
metadata service discovery).

3. The default **MAIN** stage, which holds the rest of the plugins which are
(re)executed according to their saved status. The metadata service loaded needs to provide
an instance id for the plugins to be able to have a saved status. If the metadata service
cannot provide an instance id, the plugins state from the **MAIN** stage cannot be saved,
and therefore, all plugins will be executed at every boot.

Note that the plugins from the two stages are executed each time the cloudbase-init service
starts (those plugins do not have saved status).

The `plugins_per_boot` option is a list of class paths of enabled plugins, which
are executed at every boot, irrespective of their saved status. It is empty by
default. The plugins in this list need to be safe to repeat:

* a script which exits with 1001 or 1003 reboots the instance at every boot, without
  an end, when the plugin that runs it is in this list
* `SetUserPasswordPlugin` sets the user password again at every boot, so a password
  which was changed by the user is lost

*Example* (the host name is updated at every boot):

.. code-block:: ini

    [DEFAULT]
    plugins_per_boot = cloudbaseinit.plugins.common.sethostname.SetHostNamePlugin

To execute all the plugins again on the next start of the service, remove the
saved status. It has to be run as an administrator, with the path of the
installation:

.. code-block:: none

    cloudbase-init.exe --config-file "C:\Program Files\Cloudbase Solutions\Cloudbase-Init\conf\cloudbase-init.conf" --reset

This also sets the user password and executes the scripts again.

.. _execution_status:

Other programs can read the result of the last execution from a JSON file. The
folder has to exist:

.. code-block:: ini

    [DEFAULT]
    status_file = C:\Program Files\Cloudbase Solutions\Cloudbase-Init\log\status.json

==================  ===========================================================
Key                 Value
==================  ===========================================================
`status`            `running`, `restarting` (a plugin asked for a restart),
                    `done` or `error`
`version`           The version of this program
`start`, `finish`   UTC times in ISO 8601 format, `finish` is `null` until the
                    end
`metadata_service`  The name of the metadata service, or `null`
`reboot_required`   `true` if a plugin asked for a restart
`errors`            The plugins that failed, with the type of the exception.
                    The details are only in the log, because they can contain
                    metadata
==================  ===========================================================

The same as text, with the path of the installation:

.. code-block:: none

    cloudbase-init.exe --config-file "C:\Program Files\Cloudbase Solutions\Cloudbase-Init\conf\cloudbase-init.conf" --status

The exit code is 1 if the status is `error`, 2 if `status_file` is not set or can
not be read, and 0 for every other status, also for `not started` if there is no
file yet. After a restart of the system the
file has the result of the previous execution until the service starts, so
compare `start`. An exit code of a script in the user data or in the local
scripts folder is only in the log, it is not an error of a plugin.

Just before the **MAIN** stage, the metadata service can report to the
cloud service that the provision started. After the **MAIN** stage ended,
the metadata service can report to the cloud service that the provisioning completed
successfully or failed.


----


.. _provided_settings:

Changing only the provided settings
-----------------------------------

Some plugins have a default for what the metadata does not provide. Set this
option to leave such settings as they are in the image, as cloud-init does with
passwords:

.. code-block:: ini

    [DEFAULT]
    change_only_provided_settings = true

==============================  =======================  =======================
Not provided                    Default (*false*)        With *true*
==============================  =======================  =======================
Password                        A random one is set      The password is kept
User name, password and keys    `username` is created    No user is created or
                                or changed               changed
WinRM listeners                 An HTTPS listener is     WinRM is not changed
                                created
==============================  =======================  =======================

A new user still gets a random password if none is provided. The host name, the
public keys and the network configuration are never changed if they are not
provided. The clock service and the size of the volumes do not depend on the
metadata, use `ntp_enable_service` and the list of plugins for them.

Do not enable it for images with a well-known password: every instance would
keep it. On Windows Server 2022 and 2025, Sysprep removes the password of the
user `Administrator`. If no password is provided there, it stays empty and
must be changed at the first logon.

Configuring selected plugins
----------------------------

By default, only a subset of plugins is executed. The plugins are:

.. code:: python

    [DEFAULT]
    plugins = cloudbaseinit.plugins.common.mtu.MTUPlugin, cloudbaseinit.plugins.windows.ntpclient.NTPClientPlugin, cloudbaseinit.plugins.common.sethostname.SetHostNamePlugin, cloudbaseinit.plugins.windows.createuser.CreateUserPlugin, cloudbaseinit.plugins.common.networkconfig.NetworkConfigPlugin, cloudbaseinit.plugins.windows.licensing.WindowsLicensingPlugin, cloudbaseinit.plugins.common.sshpublickeys.SetUserSSHPublicKeysPlugin, cloudbaseinit.plugins.windows.sanpolicy.SANPolicyPlugin, cloudbaseinit.plugins.windows.extendvolumes.ExtendVolumesPlugin, cloudbaseinit.plugins.common.userdata.UserDataPlugin, cloudbaseinit.plugins.common.setuserpassword.SetUserPasswordPlugin, cloudbaseinit.plugins.windows.winrmlistener.ConfigWinRMListenerPlugin, cloudbaseinit.plugins.windows.winrmcertificateauth.ConfigWinRMCertificateAuthPlugin, cloudbaseinit.plugins.common.localscripts.LocalScriptsPlugin


A custom list of plugins can be specified through the `plugins` option in the configuration file.

For more details on doing this, see :ref:`configuration <config>`
file in :ref:`tutorial`.


----


Setting hostname (MAIN)
--------------------------

.. class:: cloudbaseinit.plugins.common.sethostname.SetHostNamePlugin

Sets the instance hostname. The hostname gets truncated to 15 characters for
Netbios compatibility reasons if `netbios_host_name_compatibility` is set.

If the metadata has no host name, `host_name_from_user_data = true` takes the
`hostname` of a cloud-config in the user data. Templates and multi-part user
data are not used for this, there the user data plugin sets the name as before.
In "cloudbase-init-unattend.conf" this sets the name during the Sysprep phase,
so the user data plugin does not have to restart Windows for it.

If the metadata and the user data have different host names, the name of the user
data wins. The name of the metadata is set first, so this takes one more restart.

Windows 11 gives itself a random name at the end of its setup. A name that was
set during the Sysprep phase is set again after that, which takes one more
restart.

Config options:

    * netbios_host_name_compatibility (bool: True)
    * host_name_from_user_data (bool: False)

Notes:

    * Requires support in the metadata service.
    * May require a system restart.


Creating user (MAIN)
----------------------

.. class:: cloudbaseinit.plugins.windows.createuser.CreateUserPlugin

Creates (or updates if existing) a new user and adds it to a
set of provided local groups. By default, it creates the user "Admin" under
"Administrators" group, but this can be changed in the configuration file.

A random user password is set for the user. The password length is by default set
to 20 and can be customized using the `user_password_length` configuration option.

If `rename_admin_user` is set to `True`, the user `Administrator` is renamed
to the `username` config value or to the metadata service provided value.

An existing user can be disabled. For example, Sysprep disables the user
`Administrator` on Windows 11. Then nobody can log on, although the password is
set. `enable_user_if_disabled` controls what happens with this user:

* *false*: the state of the account is not changed. An enabled account stays
  enabled, a disabled one stays disabled. This program never disables an account
  because of this option.
* *true*: a disabled account is enabled if the metadata provides a password or
  public keys. The password is set first. If it is refused, the account stays
  disabled. If there are only public keys, a random password is set, also with
  `change_only_provided_settings`, because the old one could be empty or known to
  others. Without a password and public keys the account stays disabled.

Only the user of this plugin is enabled, never another one. The plugin runs on
every new instance, so an account that was disabled by hand is enabled again if
the instance gets a new password.

If the option is *false*, the user is disabled and the metadata has public keys,
the plugin for the public keys fails at every boot with an error in the log,
because a disabled user has no profile. The other plugins still run.

Config options:

    * username (string: "Admin")
    * groups (list of strings: ["Administrators"])
    * user_password_length (int: 20)
    * rename_admin_user (bool: false)
    * enable_user_if_disabled (bool: False)

Notes:

    * The metadata service can provide the username. If the metadata service
      provides the admin username, it will override the `username` configuration
      value.


Setting password (MAIN)
-------------------------

.. class:: cloudbaseinit.plugins.common.setuserpassword.SetUserPasswordPlugin

Sets the cloud user's password. If a password has been provided in the metadata
during boot it will be used, otherwise a random password will be generated,
encrypted with the user's SSH public key and posted to the metadata provider.

An option called `inject_user_password` is set *True* by default to make
available the use of metadata password which is found under the "admin_pass"
field or through an URL request. If the option is set to *False* or if the
password isn't found in metadata, then an attempt of using an already set
password is done (usually a random value by the CreateUserPlugin plugin).
With `first_logon_behaviour` you can control what happens with the password at
the next logon. If this option is set to "always", the user will be forced to
change the password at the next logon.

If it is set to "clear_text_injected_only",
the user will be forced to change the password only if the password is a
clear text password, coming from the metadata. The last option is "no",
when the user is never forced to change the password.

If the metadata source can not receive the generated password, nobody knows it.
With `change_only_provided_settings` the password of an existing user is not
changed when no password is provided, see :ref:`provided_settings`. This also
applies to the *users* directive of a cloud-config, see :ref:`cloud-config`.

Config options:

    * username (string: "Admin")
    * inject_user_password (bool: True)
    * change_only_provided_settings (bool: False)
    * first_logon_behaviour (string: "clear_text_injected_only")
    * user_password_length (int: 20)

Notes:

    * The metadata service may provide the username. If the metadata service
      provides the admin username, it will override the `username` configuration
      value.
    * May run at every boot to (re)set and post the password if the
      metadata service supports this behaviour.


Static networking (MAIN)
--------------------------

.. class:: cloudbaseinit.plugins.common.networkconfig.NetworkConfigPlugin

Statically configures each network adapter for which corresponding details
are found into metadata. The details/addresses association is done using
MAC matching and if this fails, then name or interface index matching.
The basic setting is based on IPv4 addresses, but it supports IPv6 addresses
too if they are enabled and exposed to the metadata.
The purpose of this plugin is to configure network adapters, for which the
DHCP server is disabled, to have internet access and static IPs.
By default, DHCP entries of the metadata are not applied, see
`network_apply_dhcp` below.

Metadata without MAC addresses, with names like `eth0` and `eth1`, is matched
by the position of the adapter. By default this is the position in the list of
the adapter names, for example "Ethernet" and "Ethernet 2". Windows does not
always give these names in the order of the virtual hardware. To use the PCI
bus, device and function numbers of the adapters instead, set:

::

    network_adapter_order = pci_location

If the PCI location of an adapter is unknown, a warning is logged and the names
are used. `eth1` is always the second adapter that Windows has, also if the
hypervisor calls that one `net2`.

NIC teaming (bonding) is supported and uses `NetLBFO <https://docs.microsoft.com/en-us/windows-server/networking/technologies/nic-teaming/nic-teaming>`_ implementation.

By default the network configuration is applied once for every instance id. If
the metadata of a running instance can change, for example when it gets
another IP address, set:

::

    network_config_update = on_change

The configuration in the metadata is then compared at every boot with the one
that was applied before, and only the difference is applied:

    * Only the addresses, gateways and DNS servers that this plugin configured
      are replaced. An address that was added by the user is kept.
    * The new address is added before the old one is removed. If it can not be
      set, or if it is already in use on the network, the adapter keeps the
      old one and the update is tried again on the next boot.
    * If the metadata has no IPv4, IPv6 or DNS configuration any more, the
      existing one is kept.
    * If the option is enabled on an instance that is already configured,
      the current metadata is the starting point: nothing is applied until the
      next change.
    * NIC teams and VLANs are not updated.
    * An address that moves from one adapter to another one can need two boots.
      Two adapters can not exchange their addresses.
    * Requires Windows 8 / Windows Server 2012 or above.

Some metadata sources change the instance id together with the network
configuration. Proxmox VE does it by default, because its instance id is a hash
of the user data and the network configuration. A new instance id normally
executes all the plugins again. With `on_change`, only the network
configuration is applied if nothing else changed: the user data, the host name,
the user name, the password, the public keys and the UUID of the machine
(SMBIOS). If any of them changed, all the plugins are executed again.
After the option is enabled, Cloudbase-Init has to run once before the network
configuration changes. If the option is disabled later, all the plugins can be
executed again. With `once`, a change that is reverted later is not applied on Proxmox VE,
because the plugins were already executed for that instance id.

The metadata can also say that an adapter gets its IPv4 or IPv6 configuration
from a DHCP server or, for IPv6, from the router. To apply these entries, set:

::

    network_apply_dhcp = true

They are read from the config drive and the OpenStack HTTP service (the
`interfaces` file and `network_data.json`), NoCloud, MaaS and VMware. The
metadata needs an instance id. For each IP version with such an entry:

    * On the first boot of an instance, static addresses, the default gateway
      and the DNS servers of the image are removed and DHCP is enabled.
    * With `network_config_update = on_change`, a change from a static address
      to DHCP is applied on a later boot too. Only the address and gateway that
      this plugin set are removed. If the adapter has another static address,
      that was added by the user, this IP version is not changed, because
      Windows can remove it when DHCP is enabled. A warning is written to the
      log at every boot. After the address is removed, the next boot applies
      the change.
    * If no DHCP server answers, the adapter stays on DHCP and the old address
      is not set again: it can already belong to another machine. Windows keeps
      asking for an address. Until there is one, or until the next restart,
      Windows can still use the old IPv4 address, without its gateway. To go
      back, set a static address in the metadata and restart.
    * DNS servers next to the DHCP entry are set. Without them, the servers of
      DHCP are used.
    * IPv6 router discovery is enabled if it was disabled. If the old static
      gateway was the link-local address of the router, Windows removes the
      route of the router with it. The routers are asked for it at once. If
      none answers, it comes back with the next advertisement or at the next
      start of Windows.
    * An IP version without any entry in the metadata is not changed. If there
      is a static address and a DHCP entry for the same IP version, the static
      one is used.
    * DHCP is not enabled for an IP version that is disabled on the adapter. A
      warning is written to the log. On the first boot, a static IPv6
      configuration of the image is removed anyway, so that it does not come
      back when IPv6 is enabled. A change on a later boot, with `on_change`, is
      applied after the IP version is enabled.
    * If one adapter or IP version fails on the first boot, the others are
      configured and the plugin is executed again on the next boot. Then only
      the rest is done, and the DNS servers in the metadata are set again for
      the whole adapter. An address that the user added stays if the
      configuration of the image was already removed for that IP version. It
      stays too if DHCP for IPv4 could not be enabled, and then this IP version
      is not changed any more. If the network metadata changed, the first boot
      starts again. If it has no network configuration any more, the plugin
      fails until it is back.
    * NIC teams and VLANs are not changed.

If this option is enabled on an instance that is already configured, a DHCP
entry that was ignored until then is the starting point and nothing is changed.
If the metadata changed from a static address to DHCP before, the change is
applied.

An image can have a static address for an IP version that the metadata does not
have at all, for example a guest that only gets IPv6. To remove the static
addresses, the default gateway and the DNS servers of that IP version, set:

::

    network_remove_missing_ip_version = true

This happens only on the first boot of an instance, and only for an adapter
that is in the metadata with the other IP version. DHCP is not enabled or
disabled. An IPv6 gateway with a link-local address is kept, because Windows
does not show if it came from the router.

With `network_config_update = once`, every new instance id is a first boot. On
Proxmox VE this is every change on the Cloud-Init tab, so an address that was
added by the user is removed then. Use both options together with `on_change`:
a new instance id on the same machine is then handled like a later boot. This
needs a valid UUID of the machine.

Start the service once after the options are enabled, before the metadata
changes. Without a saved network configuration, the next new instance id is a
first boot.

Notes:

    * Requires support in the metadata service.
    * May require a system restart.


Saving public keys (MAIN)
---------------------------

.. class:: cloudbaseinit.plugins.common.sshpublickeys.SetUserSSHPublicKeysPlugin

Creates an **authorized_keys** file in the user's home directory containing
the SSH keys provided in the metadata. It is needed by the plugin responsible
for encrypting and setting passwords.

If the user is a member of the local Administrators group, the keys are also
added to *%ProgramData%\\ssh\\administrators_authorized_keys*, which is the file that
the default configuration of the Windows OpenSSH server uses for all the
administrators. The keys that are already in this file are kept, and any
of them can be used to log on as any member of the group. A key that is not in
the metadata any more has to be removed from this file by hand.

Config options:

    * username (string: "Admin")

Notes:

    * Requires support in the metadata service. The metadata service provides
      the SSH public keys.
    * The metadata service can provide the username. If the metadata service
      provides the admin username, it will override the `username` configuration
      value.


Volume expanding (MAIN)
-------------------------

.. class:: cloudbaseinit.plugins.windows.extendvolumes.ExtendVolumesPlugin

Extends automatically a disk partition to its maximum size. This is useful
when booting images with different flavors. By default, all the volumes are
extended, but you can select specific ones by populating with their indexes the
`volumes_to_extend` option.

Config options:

    * volumes_to_extend (list of integers: None)

Notes:

    * Runs at every boot.


WinRM listener (MAIN)
-----------------------

.. class:: cloudbaseinit.plugins.windows.winrmlistener.ConfigWinRMListenerPlugin

Configures a WinRM HTTPS listener to allow remote management via
`WinRM <https://msdn.microsoft.com/en-us/library/aa384426(v=vs.85).aspx>`_
or PowerShell.

If `winrm_enable_basic_auth` is set to True, it enables basic authentication
(authentication using username and password) for the WinRM listeners.

If `winrm_configure_http_listener` is set to True, the WinRM http listener will also
be enabled.

Config options:

    * winrm_enable_basic_auth (bool: True)
    * winrm_configure_https_listener (bool: True)
    * winrm_configure_http_listener (bool: False)

Notes:
    * The metadata service can provide the listeners configuration (protocol
      and certificate thumbprint).
    * May run at every boot. If the `WinRM` Windows service does not exist,
      it will run at the next boot.


.. _certificate:

WinRM certificate (MAIN)
--------------------------

.. class:: cloudbaseinit.plugins.windows.winrmcertificateauth.ConfigWinRMCertificateAuthPlugin

Enables password-less authentication for remote management via WinRS or
PowerShell. Usually uses x509 embedded with UPN certificates.

Config options:

    * username (string: "Admin")

Notes

    * Requires support in the metadata service.
      The metadata service must provide the certificate metadata.
      The admin user password needs to be present, either from the metadata,
      either as shared data set by running CreateUserPlugin or SetUserPasswordPlugin.
      The metadata service can provide the username. If the metadata service
      provides the admin username, it will override the `username` configuration
      value.
    * How to use this feature: http://www.cloudbase.it/windows-without-passwords-in-openstack/


.. _scripts:

Local Scripts execution (MAIN)
--------------------------------

.. class:: cloudbaseinit.plugins.common.localscripts.LocalScriptsPlugin

Executes any script (powershell, batch, python etc.) located in the following
path indicated by `local_scripts_path` option.

More details about the supported scripts and content can be found
in :ref:`tutorial` on :ref:`file execution <execution>` subject.

Config options:

    * local_scripts_path (string: None)

Notes:

    * May require a system restart.
    * May run at every boot. It depends on the exit codes of the scripts.


Licensing (MAIN)
------------------

.. class:: cloudbaseinit.plugins.windows.licensing.WindowsLicensingPlugin

Activates the Windows instance if the `activate_windows` option is *True*.
If `set_kms_product_key` or `set_avma_product_key` are set, it will use that
KMS or AVMA product key in Windows.

If `kms_host` is set, it will set the provided host as the KMS licensing server.

Config options:

    * activate_windows (bool: False)
    * set_kms_product_key (bool: False)
    * set_avma_product_key (bool: False)
    * kms_host (string: None)
    * log_licensing_info (bool: True)

Notes:

    * The metadata service can provide the KMS host, overriding the configuration
      option `kms_host`.
      The metadata service can provide the avma_product_key, overriding the configuration
      option `set_avma_product_key`.


Clock synchronization (PRE_NETWORKING)
----------------------------------------

.. class:: cloudbaseinit.plugins.windows.ntpclient.NTPClientPlugin

Applies NTP client info based on the DHCP server options, if available. This
behavior is enabled only when the `ntp_use_dhcp_config` option is set
to *True* (which by default is *False*).

If `real_time_clock_utc` is set to True, it will set the real time clock to use
universal time. If set to `False`, it will set the real time clock to use the
local time.

Config options:

    * ntp_use_dhcp_config (bool: False)
    * real_time_clock_utc (bool: False)
    * ntp_enable_service (bool: True)

Notes:

    * May require a reboot.
    * May run at every boot.


MTU customization (PRE_METADATA_DISCOVERY)
--------------------------------------------

.. class:: cloudbaseinit.plugins.common.mtu.MTUPlugin

Sets the network interfaces MTU based on the value provided by the DHCP server
options, if available and enabled (by default is *True*).
This is particularly useful for cases in which a lower MTU value is required
for networking (e.g. OpenStack GRE Neutron Open vSwitch configurations).

Config options:

    * mtu_use_dhcp_config (bool: True)

Notes:

    * Runs at every boot.


User data (MAIN)
------------------

.. class:: cloudbaseinit.plugins.common.userdata.UserDataPlugin

Executes custom scripts provided by user data metadata as plain text or
compressed with Gzip.
More details, examples and possible formats here: :ref:`userdata`.


Trim Config (MAIN)
------------------

.. class:: cloudbaseinit.plugins.common.trim.TrimConfigPlugin

Enables or disables TRIM delete notifications for the underlying
storage device.

Config options:

    * trim_enabled (bool: False)


San Policy Config (MAIN)
------------------------

.. class:: cloudbaseinit.plugins.windows.sanpolicy.SANPolicyPlugin

If not None, the SAN policy is set to the given value of the configuration
option `san_policy`. The possible values are: OnlineAll, OfflineAll or OfflineShared.
On Windows Server, a new disk of a virtual machine can stay offline until an
administrator brings it online. With `san_policy = OnlineAll`, Windows brings the
disks online that are added later. A disk that is already offline is not changed.

Config options:

    * san_policy (string: None)


RDP Settings Config (MAIN)
--------------------------

.. class:: cloudbaseinit.plugins.windows.rdp.RDPSettingsPlugin

Sets the registry key `KeepAliveEnable`, to enable or disable the RDP keep alive functionality.

Config options:

    * rdp_set_keepalive (bool: False)


RDP Post Certificate Thumbprint (MAIN)
--------------------------------------

.. class:: cloudbaseinit.plugins.windows.rdp.RDPPostCertificateThumbprintPlugin

Posts the RDP certificate thumbprint to the metadata service endpoint.

Notes:

    * Requires support in the metadata service.
      The metadata service should expose an HTTP endpoint where the certificate
      thumbprint can be posted.


Page Files (MAIN)
-----------------

.. class:: cloudbaseinit.plugins.windows.pagefiles.PageFilesPlugin

Sets custom page files according to the config options.

Config options:

    * page_file_volume_labels (array: [])
    * page_file_volume_mount_points (array: [])

Notes:

    * May require a reboot.
      If the page file is configured, a reboot is required.
    * Runs at every boot.


Display Idle Timeout Config (MAIN)
----------------------------------

.. class:: cloudbaseinit.plugins.windows.displayidletimeout.DisplayIdleTimeoutConfigPlugin

Sets the idle timeout, in seconds, before powering off the display.
Set 0 to leave the display always on.

Config options:

    * display_idle_timeout (int: 0)


Boot Status Policy Config (MAIN)
--------------------------------

.. class:: cloudbaseinit.plugins.windows.bootconfig.BootStatusPolicyPlugin

Sets the Windows BCD boot status policy according to the config option.
When set, the only possible value for `bcd_boot_status_policy` is `ignoreallfailures`.

Config options:

    * bcd_boot_status_policy (string: None)


BCD Config (MAIN)
-----------------------

.. class:: cloudbaseinit.plugins.windows.bootconfig.BCDConfigPlugin

A unique disk ID is needed to avoid disk signature collisions.
This plugin resets the boot disk id and enables auto-recovery in the
BCD store.

Config options:

    * set_unique_boot_disk_id (bool: False)
    * bcd_enable_auto_recovery (bool: False)


Ephemeral Disk Config (MAIN)
----------------------------

.. class:: cloudbaseinit.plugins.common.ephemeraldisk.EphemeralDiskPlugin

Sets the ephemeral disk data loss warning file.
On public clouds like Azure, the ephemeral disk should contain a read only
file with data loss warning text, that warns the user to not use the
ephemeral disk as a persistent storage disk.

Config options:

    * ephemeral_disk_volume_label (string: None)
    * ephemeral_disk_volume_mount_point (string: None)
    * ephemeral_disk_data_loss_warning_path (string: None)

Notes:

    * Requires support in the metadata service.
      The metadata service should provide the disk data loss warning text.


Windows Auto Updates (MAIN)
---------------------------

.. class:: cloudbaseinit.plugins.windows.updates.WindowsAutoUpdatesPlugin

Enables automatic Windows updates based on the user configuration or
the metadata service information. The metadata service setting takes
priority over the configuration option.

Config options:

    * enable_automatic_updates (bool: False)

Notes:

    * If the metadata service provides the information needed to enable the
      automatic updates, it will override the `enable_automatic_updates`
      configuration value.


Server Certificates (MAIN)
--------------------------

.. class:: cloudbaseinit.plugins.windows.certificates.ServerCertificatesPlugin

Imports X509 certificates into the desired store location. The metadata service
provides the certificate and key in a PFX archive, their store location and store name.

Notes:

    * Requires support in the metadata service.


Azure Guest Agent (MAIN)
------------------------

.. class:: cloudbaseinit.plugins.windows.azureguestagent.AzureGuestAgentPlugin

Installs Azure Guest agent, which is required for the Azure cloud platform.

Notes:

    * Requires support in the metadata service.
      Azure metadata service should provide the agent package provisioning data.

