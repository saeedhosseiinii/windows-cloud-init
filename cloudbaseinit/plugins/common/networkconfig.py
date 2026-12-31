# Copyright 2012 Cloudbase Solutions Srl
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

import json
import re

import netaddr
from oslo_log import log as oslo_logging

from cloudbaseinit import conf as cloudbaseinit_conf
from cloudbaseinit import constant
from cloudbaseinit import exception
from cloudbaseinit.models import network as network_model
from cloudbaseinit.osutils import factory as osutils_factory
from cloudbaseinit.plugins.common import base as plugin_base
from cloudbaseinit.plugins.common import constants as plugin_constant
from cloudbaseinit.utils import network


CONF = cloudbaseinit_conf.CONF
LOG = oslo_logging.getLogger(__name__)

APPLIED_CONFIG_NAME = "NetworkConfig"

# Mandatory network details are marked with True. And
# if the key is a tuple, then at least one field must exist.
NET_REQUIRE = {
    ("name", "mac"): True,
    ("address", "address6"): True,
    ("netmask", "netmask6"): True,
    "broadcast": False,    # currently not used
    ("gateway", "gateway6"): False,
    "dnsnameservers": False
}

BOND_FORMAT_STR = "bond_%s"


def _name2idx(name):
    """Get the position of a network interface by its name."""
    match = re.search(r"eth(\d+)", name, re.I)
    if not match:
        raise exception.CloudbaseInitException(
            "invalid NetworkDetails name {!r}"
            .format(name)
        )
    return int(match.group(1))


def _sort_adapters(network_adapters):
    """Sort the adapters in the order of the interfaces in the metadata."""
    if (CONF.network_adapter_order ==
            constant.NETWORK_ADAPTER_ORDER_PCI_LOCATION):
        osutils = osutils_factory.get_os_utils()
        locations = osutils.get_network_adapter_pci_locations()
        unknown = [name for name, mac in network_adapters
                   if not locations.get(mac)]
        if not unknown:
            return sorted(network_adapters, key=lambda arg: locations[arg[1]])
        LOG.warning("The PCI location of these network adapters is unknown, "
                    "the adapters are sorted by name: %s", unknown)
    return sorted(network_adapters, key=lambda arg: arg[0])


def _preprocess_nics(network_details, network_adapters):
    """Check NICs and fill missing data if possible."""
    # Initial checks.
    if not network_adapters:
        raise exception.CloudbaseInitException(
            "no network adapters available")
    # Sort VM adapters (assuming that those
    # from the context are in correct order).
    # Do this for a better matching by order
    # if hardware address is missing.
    network_adapters = _sort_adapters(network_adapters)
    refined_network_details = []    # store here processed interfaces
    # Check and update every NetworkDetails object.
    total = len(network_adapters)
    for nic in network_details:
        if not isinstance(nic, network_model.NetworkDetails):
            raise exception.CloudbaseInitException(
                "invalid NetworkDetails object {!r}"
                .format(type(nic))
            )
        # Check requirements.
        final_status = True
        for fields, status in NET_REQUIRE.items():
            if not status:
                continue    # skip 'not required' entries
            if not isinstance(fields, tuple):
                fields = (fields,)
            final_status = any([getattr(nic, field) for field in fields])
            if not final_status:
                break
        address, netmask = nic.address, nic.netmask
        if final_status:
            # Additional check for info version.
            if not (address and netmask):
                final_status = nic.address6 and nic.netmask6
                if final_status:
                    address = address or network.address6_to_4_truncate(
                        nic.address6)
                    netmask = netmask or network.netmask6_to_4_truncate(
                        nic.netmask6)
        if not final_status:
            LOG.error("Incomplete NetworkDetails object %s", nic)
            continue
        # Complete hardware address if missing by selecting
        # the corresponding MAC in terms of naming, then ordering.
        if not nic.mac:
            # By name...
            macs = [adapter[1] for adapter in network_adapters
                    if adapter[0] == nic.name]
            mac = macs[0] if macs else None
            # ...or by order.
            idx = _name2idx(nic.name)
            if not mac and idx < total:
                mac = network_adapters[idx][1]
            nic = network_model.NetworkDetails(
                nic.name,
                mac,
                address,
                nic.address6,
                netmask,
                nic.netmask6,
                nic.broadcast,
                nic.gateway,
                nic.gateway6,
                nic.dnsnameservers
            )
        refined_network_details.append(nic)
    return refined_network_details


