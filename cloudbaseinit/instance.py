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

import binascii
import hashlib
import json
import os

from oslo_log import log as oslo_logging

from cloudbaseinit import conf as cloudbaseinit_conf
from cloudbaseinit import constant
from cloudbaseinit.metadata.services import base as services_base
from cloudbaseinit.plugins.common import networkconfig

CONF = cloudbaseinit_conf.CONF
LOG = oslo_logging.getLogger(__name__)

INSTANCE_CONFIG_NAME = "Instance"
FINGERPRINT_ITERATIONS = 200000


def _get_metadata(getter):
    try:
        return getter()
    except services_base.NotExistingMetadataException:
        return None


def _get_fingerprint(service, salt):
    """Hash everything in the metadata that is not network configuration.

    The hash is slow and salted, because the data can contain a password and
    the registry can be read by all the users.
    """
    user_data = _get_metadata(service.get_user_data) or b""
    if isinstance(user_data, str):
        user_data = user_data.encode()
    # A password that can be updated is not bound to the instance id, and
    # some services provide it only once
    password = (None if service.can_update_password else
                _get_metadata(service.get_admin_password))
    # Some services return the keys in a random order
    public_keys = sorted(
        str(key) for key in _get_metadata(service.get_public_keys) or [])
    metadata = json.dumps(
        [_get_metadata(service.get_host_name),
         _get_metadata(service.get_admin_username), password, public_keys],
        default=str).encode()
    data = b"%d:%s%s" % (len(metadata), metadata, user_data)
    return hashlib.pbkdf2_hmac(
        "sha256", data, binascii.unhexlify(salt),
        FINGERPRINT_ITERATIONS).hex()


def get_instance_id(osutils, service):
    """Get the id under which the state of this instance is saved.

    It is the instance id of the metadata, unless only the network
    configuration changed together with it. Proxmox VE, for example, uses a
    hash of the user data and the network configuration as instance id. The
    first id is used in this case, so only the network configuration is
    applied again.
    """
    metadata_id = service.get_instance_id()
    if (CONF.network_config_update !=
            constant.NETWORK_CONFIG_UPDATE_ON_CHANGE or not metadata_id):
        return metadata_id
    metadata_id = str(metadata_id)

    saved_instance = osutils.get_config_value(INSTANCE_CONFIG_NAME)
    saved_instance = json.loads(saved_instance) if saved_instance else {}
    if saved_instance.get("metadata_id") == metadata_id:
        return saved_instance["instance_id"]

    machine_uuid = osutils.get_machine_uuid()
    if not machine_uuid:
        LOG.warning("The machine has no valid UUID, it is not possible to "
                    "tell if a new instance id is a new instance")
        return metadata_id

    salt = saved_instance.get("salt") or os.urandom(16).hex()
    fingerprint = _get_fingerprint(service, salt)
    instance_id = metadata_id
    if (saved_instance.get("machine_uuid") == machine_uuid and
            saved_instance.get("fingerprint") == fingerprint):
        instance_id = saved_instance["instance_id"]
        LOG.info("Only the network configuration changed with the new "
                 "instance id %(new_id)s, the state of %(id)s is used",
                 {"new_id": metadata_id, "id": instance_id})
    elif saved_instance:
        # The id is not always new, a metadata change can also be reverted
        LOG.info("New instance: %s", metadata_id)
        network_config = None
        if ((CONF.network_apply_dhcp or
                CONF.network_remove_missing_ip_version) and
                saved_instance.get("machine_uuid") == machine_uuid):
            # These options are only for the first boot of a machine. Later,
            # only what this program configured can be changed
            network_config = osutils.get_config_value(
                networkconfig.APPLIED_CONFIG_NAME,
                saved_instance["instance_id"])
        osutils.delete_config_section(metadata_id)
        if network_config:
            osutils.set_config_value(
                networkconfig.APPLIED_CONFIG_NAME, network_config,
                metadata_id)

    osutils.set_config_value(INSTANCE_CONFIG_NAME, json.dumps({
        "metadata_id": metadata_id, "instance_id": instance_id,
        "machine_uuid": machine_uuid, "salt": salt,
        "fingerprint": fingerprint}))
    return instance_id


def reset(osutils):
    """Remove the saved state, so the next execution is a first one."""
    osutils.delete_all_config()
    LOG.info("The saved state was removed. All the plugins are executed on "
             "the next start of Cloudbase-Init")
