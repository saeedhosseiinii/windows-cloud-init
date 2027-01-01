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
from cloudbaseinit import exception
from cloudbaseinit import init
from cloudbaseinit import instance
from cloudbaseinit.osutils import factory as osutils_factory
from cloudbaseinit import status
from cloudbaseinit.utils import log as logging

CONF = cloudbaseinit_conf.CONF

LOG = oslo_logging.getLogger(__name__)

RESET_ARGUMENT = "--reset"
STATUS_ARGUMENT = "--status"


def main():
    # Not options of the configuration, they would be used every time
    args = [arg for arg in sys.argv[1:]
            if arg not in (RESET_ARGUMENT, STATUS_ARGUMENT)]
    CONF(args)
    if STATUS_ARGUMENT in sys.argv[1:]:
        # Without the log, the service can have the file open
        try:
            sys.exit(status.show())
        except exception.CloudbaseInitException as exc:
            print(exc, file=sys.stderr)
            sys.exit(2)
    logging.setup('cloudbaseinit')

    try:
        if RESET_ARGUMENT in sys.argv[1:]:
            instance.reset(osutils_factory.get_os_utils())
            return
        manager = init.InitManager()
        try:
            manager.configure_host()
        except Exception as exc:
            manager.status.fail(exc)
            raise
    except Exception as exc:
        LOG.exception(exc)
        raise


if __name__ == "__main__":
    main()
