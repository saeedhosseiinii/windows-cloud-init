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
import unittest
import unittest.mock as mock

from cloudbaseinit import exception
from cloudbaseinit import shell
from cloudbaseinit.tests import testutils


@mock.patch("cloudbaseinit.shell.logging.setup")
@mock.patch("cloudbaseinit.shell.CONF")
@mock.patch("cloudbaseinit.shell.osutils_factory.get_os_utils")
@mock.patch("cloudbaseinit.shell.instance.reset")
@mock.patch("cloudbaseinit.shell.init.InitManager")
class TestShell(unittest.TestCase):

    @mock.patch("sys.argv", ["cloudbase-init", "--config-file", "a.conf"])
    def test_main(self, mock_init_manager, mock_reset, mock_get_os_utils,
                  mock_conf, _):
        shell.main()
        mock_conf.assert_called_once_with(["--config-file", "a.conf"])
        mock_init_manager.return_value.configure_host.assert_called_once_with()
        mock_reset.assert_not_called()

    @mock.patch("sys.argv",
                ["cloudbase-init", "--config-file", "a.conf", "--reset"])
    def test_main_reset(self, mock_init_manager, mock_reset,
                        mock_get_os_utils, mock_conf, _):
        shell.main()
        mock_conf.assert_called_once_with(["--config-file", "a.conf"])
        mock_reset.assert_called_once_with(mock_get_os_utils.return_value)
        mock_init_manager.assert_not_called()

    @mock.patch("cloudbaseinit.shell.status.show", return_value=1)
    @mock.patch("sys.argv",
                ["cloudbase-init", "--config-file", "a.conf", "--status"])
    def test_main_status(self, mock_show, mock_init_manager, mock_reset,
                         mock_get_os_utils, mock_conf, mock_setup):
        with self.assertRaises(SystemExit) as result:
            shell.main()
        self.assertEqual(1, result.exception.code)
        mock_conf.assert_called_once_with(["--config-file", "a.conf"])
        mock_setup.assert_not_called()
        mock_init_manager.assert_not_called()

    @mock.patch("cloudbaseinit.shell.status.show",
                side_effect=exception.CloudbaseInitException("fake error"))
    @mock.patch("sys.argv", ["cloudbase-init", "--status"])
    def test_main_status_fails(self, *_):
        with contextlib.redirect_stderr(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as result:
                shell.main()
        self.assertEqual(2, result.exception.code)
        self.assertEqual("fake error\n", output.getvalue())

    @mock.patch("sys.argv", ["cloudbase-init"])
    def test_main_fails(self, mock_init_manager, *_):
        manager = mock_init_manager.return_value
        manager.configure_host.side_effect = error = ValueError("fake")
        with testutils.LogSnatcher("cloudbaseinit.shell"):
            self.assertRaises(ValueError, shell.main)
        self.assertEqual(
            [mock.call.fail(error)], manager.status.mock_calls)
