# Copyright 2026 the project contributors
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

"""Tests of the network plugin and WindowsUtils together, on a fake Windows.

The fake one follows what was measured on Windows: it removes the static
addresses of an IP version when DHCP is enabled for it, keeps the static
gateway, and refuses a static address while DHCP is enabled. If DHCP for IPv4
is enabled with MSFT_NetIPInterface, there is no lease for two minutes.
EnableDHCP needs an IP address on the adapter. The old address is used until
there is a lease, and a lease of the same address looks like a static one
until the next start. What is static stays in the persistent store if the IP
version is disabled on the adapter.
There is one route for a router and a static gateway with the same address. If
it was removed, it comes back after the next start, a solicitation, or when
router discovery is enabled.
"""

import datetime
import importlib
import json
import socket
import textwrap
import unittest
import unittest.mock as mock

import netaddr

from cloudbaseinit import init
from cloudbaseinit import instance
from cloudbaseinit.metadata.services import nocloudservice
from cloudbaseinit.plugins.common import networkconfig
from cloudbaseinit.tests import fake
from cloudbaseinit.tests import testutils
from cloudbaseinit.utils import debiface
from cloudbaseinit.utils import serialization

NAME = "Ethernet"
MAC = "52:54:00:00:00:01"
FAMILIES = {4: 2, 6: 23}
DEFAULT_ROUTES = {2: "0.0.0.0/0", 23: "::/0"}
MANUAL, WELL_KNOWN, DHCP = 1, 2, 3
# A static address after EnableDHCP, until there is a lease
OLD = "old"

LEASE = ("192.0.2.200/24", "192.0.2.1", "192.0.2.253")
LEASE6 = ("2001:db8::200/64", "fe80::ff", "2001:db8::253")
LINK_LOCAL = "fe80::5/64"

# As written by Proxmox VE for Windows guests
# (PVE::QemuServer::Cloudinit::cloudbase_network_eni)
STATIC = """\
auto eth0
iface eth0 inet static
        address 192.0.2.10
        netmask 255.255.255.0
        gateway 192.0.2.1
        dns-nameservers 192.0.2.53
"""
STATIC_2 = STATIC.replace("192.0.2.10", "192.0.2.11")
STATIC_BOTH = STATIC + """\
iface eth0 inet6 static
        address 2001:db8::10
        netmask 64
        gateway 2001:db8::1
        dns-nameservers 192.0.2.53
"""
ONLY_STATIC6 = """\
auto eth0
iface eth0 inet6 static
        address 2001:db8::10
        netmask 64
        gateway 2001:db8::1
        dns-nameservers 2001:db8::53
"""
# The static gateway is the address of the router too
ROUTER_STATIC6 = ONLY_STATIC6.replace("2001:db8::1\n", LEASE6[1] + "\n")
DHCP4 = "auto eth0\niface eth0 inet dhcp\n"
AUTO6 = "auto eth0\niface eth0 inet6 auto\n"
DHCP_BOTH = DHCP4 + "iface eth0 inet6 auto\n"
STATIC_AUTO6 = STATIC + "iface eth0 inet6 auto\n"
# "citype: nocloud" (PVE::QemuServer::Cloudinit::nocloud_network)
NOCLOUD_DHCP4 = """\
version: 1
config:
    - type: physical
      name: eth0
      mac_address: '52:54:00:00:00:01'
      subnets:
      - type: dhcp4
    - type: nameserver
      address:
      - '192.0.2.54'
"""
NOCLOUD_DHCP_BOTH = NOCLOUD_DHCP4.replace(
    "- type: dhcp4\n", "- type: dhcp4\n      - type: ipv6_slaac\n") + """\
      - '2001:db8::54'
"""

# Written by version 1.2.0
STATE_120_STATIC = {MAC: {
    "ipv4": {"addresses": ["192.0.2.10/24"], "gateway": "192.0.2.1"},
    "ipv6": None, "dns": ["192.0.2.53"]}}
STATE_120_STATIC_CUT = {MAC: dict(
    STATE_120_STATIC[MAC], dhcp=[], pending=[{
        "ipv4": {"addresses": ["192.0.2.11/24"], "gateway": "192.0.2.1"},
        "ipv6": None, "dns": ["192.0.2.53"]}])}
STATE_120_DHCP_CUT = {MAC: {
    "ipv4": None, "ipv6": None, "dns": [], "dhcp": [4],
    "pending": [STATE_120_STATIC[MAC]]}}
STATE_120_DHCP = {}


class PowerCut(BaseException):
    pass


class WrongOrder(BaseException):
    """The adapter would be without an address or a route for minutes."""


class FakeObject(object):
    def __init__(self, **properties):
        self.__dict__.update(properties)


