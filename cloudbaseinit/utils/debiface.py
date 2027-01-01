# Copyright 2014 Cloudbase Solutions Srl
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


import re

from oslo_log import log as oslo_logging

from cloudbaseinit.models import network as network_model


LOG = oslo_logging.getLogger(__name__)

NAME = "name"
MAC = "mac"
ADDRESS = "address"
ADDRESS6 = "address6"
NETMASK = "netmask"
NETMASK6 = "netmask6"
BROADCAST = "broadcast"
GATEWAY = "gateway"
GATEWAY6 = "gateway6"
DNSNS = "dnsnameservers"
# Fields of interest by regexps.
FIELDS = {
    NAME: re.compile(r"iface\s+(?P<{}>\S+)"
                     r"\s+inet6?\s+static".format(NAME)),
    MAC: re.compile(r"hwaddress\s+ether\s+"
                    r"(?P<{}>\S+)".format(MAC)),
    ADDRESS: re.compile(r"address\s+"
                        r"(?P<{}>\S+)".format(ADDRESS)),
    ADDRESS6: re.compile(r"post-up ip -6 addr add (?P<{}>[^/]+)/"
                         r"(\d+) dev".format(ADDRESS6)),
    NETMASK: re.compile(r"netmask\s+"
                        r"(?P<{}>\S+)".format(NETMASK)),
    NETMASK6: re.compile(r"post-up ip -6 addr add ([^/]+)/"
                         r"(?P<{}>\d+) dev".format(NETMASK6)),
    BROADCAST: re.compile(r"broadcast\s+"
                          r"(?P<{}>\S+)".format(BROADCAST)),
    GATEWAY: re.compile(r"gateway\s+"
                        r"(?P<{}>\S+)".format(GATEWAY)),
    GATEWAY6: re.compile(r"post-up ip -6 route add default via "
                         r"(?P<{}>.+) dev".format(GATEWAY6)),
    # Proxmox VE writes "dns_nameservers".
    DNSNS: re.compile(r"dns[-_]nameservers\s+(?P<{}>.+)".format(DNSNS))
}
LOOPBACK = re.compile(r"iface\s+\S+\s+inet\s+loopback")
IFACE_TEMPLATE = dict.fromkeys(FIELDS.keys())
# Map IPv6 availability by value index under `NetworkDetails`.
V6_PROXY = {
    ADDRESS: ADDRESS6,
    NETMASK: NETMASK6,
    GATEWAY: GATEWAY6,
    NAME: NAME,
    MAC: MAC,
}
DETAIL_PREPROCESS = {
    MAC: lambda value: value.upper(),
    DNSNS: lambda value: value.strip().split()
}
IFACE_STANZA = re.compile(r"iface\s+(?P<name>\S+)\s+(?P<family>inet6?)"
                          r"\s+(?P<method>\S+)")
DHCP_STANZAS = {
    ("inet", "dhcp"): 4,
    ("inet6", "dhcp"): 6,
    ("inet6", "auto"): 6,
}


def _get_iface_blocks(data):
    """"Yield interface blocks as pairs of v4 and v6 halves."""
    lines, lines6 = [], []
    crt_lines = lines
    static_name = None    # name of the current static IPv4 stanza
    for line in data.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "iface" in line:
            stanza = IFACE_STANZA.match(line)
            if (stanza and static_name and
                    stanza.group("family") == "inet6" and
                    stanza.group("name") == static_name):
                # IPv6 stanza of an interface that already has a static
                # IPv4 one (e.g. Proxmox VE): it is the v6 half of the
                # same NIC, not a new NIC.
                crt_lines = lines6
            else:
                if lines:
                    yield lines, lines6
                lines[:] = []
                lines6[:] = []
                crt_lines = lines
                static_name = None
                if (stanza and stanza.group("family", "method") ==
                        ("inet", "static")):
                    static_name = stanza.group("name")
        crt_lines.append(line)
    if lines:
        yield lines, lines6


def _get_dhcp_version(line):
    """Get the IP version of a DHCP or IPv6 autoconfiguration stanza."""
    stanza = IFACE_STANZA.match(line)
    return stanza and DHCP_STANZAS.get(stanza.group("family", "method"))


def _get_field(line):
    for field, regex in FIELDS.items():
        match = regex.match(line)
        if match:
            yield field, match.group(field)


def _add_dhcp(nics, dhcp_nics):
    """Add the DHCP stanzas to the static ones of the same interface.

    An interface that has only DHCP stanzas gets details without an address.
    """
    names = [nic.name for nic in nics]
    return ([nic._replace(dhcp=dhcp_nics[nic.name].dhcp)
             if nic.name in dhcp_nics else nic for nic in nics] +
            [nic for name, nic in dhcp_nics.items() if name not in names])


def _add_nic(iface, nics):
    if not iface or iface == IFACE_TEMPLATE:
        return    # no information gathered
    LOG.debug("Found new interface: %s", iface)
    # Each missing detail is marked as None.
    nic = network_model.NetworkDetails(**iface)
    nics.append(nic)


def parse(data):
    """Parse the received content and obtain network details."""
    if not data or not isinstance(data, str):
        LOG.error("Invalid Debian config to parse:\n%s", data)
        return

    LOG.info("Parsing Debian config...\n%s", data)
    nics = []    # list of NetworkDetails objects
    lo_dnsns = None    # nameservers set on the loopback stanza
    dnsns6 = {}    # nameservers set on the v6 halves, by NIC name
    dhcp_nics = {}    # interfaces with DHCP stanzas, by NIC name
    for lines_pair in _get_iface_blocks(data):
        iface = IFACE_TEMPLATE.copy()
        for lines, use_proxy in zip(lines_pair, (False, True)):
            for line in lines:
                for field, value in _get_field(line):
                    if use_proxy:
                        if field == DNSNS and value != "None":
                            dnsns6.setdefault(iface[NAME], []).extend(
                                DETAIL_PREPROCESS[DNSNS](value))
                        field = V6_PROXY.get(field)
                        if not field:
                            continue
                    func = DETAIL_PREPROCESS.get(field, lambda value: value)
                    iface[field] = func(value) if value != "None" else None
        if LOOPBACK.match(lines_pair[0][0]):
            # Proxmox VE puts the nameservers on the loopback stanza,
            # they apply to every NIC without nameservers of its own.
            lo_dnsns = iface[DNSNS] or lo_dnsns
            continue
        ip_versions = [_get_dhcp_version(lines[0]) if lines else None
                       for lines in lines_pair]
        if any(ip_versions):
            name = IFACE_STANZA.match(lines_pair[0][0]).group("name")
            nic = dhcp_nics.setdefault(name, network_model.NetworkDetails(
                **dict(IFACE_TEMPLATE, name=name, mac=iface[MAC]), dhcp={}))
            # The nameservers of a v6 half already belong to the static one
            for ip_version, nameservers in zip(ip_versions,
                                               (iface[DNSNS], None)):
                if ip_version:
                    nic.dhcp[ip_version] = nameservers or []
            if ip_versions[0] and not (iface[ADDRESS] or iface[ADDRESS6]):
                continue
        _add_nic(iface, nics)

    nics = _add_dhcp(nics, dhcp_nics)
    if lo_dnsns:
        nics = [nic if nic.dnsnameservers else
                nic._replace(dnsnameservers=lo_dnsns) for nic in nics]
    return [nic if nic.name not in dnsns6 else
            nic._replace(dnsnameservers=list(dict.fromkeys(
                (nic.dnsnameservers or []) + dnsns6[nic.name])))
            for nic in nics]
