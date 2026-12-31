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

PLUGIN_EXECUTION_DONE = 1
PLUGIN_EXECUTE_ON_NEXT_BOOT = 2
PLUGIN_EXECUTION_INTERRUPTED = 3

PLUGIN_STAGE_PRE_NETWORKING = "PRE_NETWORKING"
PLUGIN_STAGE_PRE_METADATA_DISCOVERY = "PRE_METADATA_DISCOVERY"
PLUGIN_STAGE_MAIN = "MAIN"


class BasePlugin(object):
    execution_stage = PLUGIN_STAGE_MAIN

    def get_name(self):
        return self.__class__.__name__

    def get_os_requirements(self):
        return None, None

    def execute(self, service, shared_data):
        pass

    def is_update_enabled(self):
        """Check if `update` is called on the boots after the execution."""
        return False

    def update(self, service, shared_data):
        """Apply what changed in the metadata since the last execution.

        :return: True if a reboot is required.
        """
        return False