class FakeWindows(object):

    def __init__(self):
        self.registry = {}
        self.addresses = []
        self.routes = []
        self.dns = {2: [], 23: []}
        self.dhcp_server = True
        self.connected = True
        self.duplicates = []
        self.failures = []
        self.changes = []
        self.power_cut = None
        self.interfaces = {}
        # The address families that are disabled on the adapter
        self.disabled = set()
        self.router_discovery = 1
        # How often Windows does not take the value 1
        self.router_discovery_failures = 0
        self.is_router_route_removed = False
        for family in (2, 23):
            interface = FakeObject(
                InterfaceAlias=NAME, AddressFamily=family, Dhcp=1,
                InterfaceIndex=5)
            interface.put = lambda interface=interface: self._put(interface)
            self.interfaces[family] = interface
            self._enabled = {2: 1, 23: 1}
            self._add_lease(family)
        self._add_address(23, LINK_LOCAL, WELL_KNOWN)

    def change(self, *change):
        if len(self.changes) == self.power_cut:
            raise PowerCut()
        if change in self.failures:
            raise Exception("fake failure")
        self.changes.append(change)

    def _add_address(self, family, address, origin, source=None):
        """Add an address. The source is what the origin should be."""
        ip_address, prefix_len = address.split("/")
        self.addresses.append(FakeObject(
            InterfaceAlias=NAME, AddressFamily=family,
            IPAddress=str(netaddr.IPAddress(ip_address)),
            PrefixLength=int(prefix_len), PrefixOrigin=origin,
            origin=source or origin, persistent=not source,
            AddressState=2 if ip_address in self.duplicates else 4))

    def _add_route(self, family, prefix, next_hop, origin):
        self.routes.append(FakeObject(
            InterfaceAlias=NAME, AddressFamily=family,
            DestinationPrefix=prefix, persistent=True,
            NextHop=str(netaddr.IPAddress(next_hop)), origin=origin))

    def query(self, instances, operation_options=None, **query):
        is_persistent = operation_options is not None
        if is_persistent:
            option, = operation_options["custom_options"]
            assert (option["name"], option["value"]) == (
                "PolicyStore", "PersistentStore")
        result = []
        for item in instances:
            if (item.persistent and item.origin == MANUAL if is_persistent
                    else item.AddressFamily not in self.disabled) and all(
                        getattr(item, name) == value
                        for name, value in query.items()):
                row = FakeObject(**item.__dict__)
                row.Delete_ = lambda item=item: self._delete(instances, item)
                result.append(row)
        return result

    def _delete(self, instances, instance):
        is_address = instances is self.addresses
        self.change("delete", instance.IPAddress if is_address else
                    instance.DestinationPrefix)
        if (instance.AddressFamily == 2 and self._enabled[2] and
                (is_address or instance.origin == DHCP)):
            raise WrongOrder("Deleted while DHCP is enabled")
        if not is_address and self._is_router_route(instance):
            self.is_router_route_removed = True
        instances.remove(instance)

    @staticmethod
    def _is_router_route(route):
        return (route.DestinationPrefix, route.NextHop) == ("::/0", LEASE6[1])

    def _add_lease(self, family):
        if not self.dhcp_server:
            return
        address, gateway, _ = LEASE6 if family == 23 else LEASE
        origin = DHCP
        if family == 2:
            # The old addresses were used until now
            if any("%s/%s" % (value.IPAddress, value.PrefixLength) == address
                   for value in self.addresses if value.origin == OLD):
                origin = MANUAL
            self._remove(self.addresses, family, OLD)
        if family == 2 or not any(
                (value.AddressFamily, value.origin) == (23, DHCP)
                for value in self.addresses):
            self._add_address(family, address, origin, DHCP)
        if family == 2 or not self.is_router_route_removed and not any(
                self._is_router_route(route) for route in self.routes):
            self._add_route(family, DEFAULT_ROUTES[family], gateway, DHCP)

    @staticmethod
    def _remove(instances, family, origin):
        instances[:] = [
            instance for instance in instances
            if (instance.AddressFamily, instance.origin) != (family, origin)]

    def _remove_lease(self, family):
        self._remove(self.addresses, family, DHCP)
        self._remove(self.addresses, family, OLD)
        self._remove(self.routes, family, DHCP)

    def start(self):
        """The start of Windows, it asks the DHCP server and the router."""
        if self._enabled[2] and 2 not in self.disabled and self.connected:
            self._remove_lease(2)
            self._add_lease(2)
        self._ask_router()

    def _ask_router(self):
        self.is_router_route_removed = False
        if self.router_discovery and self._enabled[23]:
            self._add_lease(23)

    def solicit(self):
        self.change("solicit")
        self._ask_router()

    def get_adapter_config(self, InterfaceIndex):
        assert InterfaceIndex == 5
        return [FakeObject(EnableDHCP=self._enable_dhcp)]

    def _enable_dhcp(self):
        if not self.connected or not self.query(self.addresses):
            return (84,)
        self.change("dhcp", 2, 1)
        if not self._enabled[2]:
            self._enabled[2] = 1
            for address in self.query(
                    self.addresses, AddressFamily=2, origin=MANUAL):
                self._add_address(
                    2, "%s/%s" % (address.IPAddress, address.PrefixLength),
                    MANUAL, OLD)
            self._remove(self.addresses, 2, MANUAL)
            self._add_lease(2)
        return (0,)

    def _put(self, interface):
        family = interface.AddressFamily
        if (family == 23 and
                interface.RouterDiscovery != self.router_discovery):
            self.change("router discovery", interface.RouterDiscovery)
            if not interface.RouterDiscovery:
                raise WrongOrder("Router discovery is disabled")
            if self.router_discovery_failures:
                self.router_discovery_failures -= 1
                return
            self.router_discovery = interface.RouterDiscovery
            self._ask_router()
            return
        self.change("dhcp", family, interface.Dhcp)
        if interface.Dhcp == self._enabled[family]:
            if family == 2 and interface.Dhcp:
                raise WrongOrder("The request of EnableDHCP is cancelled")
            return
        self._enabled[family] = interface.Dhcp
        if interface.Dhcp:
            self._remove(self.addresses, family, MANUAL)
            if family == 23 and self.router_discovery:
                self._add_lease(family)
        else:
            self._remove_lease(family)

    def get_interfaces(self, InterfaceAlias, AddressFamily):
        if AddressFamily in self.disabled:
            return []
        interface = self.interfaces[AddressFamily]
        interface.Dhcp = self._enabled[AddressFamily]
        interface.RouterDiscovery = self.router_discovery
        return [interface]

    def create_address(self, AddressFamily, InterfaceAlias, IPAddress,
                       PrefixLength, DefaultGateway=None):
        self.change("create", IPAddress)
        if self._enabled[AddressFamily]:
            raise Exception("Inconsistent parameters PolicyStore "
                            "PersistentStore and Dhcp Enabled")
        self._add_address(
            AddressFamily, "%s/%s" % (IPAddress, PrefixLength), MANUAL)
        if DefaultGateway:
            self._add_route(AddressFamily, DEFAULT_ROUTES[AddressFamily],
                            DefaultGateway, MANUAL)

    def create_route(self, AddressFamily, InterfaceAlias, DestinationPrefix,
                     NextHop=None):
        self.change("create", DestinationPrefix)
        if (DestinationPrefix, NextHop) in [
                (route.DestinationPrefix, route.NextHop)
                for route in self.query(self.routes)]:
            raise Exception("Instance MSFT_NetRoute already exists")
        self._add_route(
            AddressFamily, DestinationPrefix,
            NextHop or ("::" if AddressFamily == 23 else "0.0.0.0"), MANUAL)

    def get_dns(self, InterfaceAlias, AddressFamily):
        nameservers = self.dns[AddressFamily]
        if not nameservers and self._enabled[AddressFamily]:
            nameservers = [(LEASE6 if AddressFamily == 23 else LEASE)[2]]
        return [FakeObject(ServerAddresses=nameservers)]

    def set_dns(self, name, nameservers):
        self.change("dns", *nameservers)
        for family, version in ((2, 4), (23, 6)):
            self.dns[family] = [
                value for value in nameservers
                if netaddr.IPAddress(value).version == version
            ] or self.dns[family]

    def netsh(self, args, shell):
        self.change("netsh")
        assert args[-1] == "source=dhcp" and args[-2] == "name=" + NAME
        self.dns[{"ipv4": 2, "ipv6": 23}[args[2]]] = []
        return b"", b"", 0

    def set_static(self, ip_version, addresses, gateway=None, dns=()):
        """Configure an IP version by hand, or as the image was."""
        family = FAMILIES[ip_version]
        interface = self.get_interfaces(NAME, family)[0]
        interface.Dhcp = 0
        interface.put()
        for address in addresses:
            self._add_address(family, address, MANUAL)
        if gateway:
            self._add_route(family, DEFAULT_ROUTES[family], gateway, MANUAL)
        self.dns[family] = list(dns)

    def show(self, ip_version):
        """Get (DHCP, addresses, default gateways, static DNS servers)"""
        family = FAMILIES[ip_version]
        return (
            bool(self._enabled[family]),
            sorted("%s/%s" % (address.IPAddress, address.PrefixLength)
                   for address in self.addresses
                   if address.AddressFamily == family and
                   address.PrefixOrigin != WELL_KNOWN),
            [route.NextHop for route in self.routes
             if route.DestinationPrefix == DEFAULT_ROUTES[family]],
            self.dns[family])


ON_DHCP = (True, [LEASE[0]], [LEASE[1]], [])
ON_DHCP6 = (True, [LEASE6[0]], [LEASE6[1]], [])
ON_STATIC = (False, ["192.0.2.10/24"], ["192.0.2.1"], ["192.0.2.53"])
IMAGE = (False, ["198.51.100.9/24"], ["198.51.100.1"], ["198.51.100.53"])


