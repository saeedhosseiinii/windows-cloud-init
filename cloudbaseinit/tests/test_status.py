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

import contextlib
import io
import json
import os
import tempfile
import unittest
import unittest.mock as mock

from cloudbaseinit import exception
from cloudbaseinit import init
from cloudbaseinit.plugins.common import base
from cloudbaseinit import status
from cloudbaseinit.tests import testutils


class TestStatus(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self._folder = folder.name
        self._path = os.path.join(self._folder, "status.json")
        self._set_option("status_file", self._path)
        patcher = mock.patch("cloudbaseinit.version.get_version",
                             return_value="1.2.3")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _set_option(self, name, value):
        patcher = testutils.ConfPatcher(name, value)
        patcher.__enter__()
        self.addCleanup(patcher.__exit__, None, None, None)

    def _read(self):
        with open(self._path) as stream:
            return json.load(stream)

    def _show(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            exit_code = status.show()
        return exit_code, output.getvalue()

    def _configure_host(self, plugin, service=True, osutils=None):
        """Execute one plugin, return the status that it could read"""
        execute = plugin.execute.side_effect
        during = []

        def _execute(*args):
            during.append(self._read())
            return execute(*args)

        plugin.execute.side_effect = _execute
        plugin.get_name.return_value = "FakePlugin"
        plugin.get_os_requirements.return_value = (None, None)
        plugin.is_update_enabled.return_value = False
        fake_service = mock.Mock()
        fake_service.get_name.return_value = "FakeService"
        fake_service.get_instance_id.return_value = "secret id"
        with mock.patch.multiple(
                "cloudbaseinit.init",
                osutils_factory=mock.DEFAULT, plugins_factory=mock.DEFAULT,
                metadata_factory=mock.DEFAULT) as mocks:
            osutils = osutils or mock.Mock()
            osutils.get_config_value.return_value = None
            # Only called if the tests run on Windows
            osutils.reset_service_password.return_value = None
            mocks["osutils_factory"].get_os_utils.return_value = osutils
            mocks["plugins_factory"].load_plugins.side_effect = (
                lambda stage: [plugin]
                if stage == base.PLUGIN_STAGE_MAIN else [])
            get_service = mocks["metadata_factory"].get_metadata_service
            get_service.return_value = fake_service
            if not service:
                get_service.side_effect = (
                    exception.MetadataNotFoundException)
            with testutils.LogSnatcher("cloudbaseinit.init"):
                init.InitManager().configure_host()
        return during

    def _get_plugin(self, result=(base.PLUGIN_EXECUTION_DONE, False)):
        plugin = mock.Mock()
        plugin.execute.side_effect = lambda *_: result
        return plugin

    @mock.patch("time.sleep")
    def test_file_is_read_by_another_program(self, mock_sleep):
        replace = os.replace
        results = iter([None, None] + [PermissionError] * 10 + [None])

        def _replace(*args):
            result = next(results)
            if result:
                raise result
            replace(*args)

        with mock.patch("os.replace", side_effect=_replace):
            self._configure_host(self._get_plugin())
        self.assertEqual("done", self._read()["status"])
        # Many short waits: a program that reads the file all the time must not
        # keep the old status in it
        self.assertEqual([mock.call(0.1)] * 10, mock_sleep.mock_calls)

    @mock.patch("time.sleep")
    def test_folder_is_not_writable(self, mock_sleep):
        # The start of the system must not wait for it
        with mock.patch("cloudbaseinit.status.open", create=True,
                        side_effect=PermissionError):
            with testutils.LogSnatcher("cloudbaseinit.status") as snatcher:
                status.ExecutionStatus().start()
        self.assertIn("Cannot write the status file", snatcher.output[0])
        mock_sleep.assert_not_called()

    @mock.patch("time.sleep")
    def test_file_stays_locked(self, _):
        execution = status.ExecutionStatus()
        with mock.patch("os.replace", side_effect=PermissionError):
            with testutils.LogSnatcher("cloudbaseinit.status") as snatcher:
                execution.start()
        self.assertIn("Cannot write the status file", snatcher.output[-1])

    def test_done(self):
        during, = self._configure_host(self._get_plugin())
        self.assertEqual("running", during["status"])
        self.assertEqual("FakeService", during["metadata_service"])
        self.assertEqual("1.2.3", during["version"])
        self.assertIsNone(during["finish"])

        data = self._read()
        self.assertEqual(
            ("done", [], False),
            (data["status"], data["errors"], data["reboot_required"]))
        self.assertLessEqual(data["start"], data["finish"])
        self.assertEqual(["status.json"], os.listdir(self._folder))
        # On Proxmox VE it is a hash of data that can have a password
        self.assertNotIn("secret id", str(data))

    def test_error_has_no_details(self):
        plugin = mock.Mock()
        plugin.execute.side_effect = mock.Mock(
            side_effect=ValueError("Passw0rd"))
        with mock.patch.object(init.LOG, "exception"):
            self._configure_host(plugin)
        data = self._read()
        self.assertEqual("error", data["status"])
        self.assertEqual(["FakePlugin: ValueError"], data["errors"])
        exit_code, output = self._show()
        self.assertEqual(1, exit_code)
        self.assertIn("status: error\n", output)
        self.assertIn("error: FakePlugin: ValueError\n", output)

    def test_update_error(self):
        plugin = mock.Mock()
        plugin.get_name.return_value = "FakePlugin"
        plugin.update.side_effect = ValueError
        osutils = mock.Mock()
        osutils.get_config_value.return_value = base.PLUGIN_EXECUTION_DONE
        manager = init.InitManager()
        with testutils.LogSnatcher("cloudbaseinit.init"):
            manager._exec_plugin(osutils, None, plugin, "id", {})
        manager.status.finish()
        self.assertEqual(["FakePlugin: ValueError"], self._read()["errors"])

    def test_restart(self):
        osutils = mock.Mock()
        during = []
        osutils.reboot.side_effect = lambda: during.append(self._read())
        self._configure_host(
            self._get_plugin((base.PLUGIN_EXECUTION_DONE, True)),
            osutils=osutils)
        self.assertEqual(("restarting", True), (
            during[0]["status"], during[0]["reboot_required"]))

    def test_restart_fails(self):
        osutils = mock.Mock()
        osutils.reboot.side_effect = OSError
        self._configure_host(
            self._get_plugin((base.PLUGIN_EXECUTION_DONE, True)),
            osutils=osutils)
        data = self._read()
        self.assertEqual(("error", ["reboot: OSError"]),
                         (data["status"], data["errors"]))

    def test_restart_not_allowed(self):
        self._set_option("allow_reboot", False)
        self._configure_host(
            self._get_plugin((base.PLUGIN_EXECUTION_DONE, True)))
        data = self._read()
        self.assertEqual(("done", True),
                         (data["status"], data["reboot_required"]))

    def test_restart_of_an_earlier_plugin(self):
        manager = init.InitManager()
        with testutils.LogSnatcher("cloudbaseinit.init"):
            for reboot_required in (True, False):
                plugin = self._get_plugin(
                    (base.PLUGIN_EXECUTION_DONE, reboot_required))
                manager._exec_plugin(mock.Mock(), None, plugin, None, {})
        manager.status.finish()
        self.assertTrue(self._read()["reboot_required"])

    def test_error_after_the_end(self):
        # For example if the service is not running and can not be stopped
        execution = status.ExecutionStatus()
        execution.start()
        execution.set_reboot_required()
        execution.finish()
        data = self._read()
        execution.fail(OSError())
        self.assertEqual(data, self._read())
        self.assertEqual(("done", True),
                         (data["status"], data["reboot_required"]))

    @testutils.ConfPatcher("reset_service_password", True)
    @mock.patch("sys.platform", "win32")
    @mock.patch("cloudbaseinit.osutils.factory.get_os_utils")
    def test_service_password_reset_fails(self, mock_get_os_utils):
        mock_get_os_utils.return_value.reset_service_password.side_effect = (
            OSError)
        manager = init.InitManager()
        self.assertRaises(OSError, manager.configure_host)
        manager.status.fail(OSError())
        data = self._read()
        self.assertEqual(("error", ["cloudbase-init: OSError"], "1.2.3"),
                         (data["status"], data["errors"], data["version"]))
        self.assertIsNotNone(data["start"])

    def test_finished_before_service_stops(self):
        osutils = mock.Mock()
        during = []
        osutils.terminate.side_effect = lambda: during.append(self._read())
        self._configure_host(self._get_plugin(), osutils=osutils)
        self.assertEqual("done", during[0]["status"])

    def test_no_metadata_service(self):
        self._configure_host(self._get_plugin(), service=False)
        data = self._read()
        self.assertEqual(("done", None),
                         (data["status"], data["metadata_service"]))

    def test_file_can_not_be_written(self):
        self._set_option("status_file",
                         os.path.join(self._folder, "missing", "a.json"))
        with testutils.LogSnatcher("cloudbaseinit.status") as snatcher:
            status.ExecutionStatus().start()
        self.assertIn("Cannot write the status file", snatcher.output[0])

    def test_option_not_set(self):
        self._set_option("status_file", None)
        with mock.patch("builtins.open") as mock_open:
            status.ExecutionStatus().start()
        mock_open.assert_not_called()
        self.assertRaises(exception.CloudbaseInitException, status.show)

    def test_show_without_errors(self):
        with open(self._path, "w") as stream:
            stream.write('{"status": "done", "errors": null}')
        with mock.patch("builtins.print"):
            self.assertEqual(0, status.show())

    def test_show_damaged_file(self):
        for text in ("", "{", "[]", "{}", '"text"',
                     '{"status": "done", "errors": 1}'):
            with open(self._path, "w") as stream:
                stream.write(text)
            self.assertRaises(exception.CloudbaseInitException, status.show)

    def test_show(self):
        self.assertEqual((0, "status: not started\n"), self._show())
        execution = status.ExecutionStatus()
        execution.start()
        exit_code, output = self._show()
        self.assertEqual(0, exit_code)
        self.assertTrue(output.startswith("status: running\nstart: "))
        execution.finish()
        self.assertTrue(self._show()[1].startswith("status: done\n"))
