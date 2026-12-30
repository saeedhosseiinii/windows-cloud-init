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

import unittest
import unittest.mock as mock

from cloudbaseinit import shell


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