class DHCPTestCase(unittest.TestCase):

    OPTIONS = {}

    def setUp(self):
        self._windows = FakeWindows()
        modules = {name: mock.MagicMock() for name in (
            "win32api", "win32com", "win32process", "win32security",
            "win32net", "win32netcon", "win32service", "winerror", "mi",
            "wmi", "winreg", "pywintypes", "tzlocal", "winioctlcon",
            "ctypes", "xmlrpc.client")}
        modules["pywintypes"].error = fake.FakeError
        patcher = mock.patch.dict("sys.modules", modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        with mock.patch("cloudbaseinit.utils.windows.disk.GUID"):
            windows = importlib.import_module("cloudbaseinit.osutils.windows")

        conn = mock.Mock()
        conn.MSFT_NetIPInterface.side_effect = self._windows.get_interfaces
        conn.MSFT_DnsClientServerAddress.side_effect = self._windows.get_dns
        conn.Win32_NetworkAdapterConfiguration.side_effect = (
            self._windows.get_adapter_config)
        for name, instances, create in (
                ("MSFT_NetIPAddress", self._windows.addresses,
                 self._windows.create_address),
                ("MSFT_NetRoute", self._windows.routes,
                 self._windows.create_route)):
            getattr(conn, name).side_effect = (
                lambda instances=instances, **query:
                    self._windows.query(instances, **query))
            getattr(conn, name).create.side_effect = create

        self._osutils = windows.WindowsUtils()
        for name, value in {
                "check_os_version": lambda *_: True,
                "get_network_adapters": lambda: [(NAME, MAC.upper())],
                "get_network_adapter_name_by_mac_address": lambda _: NAME,
                "rename_network_adapter": lambda *_: None,
                "enable_network_adapter": lambda *_: None,
                "get_machine_uuid": lambda: "UUID1",
                "flush_registry": lambda: None,
                "set_config_value": self._set_config_value,
                "get_config_value": self._get_config_value,
                "delete_config_section": self._delete_config_section,
                "_set_interface_dns": self._windows.set_dns,
                "execute_system32_process": self._windows.netsh}.items():
            setattr(self._osutils, name, value)

        self._conn = conn
        self._sleep = mock.Mock()
        self._socket = mock.MagicMock()
        self._socket.return_value.__enter__.return_value.sendto.side_effect = (
            lambda _, address: self._solicit(address[3]))
        for patcher in (
                mock.patch.object(windows, "wmi",
                                  mock.Mock(WMI=lambda moniker: conn)),
                mock.patch.object(windows.time, "sleep", self._sleep),
                mock.patch.object(windows.socket, "socket", self._socket),
                mock.patch.object(instance, "FINGERPRINT_ITERATIONS", 1),
                mock.patch("cloudbaseinit.osutils.factory.get_os_utils",
                           return_value=self._osutils)):
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in self.OPTIONS.items():
            self._set_option(name, value)

    def _solicit(self, interface_index):
        self.assertEqual(5, interface_index)
        self._windows.solicit()

    def _set_option(self, name, value):
        patcher = testutils.ConfPatcher(name, value)
        patcher.__enter__()
        self.addCleanup(patcher.__exit__, None, None, None)

    def _set_config_value(self, name, value, section=None):
        self._windows.change("registry", name)
        self._windows.registry[(section, name)] = value

    def _get_config_value(self, name, section=None):
        return self._windows.registry.get((section, name))

    def _delete_config_section(self, section):
        for key in list(self._windows.registry):
            if (key[0] or "").split("/")[0] == section:
                del self._windows.registry[key]

    def _get_service(self, network, instance_id, password):
        service = mock.Mock(can_update_password=False)
        service.get_instance_id.return_value = instance_id
        service.get_user_data.return_value = b""
        service.get_host_name.return_value = None
        service.get_admin_username.return_value = None
        service.get_admin_password.return_value = password
        service.get_public_keys.return_value = []
        is_v2 = network.startswith("version")
        service.get_network_details_v2.return_value = (
            nocloudservice.NoCloudNetworkConfigParser.parse(
                serialization.parse_network_config(textwrap.dedent(network)))
            if is_v2 else None)
        service.get_network_details.return_value = (
            None if is_v2 else debiface.parse(network))
        return service

    def _boot(self, network, instance_id="id1", password="a", success=True):
        """Execute the plugin as at a boot, and return its warnings"""
        self._windows.start()
        service = self._get_service(network, instance_id, password)
        with testutils.LogSnatcher("cloudbaseinit") as snatcher:
            instance_id = instance.get_instance_id(self._osutils, service)
            result, _ = init.InitManager()._exec_plugin(
                self._osutils, service, networkconfig.NetworkConfigPlugin(),
                instance_id, {"instance_id": instance_id})
        self.assertEqual(success, result, snatcher.output)
        return snatcher.output

    def _get_state(self, instance_id="id1"):
        return json.loads(self._windows.registry[
            (instance_id, networkconfig.APPLIED_CONFIG_NAME)])

    def _set_state(self, state, instance_id="id1"):
        """Start from an instance that was configured by version 1.2.0"""
        self._windows.registry.update({
            (instance_id, networkconfig.APPLIED_CONFIG_NAME):
                json.dumps(state),
            (instance_id + "/Plugins", "NetworkConfigPlugin"): 1})

    def _fail_once(self, *failure):
        original = self._windows.change

        def change(*args):
            if args == failure:
                self._windows.change = original
                raise Exception("fake failure")
            original(*args)

        self._windows.change = change

    def _get_network_changes(self):
        return [change for change in self._windows.changes
                if change[0] != "registry"]

    def _set_image(self):
        self._windows.set_static(
            4, ["198.51.100.9/24"], "198.51.100.1", ["198.51.100.53"])
        self._windows.changes.clear()

    def _assert_network(self, ipv4, ipv6=ON_DHCP6):
        self.assertEqual(ipv4, self._windows.show(4))
        self.assertEqual(ipv6, self._windows.show(6))


class TestDefaults(DHCPTestCase):

    def test_dhcp_is_ignored(self):
        self._set_image()
        for index, network in enumerate(
                (DHCP4, AUTO6, DHCP_BOTH, NOCLOUD_DHCP4, NOCLOUD_DHCP_BOTH)):
            self._boot(network, instance_id="id%d" % index)
        self.assertEqual([], self._get_network_changes())

    def test_dhcp_is_ignored_on_change(self):
        self._set_option("network_config_update", "on_change")
        self._boot(STATIC)
        state = self._get_state()
        self.assertEqual(STATE_120_STATIC, state)
        self._windows.changes.clear()
        for network in (DHCP4, DHCP_BOTH, NOCLOUD_DHCP4):
            self._boot(network)
        self.assertEqual([], self._windows.changes)
        self.assertEqual(state, self._get_state())

    def test_dhcp_next_to_static_is_ignored_on_change(self):
        self._set_option("network_config_update", "on_change")
        self._boot(STATIC_AUTO6)
        self.assertEqual(STATE_120_STATIC, self._get_state())

    def test_dhcp_without_adapter(self):
        self._osutils.get_network_adapters = lambda: []
        self._boot(DHCP4)
        self._set_option("network_config_update", "on_change")
        self._boot(DHCP4)
        self._boot(DHCP4, instance_id="id2")

    def test_missing_ip_version_is_kept(self):
        self._set_image()
        self._boot(ONLY_STATIC6)
        self.assertEqual(IMAGE, self._windows.show(4))

    def test_update_stops_at_the_first_error(self):
        self._set_option("network_config_update", "on_change")
        self._boot(STATIC_BOTH)
        self._windows.failures = [("create", "192.0.2.11")]
        self._boot(STATIC_BOTH.replace(".10", ".11").replace(
            "::10", "::11").replace(".53", ".54"), success=False)
        self._assert_network(
            ON_STATIC, (False, ["2001:db8::10/64"], ["2001:db8::1"], []))

    def test_dhcp_is_enabled_again(self):
        # The old way is used if the other one is not possible
        self._set_option("network_config_update", "on_change")
        self._windows.duplicates = ["192.0.2.10"]
        get_adapter_config = self._conn.Win32_NetworkAdapterConfiguration
        for side_effect in (
                lambda **_: [], ValueError,
                lambda **_: [mock.Mock(EnableDHCP=lambda: (1,))]):
            get_adapter_config.side_effect = side_effect
            self._boot(DHCP4)
            self._boot(STATIC, success=False)
            self.assertTrue(self._windows.show(4)[0])

    def _refuse_static_address(self):
        self._set_option("network_config_update", "on_change")
        self._windows.duplicates = ["192.0.2.10"]
        self._boot(DHCP4 + ONLY_STATIC6)
        self._boot(STATIC + ONLY_STATIC6, success=False)
        self.assertTrue(self._windows.show(4)[0])

    def test_address_set_by_hand_after_refused_one(self):
        self._refuse_static_address()
        self._windows.set_static(4, ["192.0.2.99/24"], "192.0.2.77")
        by_hand = (False, ["192.0.2.99/24"], ["192.0.2.77"])
        for _ in range(2):
            self._boot(STATIC + ONLY_STATIC6, success=False)
            self.assertEqual(by_hand, self._windows.show(4)[:3])
        self._boot(ONLY_STATIC6)
        self.assertEqual(by_hand, self._windows.show(4)[:3])

    def test_address_set_by_hand_is_removed_again(self):
        self._refuse_static_address()
        self._windows.set_static(4, ["192.0.2.99/24"], "192.0.2.77")
        self._boot(STATIC + ONLY_STATIC6, success=False)
        self._windows.addresses[:] = [
            address for address in self._windows.addresses
            if address.IPAddress != "192.0.2.99"]
        self._boot(STATIC + ONLY_STATIC6, success=False)
        self.assertTrue(self._windows.show(4)[0])

    def test_dhcp_is_enabled_again_without_ipv6(self):
        # EnableDHCP is refused if the adapter has no address at all
        self._set_option("network_config_update", "on_change")
        self._windows.disabled = {23}
        self._windows.duplicates = ["192.0.2.10"]
        self._boot(DHCP4)
        self._boot(STATIC, success=False)
        self._assert_network(ON_DHCP)


class TestFirstBoot(DHCPTestCase):

    OPTIONS = {"network_apply_dhcp": True}

    def test_static_image(self):
        self._set_image()
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_static_image_proxmox_dns(self):
        self._set_image()
        self._boot(NOCLOUD_DHCP_BOTH)
        self._assert_network(ON_DHCP[:3] + (["192.0.2.54"],),
                             ON_DHCP6[:3] + (["2001:db8::54"],))

    def test_already_dhcp(self):
        self._boot(DHCP_BOTH)
        self._assert_network(ON_DHCP)
        self.assertEqual(
            [("netsh",), ("netsh",)], self._get_network_changes())

    def test_ipv6_auto(self):
        self._windows.set_static(
            6, ["2001:db8:9::9/64"], "2001:db8:9::1", ["2001:db8:9::53"])
        self._windows.router_discovery = 0
        self._boot(AUTO6)
        self._assert_network(ON_DHCP)
        self.assertEqual(1, self._windows.router_discovery)

    def test_static_and_auto(self):
        self._windows.set_static(6, ["2001:db8:9::9/64"], "2001:db8:9::1")
        self._boot(STATIC_AUTO6)
        self._assert_network(ON_STATIC)

    def test_missing_ip_version_is_kept(self):
        self._set_image()
        self._boot(AUTO6)
        self.assertEqual(IMAGE, self._windows.show(4))

    def test_no_dhcp_server(self):
        self._set_image()
        self._windows.dhcp_server = False
        self._boot(DHCP4)
        # Windows uses the old address until the next start
        self.assertEqual((True, ["198.51.100.9/24"], [], []),
                         self._windows.show(4))
        self._boot(DHCP4)
        self.assertEqual((True, [], [], []), self._windows.show(4))

    def test_failure_is_tried_again(self):
        self._set_image()
        self._windows.failures = [("dhcp", 2, 1)]
        self._boot(DHCP4, success=False)
        self._windows.failures = []
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_no_instance_id(self):
        self._set_image()
        output = self._boot(DHCP4, instance_id=None)
        self.assertEqual(IMAGE, self._windows.show(4))
        self.assertTrue(any("no instance id" in line for line in output))

    def test_two_dhcp_entries(self):
        output = self._boot(NOCLOUD_DHCP4.replace("- type: dhcp4\n", """\
- type: dhcp6
      - type: ipv6_slaac
        dns_nameservers: 2001:db8::55
"""))
        self.assertFalse(any("static address too" in line for line in output))
        self.assertEqual(["2001:db8::55"], self._windows.show(6)[3])

    def test_ip_version_is_disabled(self):
        for family, network in ((23, ON_DHCP[:3] + (["192.0.2.54"],)),
                                (2, IMAGE)):
            self._set_image()
            self._windows.disabled = {family}
            self._sleep.reset_mock()
            output = self._boot(NOCLOUD_DHCP_BOTH, "id%d" % family)
            self.assertEqual(network, self._windows.show(4))
            self.assertTrue(any("is disabled" in line for line in output))
            self.assertEqual([mock.call(1)] * 5, self._sleep.mock_calls)

    def test_lease_without_ipv6(self):
        self._set_image()
        self._windows.disabled = {23}
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_lease_of_the_same_address(self):
        # Windows shows it as a static address until the next start
        self._windows.set_static(4, [LEASE[0]], LEASE[1])
        self._fail_ipv6(DHCP_BOTH)
        self._assert_network(ON_DHCP, mock.ANY)
        self._boot(DHCP_BOTH, success=False)
        self._windows.failures = []
        self._boot(DHCP_BOTH)
        self._assert_network(ON_DHCP)

    def test_not_connected(self):
        self._set_image()
        self._windows.connected = False
        self._boot(DHCP4)
        self.assertEqual((True, [], [], []), self._windows.show(4))
        self._windows.connected = True
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_address_added_by_hand_after_dhcp_failed(self):
        # The address of the image is still there
        self._set_image()
        self._windows.failures = [("dhcp", 2, 1)]
        self._boot(DHCP4, success=False)
        self._assert_network(IMAGE)
        self._windows._add_address(2, "192.0.2.99/24", MANUAL)
        self._windows.failures = []
        output = self._boot(DHCP4)
        self.assertEqual(["192.0.2.99/24", "198.51.100.9/24"],
                         self._windows.show(4)[1])
        self.assertTrue(any("added by hand" in line for line in output))

    def _set_disabled_ipv6_image(self):
        self._windows.disabled = set()
        self._windows.set_static(
            6, ["2001:db8:9::9/64"], "2001:db8:9::1", ["2001:db8:9::53"])
        self._windows.disabled = {23}
        self._windows.changes.clear()

    def test_image_has_disabled_ipv6(self):
        # Its configuration would come back when IPv6 is enabled
        self._set_image()
        self._set_disabled_ipv6_image()
        self._boot(NOCLOUD_DHCP_BOTH)
        self._assert_network(ON_DHCP[:3] + (["192.0.2.54"],),
                             (False, [], [], []))

    def test_power_cut_with_disabled_ipv6(self):
        is_cut = True
        step = 0
        while is_cut:
            with self.subTest(step=step):
                self._windows.registry.clear()
                self._set_image()
                self._set_disabled_ipv6_image()
                is_cut = self._power_cut(step, NOCLOUD_DHCP_BOTH)
                self._boot(NOCLOUD_DHCP_BOTH)
                self._assert_network(ON_DHCP[:3] + (["192.0.2.54"],),
                                     (False, [], [], []))
            step += 1
        self.assertGreater(step, 8)

    def test_ip_interface_appears_late(self):
        self._set_image()
        for seconds, appears in ((3, {23}), (20, {2, 23})):
            self._windows.disabled = set(appears)
            calls = iter(range(200))

            def sleep(_):
                if next(calls) == seconds:
                    self._windows.disabled.clear()

            self._sleep.side_effect = sleep
            self._boot(NOCLOUD_DHCP_BOTH, "id%d" % seconds)
            self._assert_network(ON_DHCP[:3] + (["192.0.2.54"],),
                                 ON_DHCP6[:3] + (["2001:db8::54"],))

    def test_no_ip_interface(self):
        self._windows.disabled = {2, 23}
        self._boot(DHCP4, success=False)
        self._windows.disabled.clear()
        self._set_image()
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def _fail_ipv6(self, network):
        """Boot with an IPv6 image, and without a way to DHCP for IPv6."""
        self._windows.set_static(6, ["2001:db8:9::9/64"], "2001:db8:9::1")
        self._windows.failures = [("dhcp", 23, 1)]
        self._boot(network, success=False)

    def test_other_ip_version_fails(self):
        self._set_image()
        self._fail_ipv6(NOCLOUD_DHCP_BOTH)
        self.assertEqual(ON_DHCP[:3] + (["192.0.2.54"],),
                         self._windows.show(4))
        self._windows.failures = []
        self._boot(NOCLOUD_DHCP_BOTH)
        self._assert_network(ON_DHCP[:3] + (["192.0.2.54"],),
                             ON_DHCP6[:3] + (["2001:db8::54"],))

    def test_remove_fails(self):
        self._set_image()
        self._windows.failures = [("delete", "0.0.0.0/0")]
        self._boot(DHCP4, success=False)
        self.assertEqual(IMAGE, self._windows.show(4))
        self._windows.failures = []
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_address_added_by_hand_before_retry(self):
        self._fail_ipv6(STATIC_AUTO6)
        self._windows._add_address(2, "192.0.2.99/24", MANUAL)
        self._boot(STATIC_AUTO6, success=False)
        self._windows._add_address(23, "2001:db8::99/64", MANUAL)
        self._windows.failures = []
        output = self._boot(STATIC_AUTO6)
        self.assertEqual(["192.0.2.10/24", "192.0.2.99/24"],
                         self._windows.show(4)[1])
        self.assertEqual(["2001:db8::99/64"], self._windows.show(6)[1])
        self.assertTrue(any("added by hand" in line for line in output))

    def test_new_metadata_before_retry(self):
        self._fail_ipv6(STATIC_AUTO6)
        self._windows.failures = []
        self._boot(STATIC_AUTO6.replace("192.0.2.10", "192.0.2.11"))
        self._assert_network(
            (False, ["192.0.2.11/24"], ["192.0.2.1"], ["192.0.2.53"]))

    def test_power_cut_at_retry(self):
        self._set_image()
        self._fail_ipv6(NOCLOUD_DHCP_BOTH)
        self._windows.failures = []
        self._windows.changes.clear()
        self._boot(NOCLOUD_DHCP_BOTH)
        network = [self._windows.show(4), self._windows.show(6)]
        steps = len(self._windows.changes)
        self.assertGreater(steps, 3)
        for step in range(steps):
            with self.subTest(step=step):
                instance_id = "step%d" % step
                self._set_image()
                self._windows.set_static(6, ["2001:db8:9::9/64"])
                self._windows.failures = [("dhcp", 23, 1)]
                self._boot(NOCLOUD_DHCP_BOTH, instance_id, success=False)
                self._windows.failures = []
                self._windows.changes.clear()
                self._windows.power_cut = step
                self.assertRaises(PowerCut, self._boot, NOCLOUD_DHCP_BOTH,
                                  instance_id=instance_id)
                self._windows.power_cut = None
                self._boot(NOCLOUD_DHCP_BOTH, instance_id)
                self._assert_network(*network)

    def _get_first_boot(self):
        return json.loads(self._windows.registry[
            (None, networkconfig.FIRST_BOOT_NAME)])

    def _power_cut(self, step, *args, **kwargs):
        """Boot with a power cut, return False if the boot had ended."""
        self._windows.changes.clear()
        self._windows.power_cut = step
        try:
            self._boot(*args, **kwargs)
        except PowerCut:
            return True
        finally:
            self._windows.power_cut = None
        return False

    def test_nothing_is_left_after_the_first_boot(self):
        self._fail_ipv6(STATIC_AUTO6)
        self.assertEqual("id1", self._get_first_boot()["instance_id"])
        self._windows.failures = []
        self._boot(STATIC_AUTO6)
        self.assertEqual({}, self._get_first_boot())

    def test_power_cut_before_the_result_is_on_the_disk(self):
        # Windows writes the registry some seconds later without a flush
        for option in ("once", "on_change"):
            with self.subTest(option=option):
                self._set_option("network_config_update", option)
                self._windows.registry.clear()
                self._fail_ipv6(STATIC_AUTO6)
                self._windows._add_address(2, "192.0.2.99/24", MANUAL)
                self._windows.failures = []
                disk = {}

                def flush():
                    disk.clear()
                    disk.update(self._windows.registry)

                with mock.patch.object(self._osutils, "flush_registry", flush):
                    self._boot(STATIC_AUTO6)
                self.assertNotIn(("id1/Plugins", "NetworkConfigPlugin"), disk)
                self._windows.registry = disk
                self._boot(STATIC_AUTO6)
                self.assertEqual(["192.0.2.10/24", "192.0.2.99/24"],
                                 self._windows.show(4)[1])

    def test_back_to_metadata_that_failed(self):
        # As on Proxmox VE, where the old metadata has the old instance id
        for option in ("once", "on_change"):
            with self.subTest(option=option):
                self._set_option("network_config_update", option)
                self._windows.registry.clear()
                self._fail_ipv6(STATIC_AUTO6)
                self._windows.failures = []
                self._boot(STATIC_BOTH.replace("192.0.2.10", "192.0.2.11"),
                           "id2")
                self._boot(STATIC_AUTO6)
                self._assert_network(ON_STATIC)

    def test_back_to_metadata_that_failed_after_power_cut(self):
        # A cut while other metadata is applied, with any instance id
        other = STATIC_BOTH.replace("192.0.2.10", "192.0.2.11")
        for option in ("once", "on_change"):
            for instance_id in ("id1", "id2"):
                self._set_option("network_config_update", option)
                is_cut = True
                step = 0
                while is_cut:
                    with self.subTest(option=option, step=step,
                                      instance_id=instance_id):
                        self._windows.registry.clear()
                        self._fail_ipv6(STATIC_AUTO6)
                        self._windows.failures = []
                        is_cut = self._power_cut(step, other, instance_id)
                        if is_cut:
                            self._boot(STATIC_AUTO6)
                            self._assert_network(ON_STATIC)
                    step += 1
                self.assertGreater(step, 5)

    def test_back_to_metadata_that_failed_after_error(self):
        self._fail_ipv6(STATIC_AUTO6)
        self._windows.failures = [("create", "192.0.2.11")]
        self._boot(STATIC_AUTO6.replace("192.0.2.10", "192.0.2.11"),
                   success=False)
        self._windows.failures = []
        self._boot(STATIC_AUTO6)
        self._assert_network(ON_STATIC)

    def test_static_ip_version_fails(self):
        self._set_image()
        self._windows.failures = [("create", "2001:db8::10")]
        for _ in range(2):
            self._boot(DHCP4 + ONLY_STATIC6, success=False)
            self.assertEqual(ON_DHCP, self._windows.show(4))
        self._windows.failures = []
        self._boot(DHCP4 + ONLY_STATIC6)
        self._assert_network(ON_DHCP, (
            False, ["2001:db8::10/64"], ["2001:db8::1"], ["2001:db8::53"]))

    def test_static_ip_version_is_disabled(self):
        self._set_image()
        self._windows.disabled = {23}
        self._boot(DHCP4 + ONLY_STATIC6, success=False)
        self.assertEqual(ON_DHCP, self._windows.show(4))

    def test_address_added_by_hand_next_to_static_one(self):
        self._windows.failures = [("create", "2001:db8::10")]
        self._boot(STATIC_BOTH, success=False)
        self.assertEqual(ON_STATIC, self._windows.show(4))
        self._windows._add_address(2, "192.0.2.99/24", MANUAL)
        for failures in (self._windows.failures, []):
            self._windows.failures = failures
            self._boot(STATIC_BOTH, success=not failures)
            self.assertEqual(["192.0.2.10/24", "192.0.2.99/24"],
                             self._windows.show(4)[1])
        self.assertEqual(["2001:db8::10/64"], self._windows.show(6)[1])

    def test_power_cut_after_static_ip_version_failed(self):
        network = DHCP4 + ONLY_STATIC6
        for cut_first in (True, False):
            is_cut = True
            step = 0
            while is_cut:
                with self.subTest(cut_first=cut_first, step=step):
                    self._windows.registry.clear()
                    self._set_image()
                    self._windows.set_static(6, [])
                    self._windows.failures = [("create", "2001:db8::10")]
                    if cut_first:
                        is_cut = self._power_cut(step, network, success=False)
                    else:
                        self._boot(network, success=False)
                        self._windows.failures = []
                        is_cut = self._power_cut(step, network)
                    self._windows.failures = []
                    self._boot(network)
                    self._assert_network(ON_DHCP, (
                        False, ["2001:db8::10/64"], ["2001:db8::1"],
                        ["2001:db8::53"]))
                step += 1
            self.assertGreater(step, 5)

    def test_no_metadata_before_retry(self):
        self._fail_ipv6(STATIC_AUTO6)
        self._windows.failures = []
        output = self._boot("auto lo\niface lo inet loopback\n",
                            success=False)
        self.assertTrue(any("not in the metadata" in line for line in output))
        self._boot(STATIC_AUTO6)
        self._assert_network(ON_STATIC)

    def test_no_metadata_for_another_instance(self):
        # For example a clone of a machine with a failed first boot
        self._fail_ipv6(STATIC_AUTO6)
        self._windows.changes.clear()
        self._boot("auto lo\niface lo inet loopback\n", "id2")
        self.assertEqual([], self._get_network_changes())

    def test_instance_id_is_a_date(self):
        self._set_option("network_config_update", "once")
        self._boot(STATIC_AUTO6, datetime.date(2024, 5, 1))
        self._assert_network(ON_STATIC)

    def test_back_to_metadata_that_failed_without_the_options(self):
        self._fail_ipv6(STATIC_AUTO6)
        self._windows.failures = []
        self._set_option("network_apply_dhcp", False)
        self._boot(STATIC_AUTO6.replace("192.0.2.10", "192.0.2.11"), "id2")
        self._set_option("network_apply_dhcp", True)
        self._boot(STATIC_AUTO6)
        self._assert_network(ON_STATIC)

    def test_dns_of_static_ip_version_in_dhcp_block(self):
        # The servers are not set with the static address in this case
        self._boot(DHCP4 + """\
        hwaddress ether 52:54:00:00:00:01
        dns-nameservers 192.0.2.53 2001:db8::53
        post-up ip -6 addr add 2001:db8::10/64 dev eth0
""")
        self._assert_network(
            ON_DHCP[:3] + (["192.0.2.53"],),
            (False, ["2001:db8::10/64"], [], ["2001:db8::53"]))

    def test_router_discovery_is_tried_again(self):
        for failures in (1, 2):
            self._windows.set_static(6, ["2001:db8:9::9/64"])
            self._windows.router_discovery = 0
            self._windows.router_discovery_failures = failures
            self._boot(AUTO6, "id%d" % failures)
            self.assertEqual(1, self._windows.router_discovery)
            self._assert_network(ON_DHCP)

    def test_router_discovery_can_not_be_enabled(self):
        self._windows.set_static(6, ["2001:db8:9::9/64"])
        self._windows.router_discovery = 0
        self._windows.router_discovery_failures = 3
        output = self._boot(AUTO6, success=False)
        self.assertTrue(any("Cannot enable IPv6 router" in line
                            for line in output))
        self._boot(AUTO6)
        self._assert_network(ON_DHCP)

    def test_image_has_the_gateway_of_the_router(self):
        self._windows.set_static(6, ["2001:db8:9::9/64"], LEASE6[1])
        self._boot(AUTO6)
        self._assert_network(ON_DHCP)
        self.assertNotIn(("solicit",), self._windows.changes)

    def test_dns_reset_fails(self):
        self._set_image()
        self._osutils.execute_system32_process = (
            lambda *_, **__: (b"", b"", 1))
        output = self._boot(DHCP4)
        self.assertTrue(any("netsh exit code: 1" in line for line in output))
        self.assertEqual(ON_DHCP[:3], self._windows.show(4)[:3])

    def test_every_boot(self):
        # Later boots do not remove what the user changed
        self._set_option("plugins_per_boot", [
            "cloudbaseinit.plugins.common.networkconfig.NetworkConfigPlugin"])
        self._boot(DHCP4)
        self._set_image()
        self._boot(DHCP4)
        self.assertEqual(IMAGE, self._windows.show(4))

    def test_power_cut(self):
        self._set_image()
        self._boot(NOCLOUD_DHCP_BOTH)
        network = [self._windows.show(4), self._windows.show(6)]
        steps = len(self._windows.changes)
        self.assertGreater(steps, 4)
        for step in range(steps):
            with self.subTest(step=step):
                self._windows.set_static(6, [])
                self._set_image()
                instance_id = "step%d" % step
                self._windows.power_cut = step
                self.assertRaises(PowerCut, self._boot, NOCLOUD_DHCP_BOTH,
                                  instance_id=instance_id)
                self._windows.power_cut = None
                self._boot(NOCLOUD_DHCP_BOTH, instance_id=instance_id)
                self._assert_network(*network)


class TestRemoveMissingIPVersion(DHCPTestCase):

    OPTIONS = {"network_remove_missing_ip_version": True}
    REMOVED = (False, [], [], [])
    ON_STATIC6 = (False, ["2001:db8::10/64"], ["2001:db8::1"],
                  ["2001:db8::53"])

    def test_first_boot(self):
        self._set_image()
        self._boot(ONLY_STATIC6)
        self._assert_network(self.REMOVED, self.ON_STATIC6)

    def test_ipv6(self):
        # A link-local gateway can be the one of a router
        self._windows.set_static(6, ["2001:db8:9::9/64"], "2001:db8:9::1")
        self._windows._add_route(23, "::/0", "fe80::1", MANUAL)
        self._boot(STATIC)
        self._assert_network(ON_STATIC, (False, [], ["fe80::1"], []))
        self.assertIn("fe80::5", [address.IPAddress for address in
                                  self._windows.addresses])

    def test_disabled_ipv6(self):
        self._windows.set_static(
            6, ["2001:db8:9::9/64"], "2001:db8:9::1", ["2001:db8:9::53"])
        self._windows.disabled = {23}
        self._boot(STATIC)
        self._assert_network(ON_STATIC, self.REMOVED)

    def test_dhcp_is_not_changed(self):
        self._boot(ONLY_STATIC6)
        self._assert_network(ON_DHCP, self.ON_STATIC6)

    def test_dhcp_entry_is_not_missing(self):
        self._set_image()
        self._boot(ONLY_STATIC6 + "iface eth0 inet dhcp\n")
        self.assertEqual(IMAGE, self._windows.show(4))

    def test_nameserver_in_metadata_is_kept(self):
        self._set_image()
        self._boot(ONLY_STATIC6.replace("2001:db8::53", "192.0.2.53"))
        self.assertEqual((False, [], [], ["192.0.2.53"]),
                         self._windows.show(4))

    def test_adapter_without_entry(self):
        self._set_image()
        self._boot("auto eth1\niface eth1 inet dhcp\n")
        self._boot("auto lo\niface lo inet loopback\n", instance_id="id2")
        self.assertEqual([], self._get_network_changes())

    def test_address_added_by_hand_before_retry(self):
        self._set_image()
        self._osutils.execute_system32_process = mock.Mock(
            side_effect=ValueError)
        self._boot(ONLY_STATIC6, success=False)
        self._windows._add_address(2, "192.0.2.99/24", MANUAL)
        self._osutils.execute_system32_process = self._windows.netsh
        self._boot(ONLY_STATIC6)
        self.assertEqual(["192.0.2.99/24"], self._windows.show(4)[1])

    def test_dns_of_missing_ip_version_after_error(self):
        network = ONLY_STATIC6.replace(
            "2001:db8::53", "192.0.2.53 2001:db8::53")
        self._set_image()
        self._windows.failures = [("delete", "198.51.100.9")]
        self._fail_once("create", "2001:db8::10")
        self._boot(network, success=False)
        self._windows.failures = []
        self._boot(network)
        self._assert_network(self.REMOVED[:3] + (["192.0.2.53"],),
                             self.ON_STATIC6)

    def test_later_boot(self):
        self._set_option("network_config_update", "on_change")
        self._boot(ONLY_STATIC6)
        # The user adds IPv4 by hand
        self._set_image()
        self._boot(ONLY_STATIC6)
        self._boot(ONLY_STATIC6.replace("::10", "::11"), instance_id="id2")
        self.assertEqual(IMAGE, self._windows.show(4))
        self._boot(ONLY_STATIC6, instance_id="id3", password="b")
        self._assert_network(IMAGE, self.ON_STATIC6)


class TestUpdate(DHCPTestCase):

    OPTIONS = {"network_apply_dhcp": True,
               "network_config_update": "on_change"}

    def _boot_changes(self, *args, **kwargs):
        self._windows.changes.clear()
        self._boot(*args, **kwargs)
        return self._get_network_changes()

    def test_static_to_dhcp(self):
        self._boot(STATIC)
        self._assert_network(ON_STATIC)
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)
        self.assertEqual([], self._boot_changes(DHCP4))

        self._boot(STATIC)
        self._assert_network(ON_STATIC)
        self.assertEqual([], self._boot_changes(STATIC))

    def test_static_to_dhcp_without_ipv6(self):
        self._windows.disabled = {23}
        self._boot(STATIC)
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_dhcp_to_static_is_refused_without_ipv6(self):
        self._windows.disabled = {23}
        self._windows.duplicates = ["192.0.2.10"]
        self._boot(DHCP4)
        self._boot(STATIC, success=False)
        self._assert_network(ON_DHCP)

    def test_static_to_dhcp_both(self):
        self._boot(STATIC_BOTH)
        self._boot(DHCP_BOTH)
        self._assert_network(ON_DHCP)

    def test_missing_ip_version_is_kept(self):
        self._boot(STATIC_BOTH)
        self._boot(DHCP4)
        self._assert_network(
            ON_DHCP, (False, ["2001:db8::10/64"], ["2001:db8::1"], []))

    def test_new_instance_id(self):
        # Proxmox VE gives a new id for every change
        self._boot(STATIC, instance_id="id1")
        self._boot(DHCP4, instance_id="id2")
        self._assert_network(ON_DHCP)
        self._boot(STATIC_2, instance_id="id3", password="b")
        self.assertEqual(["192.0.2.11/24"], self._windows.show(4)[1])
        self._boot(DHCP4, instance_id="id4", password="c")
        self._assert_network(ON_DHCP)

    def test_new_instance_keeps_address_added_by_hand(self):
        self._boot(DHCP4)
        self._set_image()
        self.assertEqual(
            [], self._boot_changes(DHCP4, instance_id="id2", password="b"))
        self.assertEqual(IMAGE, self._windows.show(4))

    def test_dns(self):
        self._boot(NOCLOUD_DHCP4)
        self._assert_network(ON_DHCP[:3] + (["192.0.2.54"],))
        self._boot(NOCLOUD_DHCP4.replace("192.0.2.54", "192.0.2.55"))
        self._assert_network(ON_DHCP[:3] + (["192.0.2.55"],))
        self._boot(NOCLOUD_DHCP4[:NOCLOUD_DHCP4.index("    - type: names")])
        self._assert_network(ON_DHCP)

    def test_dns_of_one_ip_version_removed_before(self):
        # The server stays on the adapter, and must not be forgotten
        self._boot(STATIC.replace("192.0.2.53", "192.0.2.53 2001:db8::53"))
        self._boot(STATIC.replace("192.0.2.53", "2001:db8::53"))
        self.assertEqual(["192.0.2.53"], self._windows.show(4)[3])
        self._boot(DHCP4)
        self.assertEqual(ON_DHCP, self._windows.show(4))

    def test_dns_set_by_hand_is_kept(self):
        def get_network(nameservers):
            return STATIC_BOTH.replace("192.0.2.53", nameservers)

        self._boot(get_network("192.0.2.53 2001:db8::53"))
        self._windows.dns[2] = ["192.0.2.99"]
        # Not in the metadata any more, then only the other IP version changes
        for nameserver in ("2001:db8::53", "2001:db8::54"):
            self._boot(get_network(nameserver))
            self.assertEqual(["192.0.2.99"], self._windows.show(4)[3])
            self.assertEqual([nameserver], self._windows.show(6)[3])
        self._boot(get_network("192.0.2.54 2001:db8::54"))
        self.assertEqual(["192.0.2.54"], self._windows.show(4)[3])

    def test_dns_added_by_hand_is_kept(self):
        self._boot(STATIC)
        self._windows.dns[2] = ["192.0.2.53", "192.0.2.99"]
        output = self._boot(DHCP4)
        self._assert_network(
            ON_DHCP[:3] + (["192.0.2.53", "192.0.2.99"],))
        self.assertTrue(any("Keeping the DNS servers" in line
                            for line in output))

    def test_no_dhcp_server(self):
        self._boot(STATIC)
        self._windows.dhcp_server = False
        self._boot(DHCP4)
        self.assertEqual((True, ["192.0.2.10/24"], [], []),
                         self._windows.show(4))
        self.assertEqual([], self._boot_changes(DHCP4))
        self.assertEqual((True, [], [], []), self._windows.show(4))
        # The way back
        self._boot(STATIC)
        self._assert_network(ON_STATIC)

    def _get_solicitations(self, network=AUTO6):
        return self._boot_changes(network).count(("solicit",))

    def test_gateway_of_the_router(self):
        # Windows removes the route of the router with the static gateway
        self._boot(ROUTER_STATIC6)
        self.assertEqual(1, self._get_solicitations())
        self._assert_network(ON_DHCP)
        self._socket.assert_called_once_with(
            socket.AF_INET6, socket.SOCK_RAW, 58)
        self._socket.return_value.__exit__.assert_called_once()
        sock = self._socket.return_value.__enter__.return_value
        self.assertEqual([
            mock.call.setsockopt(41, socket.IPV6_MULTICAST_HOPS, 255),
            mock.call.setsockopt(41, socket.IPV6_MULTICAST_IF, 5),
            mock.call.sendto(b"\x85" + bytes(7), ("ff02::2", 0, 0, 5))],
            sock.mock_calls)

    def test_gateway_of_the_router_with_disabled_router_discovery(self):
        self._boot(ROUTER_STATIC6)
        self._windows.router_discovery = 0
        self._boot(AUTO6)
        self._assert_network(ON_DHCP)

    def test_no_solicitation(self):
        for gateway in ("2001:db8::1", "fe80::1"):
            self._boot(ROUTER_STATIC6.replace(LEASE6[1], gateway))
            self.assertEqual(0, self._get_solicitations())
            self._assert_network(ON_DHCP)

    def test_router_answers_late(self):
        solicit = self._windows.solicit
        for count in (2, 3):
            self._boot(ROUTER_STATIC6)
            self._windows.solicit = mock.Mock(
                side_effect=[None] * (count - 1) + [mock.DEFAULT],
                wraps=solicit)
            self._sleep.reset_mock()
            self._boot(AUTO6)
            self.assertEqual(count, self._windows.solicit.call_count)
            self.assertEqual([mock.call(1)] * count, self._sleep.mock_calls)
            self._assert_network(ON_DHCP)

    def test_router_does_not_answer(self):
        self._boot(ROUTER_STATIC6)
        self._windows.solicit = mock.Mock()
        self._boot(AUTO6)
        self.assertEqual(3, self._windows.solicit.call_count)
        self._assert_network(ON_DHCP, (True, [LEASE6[0]], [], []))
        # Windows asks at its start
        self.assertEqual([], self._boot_changes(AUTO6))
        self._assert_network(ON_DHCP)

    def test_solicitation_is_refused(self):
        self._boot(ROUTER_STATIC6)
        self._socket.side_effect = PermissionError("fake error")
        output = self._boot(AUTO6)
        self.assertTrue(any("fake error" in line for line in output))
        self._socket.assert_called_once()
        self.assertTrue(self._windows.show(6)[0])

    def test_power_cut_with_the_gateway_of_the_router(self):
        self._test_power_cut(
            ROUTER_STATIC6, AUTO6, [ON_DHCP, ON_DHCP6])

    def test_address_added_by_hand(self):
        self._boot(STATIC)
        self._windows._add_address(2, "192.0.2.99/24", MANUAL)
        for _ in range(2):
            self._windows.changes.clear()
            output = self._boot(DHCP4)
            self.assertTrue(any("added by hand" in line for line in output))
            self.assertEqual([], self._windows.changes)
        self.assertEqual(["192.0.2.10/24", "192.0.2.99/24"],
                         self._windows.show(4)[1])

        self._windows.addresses.pop()
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_address_added_by_hand_other_ip_version(self):
        self._boot(STATIC_BOTH)
        self._windows._add_address(2, "192.0.2.99/24", MANUAL)
        self._boot(DHCP_BOTH)
        self._assert_network(
            (False, ["192.0.2.10/24", "192.0.2.99/24"], ["192.0.2.1"],
             ["192.0.2.53"]))

    def test_address_added_by_hand_after_power_cut(self):
        self._set_state(dict(STATE_120_STATIC_CUT, dhcp_applied=True))
        self._set_image()
        for network in (DHCP4, DHCP_BOTH):
            self._boot(network)
            self.assertEqual([], self._get_network_changes())
        self.assertEqual(IMAGE, self._windows.show(4))

    def test_address_added_by_hand_next_to_dhcp(self):
        # Windows can have both for IPv6
        self._boot(STATIC)
        self._windows._add_address(23, "2001:db8::99/64", MANUAL)
        output = self._boot(STATIC_AUTO6)
        self.assertFalse(any("added by hand" in line for line in output))
        self.assertTrue(self._get_state()[MAC]["ipv6"]["dhcp"])
        self.assertIn("2001:db8::99/64", self._windows.show(6)[1])

    def test_static_address_by_hand_on_dhcp(self):
        self._boot(DHCP4)
        self._set_image()
        self.assertEqual([], self._boot_changes(DHCP4))
        self._boot(NOCLOUD_DHCP4)
        self.assertEqual(IMAGE[:3], self._windows.show(4)[:3])

    def test_enable_fails(self):
        self._boot(STATIC)
        self._windows.failures = [("dhcp", 2, 1)]
        self._boot(DHCP4, success=False)
        self._assert_network(ON_STATIC)
        self._windows.failures = []
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_remove_fails(self):
        for change in (("delete", "0.0.0.0/0"), ("dhcp", 2, 1)):
            self._boot(STATIC)
            self._windows.failures = [change]
            self._boot(DHCP4, success=False)
            self._assert_network(ON_STATIC)
            self._windows.failures = []
            self._boot(DHCP4)
            self._assert_network(ON_DHCP)

    def test_other_ip_version_fails(self):
        self._boot(STATIC_BOTH)
        self._windows.failures = [("dhcp", 23, 1)]
        for _ in range(2):
            self._boot(DHCP_BOTH, success=False)
            self._assert_network(
                ON_DHCP, (False, ["2001:db8::10/64"], ["2001:db8::1"], []))
        self._windows.failures = []
        self._boot(DHCP_BOTH)
        self._assert_network(ON_DHCP)

    def test_ip_version_is_disabled(self):
        self._boot(STATIC)
        self._windows.disabled = {23}
        network = NOCLOUD_DHCP_BOTH.replace("192.0.2.54", "192.0.2.53")
        for _ in range(2):
            self._sleep.reset_mock()
            output = self._boot(network)
            self.assertEqual(ON_DHCP[:3] + (["192.0.2.53"],),
                             self._windows.show(4))
            self.assertTrue(any("is disabled" in line for line in output))
            self.assertEqual([mock.call(1)] * 5, self._sleep.mock_calls)
        self.assertEqual([], self._boot_changes(network))

        self._windows.disabled = set()
        self._boot(network)
        self._assert_network(ON_DHCP[:3] + (["192.0.2.53"],),
                             ON_DHCP6[:3] + (["2001:db8::54"],))
        self.assertEqual([], self._boot_changes(network))

    def test_disabled_ip_version_keeps_its_old_config(self):
        self._boot(ONLY_STATIC6)
        self._windows.disabled = {23}
        self._boot(DHCP_BOTH)
        self._windows.disabled = set()
        self._boot(DHCP_BOTH)
        self._assert_network(ON_DHCP)

    def _test_power_cut(self, first, second, expected):
        self._boot(first)
        self._windows.changes.clear()
        self._boot(second)
        expected_network = [self._windows.show(4), self._windows.show(6)]
        self.assertEqual(expected, expected_network)
        steps = len(self._windows.changes)
        self.assertGreater(steps, 4)
        for step in range(steps):
            with self.subTest(step=step):
                self._boot(first)
                self._windows.changes.clear()
                self._windows.power_cut = step
                self.assertRaises(PowerCut, self._boot, second)
                self._windows.power_cut = None
                self._boot(second)
                self.assertEqual(expected_network, [
                    self._windows.show(4), self._windows.show(6)])
                self.assertNotIn("pending", self._get_state()[MAC])

    def test_power_cut_static_to_dhcp(self):
        self._test_power_cut(STATIC_BOTH, DHCP_BOTH, [ON_DHCP, ON_DHCP6])

    def test_power_cut_static_to_dhcp_with_dns(self):
        self._test_power_cut(STATIC, NOCLOUD_DHCP4, [
            ON_DHCP[:3] + (["192.0.2.54"],), ON_DHCP6])

    def test_power_cut_dhcp_to_static(self):
        self._test_power_cut(DHCP4, STATIC, [ON_STATIC, ON_DHCP6])

    def test_power_cut_with_disabled_ip_version(self):
        self._windows.disabled = {23}
        self._test_power_cut(STATIC, DHCP_BOTH, [ON_DHCP, ON_DHCP6])

    def _cut(self, network, change):
        """Cut the power right after a change"""
        self._windows.changes.clear()
        self._windows.power_cut = None
        original = self._windows.change

        def cut(*args):
            if change in self._windows.changes:
                raise PowerCut()
            original(*args)

        with mock.patch.object(self._windows, "change", cut):
            self.assertRaises(PowerCut, self._boot, network)

    def test_new_static_address_after_power_cut(self):
        self._boot(STATIC)
        self._cut(DHCP4, ("dhcp", 2, 1))
        self._boot(STATIC_2)
        self.assertEqual(
            (False, ["192.0.2.11/24"], ["192.0.2.1"], ["192.0.2.53"]),
            self._windows.show(4))

    def test_static_address_in_use_after_power_cut(self):
        # The old address is gone, so DHCP is the way to get one
        self._boot(STATIC)
        self._cut(DHCP4, ("dhcp", 2, 1))
        self._windows.duplicates = ["192.0.2.11"]
        self._boot(STATIC_2, success=False)
        self.assertEqual(ON_DHCP[:3], self._windows.show(4)[:3])

    def test_static_entry_removed_after_power_cut_without_ipv6(self):
        # DHCP of the system is enabled again
        network = "auto eth0\niface eth0 inet6 static\n" \
            " address 2001:db8::10\n netmask 64\n"
        self._boot(network)
        self._cut(STATIC + network.split("\n", 1)[1],
                  ("create", "192.0.2.10"))
        self._windows.disabled = {23}
        self._boot(network)
        self.assertEqual(ON_DHCP, self._windows.show(4))

    def test_reverted_after_power_cut(self):
        self._boot(STATIC)
        self._cut(DHCP4, ("delete", "0.0.0.0/0"))
        self._boot(STATIC)
        self._assert_network(ON_STATIC)

    def test_dhcp_entry_removed_after_power_cut(self):
        self._boot(ONLY_STATIC6)
        self._windows.set_static(4, [])
        self._cut(ONLY_STATIC6 + "iface eth0 inet dhcp\n", ("dhcp", 2, 1))
        self._boot(ONLY_STATIC6)
        self.assertEqual(ON_DHCP, self._windows.show(4))
        self.assertNotIn("pending", self._get_state()[MAC])

    def test_120_static(self):
        self._boot(STATIC)
        self._set_state(STATE_120_STATIC)
        self.assertEqual([], self._boot_changes(STATIC))
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_120_static_power_cut(self):
        self._boot(STATIC_2)
        self._set_state(STATE_120_STATIC_CUT)
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_120_dhcp_power_cut(self):
        self._boot(STATIC)
        self._set_state(STATE_120_DHCP_CUT)
        self._boot(DHCP4)
        self._assert_network(ON_DHCP)

    def test_120_dhcp(self):
        # What the user did next to the ignored DHCP entry stays
        self._set_state(STATE_120_DHCP)
        self._set_image()
        for network in (NOCLOUD_DHCP4, NOCLOUD_DHCP4, NOCLOUD_DHCP_BOTH):
            self._boot(network)
            self.assertEqual(IMAGE[:3], self._windows.show(4)[:3])
        self._set_state(STATE_120_DHCP)
        self.assertEqual([], self._boot_changes(NOCLOUD_DHCP4))

        self._boot(STATIC)
        self.assertEqual(["192.0.2.10/24", "198.51.100.9/24"],
                         self._windows.show(4)[1])

    def test_120_dhcp_with_dns_by_hand(self):
        self._set_state(STATE_120_DHCP)
        self._windows.dns[2] = ["192.0.2.99"]
        self.assertEqual([], self._boot_changes(NOCLOUD_DHCP4))
        self.assertEqual(["192.0.2.99"], self._windows.show(4)[3])

    def test_120_reads_the_new_state(self):
        # A downgrade only needs these keys
        self._boot(DHCP4)
        self.assertEqual(
            {"addresses": [], "gateway": None, "dhcp": True},
            self._get_state()[MAC]["ipv4"])


class TestUpgrade(DHCPTestCase):

    OPTIONS = {"network_config_update": "on_change"}

    def test_no_change(self):
        for state, network in (
                (STATE_120_STATIC, STATIC), (STATE_120_STATIC, DHCP4),
                (STATE_120_STATIC, NOCLOUD_DHCP4),
                (STATE_120_DHCP, DHCP4), (STATE_120_DHCP, NOCLOUD_DHCP4)):
            self._set_state(state)
            self._windows.changes.clear()
            self._boot(network)
            self.assertEqual([], [
                change for change in self._windows.changes
                if change != ("registry", "Instance")])
            self.assertEqual(state, self._get_state())
