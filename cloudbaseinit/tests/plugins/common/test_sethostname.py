# Copyright 2013 Cloudbase Solutions Srl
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

import unittest
import unittest.mock as mock

from cloudbaseinit import init
from cloudbaseinit.plugins.common import base
from cloudbaseinit.plugins.common import sethostname
from cloudbaseinit.plugins.common.userdataplugins.cloudconfigplugins import (
    set_hostname
)
from cloudbaseinit.tests import testutils


class SetHostNamePluginPluginTests(unittest.TestCase):

    def setUp(self):
        self._sethostname_plugin = sethostname.SetHostNamePlugin()

    @testutils.ConfPatcher('netbios_host_name_compatibility', True)
    @mock.patch('cloudbaseinit.osutils.factory.get_os_utils')
    @mock.patch('cloudbaseinit.utils.hostname.set_hostname')
    def _test_execute(self, mock_set_hostname, mock_get_os_utils,
                      hostname_exists=False, setup_in_progress=False):
        new_hostname = 'hostname'
        shared_data = 'fake_shared_data'
        mock_osutils = mock_get_os_utils.return_value
        mock_osutils.is_setup_in_progress.return_value = setup_in_progress
        mock_service = mock.MagicMock()
        if hostname_exists:
            mock_service.get_host_name.return_value = new_hostname
        else:
            mock_service.get_host_name.return_value = None
        mock_set_hostname.return_value = (new_hostname, True)

        response = self._sethostname_plugin.execute(mock_service, shared_data)

        mock_service.get_host_name.assert_called_once_with()

        if hostname_exists:
            mock_set_hostname.assert_called_once_with(
                mock_osutils, new_hostname)
        else:
            self.assertFalse(mock_set_hostname.called)

        status = (base.PLUGIN_EXECUTE_ON_NEXT_BOOT if setup_in_progress
                  else base.PLUGIN_EXECUTION_DONE)
        self.assertEqual((status, hostname_exists), response)

    def test_execute_new_hostname(self):
        self._test_execute(hostname_exists=True)

    def test_execute_during_setup(self):
        self._test_execute(hostname_exists=True, setup_in_progress=True)

    @mock.patch('platform.node')
    @mock.patch('cloudbaseinit.osutils.factory.get_os_utils')
    def test_user_data_name_wins(self, mock_get_os_utils, mock_node):
        config = {}
        names = []
        osutils = mock_get_os_utils.return_value
        osutils.get_config_value.side_effect = (
            lambda name, section: config.get((section, name)))
        osutils.set_config_value.side_effect = (
            lambda name, value, section: config.update(
                {(section, name): value}))
        osutils.set_host_name.side_effect = (
            lambda name: names.append(name) or True)
        mock_node.side_effect = lambda: names[-1] if names else 'template'
        service = mock.Mock()
        service.get_host_name.return_value = 'metadata'
        manager = init.InitManager()

        def run():
            return manager._exec_plugin(
                osutils, service, self._sethostname_plugin, 'instance', {})

        osutils.is_setup_in_progress.return_value = True
        self.assertEqual((True, True), run())

        osutils.is_setup_in_progress.return_value = False
        names.append('DESKTOP-1')
        self.assertEqual((True, True), run())
        self.assertEqual('metadata', names[-1])

        set_hostname.SetHostnamePlugin().process('user-data')
        self.assertEqual((True, None), run())
        self.assertEqual('user-data', names[-1])

    def test_execute_no_hostname(self):
        self._test_execute(hostname_exists=False)

    @mock.patch('cloudbaseinit.osutils.factory.get_os_utils')
    @mock.patch('cloudbaseinit.utils.hostname.set_hostname')
    def _test_user_data(self, user_data, expected_host_name,
                        mock_set_hostname, mock_get_os_utils):
        mock_service = mock.Mock()
        mock_service.get_host_name.return_value = None
        if isinstance(user_data, Exception):
            mock_service.get_decoded_user_data.side_effect = user_data
        else:
            mock_service.get_decoded_user_data.return_value = user_data
        mock_set_hostname.return_value = (expected_host_name, True)
        mock_get_os_utils.return_value.is_setup_in_progress.return_value = (
            False)

        response = self._sethostname_plugin.execute(mock_service, {})

        if expected_host_name:
            mock_set_hostname.assert_called_once_with(
                mock_get_os_utils.return_value, expected_host_name)
        else:
            mock_set_hostname.assert_not_called()
        self.assertEqual(
            (base.PLUGIN_EXECUTION_DONE, bool(expected_host_name)), response)

    def test_user_data_not_used_by_default(self):
        self._test_user_data(b'#cloud-config\nhostname: server1\n', None)

    @testutils.ConfPatcher('host_name_from_user_data', True)
    def test_user_data(self):
        for user_data, expected_host_name in (
                (b'#cloud-config\nhostname: server1\nusers:\n  - default\n',
                 'server1'),
                (b'#cloud-config\nhostname: "server1.example.org"\n',
                 'server1.example.org'),
                (b'#cloud-config\nfqdn: server1.example.org\n', None),
                (b'#cloud-config\nhostname: 123\n', None),
                (b'#cloud-config\nhostname: ""\n', None),
                (b'#cloud-config\nhostname: "{{ v1.name }}"\n', None),
                (b'#cloud-config\nhostname: {{ v1.name }}\n', None),
                (b'#cloud-config\nhostname: a\nset_hostname: b\n', None),
                (b'#cloud-config\n- hostname\n', None),
                (b'#cloud-config\n', None),
                (b'#cloud-config\nhostname: [\n', None),
                (b'## template: jinja\n#cloud-config\nhostname: a\n', None),
                (b'Content-Type: multipart/mixed; boundary="B"\n\n--B\n'
                 b'Content-Type: text/cloud-config\n\n#cloud-config\n'
                 b'hostname: a\n--B--\n', None),
                (b'#ps1\nhostname: a\n', None),
                (b'', None),
                (None, None),
                (OSError(), None)):
            with self.subTest(user_data=user_data):
                self._test_user_data(user_data, expected_host_name)

    @testutils.ConfPatcher('host_name_from_user_data', True)
    def test_user_data_not_executed(self):
        for option, value in (('process_userdata', False),
                              ('cloud_config_plugins', ['users'])):
            with testutils.ConfPatcher(option, value):
                self._test_user_data(
                    b'#cloud-config\nhostname: server1\n', None)
