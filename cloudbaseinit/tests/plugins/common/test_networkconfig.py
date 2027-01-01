# Copyright 2013 Cloudbase Solutions Srl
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
#
#    Modified by the windows-cloud-init contributors.


import functools
import textwrap
import unittest
import unittest.mock as mock

from cloudbaseinit import exception
from cloudbaseinit.metadata.services import nocloudservice
from cloudbaseinit.models import network as network_model
from cloudbaseinit.plugins.common import base as plugin_base
from cloudbaseinit.plugins.common import constants
from cloudbaseinit.plugins.common import networkconfig
from cloudbaseinit.tests import testutils
from cloudbaseinit.utils import debiface
from cloudbaseinit.utils import serialization


class TestNetworkConfigPlugin(unittest.TestCase):

    def setUp(self):
        self._setup_network_details_v1()

    @mock.patch("cloudbaseinit.osutils.factory.get_os_utils")
    def _test_execute_network_details_v1(self, mock_get_os_utils,
                                         network_adapters=None,
                                         network_details=None,
                                         invalid_details=False,
                                         missed_adapters=[],
                                         extra_network_details=[]):
        # Prepare mock environment.
        mock_service = mock.MagicMock()
        mock_shared_data = mock.Mock()
        mock_osutils = mock.MagicMock()
        mock_service.get_network_details.return_value = network_details
        mock_service.get_network_details_v2.return_value = None
        mock_get_os_utils.return_value = mock_osutils
        mock_osutils.get_network_adapters.return_value = network_adapters
        mock_osutils.set_static_network_config.return_value = True

        mock_osutils.get_network_adapter_name_by_mac_address = (
            lambda mac: [n[0] for n in network_adapters if n[1] == mac][0])

        network_execute = functools.partial(
            self._network_plugin.execute,
            mock_service, mock_shared_data
        )
        # Actual tests.
        if not network_details:
            ret = network_execute()
            self.assertEqual((plugin_base.PLUGIN_EXECUTION_DONE, False), ret)
            return
        if invalid_details or not network_adapters:
            with self.assertRaises(exception.CloudbaseInitException):
                network_execute()
            return
        # Good to go for the configuration process.
        with testutils.LogSnatcher('cloudbaseinit.plugins.'
                                   'common.networkconfig'):
            ret = network_execute()

        calls = []
        for adapter in set(network_adapters) - set(missed_adapters):
            nics = [nic for nic in (network_details +
                                    extra_network_details)
                    if nic.mac == adapter[1]]
            self.assertTrue(nics)    # missed_adapters should do the job
            nic = nics[0]
            call = mock.call(
                adapter[0],
                nic.address,
                nic.netmask,
                nic.gateway,
                nic.dnsnameservers
            )
            call6 = mock.call(
                adapter[0],
                nic.address6,
                nic.netmask6,
                nic.gateway6,
                []
            )
            if nic.address and nic.netmask:
                calls.append(call)
            if nic.address6 and nic.netmask6:
                calls.append(call6)
        self.assertEqual(
            len(calls),
            mock_osutils.set_static_network_config.call_count)
        mock_osutils.set_static_network_config.assert_has_calls(
            calls, any_order=True)
        reboot = len(missed_adapters) != self._count
        self.assertEqual((plugin_base.PLUGIN_EXECUTION_DONE, reboot), ret)

    def _setup_network_details_v1(self, same_names=True, wrong_names=False,
                                  no_macs=False):
        # Generate fake pairs of NetworkDetails objects and
        # local ethernet network adapters.
        iface_name = "Ethernet" if wrong_names else "eth"
        self._count = 3
        details_names = ["{}{}".format(iface_name, idx)
                         for idx in range(self._count)]
        if same_names:
            adapters_names = details_names[:]
        else:
            adapters_names = ["vm " + name for name in details_names]
        macs = [
            "54:EE:75:19:F4:61",
            "54:EE:75:19:F4:62",
            "54:EE:75:19:F4:63"
        ]
        addresses = [
            "192.168.122.101",
            "192.168.103.104",
            "192.168.122.105",
        ]
        addresses6 = [
            "::ffff:c0a8:7a65",
            "::ffff:c0a8:6768",
            "::ffff:c0a8:7a69"
        ]
        netmasks = [
            "255.255.255.0",
            "255.255.0.0",
            "255.255.255.128",
        ]
        netmasks6 = [
            "96",
            "64",
            "100"
        ]
        broadcasts = [
            "192.168.122.255",
            "192.168.255.255",
            "192.168.122.127",
        ]
        gateways = [
            "192.168.122.1",
            "192.168.122.16",
            "192.168.122.32",
        ]
        gateways6 = [
            "::ffff:c0a8:7a01",
            "::ffff:c0a8:7a10",
            "::ffff:c0a8:7a20"
        ]
        dnsnses = [
            "8.8.8.8",
            "8.8.8.8 8.8.4.4",
            "8.8.8.8 0.0.0.0",
        ]
        self._network_adapters = []
        self._network_details = []
        for ind in range(self._count):
            adapter = (adapters_names[ind], macs[ind])
            nic = network_model.NetworkDetails(
                details_names[ind],
                None if no_macs else macs[ind],
                addresses[ind],
                addresses6[ind],
                netmasks[ind],
                netmasks6[ind],
                broadcasts[ind],
                gateways[ind],
                gateways6[ind],
                dnsnses[ind].split()
            )
            self._network_adapters.append(adapter)
            self._network_details.append(nic)
        # Get the network config plugin.
        self._network_plugin = networkconfig.NetworkConfigPlugin()
        # Execution wrapper.
        self._partial_test_execute_network_details_v1 = functools.partial(
            self._test_execute_network_details_v1,
            network_adapters=self._network_adapters,
            network_details=self._network_details
        )

    def test_execute_no_network_details(self):
        self._network_details[:] = []
        self._partial_test_execute_network_details_v1()

    def test_execute_no_network_adapters(self):
        self._network_adapters[:] = []
        self._partial_test_execute_network_details_v1()

    def test_execute_invalid_network_details(self):
        self._network_details.append([None] * 6)
        self._partial_test_execute_network_details_v1(invalid_details=True)

    def test_execute_invalid_network_details_name(self):
        self._setup_network_details_v1(wrong_names=True, no_macs=True)
        self._partial_test_execute_network_details_v1(invalid_details=True)

    def test_execute_single(self):
        for _ in range(self._count - 1):
            self._network_adapters.pop()
            self._network_details.pop()
        self._partial_test_execute_network_details_v1()

    def test_execute_multiple(self):
        self._partial_test_execute_network_details_v1()

    def test_execute_missing_one(self):
        self.assertGreater(self._count, 1)
        self._network_details.pop(0)
        adapter = self._network_adapters[0]
        self._partial_test_execute_network_details_v1(
            missed_adapters=[adapter])

    def test_execute_missing_all(self):
        nic = self._network_details[0]
        nic = network_model.NetworkDetails(
            nic.name,
            "00" + nic.mac[2:],
            nic.address,
            nic.address6,
            nic.netmask,
            nic.netmask6,
            nic.broadcast,
            nic.gateway,
            nic.gateway6,
            nic.dnsnameservers
        )
        self._network_details[:] = [nic]
        self._partial_test_execute_network_details_v1(
            missed_adapters=self._network_adapters)

    def _test_execute_missing_smth(self, name=False, mac=False,
                                   address=False, address6=False,
                                   netmask=False, netmask6=False,
                                   gateway=False, fail=False):
        ind = self._count - 1
        nic = self._network_details[ind]
        nic2 = network_model.NetworkDetails(
            None if name else nic.name,
            None if mac else nic.mac,
            None if address else nic.address,
            None if address6 else nic.address6,
            None if netmask else nic.netmask,
            None if netmask6 else nic.netmask6,
            nic.broadcast,
            None if gateway else nic.gateway,
            None if gateway else nic.gateway6,
            nic.dnsnameservers
        )
        self._network_details[ind] = nic2
        # Excluding address and gateway switches...
        if not fail:
            # Even this way, all adapters should be configured.
            missed_adapters = []
            extra_network_details = [nic]
        else:
            # Both name and MAC are missing, so we can't make the match.
            # Or other vital details.
            missed_adapters = [self._network_adapters[ind]]
            extra_network_details = []
        self._partial_test_execute_network_details_v1(
            missed_adapters=missed_adapters,
            extra_network_details=extra_network_details
        )

    def test_execute_missing_mac(self):
        self._test_execute_missing_smth(mac=True)

    def test_execute_missing_mac2(self):
        self._setup_network_details_v1(same_names=False)
        self._test_execute_missing_smth(mac=True)

    def test_execute_missing_name_mac(self):
        self._test_execute_missing_smth(name=True, mac=True, fail=True)

    def test_execute_missing_address(self):
        self._test_execute_missing_smth(address=True)

    def test_execute_missing_netmask(self):
        self._test_execute_missing_smth(netmask=True)

    def test_execute_missing_address6(self):
        self._test_execute_missing_smth(address6=True)

    def test_execute_only_address6(self):
        nic = self._network_details[0]._replace(address=None, netmask=None)
        self._network_details[:] = [nic]
        self._partial_test_execute_network_details_v1(
            missed_adapters=self._network_adapters[1:])

    def test_execute_missing_netmask6(self):
        self._test_execute_missing_smth(netmask6=True)

    def test_execute_missing_address_netmask6(self):
        self._test_execute_missing_smth(address=True, netmask6=True,
                                        fail=True)

    def test_execute_missing_gateway(self):
        self._test_execute_missing_smth(gateway=True)

    def _get_network_details_v2(self, dns1, dns3):
        links = []
        link1 = network_model.Link(
            id=mock.sentinel.link_id1,
            name=mock.sentinel.link_name1,
            type=network_model.LINK_TYPE_PHYSICAL,
            enabled=mock.sentinel.link_enabled1,
            mac_address=mock.sentinel.link_mac1,
            mtu=mock.sentinel.link_mtu1,
            bond=None,
            vlan_link=None,
            vlan_id=None)
        links.append(link1)

        bond1 = network_model.Bond(
            members=[mock.sentinel.link_id1],
            type=mock.sentinel.bond_type1,
            lb_algorithm=mock.sentinel.bond_lb_algo1,
            lacp_rate=mock.sentinel.lacp_rate1)

        bond_link1 = network_model.Link(
            id=mock.sentinel.bond_link_id1,
            name=mock.sentinel.bond_link_name1,
            type=network_model.LINK_TYPE_BOND,
            enabled=mock.sentinel.bond_link_enabled1,
            mac_address=mock.sentinel.bond_link_mac1,
            mtu=mock.sentinel.bond_link_mtu1,
            bond=bond1,
            vlan_link=None,
            vlan_id=None)
        links.append(bond_link1)

        vlan_link1 = network_model.Link(
            id=mock.sentinel.vlan_link_id1,
            name=mock.sentinel.vlan_link_name1,
            type=network_model.LINK_TYPE_VLAN,
            enabled=mock.sentinel.vlan_link_enabled1,
            mac_address=mock.sentinel.vlan_link_mac1,
            mtu=mock.sentinel.vlan_link_mtu1,
            bond=None,
            vlan_link=mock.sentinel.bond_link_id1,
            vlan_id=mock.sentinel.vlan_id1)
        links.append(vlan_link1)

        networks = []
        route1 = network_model.Route(
            network_cidr=mock.sentinel.network_cidr1,
            gateway=mock.sentinel.gateway1)

        route2 = network_model.Route(
            network_cidr=mock.sentinel.network_cidr2,
            gateway=mock.sentinel.gateway2)

        network1 = network_model.Network(
            link=mock.sentinel.link_id1,
            address_cidr=mock.sentinel.address_cidr1,
            dns_nameservers=mock.sentinel.network_dns_list1,
            routes=[route1, route2])
        networks.append(network1)

        services = []
        service1 = network_model.NameServerService(
            addresses=[dns1, dns3],
            search=mock.sentinel.dns_search1)
        services.append(service1)

        return network_model.NetworkDetailsV2(
            links=links, networks=networks, services=services)

    @mock.patch("cloudbaseinit.osutils.factory.get_os_utils")
    def _test_execute_network_details_v2(self, mock_get_os_utils,
                                         empty_network_dns_list=False,
                                         both_ipv4_dns_list=False,
                                         both_ipv6_dns_list=False):
        mock.sentinel.link_mac1 = u"00:00:00:00:00:01"
        mock.sentinel.network_cidr1 = u"0.0.0.0/0"
        mock.sentinel.gateway1 = u"10.0.0.254"
        mock.sentinel.network_cidr2 = u"172.16.0.0/16"
        mock.sentinel.gateway2 = u"172.16.1.1"
        mock.sentinel.address_cidr1 = u"10.0.0.1/24"
        dns1 = "10.0.0.1"
        dns3 = "10.0.0.3"
        dns3_ipv6 = "2001:db8::3"
        dns3_ipv6_v2 = "2001:db8::4"
        mock.sentinel.dns1 = dns1
        mock.sentinel.dns2 = "10.0.0.2"
        mock.sentinel.network_dns_list1 = []

        if empty_network_dns_list:
            mock.sentinel.dns3 = dns3
            expected_dns_list = [mock.sentinel.dns1, mock.sentinel.dns3]
        elif both_ipv4_dns_list:
            mock.sentinel.dns3 = dns3_ipv6
            expected_dns_list = [mock.sentinel.dns1]
            dns3 = dns3_ipv6
        elif both_ipv6_dns_list:
            mock.sentinel.address_cidr1 = u"2001:db8::3/24"
            mock.sentinel.dns3 = dns3_ipv6_v2
            dns3 = dns3_ipv6_v2
            expected_dns_list = [mock.sentinel.dns3]
        else:
            mock.sentinel.network_dns_list1 = [
                mock.sentinel.dns1, mock.sentinel.dns2]
            expected_dns_list = mock.sentinel.network_dns_list1

        service = mock.Mock()
        network_details = self._get_network_details_v2(dns1, dns3)
        service.get_network_details_v2.return_value = network_details

        mock_os_utils = mock.Mock()
        mock_get_os_utils.return_value = mock_os_utils

        m = mock_os_utils.get_network_adapter_name_by_mac_address
        m.return_value = mock.sentinel.adapter_old_name1

        plugin = networkconfig.NetworkConfigPlugin()
        plugin.execute(service, {})

        service.get_network_details_v2.assert_called_once_with()
        service.get_network_details.assert_not_called()

        m.assert_called_once_with(mock.sentinel.link_mac1)

        mock_os_utils.rename_network_adapter.assert_called_once_with(
            mock.sentinel.adapter_old_name1, mock.sentinel.link_name1)

        bond_name = (networkconfig.BOND_FORMAT_STR %
                     mock.sentinel.bond_link_id1)
        mock_os_utils.create_network_team.assert_called_once_with(
            bond_name, mock.sentinel.bond_type1,
            mock.sentinel.bond_lb_algo1,
            [mock.sentinel.link_id1],
            mock.sentinel.bond_link_mac1,
            mock.sentinel.bond_link_name1,
            None,
            mock.sentinel.lacp_rate1)

        mock_os_utils.add_network_team_nic.assert_called_once_with(
            bond_name,
            mock.sentinel.vlan_link_name1,
            mock.sentinel.vlan_id1)

        mock_os_utils.set_network_adapter_mtu.assert_has_calls(
            [mock.call(mock.sentinel.link_name1, mock.sentinel.link_mtu1),
             mock.call(
                mock.sentinel.bond_link_name1, mock.sentinel.bond_link_mtu1),
             mock.call(
                mock.sentinel.vlan_link_name1, mock.sentinel.vlan_link_mtu1)],
            any_order=False)

        mock_os_utils.enable_network_adapter.assert_has_calls(
            [mock.call(mock.sentinel.link_name1, mock.sentinel.link_enabled1),
             mock.call(
                mock.sentinel.bond_link_name1,
                mock.sentinel.bond_link_enabled1),
             mock.call(
                mock.sentinel.vlan_link_name1,
                mock.sentinel.vlan_link_enabled1)],
            any_order=False)

        ip_address, prefix_len = mock.sentinel.address_cidr1.split("/")
        # When address is IPv6 but gateway is IPv4-only, gateway should
        # be None because the address family filter excludes it.
        expected_gateway = mock.sentinel.gateway1
        if ":" in ip_address:
            expected_gateway = None
        mock_os_utils.set_static_network_config.assert_called_once_with(
            mock.sentinel.link_id1, ip_address, prefix_len,
            expected_gateway, expected_dns_list, replace_existing=True)

    def test_execute_network_details_v2(self):
        self._test_execute_network_details_v2()

    def test_execute_network_details_v2_empty_network_dns_list(self):
        self._test_execute_network_details_v2(empty_network_dns_list=True)

    def test_execute_network_details_v2_ipv4_dns_list(self):
        self._test_execute_network_details_v2(both_ipv4_dns_list=True)

    def test_execute_network_details_v2_ipv6_dns_list(self):
        self._test_execute_network_details_v2(both_ipv6_dns_list=True)

    @mock.patch("cloudbaseinit.osutils.factory.get_os_utils")
    def test_execute_network_details_v2_dual_stack_gateways(
            self, mock_get_os_utils):
        """IPv4 address gets IPv4 gateway, IPv6 address gets IPv6 gateway."""
        link1 = network_model.Link(
            id="eth0",
            name="eth0",
            type=network_model.LINK_TYPE_PHYSICAL,
            enabled=True,
            mac_address=u"00:00:00:00:00:01",
            mtu=None,
            bond=None,
            vlan_link=None,
            vlan_id=None)

        route_v4 = network_model.Route(
            network_cidr=u"0.0.0.0/0",
            gateway=u"169.254.0.1")
        route_v6 = network_model.Route(
            network_cidr=u"::/0",
            gateway=u"fe80::1")

        network_v4 = network_model.Network(
            link="eth0",
            address_cidr=u"10.0.0.1/32",
            dns_nameservers=["1.1.1.1"],
            routes=[route_v4, route_v6])
        network_v6 = network_model.Network(
            link="eth0",
            address_cidr=u"2001:db8::1/96",
            dns_nameservers=["1.1.1.1"],
            routes=[route_v4, route_v6])

        network_details = network_model.NetworkDetailsV2(
            links=[link1],
            networks=[network_v4, network_v6],
            services=[])

        service = mock.Mock()
        service.get_network_details_v2.return_value = network_details

        mock_os_utils = mock.Mock()
        mock_get_os_utils.return_value = mock_os_utils
        mock_os_utils.get_network_adapter_name_by_mac_address.return_value = \
            "eth0"

        plugin = networkconfig.NetworkConfigPlugin()
        plugin.execute(service, {})

        calls = mock_os_utils.set_static_network_config.call_args_list
        self.assertEqual(len(calls), 2)
        # IPv4 address should get IPv4 gateway
        self.assertEqual(calls[0], mock.call(
            "eth0", "10.0.0.1", "32", "169.254.0.1", ["1.1.1.1"],
            replace_existing=True))
        # IPv6 address should get IPv6 gateway
        self.assertEqual(calls[1], mock.call(
            "eth0", "2001:db8::1", "96", "fe80::1", ["1.1.1.1"],
            replace_existing=True))

    @mock.patch("cloudbaseinit.osutils.factory.get_os_utils")
    def _execute_nocloud(self, network_config, mock_get_os_utils,
                         network_adapters=()):
        network_data = serialization.parse_network_config(
            textwrap.dedent(network_config))
        service = mock.Mock()
        service.get_network_details_v2.return_value = (
            nocloudservice.NoCloudNetworkConfigParser.parse(network_data))
        mock_os_utils = mock_get_os_utils.return_value
        mock_os_utils.get_network_adapter_name_by_mac_address.return_value = \
            "Ethernet"
        mock_os_utils.get_network_adapters.return_value = network_adapters
        mock_os_utils.set_static_network_config.return_value = False

        ret = networkconfig.NetworkConfigPlugin().execute(service, {})

        self.assertEqual((plugin_base.PLUGIN_EXECUTION_DONE, False), ret)
        return mock_os_utils

    def test_execute_nocloud_v1_proxmox_dynamic(self):
        for subnet_types in (["dhcp4"], ["dhcp6"], ["ipv6_slaac"],
                             ["dhcp4", "ipv6_slaac"]):
            mock_os_utils = self._execute_nocloud("""
                version: 1
                config:
                    - type: physical
                      name: eth0
                      mac_address: '52:54:00:00:00:01'
                      subnets: [%s]
                    - type: nameserver
                      address:
                      - '192.0.2.53'
                """ % ", ".join("{type: %s}" % t for t in subnet_types))
            mock_os_utils.rename_network_adapter.assert_called_once_with(
                "Ethernet", "eth0")
            mock_os_utils.set_static_network_config.assert_not_called()

    def test_execute_nocloud_v1_proxmox_static_and_slaac(self):
        mock_os_utils = self._execute_nocloud("""
            version: 1
            config:
                - type: physical
                  name: eth0
                  mac_address: '52:54:00:00:00:01'
                  subnets:
                  - type: static
                    address: '192.0.2.10'
                    netmask: '255.255.255.0'
                    gateway: '192.0.2.1'
                  - type: ipv6_slaac
                - type: nameserver
                  address:
                  - '192.0.2.53'
            """)
        mock_os_utils.set_static_network_config.assert_called_once_with(
            "eth0", "192.0.2.10", "24", "192.0.2.1", ["192.0.2.53"],
            replace_existing=True)

    def _test_execute_nocloud_v2_dual_stack(self, gateways):
        mock_os_utils = self._execute_nocloud("""
            version: 2
            ethernets:
              eth0:
                match:
                  macaddress: "52:54:00:00:00:01"
                addresses:
                  - "192.0.2.10/24"
                  - "2001:db8::10/64"
                %s
            """ % gateways)
        self.assertEqual(
            [mock.call("eth0", "192.0.2.10", "24", "192.0.2.1", [],
                       replace_existing=True),
             mock.call("eth0", "2001:db8::10", "64", "2001:db8::1", [],
                       replace_existing=True)],
            mock_os_utils.set_static_network_config.call_args_list)

    def test_execute_nocloud_v2_gateway4_gateway6(self):
        self._test_execute_nocloud_v2_dual_stack(
            """gateway4: 192.0.2.1
                gateway6: "2001:db8::1"
            """)

    def test_execute_nocloud_v2_dual_stack_default_routes(self):
        for ipv4, ipv6 in (("default", "default"), ("0.0.0.0/0", "::/0")):
            self._test_execute_nocloud_v2_dual_stack(
                """routes:
                  - to: "%s"
                    via: 192.0.2.1
                  - to: "%s"
                    via: "2001:db8::1"
                """ % (ipv4, ipv6))

    def test_execute_nocloud_v2_multiple_addresses(self):
        mock_os_utils = self._execute_nocloud("""
            version: 2
            ethernets:
              eth0:
                match:
                  macaddress: "52:54:00:00:00:01"
                addresses:
                  - "192.0.2.10/24"
                  - "2001:db8::10/64"
                  - "192.0.2.11/24"
                gateway4: 192.0.2.1
              eth1:
                match:
                  macaddress: "52:54:00:00:00:02"
                addresses:
                  - "198.51.100.10/24"
            """)
        self.assertEqual(
            [mock.call("eth0", "192.0.2.10", "24", "192.0.2.1", [],
                       replace_existing=True),
             mock.call("eth0", "2001:db8::10", "64", None, [],
                       replace_existing=True),
             mock.call("eth0", "192.0.2.11", "24", None, [],
                       replace_existing=False),
             mock.call("eth1", "198.51.100.10", "24", None, [],
                       replace_existing=True)],
            mock_os_utils.set_static_network_config.call_args_list)

    @mock.patch("cloudbaseinit.osutils.factory.get_os_utils")
    def test_process_network_details_v2_twice(self, mock_get_os_utils):
        networks = [
            network_model.Network(
                link="eth0", address_cidr=address, dns_nameservers=[],
                routes=[network_model.Route("0.0.0.0/0", "192.0.2.1")])
            for address in ("192.0.2.10/24", "192.0.2.11/24")]
        details = network_model.NetworkDetailsV2(
            links=[], networks=networks, services=[])
        plugin = networkconfig.NetworkConfigPlugin()

        plugin._process_network_details_v2(details)
        plugin._process_network_details_v2(details)

        self.assertEqual(
            [mock.call("eth0", "192.0.2.10", "24", "192.0.2.1", [],
                       replace_existing=True),
             mock.call("eth0", "192.0.2.11", "24", None, [],
                       replace_existing=False)] * 2,
            mock_get_os_utils.return_value.
            set_static_network_config.call_args_list)

    def test_execute_nocloud_v1_multiple_gateways(self):
        with testutils.LogSnatcher('cloudbaseinit.plugins.'
                                   'common.networkconfig') as snatcher:
            mock_os_utils = self._execute_nocloud("""
                version: 1
                config:
                - type: physical
                  name: eth0
                  mac_address: "52:54:00:00:00:01"
                  subnets:
                  - type: static
                    address: 192.0.2.10/24
                  - type: static
                    address: 198.51.100.10/24
                    gateway: 198.51.100.1
                  - type: static
                    address: 203.0.113.10/24
                    gateway: 203.0.113.1
                """)
        self.assertEqual(
            [mock.call("eth0", "192.0.2.10", "24", None, [],
                       replace_existing=True),
             mock.call("eth0", "198.51.100.10", "24", "198.51.100.1", [],
                       replace_existing=False),
             mock.call("eth0", "203.0.113.10", "24", None, [],
                       replace_existing=False)],
            mock_os_utils.set_static_network_config.call_args_list)
        self.assertTrue(any(
            "Ignoring gateway" in line and "203.0.113.1" in line
            for line in snatcher.output))

    def _test_execute_nocloud_no_mac(self, network_config, adapter_name,
                                     new_name):
        mock_os_utils = self._execute_nocloud(
            network_config,
            network_adapters=[("Ethernet", "52:54:00:00:00:01"),
                              (adapter_name, "52:54:00:00:00:02")])

        (mock_os_utils.get_network_adapter_name_by_mac_address.
            assert_not_called())
        if new_name != adapter_name:
            mock_os_utils.rename_network_adapter.assert_called_once_with(
                adapter_name, new_name)
        else:
            mock_os_utils.rename_network_adapter.assert_not_called()
        mock_os_utils.set_static_network_config.assert_called_once_with(
            new_name, "192.0.2.10", "24", None, [], replace_existing=True)

    def test_execute_nocloud_v1_no_mac(self):
        self._test_execute_nocloud_no_mac("""
            version: 1
            config:
            - type: physical
              name: Ethernet0
              subnets:
              - type: static
                address: 192.0.2.10/24
            """, adapter_name="Ethernet0", new_name="Ethernet0")

    def test_execute_nocloud_v2_no_mac(self):
        self._test_execute_nocloud_no_mac("""
            version: 2
            ethernets:
              Ethernet0:
                addresses: ["192.0.2.10/24"]
            """, adapter_name="Ethernet0", new_name="Ethernet0")

    def test_execute_nocloud_v2_no_mac_set_name(self):
        # The second name is the one after a previous execution
        for adapter_name in ("Ethernet0", "lan"):
            self._test_execute_nocloud_no_mac("""
                version: 2
                ethernets:
                  Ethernet0:
                    set-name: lan
                    addresses: ["192.0.2.10/24"]
                """, adapter_name=adapter_name, new_name="lan")

    def test_execute_nocloud_v2_no_mac_unknown_name(self):
        with self.assertRaisesRegex(
                exception.ItemNotFoundException, "eth0.*MAC address"):
            self._execute_nocloud("""
                version: 2
                ethernets:
                  eth0:
                    addresses: ["192.0.2.10/24"]
                """, network_adapters=[("Ethernet", "52:54:00:00:00:01")])

    def test_execute_nocloud_unquoted_numeric_values(self):
        mock_os_utils = self._execute_nocloud("""
            version: 1
            config:
            - type: physical
              name: eth0
              mac_address: 52:54:00:00:00:01
            - type: vlan
              name: 2920.3900
              vlan_link: 2920
              vlan_id: 3900
            """)
        (mock_os_utils.get_network_adapter_name_by_mac_address.
            assert_called_once_with("52:54:00:00:00:01"))
        mock_os_utils.add_network_team_nic.assert_called_once_with(
            "bond_2920", "2920.3900", 3900)


