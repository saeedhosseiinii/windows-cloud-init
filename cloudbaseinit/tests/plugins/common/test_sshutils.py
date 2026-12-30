# Copyright 2026 Cloudbase Solutions Srl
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

import os
import unittest
import unittest.mock as mock

from cloudbaseinit import exception
from cloudbaseinit.plugins.common import sshutils
from cloudbaseinit.tests import testutils


class SSHUtilsTests(unittest.TestCase):

    def setUp(self):
        tempdir = testutils.create_tempdir()
        self._program_data = tempdir.__enter__()
        self.addCleanup(tempdir.__exit__, None, None, None)
        env_patcher = mock.patch.dict('os.environ',
                                      {'ProgramData': self._program_data})
        env_patcher.start()
        self.addCleanup(env_patcher.stop)

        self._user_home = os.path.join(self._program_data, 'home')
        self._user_keys_path = os.path.join(self._user_home, '.ssh',
                                            'authorized_keys')
        self._ssh_dir = os.path.join(self._program_data, 'ssh')
        self._admin_keys_path = os.path.join(
            self._ssh_dir, 'administrators_authorized_keys')
        self._osutils = mock.Mock()
        self._osutils.get_user_home.return_value = self._user_home
        self._osutils.is_local_admin.return_value = True

    def _set_public_keys(self, public_keys):
        sshutils.set_public_keys('fake user', public_keys, self._osutils)

    def _assert_file(self, path, expected_content):
        with open(path, 'rb') as stream:
            self.assertEqual(expected_content, stream.read())

    def _assert_user_keys(self, expected_content):
        self._assert_file(
            self._user_keys_path,
            expected_content.replace(b'\n', os.linesep.encode()))

    def test_set_public_keys_not_admin(self):
        self._osutils.is_local_admin.return_value = False

        self._set_public_keys(['key1', 'key2'])

        self._osutils.get_user_home.assert_called_once_with('fake user')
        self._osutils.is_local_admin.assert_called_once_with('fake user')
        self._assert_user_keys(b'key1\nkey2\n')
        self.assertFalse(os.path.exists(self._ssh_dir))

    def test_set_public_keys_text(self):
        for public_keys, expected_content in (
                ('ssh-rsa key1', b'ssh-rsa key1\n'),
                ('ssh-rsa key1\nssh-rsa key2\n',
                 b'ssh-rsa key1\nssh-rsa key2\n')):
            self._set_public_keys(public_keys)

            self._assert_user_keys(expected_content)
            self._assert_file(self._admin_keys_path, expected_content)

    def test_set_public_keys_admin(self):
        self._set_public_keys(['key1', 'key2'])

        self._assert_user_keys(b'key1\nkey2\n')
        self._assert_file(self._admin_keys_path, b'key1\nkey2\n')
        self.assertEqual(
            [mock.call(self._ssh_dir), mock.call(self._admin_keys_path)],
            self._osutils.set_path_admin_acls.call_args_list)

    def test_set_public_keys_admin_keeps_existing_keys(self):
        os.makedirs(self._ssh_dir)
        for content, expected_content in (
                (b'# \xe9\r\nkey1\r\n', b'# \xe9\r\nkey1\r\nkey2\n'),
                (b'key3\nkey1', b'key3\nkey1\nkey2\n'),
                (b'key2\nkey1\n', b'key2\nkey1\n')):
            with open(self._admin_keys_path, 'wb') as stream:
                stream.write(content)
            self._osutils.set_path_admin_acls.reset_mock()

            self._set_public_keys(['key1', 'key2 ', 'key2'])

            self._assert_file(self._admin_keys_path, expected_content)
            self._osutils.set_path_admin_acls.assert_called_once_with(
                self._admin_keys_path)

    def test_set_public_keys_admin_no_profile(self):
        self._osutils.get_user_home.side_effect = OSError

        self.assertRaises(OSError, self._set_public_keys, ['key1'])

        self._assert_file(self._admin_keys_path, b'key1\n')

    def test_set_public_keys_no_user(self):
        self._osutils.get_user_home.return_value = None
        self._osutils.is_local_admin.return_value = False

        self.assertRaises(exception.CloudbaseInitException,
                          self._set_public_keys, ['key1'])

        self.assertFalse(os.path.exists(self._ssh_dir))
