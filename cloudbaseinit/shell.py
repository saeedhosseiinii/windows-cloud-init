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

import sys

from oslo_log import log as oslo_logging

from cloudbaseinit import conf as cloudbaseinit_conf
from cloudbaseinit import init
from cloudbaseinit import instance
from cloudbaseinit.osutils import factory as osutils_factory
from cloudbaseinit.utils import log as logging

CONF = cloudbaseinit_conf.CONF

LOG = oslo_logging.getLogger(__name__)

RESET_ARGUMENT = "--reset"


def main():
    # Not an option of the configuration, it would reset the state every time
    args = [arg for arg in sys.argv[1:] if arg != RESET_ARGUMENT]
    CONF(args)
    logging.setup('cloudbaseinit')

    try:
        if RESET_ARGUMENT in sys.argv[1:]:
            instance.reset(osutils_factory.get_os_utils())
            return
        init.InitManager().configure_host()
    except Exception as exc:
        LOG.exception(exc)
        raise


if __name__ == "__main__":
    main()