class TestNetworkAdapterOrder(unittest.TestCase):

    INSTANCE_ID = "fake-instance"
    # Windows gave the name that is sorted first to the second adapter
    NET0 = ("Ethernet 2", "BC:24:11:00:00:00")
    NET1 = ("Ethernet", "BC:24:11:00:00:01")

    def setUp(self):
        self._osutils = mock.MagicMock()
        self._osutils.get_network_adapters.return_value = [
            self.NET1, self.NET0]
        self._osutils.get_manual_addresses.return_value = []
        self._osutils.get_network_adapter_pci_locations.return_value = {
            self.NET0[1]: (0, 18, 0), self.NET1[1]: (0, 19, 0)}
        self._osutils.get_network_adapter_name_by_mac_address = (
            lambda mac: {mac: name for name, mac in
                         (self.NET0, self.NET1)}[mac])
        patcher = mock.patch("cloudbaseinit.osutils.factory.get_os_utils",
                             return_value=self._osutils)
        patcher.start()
        self.addCleanup(patcher.stop)

        self._service = mock.MagicMock()
        self._service.get_network_details_v2.return_value = None
        self._service.get_network_details.return_value = [
            network_model.NetworkDetails(
                "eth%d" % index, None, "10.0.%d.2" % index, None,
                "255.255.255.0", None, None, None, None, None)
            for index in range(2)]
        self._plugin = networkconfig.NetworkConfigPlugin()

    def _get_addresses(self):
        """Execute the plugin, return the address of each adapter name."""
        self._plugin.execute(self._service, {
            constants.SHARED_DATA_INSTANCE_ID: self.INSTANCE_ID})
        return {call[0][0]: call[0][1] for call in
                self._osutils.set_static_network_config.call_args_list}

    def test_default_order(self):
        self.assertEqual({"Ethernet": "10.0.0.2", "Ethernet 2": "10.0.1.2"},
                         self._get_addresses())
        self._osutils.get_network_adapter_pci_locations.assert_not_called()

    @testutils.ConfPatcher("network_adapter_order", "pci_location")
    def test_pci_location(self):
        self.assertEqual({"Ethernet 2": "10.0.0.2", "Ethernet": "10.0.1.2"},
                         self._get_addresses())

    @testutils.ConfPatcher("network_adapter_order", "pci_location")
    def test_pci_location_numbers(self):
        self._osutils.get_network_adapter_pci_locations.return_value = {
            self.NET0[1]: (0, 18, 0), self.NET1[1]: (0, 3, 0)}
        self.assertEqual({"Ethernet": "10.0.0.2", "Ethernet 2": "10.0.1.2"},
                         self._get_addresses())

    @testutils.ConfPatcher("network_adapter_order", "pci_location")
    def test_unknown_pci_location(self):
        self._osutils.get_network_adapter_pci_locations.return_value[
            self.NET1[1]] = None
        with testutils.LogSnatcher("cloudbaseinit.plugins.common."
                                   "networkconfig") as snatcher:
            addresses = self._get_addresses()
        self.assertEqual({"Ethernet": "10.0.0.2", "Ethernet 2": "10.0.1.2"},
                         addresses)
        self.assertIn("The PCI location of these network adapters is unknown, "
                      "the adapters are sorted by name: ['Ethernet']",
                      snatcher.output)

    @testutils.ConfPatcher("network_adapter_order", "pci_location")
    @testutils.ConfPatcher("network_config_update", "on_change")
    def test_update_uses_the_same_order(self):
        self._get_addresses()
        saved_config = self._osutils.set_config_value.call_args[0][1]
        self._osutils.get_config_value.return_value = saved_config
        self._service.get_network_details.return_value[0] = (
            network_model.NetworkDetails(
                "eth0", None, "10.0.0.3", None, "255.255.255.0", None,
                None, None, None, None))
        self._osutils.is_dhcp_enabled.return_value = False

        self._plugin.update(self._service, {
            constants.SHARED_DATA_INSTANCE_ID: self.INSTANCE_ID})
        self._osutils.update_static_network_config.assert_called_once_with(
            "Ethernet 2", ["10.0.0.3/24"], None, ["10.0.0.2/24"], [],
            restore_dhcp=False)

    FIRST_BOOT = {constants.SHARED_DATA_INSTANCE_ID: "id",
                  constants.SHARED_DATA_FIRST_EXECUTION: True}

    @testutils.ConfPatcher("network_adapter_order", "pci_location")
    @testutils.ConfPatcher("network_apply_dhcp", True)
    def test_dhcp_uses_the_same_order(self):
        self._osutils.get_config_value.return_value = None
        self._service.get_network_details.return_value = debiface.parse(
            "iface eth0 inet static\n address 10.0.0.2\n"
            " netmask 255.255.255.0\niface eth1 inet dhcp\n")
        with testutils.LogSnatcher("cloudbaseinit.plugins.common."
                                   "networkconfig"):
            self._plugin.execute(self._service, self.FIRST_BOOT)
        self._osutils.enable_dhcp.assert_called_once_with(
            "Ethernet", 4, old_gateways=None)

    @testutils.ConfPatcher("network_apply_dhcp", True)
    def test_dhcp_with_an_adapter_that_fails(self):
        self._osutils.get_config_value.return_value = None
        self._osutils.enable_dhcp.side_effect = [ValueError, None]
        self._service.get_network_details.return_value = debiface.parse(
            "iface eth0 inet dhcp\niface eth1 inet dhcp\n")
        with testutils.LogSnatcher("cloudbaseinit.plugins.common."
                                   "networkconfig"):
            self.assertRaises(
                exception.CloudbaseInitException, self._plugin.execute,
                self._service, self.FIRST_BOOT)
        self.assertEqual(
            [mock.call("Ethernet", 4, old_gateways=None),
             mock.call("Ethernet 2", 4, old_gateways=None)],
            self._osutils.enable_dhcp.mock_calls)

    def _execute_first_boot(self, network, registry, success=False):
        self._osutils.get_config_value.side_effect = (
            lambda name, section=None: registry.get(name))
        self._osutils.set_config_value.side_effect = (
            lambda name, value, section=None: registry.update({name: value}))
        self._osutils.is_dhcp_enabled.return_value = True
        self._osutils.set_static_network_config.return_value = False
        if isinstance(network, str):
            self._service.get_network_details.return_value = (
                debiface.parse(network))
        else:
            self._service.get_network_details_v2.return_value = (
                nocloudservice.NoCloudNetworkConfigParser.parse(network))
        with testutils.LogSnatcher("cloudbaseinit.plugins.common."
                                   "networkconfig"):
            if success:
                self._plugin.execute(self._service, self.FIRST_BOOT)
            else:
                self.assertRaises(
                    (ValueError, exception.CloudbaseInitException),
                    self._plugin.execute, self._service, self.FIRST_BOOT)

    @testutils.ConfPatcher("network_apply_dhcp", True)
    def test_dhcp_with_a_static_adapter_that_fails(self):
        self._osutils.set_static_network_config.side_effect = ValueError
        self._osutils.update_static_network_config.side_effect = ValueError
        network = ("iface eth0 inet static\n address 10.0.0.2\n"
                   " netmask 255.255.255.0\niface eth1 inet dhcp\n")
        registry = {}
        for _ in range(2):
            self._execute_first_boot(network, registry)
            # Only the adapter that failed is tried again
            self._osutils.enable_dhcp.assert_called_once_with(
                "Ethernet 2", 4, old_gateways=None)
        self._osutils.set_static_network_config.assert_called_once()
        self._osutils.update_static_network_config.side_effect = None
        self._execute_first_boot(network, registry, success=True)
        self.assertEqual(
            [mock.call("Ethernet", ["10.0.0.2/24"], None, [], [])] * 3,
            self._osutils.update_static_network_config.mock_calls)

    @testutils.ConfPatcher("network_apply_dhcp", True)
    def test_static_adapter_appears_before_retry(self):
        self._osutils.get_network_adapters.return_value = [self.NET1]
        self._osutils.enable_dhcp.side_effect = [ValueError, None]
        network = {"version": 2, "ethernets": {
            "eth0": {"match": {"macaddress": self.NET1[1]},
                     "dhcp4": True},
            "eth1": {"match": {"macaddress": self.NET0[1]},
                     "addresses": ["10.0.0.2/24"]}}}
        registry = {}
        self._execute_first_boot(network, registry)
        self._osutils.update_static_network_config.assert_not_called()
        self._osutils.get_network_adapters.return_value = [
            self.NET1, self.NET0]
        self._execute_first_boot(network, registry, success=True)
        self._osutils.update_static_network_config.assert_called_once_with(
            "Ethernet 2", ["10.0.0.2/24"], None, [], [])

    @testutils.ConfPatcher("network_apply_dhcp", True)
    def test_adapter_is_missing_at_retry(self):
        self._osutils.enable_dhcp.side_effect = ValueError
        network = {"version": 2, "ethernets": {"Ethernet": {"dhcp4": True}}}
        registry = {}
        self._execute_first_boot(network, registry)
        self._osutils.get_network_adapters.return_value = [
            ("LAN", "52:54:00:00:00:01")]
        self._execute_first_boot(network, registry)
        self.assertEqual(1, self._osutils.enable_dhcp.call_count)

    @testutils.ConfPatcher("network_apply_dhcp", True)
    def test_dhcp_with_dns_of_another_adapter(self):
        self._service.get_network_details_v2.return_value = (
            nocloudservice.NoCloudNetworkConfigParser.parse({
                "version": 2, "ethernets": {
                    "Ethernet": {
                        "addresses": ["10.0.0.2/24"],
                        "nameservers": {"addresses": ["192.0.2.53"]}},
                    "Ethernet 2": {"dhcp4": True}}}))
        config = self._plugin._get_config(self._service)
        self.assertEqual(["192.0.2.53"], config["ethernet"]["dns"])
        self.assertEqual([], config["ethernet 2"]["dns"])

    def _execute_v2(self, links, dynamic_networks, networks=()):
        self._osutils.get_config_value.return_value = None
        self._service.get_network_details_v2.return_value = (
            network_model.NetworkDetailsV2(
                links=[network_model.Link(
                    id=name, name=name, type=link_type, enabled=True,
                    mac_address=mac, mtu=None, bond=mock.Mock(),
                    vlan_link=None, vlan_id=None)
                    for name, link_type, mac in links],
                networks=networks, services=[],
                dynamic_networks=dynamic_networks))
        self._osutils.set_static_network_config.return_value = False
        with testutils.LogSnatcher("cloudbaseinit.plugins.common."
                                   "networkconfig") as snatcher:
            self._plugin.execute(self._service, self.FIRST_BOOT)
        return snatcher.output

    @testutils.ConfPatcher("network_apply_dhcp", True)
    @testutils.ConfPatcher("network_remove_missing_ip_version", True)
    def test_dhcp_and_static_address(self):
        output = self._execute_v2(
            [("Ethernet", network_model.LINK_TYPE_PHYSICAL, self.NET1[1])],
            [network_model.DynamicNetwork("Ethernet", 4, ["192.0.2.53"])],
            [network_model.Network("Ethernet", "10.0.0.2/24", [], [])])
        self._osutils.enable_dhcp.assert_not_called()
        self._osutils.set_dns_nameservers.assert_not_called()
        self._osutils.remove_manual_network_config.assert_called_once_with(
            "Ethernet", 6)
        self.assertTrue(any("Ignoring DHCP" in line for line in output))

    @testutils.ConfPatcher("network_apply_dhcp", True)
    @testutils.ConfPatcher("network_remove_missing_ip_version", True)
    def test_dhcp_with_team(self):
        self._execute_v2(
            [("Ethernet", network_model.LINK_TYPE_PHYSICAL, self.NET1[1]),
             ("bond0", network_model.LINK_TYPE_BOND, None)],
            [network_model.DynamicNetwork("Ethernet", 4, [])])
        self._osutils.enable_dhcp.assert_not_called()
        self._osutils.remove_manual_network_config.assert_not_called()

    @testutils.ConfPatcher("network_apply_dhcp", True)
    def test_dhcp_adapter_not_found(self):
        output = self._execute_v2(
            [], [network_model.DynamicNetwork("eth9", 4, [])])
        self._osutils.enable_dhcp.assert_not_called()
        self.assertIn('Network adapter "eth9" not found', output)


