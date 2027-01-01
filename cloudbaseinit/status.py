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

import datetime
import json
import os

from oslo_log import log as oslo_logging

from cloudbaseinit import conf as cloudbaseinit_conf
from cloudbaseinit import exception
from cloudbaseinit.utils import retry_decorator
from cloudbaseinit import version

CONF = cloudbaseinit_conf.CONF
LOG = oslo_logging.getLogger(__name__)

NOT_STARTED = "not started"
RUNNING = "running"
RESTARTING = "restarting"
DONE = "done"
ERROR = "error"


def _get_time():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


class ExecutionStatus(object):
    """The result of an execution, for other programs.

    It is written to the file of the `status_file` option. A problem with the
    file never stops the execution.
    """

    def __init__(self):
        self._data = {
            "status": NOT_STARTED, "version": None, "start": None,
            "finish": None, "metadata_service": None,
            "reboot_required": False, "errors": []}

    def start(self):
        self._data.update(status=RUNNING, version=version.get_version(),
                          start=_get_time())
        self._write()

    def set_metadata_service(self, name):
        self._data["metadata_service"] = name
        self._write()

    def set_reboot_required(self):
        self._data["reboot_required"] = True

    def add_error(self, source, ex):
        # The text of the exception can contain metadata, like a password
        self._data["errors"].append("%s: %s" % (source, type(ex).__name__))

    def finish(self, restarting=False):
        status = ERROR if self._data["errors"] else DONE
        self._data.update(
            status=RESTARTING if restarting else status, finish=_get_time())
        self._write()

    def fail(self, ex):
        # The result does not change any more, for example if the service can
        # not be stopped at the end
        if not self._data["finish"]:
            self.add_error("cloudbase-init", ex)
            self.finish()

    @staticmethod
    @retry_decorator.retry_decorator(
        max_retry_count=30, inc_sleep_time=0.1, max_sleep_time=0.1,
        exceptions=PermissionError)
    def _replace(source, target):
        # Windows refuses it while another program reads the file
        os.replace(source, target)

    def _write(self):
        if not CONF.status_file:
            return
        # Another program must never read half of the file
        temp_path = CONF.status_file + ".tmp"
        try:
            with open(temp_path, "w", encoding="utf-8") as stream:
                json.dump(self._data, stream, indent=4)
            self._replace(temp_path, CONF.status_file)
        except OSError as ex:
            LOG.warning("Cannot write the status file: %s", ex)


def show():
    """Print the saved status, and return the exit code for it."""
    if not CONF.status_file:
        raise exception.CloudbaseInitException(
            'The option "status_file" is not set')
    try:
        with open(CONF.status_file, encoding="utf-8") as stream:
            data = json.load(stream)
        status, errors = data["status"], list(data.get("errors") or [])
    except FileNotFoundError:
        data, status, errors = {}, NOT_STARTED, []
    except (OSError, ValueError, LookupError, TypeError) as ex:
        raise exception.CloudbaseInitException(
            'Cannot read the status file: %r' % ex)

    print("status: %s" % status)
    for name in ("start", "finish", "metadata_service", "reboot_required"):
        if data.get(name):
            print("%s: %s" % (name, data[name]))
    for error in errors:
        print("error: %s" % error)
    return 1 if status == ERROR else 0