class NetworkConfigPlugin(plugin_base.BasePlugin):
    def _process_network_details(self, network_details):
        osutils = osutils_factory.get_os_utils()
        # Check and save NICs by MAC.
        network_adapters = osutils.get_network_adapters()
        network_details = _preprocess_nics(network_details,
                                           network_adapters)
        macnics = {}
        for nic in network_details:
            # Assuming that the MAC address is unique.
            macnics[nic.mac] = nic

        # Try configuring all the available adapters.
        adapter_macs = [pair[1] for pair in network_adapters]
        reboot_required = False
        configured = False
        for mac in adapter_macs:
            nic = macnics.pop(mac, None)
            if not nic:
                LOG.warning("Missing details for adapter %s", mac)
                continue

            name = osutils.get_network_adapter_name_by_mac_address(mac)
            LOG.info("Configuring network adapter: %s", name)

            # In v6 only case, nic.address and nic.netmask could be unset
            if nic.address and nic.netmask:
                reboot = osutils.set_static_network_config(
                    name,
                    nic.address,
                    nic.netmask,
                    nic.gateway,
                    nic.dnsnameservers or []
                )
                reboot_required = reboot or reboot_required
            # Set v6 info too if available.
            if nic.address6 and nic.netmask6:
                reboot = osutils.set_static_network_config(
                    name,
                    nic.address6,
                    nic.netmask6,
                    nic.gateway6,
                    []
                )
                reboot_required = reboot or reboot_required
            configured = True
        for mac in macnics:
            LOG.warning("Details not used for adapter %s", mac)
        if not configured:
            LOG.error("No adapters were configured")

        return plugin_base.PLUGIN_EXECUTION_DONE, reboot_required

    @staticmethod
    def _process_link_common(osutils, link):
        if link.mtu:
            LOG.debug(
                "Setting MTU on network adapter \"%(name)s\": %(mtu)s",
                {"name": link.name, "mtu": link.mtu})
            osutils.set_network_adapter_mtu(link.name, link.mtu)

        LOG.debug(
            "Enable network adapter \"%(name)s\": %(enabled)s",
            {"name": link.name, "enabled": link.enabled})
        osutils.enable_network_adapter(link.name, link.enabled)

    @staticmethod
    def _get_adapter_name(osutils, link):
        if link.mac_address:
            return osutils.get_network_adapter_name_by_mac_address(
                link.mac_address)

        # Without a MAC address the link id is the name of the adapter. After
        # a previous execution the adapter already has the link name.
        adapter_names = [name for name, _ in osutils.get_network_adapters()]
        for name in (link.id, link.name):
            if name in adapter_names:
                return name

        raise exception.ItemNotFoundException(
            'Network link "%s" has no MAC address and there is no network '
            'adapter with this name' % link.id)

    @staticmethod
    def _process_physical_links(osutils, network_details):
        physical_links = [
            link for link in network_details.links if
            link.type == network_model.LINK_TYPE_PHYSICAL]

        for link in physical_links:
            adapter_name = NetworkConfigPlugin._get_adapter_name(osutils, link)

            if adapter_name != link.name:
                LOG.info(
                    "Renaming network adapter \"%(old_name)s\" to "
                    "\"%(new_name)s\"",
                    {"old_name": adapter_name, "new_name": link.name})
                osutils.rename_network_adapter(adapter_name, link.name)

            NetworkConfigPlugin._process_link_common(osutils, link)

    @staticmethod
    def _process_bond_links(osutils, network_details):
        bond_links = [
            link for link in network_details.links if
            link.type == network_model.LINK_TYPE_BOND]

        for link in bond_links:
            bond_name = BOND_FORMAT_STR % link.id
            primary_nic_vlan_id = None
            LOG.info("Creating network team: %s", bond_name)
            osutils.create_network_team(
                bond_name, link.bond.type, link.bond.lb_algorithm,
                link.bond.members, link.mac_address, link.name,
                primary_nic_vlan_id, link.bond.lacp_rate)

            NetworkConfigPlugin._process_link_common(osutils, link)

    @staticmethod
    def _process_vlan_links(osutils, network_details):
        vlan_links = [
            link for link in network_details.links if
            link.type == network_model.LINK_TYPE_VLAN]

        for link in vlan_links:
            bond_name = BOND_FORMAT_STR % link.vlan_link
            LOG.info(
                "Creating bond network adapter \"%(nic_name)s\" on team "
                "\"%(bond_name)s\" with VLAN: %(vlan_id)s",
                {"nic_name": link.name, "bond_name": bond_name,
                 "vlan_id": link.vlan_id})
            osutils.add_network_team_nic(bond_name, link.name, link.vlan_id)

            NetworkConfigPlugin._process_link_common(osutils, link)

    @staticmethod
    def _get_default_dns_nameservers(network_details):
        ipv4_nameservers = []
        ipv6_nameservers = []
        for s in network_details.services:
            if isinstance(s, network_model.NameServerService):
                for nameserver in s.addresses:
                    if netaddr.valid_ipv6(nameserver):
                        ipv6_nameservers.append(nameserver)
                    else:
                        ipv4_nameservers.append(nameserver)
        return (ipv4_nameservers, ipv6_nameservers)

    @staticmethod
    def _get_default_gateway(net, ip_version):
        for route in net.routes:
            route_network = netaddr.IPNetwork(route.network_cidr)
            if (route_network.prefixlen == 0 and
                    route_network.version == ip_version):
                return route.gateway

    @staticmethod
    def _process_networks(osutils, network_details):
        reboot_required = False
        ipv4_ns, ipv6_ns = NetworkConfigPlugin._get_default_dns_nameservers(
            network_details)
        # Default gateway of each configured (link, IP version)
        gateways = {}

        for net in network_details.networks:
            ip_address, prefix_len = net.address_cidr.split("/")

            expected_version = 6 if netaddr.valid_ipv6(ip_address) else 4
            gateway = NetworkConfigPlugin._get_default_gateway(
                net, expected_version)

            # The first address of a link and IP version replaces the existing
            # configuration, the other ones are added to it.
            gateway_key = (net.link, expected_version)
            replace_existing = gateway_key not in gateways
            current_gateway = gateways.get(gateway_key)
            if current_gateway and gateway:
                if gateway != current_gateway:
                    LOG.warning(
                        "Ignoring gateway %(gateway)s of address %(ip)s: "
                        "network adapter \"%(name)s\" already uses "
                        "%(current)s",
                        {"gateway": gateway, "ip": ip_address,
                         "name": net.link, "current": current_gateway})
                gateway = None
            gateways[gateway_key] = current_gateway or gateway

            nameservers = net.dns_nameservers or (
                ipv6_ns if expected_version == 6 else ipv4_ns)

            LOG.info(
                "Setting static IP configuration on network adapter "
                "\"%(name)s\". IP: %(ip)s, prefix length: %(prefix_len)s, "
                "gateway: %(gateway)s, dns: %(dns)s",
                {"name": net.link, "ip": ip_address, "prefix_len": prefix_len,
                 "gateway": gateway, "dns": nameservers})
            reboot = osutils.set_static_network_config(
                net.link, ip_address, prefix_len, gateway, nameservers,
                replace_existing=replace_existing)
            reboot_required = reboot or reboot_required

        return reboot_required

    @staticmethod
    def _process_network_details_v2(network_details):
        osutils = osutils_factory.get_os_utils()

        NetworkConfigPlugin._process_physical_links(
            osutils, network_details)
        NetworkConfigPlugin._process_bond_links(osutils, network_details)
        NetworkConfigPlugin._process_vlan_links(osutils, network_details)
        reboot_required = NetworkConfigPlugin._process_networks(
            osutils, network_details)

        return plugin_base.PLUGIN_EXECUTION_DONE, reboot_required

    @staticmethod
    def _add_to_config(config, adapter, address, gateway, nameservers):
        """Add an address to a config, see `_get_config`"""
        ip_network = netaddr.IPNetwork(address)
        gateway = netaddr.IPAddress(gateway) if gateway else None
        if gateway and gateway.version != ip_network.version:
            gateway = None

        adapter_config = config.setdefault(
            adapter, {"ipv4": None, "ipv6": None, "dns": []})
        family = "ipv%d" % ip_network.version
        family_config = adapter_config[family] or {
            "addresses": [], "gateway": None}
        family_config["addresses"].append(str(ip_network))
        if gateway and not family_config["gateway"]:
            family_config["gateway"] = str(gateway)
        adapter_config[family] = family_config
        for nameserver in nameservers:
            if nameserver not in adapter_config["dns"]:
                adapter_config["dns"].append(nameserver)

    def _get_config(self, service):
        """Get the static configuration of every adapter in the metadata.

        The keys are the MAC addresses, or the names of the adapters without
        a MAC address in the metadata. Return None if the metadata has links
        that can not be updated.
        """
        config = {}
        details = service.get_network_details_v2()
        if details:
            if any(link.type != network_model.LINK_TYPE_PHYSICAL
                   for link in details.links):
                LOG.warning("Updating the configuration of network teams and "
                            "VLANs is not supported")
                return None

            adapters = {link.name: (link.mac_address or link.name).lower()
                        for link in details.links}
            default_nameservers = dict(
                zip((4, 6), self._get_default_dns_nameservers(details)))
            for net in details.networks:
                version = netaddr.IPNetwork(net.address_cidr).version
                self._add_to_config(
                    config, adapters.get(net.link, net.link.lower()),
                    net.address_cidr,
                    self._get_default_gateway(net, version),
                    net.dns_nameservers or default_nameservers[version])
            return config

        details = service.get_network_details()
        if not details:
            return config

        osutils = osutils_factory.get_os_utils()
        for nic in _preprocess_nics(details, osutils.get_network_adapters()):
            for address, netmask, gateway in (
                    (nic.address, nic.netmask, nic.gateway),
                    (nic.address6, nic.netmask6, nic.gateway6)):
                if nic.mac and address and netmask:
                    prefix_len = netaddr.IPNetwork(
                        "%s/%s" % (address, netmask)).prefixlen
                    self._add_to_config(
                        config, nic.mac.lower(),
                        "%s/%s" % (address, prefix_len), gateway,
                        nic.dnsnameservers or [])
        return config

    @staticmethod
    def _find_adapter_name(osutils, adapter):
        for name, mac in osutils.get_network_adapters():
            if adapter in ((name or "").lower(), mac.lower()):
                return name

    @staticmethod
    def _save_applied_config(osutils, instance_id, config):
        # After a power failure, the saved config must not be newer than the
        # network configuration of the system, and the start of an update must
        # not be forgotten
        osutils.flush_registry()
        osutils.set_config_value(APPLIED_CONFIG_NAME, json.dumps(config),
                                 instance_id)
        osutils.flush_registry()

    def _save_present_adapters(self, osutils, instance_id, config):
        """Save the config of the adapters that the system has now.

        An adapter that appears later is configured by the next update.
        """
        self._save_applied_config(osutils, instance_id, {
            adapter: adapter_config
            for adapter, adapter_config in config.items()
            if self._find_adapter_name(osutils, adapter)})

    @staticmethod
    def _update_adapter(osutils, name, config, old_configs, dhcp_versions):
        LOG.info("Updating network adapter \"%(name)s\": %(config)s",
                 {"name": name, "config": config})
        for ip_version in (4, 6):
            family = "ipv%d" % ip_version
            old = [old_config[family] for old_config in old_configs]
            if any(value != config[family] for value in old):
                # Without a new config, remove what an update left behind
                new = config[family] or {"addresses": [], "gateway": None}
                old = [value for value in old if value]
                osutils.update_static_network_config(
                    name, new["addresses"], new["gateway"],
                    [address for value in old
                     for address in value["addresses"]],
                    [value["gateway"] for value in old if value["gateway"]],
                    restore_dhcp=ip_version in dhcp_versions)
        if config["dns"] and any(old_config["dns"] != config["dns"]
                                 for old_config in old_configs):
            osutils.set_dns_nameservers(name, config["dns"])

    def is_update_enabled(self):
        return (CONF.network_config_update ==
                constant.NETWORK_CONFIG_UPDATE_ON_CHANGE)

    def update(self, service, shared_data):
        config = self._get_config(service)
        if config is None:
            return False

        osutils = osutils_factory.get_os_utils()
        instance_id = shared_data[plugin_constant.SHARED_DATA_INSTANCE_ID]
        saved_config = osutils.get_config_value(
            APPLIED_CONFIG_NAME, instance_id)
        if not saved_config:
            # The option was enabled after the first boot. What the user
            # changed since then is unknown, so only the next change counts.
            LOG.info("No applied network configuration was saved, using the "
                     "current metadata as the starting point")
            self._save_present_adapters(osutils, instance_id, config)
            return False

        saved_config = json.loads(saved_config)
        failed_adapters = []
        for adapter, adapter_config in config.items():
            applied = saved_config.get(
                adapter, {"ipv4": None, "ipv6": None, "dns": []})
            # The configs of updates that did not end. Parts of them can be
            # on the adapter.
            pending = applied.pop("pending", [])
            dhcp_versions = applied.pop("dhcp", [])
            # What is not in the metadata any more is left as it is
            adapter_config = {key: value or applied[key]
                              for key, value in adapter_config.items()}
            if adapter_config == applied and not pending:
                continue
            name = self._find_adapter_name(osutils, adapter)
            if not name:
                LOG.warning('Network adapter "%s" not found', adapter)
                continue

            if not pending:
                dhcp_versions = [ip_version for ip_version in (4, 6)
                                 if osutils.is_dhcp_enabled(name, ip_version)]
            old_configs = [applied] + pending
            if adapter_config not in pending:
                pending = pending + [adapter_config]
            saved_config[adapter] = dict(
                applied, pending=pending, dhcp=dhcp_versions)
            self._save_applied_config(osutils, instance_id, saved_config)
            try:
                self._update_adapter(
                    osutils, name, adapter_config, old_configs,
                    dhcp_versions)
            except Exception as ex:
                LOG.exception(ex)
                failed_adapters.append(adapter)
            else:
                saved_config[adapter] = adapter_config
                self._save_applied_config(osutils, instance_id, saved_config)

        if failed_adapters:
            raise exception.CloudbaseInitException(
                "The network configuration of these adapters could not be "
                "updated, it is tried again on the next boot: %s" %
                ", ".join(failed_adapters))
        return False

    def execute(self, service, shared_data):
        result = self._execute(service)
        if self.is_update_enabled():
            instance_id = shared_data[plugin_constant.SHARED_DATA_INSTANCE_ID]
            try:
                config = self._get_config(service)
                if instance_id and config is not None:
                    self._save_present_adapters(
                        osutils_factory.get_os_utils(), instance_id, config)
            except Exception as ex:
                # The network is configured, it must not be done again
                LOG.exception(ex)
        return result

    def _execute(self, service):
        network_details = service.get_network_details_v2()
        if network_details:
            return self._process_network_details_v2(network_details)

        network_details = service.get_network_details()
        if network_details:
            return self._process_network_details(network_details)

        return plugin_base.PLUGIN_EXECUTION_DONE, False
