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

from cloudbaseinit.plugins.common import base
from cloudbaseinit.plugins.common import sshpublickeys
from cloudbaseinit.tests.metadata import fake_json_response
from cloudbaseinit.tests import testutils


class SetUserSSHPublicKeysPluginTests(unittest.TestCase):

    def setUp(self):
        self._set_ssh_keys_plugin = sshpublickeys.SetUserSSHPublicKeysPlugin()
        self.fake_data = fake_json_response.get_fake_metadata_json(
            '2013-04-04')

    @testutils.ConfPatcher('username', 'fake_username')
    @mock.patch('cloudbaseinit.osutils.factory.get_os_utils')
    @mock.patch('cloudbaseinit.plugins.common.sshutils.set_public_keys')
    def _test_execute(self, mock_set_public_keys, mock_get_os_utils,
                      metadata_username, expected_username):
        mock_service = mock.MagicMock()
        mock_service.get_public_keys.return_value = self.fake_data
        mock_service.get_admin_username.return_value = metadata_username

        response = self._set_ssh_keys_plugin.execute(mock_service, {})

        mock_set_public_keys.assert_called_once_with(
            expected_username, self.fake_data, mock_get_os_utils.return_value)
        self.assertEqual((base.PLUGIN_EXECUTION_DONE, False), response)

    def test_execute(self):
        self._test_execute(metadata_username=None,
                           expected_username='fake_username')

    def test_no_public_keys(self):
        mock_service = mock.Mock()
        mock_service.get_public_keys.return_value = None

        with testutils.LogSnatcher('cloudbaseinit.plugins.common.'
                                   'sshpublickeys') as snatcher:
            self._set_ssh_keys_plugin.execute(mock_service, {})

        expected_logging = ['Public keys not found in metadata']
        self.assertEqual(expected_logging, snatcher.output)

    def test_execute_with_user_provided_by_metadata(self):
        self._test_execute(metadata_username='metadata_username',
                           expected_username='metadata_username')