class TestNetworkConfigPluginUpdate(unittest.TestCase):

    MAC = "52:54:00:00:00:01"
    MAC2 = "52:54:00:00:00:02"
    INSTANCE_ID = "fake id"

    def setUp(self):
        self._registry = {}
        self._osutils = mock.Mock()
        self._osutils.get_config_value.side_effect = (
            lambda name, section=None: self._registry.get((section, name)))
        self._osutils.set_config_value.side_effect = (
            lambda name, value, section=None: self._registry.__setitem__(
                (section, name), value))
        self._osutils.get_network_adapters.return_value = [
            ("Ethernet", self.MAC.upper()), ("Ethernet 2", self.MAC2.upper()),
            (None, "52:54:00:00:00:99")]
        self._osutils.set_static_network_config.return_value = False
        self._osutils.is_dhcp_enabled.return_value = False

        patcher = mock.patch("cloudbaseinit.osutils.factory.get_os_utils",
                             return_value=self._osutils)
        patcher.start()
        self.addCleanup(patcher.stop)

        conf_patcher = testutils.ConfPatcher(
            "network_config_update", "on_change")
        conf_patcher.__enter__()
        self.addCleanup(conf_patcher.__exit__, None, None, None)

        self._plugin = networkconfig.NetworkConfigPlugin()

    def _get_service(self, *adapters, extra=()):
        """Create a service with (MAC, addresses, gateways, DNS) adapters"""
        links, networks = [], []
        for index, (mac, addresses, gateways, nameservers) in enumerate(
                adapters):
            name = "eth%d" % index
            links.append(network_model.Link(
                id=name, name=name, type=network_model.LINK_TYPE_PHYSICAL,
                enabled=True, mac_address=mac, mtu=None, bond=None,
                vlan_link=None, vlan_id=None))
            for address in addresses:
                routes = [
                    network_model.Route(
                        network_cidr="::/0" if ":" in gateway else "0.0.0.0/0",
                        gateway=gateway)
                    for gateway in gateways
                    if (":" in gateway) == (":" in address)]
                networks.append(network_model.Network(
                    link=name, address_cidr=address,
                    dns_nameservers=nameservers, routes=routes))
        links.extend(extra)

        service = mock.Mock()
        service.get_network_details_v2.return_value = (
            network_model.NetworkDetailsV2(
                links=links, networks=networks, services=[]))
        return service

    def _get_shared_data(self, instance_id=INSTANCE_ID):
        return {constants.SHARED_DATA_INSTANCE_ID: instance_id}

    def _update(self, *adapters, instance_id=INSTANCE_ID, **kwargs):
        self._osutils.update_static_network_config.reset_mock()
        self._osutils.set_dns_nameservers.reset_mock()
        with testutils.LogSnatcher(
                'cloudbaseinit.plugins.common.networkconfig') as snatcher:
            self.assertFalse(
                self._plugin.update(self._get_service(*adapters, **kwargs),
                                    self._get_shared_data(instance_id)))
        return snatcher.output

    def _assert_updated(self, *addresses, dns=(), restore_dhcp=False):
        self.assertEqual(
            [mock.call(*args, restore_dhcp=restore_dhcp)
             for args in addresses],
            self._osutils.update_static_network_config.call_args_list)
        self.assertEqual(
            [mock.call(*args) for args in dns],
            self._osutils.set_dns_nameservers.call_args_list)

    def _execute(self, *adapters, instance_id=INSTANCE_ID):
        self._plugin.execute(self._get_service(*adapters),
                             self._get_shared_data(instance_id))

    def test_is_update_enabled(self):
        self.assertTrue(self._plugin.is_update_enabled())
        with testutils.ConfPatcher("network_config_update", "once"):
            self.assertFalse(self._plugin.is_update_enabled())

    def test_execute_update_disabled(self):
        with testutils.ConfPatcher("network_config_update", "once"):
            self._execute((self.MAC, ["192.0.2.10/24"], [], []))
        self.assertEqual({}, self._registry)

    def test_execute_without_instance_id(self):
        self._execute((self.MAC, ["192.0.2.10/24"], [], []),
                      instance_id=None)
        self.assertEqual({}, self._registry)

    def test_update_same_config(self):
        adapter = (self.MAC, ["192.0.2.10/24", "2001:db8::10/64"],
                   ["192.0.2.1", "2001:db8::1"], ["192.0.2.53"])
        self._execute(adapter)
        self._update(adapter)
        self._assert_updated()

    def test_update_address(self):
        self._execute((self.MAC, ["192.0.2.10/24", "2001:db8::10/64"],
                       ["192.0.2.1", "2001:db8::1"], ["192.0.2.53"]))
        adapter = (self.MAC, ["198.51.100.10/24", "2001:db8::10/64"],
                   ["198.51.100.1", "2001:db8::1"], ["192.0.2.53"])

        self._update(adapter)
        self._assert_updated(
            ("Ethernet", ["198.51.100.10/24"], "198.51.100.1",
             ["192.0.2.10/24"], ["192.0.2.1"]))

        self._update(adapter)
        self._assert_updated()

    def test_update_writes_to_disk_in_order(self):
        self._execute((self.MAC, ["192.0.2.10/24"], ["192.0.2.1"], []))
        self._osutils.reset_mock()
        self._update((self.MAC, ["192.0.2.11/24"], ["192.0.2.1"],
                      ["192.0.2.53"]))

        calls = [call[0] for call in self._osutils.mock_calls]
        self.assertEqual(
            ["flush_registry", "set_config_value", "flush_registry",
             "update_static_network_config", "set_dns_nameservers",
             "flush_registry", "set_config_value", "flush_registry"],
            [name for name in calls if name in (
                "flush_registry", "set_config_value", "set_dns_nameservers",
                "update_static_network_config")])

    def test_execute_writes_to_disk_before_saving(self):
        self._execute((self.MAC, ["192.0.2.10/24"], ["192.0.2.1"], []))

        calls = [call[0] for call in self._osutils.mock_calls]
        flush = calls.index("flush_registry")
        self.assertLess(calls.index("set_static_network_config"), flush)
        self.assertLess(flush, calls.index("set_config_value"))

    def test_update_second_address(self):
        self._execute((self.MAC, ["192.0.2.10/24"], ["192.0.2.1"], []))
        self._update((self.MAC, ["192.0.2.10/24", "192.0.2.11/24"],
                      ["192.0.2.1"], []))
        self._assert_updated(
            ("Ethernet", ["192.0.2.10/24", "192.0.2.11/24"], "192.0.2.1",
             ["192.0.2.10/24"], ["192.0.2.1"]))

    def test_update_gateway(self):
        self._execute((self.MAC, ["192.0.2.10/24"], ["192.0.2.1"], []))
        self._update((self.MAC, ["192.0.2.10/24"], ["192.0.2.254"], []))
        self._assert_updated(
            ("Ethernet", ["192.0.2.10/24"], "192.0.2.254",
             ["192.0.2.10/24"], ["192.0.2.1"]))

    def test_update_dns(self):
        self._execute((self.MAC, ["192.0.2.10/24"], [], ["192.0.2.53"]))
        self._update((self.MAC, ["192.0.2.10/24"], [], ["192.0.2.54"]))
        self._assert_updated(dns=[("Ethernet", ["192.0.2.54"])])

    def test_update_ipv6(self):
        self._execute((self.MAC, ["192.0.2.10/24", "2001:db8::10/64"],
                       ["192.0.2.1", "2001:db8::1"], []))
        self._update((self.MAC, ["192.0.2.10/24", "2001:db8:1::10/64"],
                      ["192.0.2.1", "2001:db8:1::1"], []))
        self._assert_updated(
            ("Ethernet", ["2001:db8:1::10/64"], "2001:db8:1::1",
             ["2001:db8::10/64"], ["2001:db8::1"]))

    def test_update_missing_family_and_dns(self):
        adapter = (self.MAC, ["192.0.2.10/24", "2001:db8::10/64"],
                   ["192.0.2.1", "2001:db8::1"], ["192.0.2.53"])
        self._execute(adapter)

        self._update((self.MAC, ["192.0.2.10/24"], ["192.0.2.1"], []))
        self._assert_updated()

        # The addresses that were left alone are still known
        self._update((self.MAC, ["192.0.2.10/24", "2001:db8::20/64"],
                      ["192.0.2.1", "2001:db8::1"], ["192.0.2.53"]))
        self._assert_updated(
            ("Ethernet", ["2001:db8::20/64"], "2001:db8::1",
             ["2001:db8::10/64"], ["2001:db8::1"]))

    def test_update_no_saved_config(self):
        adapter = (self.MAC, ["192.0.2.10/24"], ["192.0.2.1"], [])
        output = self._update(adapter)
        self._assert_updated()
        self.assertIn("starting point", output[0])

        self._update((self.MAC, ["192.0.2.11/24"], ["192.0.2.1"], []))
        self._assert_updated(
            ("Ethernet", ["192.0.2.11/24"], "192.0.2.1",
             ["192.0.2.10/24"], ["192.0.2.1"]))

    def test_update_state_of_other_instance(self):
        self._execute((self.MAC, ["192.0.2.10/24"], [], []))
        self._update((self.MAC, ["192.0.2.11/24"], [], []),
                     instance_id="other id")
        self._assert_updated()

    def test_update_new_adapter(self):
        first = (self.MAC, ["192.0.2.10/24"], ["192.0.2.1"], [])
        self._execute(first)
        self._update(first, (self.MAC2, ["198.51.100.10/24"], [],
                             ["192.0.2.53"]))
        self._assert_updated(
            ("Ethernet 2", ["198.51.100.10/24"], None, [], []),
            dns=[("Ethernet 2", ["192.0.2.53"])])

    def test_update_failed_adapter_is_retried(self):
        self._execute((self.MAC, ["192.0.2.10/24"], [], []),
                      (self.MAC2, ["198.51.100.10/24"], [], []))
        adapters = [(self.MAC, ["192.0.2.11/24"], [], []),
                    (self.MAC2, ["198.51.100.11/24"], [], [])]
        first = ("Ethernet", ["192.0.2.11/24"], None, ["192.0.2.10/24"], [])
        second = ("Ethernet 2", ["198.51.100.11/24"], None,
                  ["198.51.100.10/24"], [])

        self._osutils.update_static_network_config.side_effect = [
            Exception("fake"), None]
        with self.assertRaisesRegex(
                exception.CloudbaseInitException, self.MAC):
            self._update(*adapters)
        self._assert_updated(first, second)

        self._osutils.update_static_network_config.side_effect = None
        self._update(*adapters)
        self._assert_updated(
            ("Ethernet", ["192.0.2.11/24"], None,
             ["192.0.2.10/24", "192.0.2.11/24"], []))
        self._update(*adapters)
        self._assert_updated()

    def test_update_adapter_appears_later(self):
        first = (self.MAC, ["192.0.2.10/24"], [], [])
        second = (self.MAC2, ["198.51.100.10/24"], [], [])
        adapters = self._osutils.get_network_adapters.return_value
        self._osutils.get_network_adapters.return_value = adapters[:1]

        self._execute(first, second)
        output = self._update(first, second)
        self._assert_updated()
        self.assertIn("not found", output[0])

        self._osutils.get_network_adapters.return_value = adapters
        self._update(first, second)
        self._assert_updated(
            ("Ethernet 2", ["198.51.100.10/24"], None, [], []))
        self._update(first, second)
        self._assert_updated()

    def test_update_teams_not_supported(self):
        self._execute((self.MAC, ["192.0.2.10/24"], [], []))
        bond = network_model.Link(
            id="bond0", name="bond0", type=network_model.LINK_TYPE_BOND,
            enabled=True, mac_address=None, mtu=None, bond=None,
            vlan_link=None, vlan_id=None)
        output = self._update((self.MAC, ["192.0.2.11/24"], [], []),
                              extra=[bond])
        self._assert_updated()
        self.assertIn("not supported", output[0])

    def test_update_static_after_no_network_details(self):
        service = mock.Mock()
        service.get_network_details_v2.return_value = None
        service.get_network_details.return_value = None
        self._plugin.execute(service, self._get_shared_data())
        self.assertFalse(
            self._plugin.update(service, self._get_shared_data()))
        self._assert_updated()

        self._update((self.MAC, ["192.0.2.10/24"], ["192.0.2.1"], []))
        self._assert_updated(
            ("Ethernet", ["192.0.2.10/24"], "192.0.2.1", [], []))

    def test_update_text_form(self):
        self._execute((self.MAC, ["2001:db8::10/64"], ["2001:db8::1"], []))
        self._update(
            (self.MAC, ["2001:DB8:0::10/64"], ["2001:DB8:0::1"], []))
        self._assert_updated()

    def test_update_after_partial_update(self):
        self._execute((self.MAC, ["192.0.2.10/24"], ["192.0.2.1"], []))
        self._osutils.set_dns_nameservers.side_effect = Exception("fake")
        with self.assertRaises(exception.CloudbaseInitException):
            self._update((self.MAC, ["198.51.100.10/24"], ["198.51.100.1"],
                          ["192.0.2.53"]))

        self._osutils.set_dns_nameservers.side_effect = None
        adapter = (self.MAC, ["192.0.2.12/24"], ["192.0.2.1"], [])
        self._update(adapter)
        self._assert_updated(
            ("Ethernet", ["192.0.2.12/24"], "192.0.2.1",
             ["192.0.2.10/24", "198.51.100.10/24"],
             ["192.0.2.1", "198.51.100.1"]))
        self._update(adapter)
        self._assert_updated()

    def test_update_reverted_after_partial_update(self):
        first = (self.MAC, ["192.0.2.10/24"], ["192.0.2.1"], [])
        self._execute(first)
        self._osutils.set_dns_nameservers.side_effect = Exception("fake")
        with self.assertRaises(exception.CloudbaseInitException):
            self._update((self.MAC, ["192.0.2.11/24"], ["192.0.2.1"],
                          ["192.0.2.53"]))

        self._update(first)
        self._assert_updated(
            ("Ethernet", ["192.0.2.10/24"], "192.0.2.1",
             ["192.0.2.10/24", "192.0.2.11/24"],
             ["192.0.2.1", "192.0.2.1"]))

    def test_update_dhcp_restored_after_interruption(self):
        self._execute((self.MAC, [], [], []))
        self._osutils.is_dhcp_enabled.side_effect = (
            lambda name, ip_version: ip_version == 4)
        self._osutils.update_static_network_config.side_effect = SystemExit
        adapter = (self.MAC, ["192.0.2.10/24"], [], [])
        self.assertRaises(SystemExit, self._update, adapter)

        # DHCP was already disabled when the update was interrupted
        self._osutils.is_dhcp_enabled.side_effect = None
        self._osutils.get_manual_addresses.return_value = []
        self._osutils.update_static_network_config.side_effect = None
        self._update(adapter)
        self._assert_updated(
            ("Ethernet", ["192.0.2.10/24"], None, ["192.0.2.10/24"], []),
            restore_dhcp=True)

    def test_update_missing_family_after_partial_update(self):
        first = (self.MAC, ["192.0.2.10/24"], [], [])
        self._execute(first)
        self._osutils.set_dns_nameservers.side_effect = Exception("fake")
        with self.assertRaises(exception.CloudbaseInitException):
            self._update((self.MAC, ["192.0.2.10/24", "2001:db8::10/64"],
                          ["2001:db8::1"], ["192.0.2.53"]))

        self._osutils.set_dns_nameservers.side_effect = None
        self._update(first)
        self._assert_updated(
            ("Ethernet", [], None, ["2001:db8::10/64"], ["2001:db8::1"]))
        self._update(first)
        self._assert_updated()

    def test_execute_save_fails(self):
        self._osutils.set_config_value.side_effect = Exception("fake")
        with testutils.LogSnatcher(
                'cloudbaseinit.plugins.common.networkconfig'):
            result = self._plugin.execute(
                self._get_service((self.MAC, ["192.0.2.10/24"], [], [])),
                self._get_shared_data())
        self.assertEqual((plugin_base.PLUGIN_EXECUTION_DONE, False), result)

    def test_update_network_details_v1(self):
        def get_service(address, address6):
            service = mock.Mock()
            service.get_network_details_v2.return_value = None
            service.get_network_details.return_value = [
                network_model.NetworkDetails(
                    "eth0", self.MAC.upper(), address, address6,
                    "255.255.255.0", "64", None, "192.0.2.1", "2001:db8::1",
                    ["192.0.2.53"])]
            return service

        self._osutils.get_network_adapters.return_value = [
            ("Ethernet", self.MAC.upper())]
        self._plugin.execute(get_service("192.0.2.10", "2001:db8::10"),
                             self._get_shared_data())
        self._plugin.update(get_service("192.0.2.10", "2001:db8::10"),
                            self._get_shared_data())
        self._assert_updated()

        self._plugin.update(get_service("192.0.2.11", "2001:db8::10"),
                            self._get_shared_data())
        self._assert_updated(
            ("Ethernet", ["192.0.2.11/24"], "192.0.2.1",
             ["192.0.2.10/24"], ["192.0.2.1"]))
