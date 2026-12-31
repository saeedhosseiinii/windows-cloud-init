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

import re

from oslo_log import log as oslo_logging
import yaml

from cloudbaseinit import conf as cloudbaseinit_conf
from cloudbaseinit.osutils import factory as osutils_factory
from cloudbaseinit.plugins.common import base
from cloudbaseinit.utils import hostname

CONF = cloudbaseinit_conf.CONF
LOG = oslo_logging.getLogger(__name__)


class SetHostNamePlugin(base.BasePlugin):
    @staticmethod
    def _get_user_data_host_name(service):
        """The "hostname" of a cloud-config that is not a template.

        Everything that is not clear is left to the user data plugin, which
        runs later.
        """
        if not CONF.process_userdata or (
                CONF.cloud_config_plugins and
                'hostname' not in CONF.cloud_config_plugins):
            return None

        try:
            user_data = service.get_decoded_user_data()
            if not user_data or not user_data.startswith(b'#cloud-config'):
                return None
            cloud_config = yaml.safe_load(user_data)
            if 'set_hostname' in cloud_config:
                return None
            host_name = cloud_config.get('hostname')
            if re.match(r'[a-z0-9][a-z0-9.-]*\Z', host_name, re.IGNORECASE):
                return host_name
        except Exception as ex:
            LOG.debug('No host name found in the user data: %s',
                      type(ex).__name__)

    def execute(self, service, shared_data):
        osutils = osutils_factory.get_os_utils()
        metadata_host_name = service.get_host_name()
        if not metadata_host_name and CONF.host_name_from_user_data:
            metadata_host_name = self._get_user_data_host_name(service)

        if not metadata_host_name:
            LOG.debug('Hostname not found in metadata')
            return base.PLUGIN_EXECUTION_DONE, False

        (_, reboot_required) = hostname.set_hostname(
            osutils, metadata_host_name)

        if osutils.is_setup_in_progress():
            # The last phase of the setup of Windows 11 gives the system a
            # random name, so the service has to check the name once more
            return base.PLUGIN_EXECUTE_ON_NEXT_BOOT, reboot_required

        return base.PLUGIN_EXECUTION_DONE, reboot_required
