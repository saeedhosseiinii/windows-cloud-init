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
# Added to the applied config if `network_apply_dhcp` was enabled
DHCP_APPLIED = "dhcp_applied"
# What the first boot already did, if it has to be tried again
FIRST_BOOT_NAME = "NetworkFirstBoot"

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


def _is_dhcp_only(nic):
    """Check for a NetworkDetails object that has no static address."""
    return bool(getattr(nic, "dhcp", None) and
                not (nic.address or nic.address6))


def _is_dhcp(family_config):
    return bool(family_config and family_config.get("dhcp"))


def _get_nameservers(nameservers, ip_version):
    return [nameserver for nameserver in nameservers
            if netaddr.valid_ipv6(nameserver) == (ip_version == 6)]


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
        if _is_dhcp_only(nic):
            final_status = bool(nic.name or nic.mac)
        elif final_status:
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
            nic = nic._replace(mac=mac, address=address, netmask=netmask)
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
    def _without_dhcp(network_details):
        """Leave out the interfaces that have no static address."""
        return network_details and [
            nic for nic in network_details if not _is_dhcp_only(nic)]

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

    @staticmethod
    def _add_dhcp_to_config(config, adapter, ip_version, nameservers):
        """Add DHCP to a config, see `_get_config`"""
        adapter_config = config.setdefault(
            adapter, {"ipv4": None, "ipv6": None, "dns": []})
        family = "ipv%d" % ip_version
        if adapter_config[family] and not _is_dhcp(adapter_config[family]):
            LOG.warning("Ignoring DHCP for IPv%(ip_version)s on adapter "
                        "\"%(name)s\", it has a static address too",
                        {"ip_version": ip_version, "name": adapter})
            return
        adapter_config[family] = {
            "addresses": [], "gateway": None, "dhcp": True}
        for nameserver in nameservers:
            if nameserver not in adapter_config["dns"]:
                adapter_config["dns"].append(nameserver)

    def _get_config(self, service, include_dhcp=None):
        """Get the configuration of every adapter in the metadata.

        The keys are the MAC addresses, or the names of the adapters without
        a MAC address in the metadata. Return None if the metadata has links
        that can not be updated.

        :param include_dhcp: Include the DHCP entries of the metadata, by
                             default only if they are applied.
        """
        if include_dhcp is None:
            include_dhcp = CONF.network_apply_dhcp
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
            if include_dhcp:
                for net in details.dynamic_networks:
                    self._add_dhcp_to_config(
                        config, adapters.get(net.link, net.link.lower()),
                        net.ip_version,
                        default_nameservers[net.ip_version]
                        if net.dns_nameservers is None
                        else net.dns_nameservers)
            return config

        details = service.get_network_details()
        if not include_dhcp:
            details = self._without_dhcp(details)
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
            if nic.mac and nic.dhcp and include_dhcp:
                for ip_version, nameservers in nic.dhcp.items():
                    self._add_dhcp_to_config(
                        config, nic.mac.lower(), ip_version,
                        nameservers or nic.dnsnameservers or [])
        return config

    @staticmethod
    def _find_adapter_name(osutils, adapter):
        for name, mac in osutils.get_network_adapters():
            if adapter in ((name or "").lower(), mac.lower()):
                return name

    @staticmethod
    def _save_applied_config(osutils, instance_id, config,
                             name=APPLIED_CONFIG_NAME):
        # After a power failure, the saved config must not be newer than the
        # network configuration of the system, and the start of an update must
        # not be forgotten
        osutils.flush_registry()
        osutils.set_config_value(name, json.dumps(config), instance_id)
        osutils.flush_registry()

    def _save_present_adapters(self, osutils, instance_id, config):
        """Save the config of the adapters that the system has now.

        An adapter that appears later is configured by the next update.
        """
        config = {
            adapter: adapter_config
            for adapter, adapter_config in config.items()
            if self._find_adapter_name(osutils, adapter)}
        if CONF.network_apply_dhcp:
            config[DHCP_APPLIED] = True
        self._save_applied_config(osutils, instance_id, config)

    @staticmethod
    def _adopt_dhcp(config, saved_config):
        """Take the DHCP entries that were ignored until now as applied.

        The user can have changed the adapter since then. An adapter that
        still has an address of this program is not concerned, it is changed
        to DHCP by the update.
        """
        for adapter, adapter_config in config.items():
            applied = saved_config.setdefault(
                adapter, {"ipv4": None, "ipv6": None, "dns": []})
            families = [family for family in ("ipv4", "ipv6")
                        if _is_dhcp(adapter_config[family]) and
                        not applied[family]]
            applied.update({
                family: adapter_config[family] for family in families})
            if families and all(adapter_config[family] == applied[family]
                                for family in ("ipv4", "ipv6")
                                if adapter_config[family]):
                applied["dns"] = adapter_config["dns"]
        saved_config[DHCP_APPLIED] = True

    @staticmethod
    def _is_set_by_hand(osutils, name, ip_version, configs):
        """Check for addresses that Windows would drop with DHCP."""
        if osutils.is_dhcp_enabled(name, ip_version):
            return False
        own_addresses = [
            netaddr.IPNetwork(address).ip for config in configs
            if config["ipv%d" % ip_version]
            for address in config["ipv%d" % ip_version]["addresses"]]
        return any(netaddr.IPNetwork(address).ip not in own_addresses
                   for address in osutils.get_manual_addresses(
                       name, ip_version))

    @staticmethod
    def _has_ip_interface(osutils, name, ip_version):
        if osutils.has_ip_interface(name, ip_version):
            return True
        LOG.warning('DHCP is not enabled for IPv%(ip_version)s on network '
                    'adapter "%(name)s", because this IP version is disabled '
                    'on it', {"ip_version": ip_version, "name": name})
        return False

    @staticmethod
    def _update_adapter(osutils, name, config, old_configs, dhcp_versions):
        """Apply a config, return the IP versions that the adapter lacks."""
        skipped = []
        failed = []
        LOG.info("Updating network adapter \"%(name)s\": %(config)s",
                 {"name": name, "config": config})
        for ip_version in (4, 6):
            family = "ipv%d" % ip_version
            old = [old_config[family] for old_config in old_configs]
            if any(value != config[family] for value in old):
                # Without a new config, remove what an update left behind
                new = config[family] or {"addresses": [], "gateway": None}
                old = [value for value in old if value]
                old_addresses = [address for value in old
                                 for address in value["addresses"]]
                old_gateways = [value["gateway"] for value in old
                                if value["gateway"]]
                try:
                    if _is_dhcp(new):
                        if NetworkConfigPlugin._has_ip_interface(
                                osutils, name, ip_version):
                            osutils.enable_dhcp(
                                name, ip_version, old_addresses, old_gateways)
                        else:
                            skipped.append(ip_version)
                    elif new["addresses"] or old_addresses:
                        osutils.update_static_network_config(
                            name, new["addresses"], new["gateway"],
                            old_addresses, old_gateways,
                            restore_dhcp=ip_version in dhcp_versions)
                except Exception as ex:
                    if not CONF.network_apply_dhcp:
                        raise
                    LOG.exception(ex)
                    failed.append(ip_version)
        # An IP version that was not changed keeps its DNS servers, also the
        # ones that the user set
        ip_versions = [ip_version for ip_version in (4, 6)
                       if ip_version not in failed + skipped]
        nameservers = [
            nameserver for ip_version in ip_versions
            for nameserver in _get_nameservers(config["dns"], ip_version)
            if any(_get_nameservers(old_config["dns"], ip_version) !=
                   _get_nameservers(config["dns"], ip_version)
                   for old_config in old_configs)]
        if nameservers:
            osutils.set_dns_nameservers(name, nameservers)
        for ip_version in ip_versions:
            old_nameservers = [
                nameserver for old_config in old_configs for nameserver in
                _get_nameservers(old_config["dns"], ip_version)]
            if (_is_dhcp(config["ipv%d" % ip_version]) and old_nameservers and
                    not _get_nameservers(config["dns"], ip_version)):
                osutils.reset_dns_nameservers(
                    name, ip_version, old_nameservers)
        if failed:
            raise exception.CloudbaseInitException(
                "These IP versions could not be updated: %s" % failed)
        return skipped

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
        if CONF.network_apply_dhcp and not saved_config.get(DHCP_APPLIED):
            self._adopt_dhcp(config, saved_config)
            self._save_applied_config(osutils, instance_id, saved_config)
        failed_adapters = []
        for adapter, adapter_config in config.items():
            applied = saved_config.get(
                adapter, {"ipv4": None, "ipv6": None, "dns": []})
            # The configs of updates that did not end. Parts of them can be
            # on the adapter.
            pending = applied.pop("pending", [])
            dhcp_versions = applied.pop("dhcp", [])
            # What is not in the metadata any more is left as it is, but DHCP
            # without DNS servers means the ones of the DHCP server
            nameservers = adapter_config["dns"] + [
                nameserver for ip_version in (4, 6)
                if not _get_nameservers(adapter_config["dns"], ip_version) and
                not _is_dhcp(adapter_config["ipv%d" % ip_version])
                for nameserver in _get_nameservers(applied["dns"], ip_version)]
            adapter_config = {key: value or applied[key]
                              for key, value in adapter_config.items()}
            adapter_config["dns"] = nameservers
            if adapter_config == applied and not pending:
                continue
            name = self._find_adapter_name(osutils, adapter)
            if not name:
                LOG.warning('Network adapter "%s" not found', adapter)
                continue

            set_by_hand = [
                ip_version for ip_version in (4, 6)
                if _is_dhcp(adapter_config["ipv%d" % ip_version]) and
                self._is_set_by_hand(
                    osutils, name, ip_version, [applied] + pending)]
            if set_by_hand:
                LOG.warning(
                    'DHCP is not enabled for IP version %(ip_versions)s on '
                    'network adapter "%(name)s", because Windows would remove '
                    'the addresses that were added by hand. Remove them to '
                    'use DHCP', {"ip_versions": set_by_hand, "name": name})
                for ip_version in set_by_hand:
                    family = "ipv%d" % ip_version
                    adapter_config[family] = applied[family]
                adapter_config["dns"] = applied["dns"]
                if pending or adapter_config == applied:
                    continue

            # An interrupted change to DHCP can have enabled it already
            if not pending or any(_is_dhcp(pending_config[family])
                                  for pending_config in pending
                                  for family in ("ipv4", "ipv6")):
                dhcp_versions = [ip_version for ip_version in (4, 6)
                                 if ip_version in dhcp_versions or
                                 osutils.is_dhcp_enabled(name, ip_version)]
            old_configs = [applied] + pending
            if adapter_config not in pending:
                pending = pending + [adapter_config]
            saved_config[adapter] = dict(
                applied, pending=pending, dhcp=dhcp_versions)
            self._save_applied_config(osutils, instance_id, saved_config)
            try:
                # DHCP is not restored if the user set an address since then
                skipped = self._update_adapter(
                    osutils, name, adapter_config, old_configs,
                    [ip_version for ip_version in dhcp_versions
                     if not self._is_set_by_hand(
                         osutils, name, ip_version, old_configs + pending)])
            except Exception as ex:
                LOG.exception(ex)
                failed_adapters.append(adapter)
            else:
                for ip_version in skipped:
                    # Tried again on the next boot
                    adapter_config["ipv%d" % ip_version] = applied[
                        "ipv%d" % ip_version]
                    adapter_config["dns"] = [
                        nameserver for nameserver in adapter_config["dns"]
                        if netaddr.valid_ipv6(nameserver) != (ip_version == 6)
                    ] + _get_nameservers(applied["dns"], ip_version)
                saved_config[adapter] = adapter_config
                self._save_applied_config(osutils, instance_id, saved_config)

        if failed_adapters:
            raise exception.CloudbaseInitException(
                "The network configuration of these adapters could not be "
                "updated, it is tried again on the next boot: %s" %
                ", ".join(failed_adapters))
        return False

    def _save_first_boot(self, osutils, progress):
        # Only one value for all the instances, a new one replaces it
        self._save_applied_config(osutils, None, progress, FIRST_BOOT_NAME)

    def _apply_first_boot_option(self, osutils, progress, adapter, name,
                                 ip_version):
        """Configure one IP version, return False if it was left alone."""
        adapter_config = progress["config"][adapter]
        family = "ipv%d" % ip_version
        family_config = adapter_config[family]
        has_dhcp = _is_dhcp(family_config)
        is_static = bool(family_config) and not has_dhcp
        has_interface = not has_dhcp or self._has_ip_interface(
            osutils, name, ip_version)
        # Windows removes the IPv4 configuration when DHCP is enabled
        is_removed_by_dhcp = has_dhcp and ip_version == 4
        if is_removed_by_dhcp and not has_interface:
            return False

        is_removed = [adapter, family] in progress["removed"]
        image_configs = progress.setdefault("image", {})
        image_config = image_configs.get(adapter)
        if is_removed or is_removed_by_dhcp and image_config:
            if not is_static and self._is_set_by_hand(
                    osutils, name, ip_version,
                    [] if is_removed else [image_config]):
                LOG.warning('IPv%(ip_version)s is not changed on network '
                            'adapter "%(name)s", because an address was added '
                            'by hand',
                            {"ip_version": ip_version, "name": name})
                return False
        elif is_removed_by_dhcp:
            # Any other address at the next try was added by the user
            image_configs[adapter] = {family: {
                "addresses": osutils.get_manual_addresses(name, ip_version)}}
            self._save_first_boot(osutils, progress)
        else:
            LOG.info('Removing the static IPv%(ip_version)s configuration of '
                     'the image from network adapter "%(name)s"',
                     {"ip_version": ip_version, "name": name})
            osutils.remove_manual_network_config(name, ip_version)
            if not has_interface:
                osutils.reset_dns_nameservers(name, ip_version)
            progress["removed"].append([adapter, family])
            self._save_first_boot(osutils, progress)
        if not has_interface:
            return False

        if is_static:
            osutils.update_static_network_config(
                name, family_config["addresses"], family_config["gateway"],
                [], [])
            return True
        if has_dhcp:
            LOG.info('Enabling DHCP for IPv%(ip_version)s on network adapter '
                     '"%(name)s"', {"ip_version": ip_version, "name": name})
            osutils.enable_dhcp(
                name, ip_version,
                old_gateways=None if is_removed_by_dhcp else ())
            if is_removed_by_dhcp and not is_removed:
                progress["removed"].append([adapter, family])
                self._save_first_boot(osutils, progress)
        if not _get_nameservers(adapter_config["dns"], ip_version):
            osutils.reset_dns_nameservers(name, ip_version)
        return True

    def _apply_first_boot_options(self, osutils, progress):
        """Configure everything that is not done, each IP version on its own.

        The configuration of the image is removed first. An address that is
        there after that was added by the user.
        """
        failed = []
        for adapter, adapter_config in progress["config"].items():
            name = self._find_adapter_name(osutils, adapter)
            if not name:
                LOG.warning('Network adapter "%s" not found', adapter)
                continue

            changed = []
            unchanged = []
            for ip_version in (4, 6):
                family = "ipv%d" % ip_version
                if ([adapter, family] in progress["done"] or
                        _is_dhcp(adapter_config[family]) and
                        not CONF.network_apply_dhcp or
                        not adapter_config[family] and
                        not CONF.network_remove_missing_ip_version):
                    continue
                try:
                    is_changed = self._apply_first_boot_option(
                        osutils, progress, adapter, name, ip_version)
                    (changed if is_changed else unchanged).append(ip_version)
                except Exception as ex:
                    LOG.exception(ex)
                    unchanged.append(ip_version)
                    failed.append("%s (IPv%d)" % (name, ip_version))
            if not changed:
                continue
            done = progress["done"] + [
                [adapter, "ipv%d" % ip_version] for ip_version in changed]
            nameservers = [
                nameserver for nameserver in adapter_config["dns"]
                if (6 if netaddr.valid_ipv6(nameserver) else 4)
                not in unchanged]
            try:
                if nameservers and any(
                        adapter_config[family] and [adapter, family] in done
                        for family in ("ipv4", "ipv6")):
                    osutils.set_dns_nameservers(name, nameservers)
            except Exception as ex:
                LOG.exception(ex)
                failed.append("%s (DNS)" % name)
            else:
                progress["done"] = done
                self._save_first_boot(osutils, progress)
        if failed:
            raise exception.CloudbaseInitException(
                "These network adapters could not be configured, it is tried "
                "again on the next boot: %s" % ", ".join(failed))

    def _execute_first_boot(self, service, instance_id):
        """Execute the plugin and the options for the first boot.

        What is done is saved, so that the next try after an error only does
        the rest.
        """
        osutils = osutils_factory.get_os_utils()
        # For example a date, if it has no quotes in a YAML file
        instance_id = str(instance_id)
        result = plugin_base.PLUGIN_EXECUTION_DONE, False
        error = None
        progress = osutils.get_config_value(FIRST_BOOT_NAME)
        progress = json.loads(progress) if progress else {}
        if progress:
            config = self._get_config(service, include_dhcp=True)
            if config == {} and progress["instance_id"] == instance_id:
                raise exception.CloudbaseInitException(
                    "The network configuration of the first boot is not "
                    "finished, but it is not in the metadata any more")
            if (progress["instance_id"], progress["config"]) != (
                    instance_id, config):
                progress = {}
                self._save_first_boot(osutils, progress)

        try:
            if not progress:
                result = self._execute(service)
            else:
                network_details = service.get_network_details_v2()
                if network_details:
                    self._process_physical_links(osutils, network_details)
        except Exception as ex:
            LOG.exception(ex)
            error = ex
        if not progress:
            config = self._get_config(service, include_dhcp=True)
            if config:
                progress = {
                    "instance_id": instance_id, "config": config,
                    "removed": [], "done": [] if error else [
                        [adapter, family] for adapter in config
                        for family in ("ipv4", "ipv6")
                        if config[adapter][family] and
                        not _is_dhcp(config[adapter][family]) and
                        self._find_adapter_name(osutils, adapter)]}
                self._save_first_boot(osutils, progress)
        if progress:
            self._apply_first_boot_options(osutils, progress)
        if error:
            raise error
        return result

    def execute(self, service, shared_data):
        has_first_boot_options = (CONF.network_apply_dhcp or
                                  CONF.network_remove_missing_ip_version)
        instance_id = shared_data.get(plugin_constant.SHARED_DATA_INSTANCE_ID)
        if has_first_boot_options and not instance_id:
            LOG.warning("network_apply_dhcp and "
                        "network_remove_missing_ip_version have no effect, "
                        "the metadata has no instance id")
        if (has_first_boot_options and self.is_update_enabled() and
                instance_id and
                osutils_factory.get_os_utils().get_config_value(
                    APPLIED_CONFIG_NAME, instance_id)):
            # Not the first boot of this machine: what the user changed since
            # then has to stay
            config = self._get_config(service)
            if config is not None:
                return (plugin_base.PLUGIN_EXECUTION_DONE,
                        self.update(service, shared_data))

        is_first_boot = (has_first_boot_options and instance_id and
                         shared_data.get(
                             plugin_constant.SHARED_DATA_FIRST_EXECUTION))
        if is_first_boot:
            result = self._execute_first_boot(service, instance_id)
        else:
            osutils = osutils_factory.get_os_utils()
            if instance_id and osutils.get_config_value(FIRST_BOOT_NAME):
                # It does not describe the network any more
                self._save_first_boot(osutils, {})
            result = self._execute(service)
        if self.is_update_enabled():
            try:
                config = self._get_config(service)
                if instance_id and config is not None:
                    self._save_present_adapters(
                        osutils_factory.get_os_utils(), instance_id, config)
            except Exception as ex:
                # The network is configured, it must not be done again
                LOG.exception(ex)
        if is_first_boot:
            # Without a flush, so this is not on the disk before the result of
            # the plugin. A new start would remove what the user added.
            osutils_factory.get_os_utils().set_config_value(
                FIRST_BOOT_NAME, json.dumps({}))
        return result

    def _execute(self, service):
        network_details = service.get_network_details_v2()
        if network_details:
            return self._process_network_details_v2(network_details)

        network_details = self._without_dhcp(service.get_network_details())
        if network_details:
            return self._process_network_details(network_details)

        return plugin_base.PLUGIN_EXECUTION_DONE, False
