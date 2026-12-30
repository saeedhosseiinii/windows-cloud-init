# Copyright 2016 Cloudbase Solutions Srl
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

from oslo_config import cfg

from cloudbaseinit import exception
from cloudbaseinit.plugins.common.userdataplugins.cloudconfigplugins import (
    users
)
from cloudbaseinit.tests import testutils

CONF = cfg.CONF
MODPATH = ("cloudbaseinit.plugins.common.userdataplugins."
           "cloudconfigplugins.users")


class UsersPluginTests(unittest.TestCase):

    def setUp(self):
        self.users_plugin = users.UsersPlugin()

    def test__get_groups(self):
        fake_data = {'groups': 'fake1, fake2', 'primary_group': 'fake3'}
        res = self.users_plugin._get_groups(fake_data)
        self.assertEqual(res, ['fake1', 'fake2', 'fake3'])

    def test__get_groups_text(self):
        for groups, expected in (('a,b', ['a', 'b']), ('a ,  b,', ['a', 'b']),
                                 ('a b', ['a b']), ('', []),
                                 (['a', 'b'], ['a', 'b'])):
            for key in ('groups', 'primary_group'):
                self.assertEqual(
                    expected, self.users_plugin._get_groups({key: groups}))

    def test__get_password_plain_text_passwd(self):
        mock_os_utils = mock.MagicMock()
        mock_os_utils.get_maximum_password_length.return_value = 10
        mock_os_utils.generate_random_password.return_value = 'random'
        for data, expected in (
                ({'plain_text_passwd': 'plain'}, 'plain'),
                ({'plain_text_passwd': 123456}, '123456'),
                ({'plain_text_passwd': 'plain', 'passwd': None}, 'plain'),
                ({'plain_text_passwd': 'plain', 'passwd': 'first'}, 'first'),
                ({'plain_text_passwd': None}, 'random')):
            self.assertEqual(
                expected, self.users_plugin._get_password(data, mock_os_utils))

    def test__get_password_plain_text_passwd_too_long(self):
        mock_os_utils = mock.MagicMock()
        mock_os_utils.get_maximum_password_length.return_value = 4
        with self.assertRaisesRegex(Exception, 'more than 4 characters'):
            self.users_plugin._get_password({'plain_text_passwd': 'plain'},
                                            mock_os_utils)

    @mock.patch(MODPATH + '.UsersPlugin._create_user_logon')
    @mock.patch('cloudbaseinit.plugins.common.sshutils.set_public_keys')
    def _test__create_user_existing(self, mock_set_ssh_keys, mock_user_logon,
                                    keep_existing_password, user_exists=True,
                                    password_data=None,
                                    expected_password=None):
        fake_user = {'name': 'fake_user', 'groups': 'test',
                     'ssh_authorized_keys': ['key']}
        fake_user.update(password_data or {})
        mock_os_utils = mock.MagicMock()
        mock_os_utils.get_maximum_password_length.return_value = 20
        mock_os_utils.generate_random_password.return_value = 'random'
        mock_os_utils.user_exists.return_value = user_exists

        with testutils.ConfPatcher('change_only_provided_settings',
                                   keep_existing_password):
            self.users_plugin._create_user(fake_user, mock_os_utils)

        set_password = (mock_os_utils.set_user_password if user_exists else
                        mock_os_utils.create_user)
        if expected_password:
            set_password.assert_called_once_with(
                'fake_user', expected_password)
            mock_user_logon.assert_called_once_with(
                'fake_user', expected_password, mock_os_utils)
        else:
            set_password.assert_not_called()
            mock_user_logon.assert_not_called()
        mock_os_utils.set_user_info.assert_called_once_with(
            'fake_user', full_name=None, expire_interval=None, disabled=False)
        mock_os_utils.add_user_to_local_group.assert_called_once_with(
            'fake_user', 'test')
        mock_set_ssh_keys.assert_called_once_with(
            'fake_user', ['key'], mock_os_utils)

    def test__create_user_existing(self):
        self._test__create_user_existing(
            keep_existing_password=False, expected_password='random')

    def test__create_user_existing_keep_password(self):
        self._test__create_user_existing(keep_existing_password=True)

    def test__create_user_existing_keep_password_provided(self):
        for key in ('passwd', 'plain_text_passwd'):
            self._test__create_user_existing(
                keep_existing_password=True, password_data={key: 'Passw0rd'},
                expected_password='Passw0rd')

    def test__create_user_new_keep_password(self):
        self._test__create_user_existing(
            keep_existing_password=True, user_exists=False,
            expected_password='random')

    def test__get_password(self):
        fake_password = 'Passw0rd'
        fake_data = {"passwd": fake_password}
        mock_os_utils = mock.MagicMock()
        mock_os_utils.get_maximum_password_length.return_value = 10
        res = self.users_plugin._get_password(fake_data, mock_os_utils)
        self.assertEqual(res, fake_password)

    def test__get_expire_interval(self):
        fake_data = {"expiredate": '2020-01-01'}
        res = self.users_plugin._get_expire_interval(fake_data)
        self.assertEqual(res, 1577836800)

    @mock.patch(MODPATH + '.UsersPlugin._get_password')
    @mock.patch(MODPATH + '.UsersPlugin._create_user_logon')
    @mock.patch('cloudbaseinit.plugins.common.sshutils.set_public_keys')
    def test__create_user(self, mock_set_ssh_keys, mock_user_logon,
                          mock_get_pass):
        fake_user = {
            'name': 'fake_user',
            'gecos': 'fake user',
            'primary_group': 'Users',
            'groups': 'test',
            'ssh_authorized_keys': ["test2", "test1"],
            'inactive': False,
            'expiredate': '3020-09-01',
            'passwd': 'Passw0rd'
        }
        mock_get_pass.return_value = 'fake_pass'
        mock_os_utils = mock.MagicMock()
        mock_os_utils.user_exists.return_value = False

        res = self.users_plugin._create_user(fake_user, mock_os_utils)
        self.assertEqual(res, None)
        mock_os_utils.create_user.assert_called_with('fake_user', 'fake_pass')
        mock_os_utils.set_user_info.assert_called_with(
            'fake_user', disabled=False, expire_interval=33155827200.0,
            full_name='fake user')
        mock_os_utils.add_user_to_local_group.assert_called_with(
            'fake_user', 'Users')
        mock_set_ssh_keys.assert_called_with('fake_user', ['test2', 'test1'],
                                             mock_os_utils)
        mock_user_logon.assert_called_with('fake_user', 'fake_pass',
                                           mock_os_utils)
        mock_get_pass.assert_called_with(fake_user, mock_os_utils)

    @mock.patch(MODPATH + '.UsersPlugin._get_password')
    def test__create_user_inactive_with_create_home(self, mock_get_pass):
        fake_user = {
            'inactive': True,
            'expiredate': '3020-09-01',
            'no_create_home': False
        }
        mock_get_pass.return_value = 'fake_pass'
        mock_os_utils = mock.MagicMock()

        with self.assertRaises(exception.CloudbaseInitException) as cm:
            self.users_plugin._create_user(fake_user, mock_os_utils)
            expected = ("The user is required to be enabled if public_keys "
                        "or create_home are set")
            self.assertEqual(expected, str(cm.exception))

    @mock.patch(MODPATH + '.UsersPlugin._create_user_logon')
    def test__create_user_inactive_no_create_home(self, mock_user_logon):
        fake_user = {
            'name': 'fake_user',
            'inactive': True,
            'no_create_home': True,
            'passwd': 'Passw0rd'
        }
        mock_os_utils = mock.MagicMock()
        mock_os_utils.get_maximum_password_length.return_value = 20
        mock_os_utils.user_exists.return_value = False

        self.users_plugin._create_user(fake_user, mock_os_utils)

        mock_os_utils.create_user.assert_called_once_with('fake_user',
                                                          'Passw0rd')
        mock_os_utils.set_user_info.assert_called_once_with(
            'fake_user', full_name=None, expire_interval=None, disabled=True)
        self.assertFalse(mock_user_logon.called)

    @mock.patch(MODPATH + '.UsersPlugin._create_user')
    @mock.patch('cloudbaseinit.osutils.factory.get_os_utils')
    def test_process_user(self, mock_get_os_utils, mock_create_user):
        fake_data = [
            {
                'name': 'fake_user',
                'gecos': 'fake user name',
                'primary_group': 'Users',
                'groups': 'test',
                'ssh_authorized_keys': ["test2", "test1"],
                'inactive': False,
                'expiredate': '2020-09-01',
                'passwd': 'Passw0rd'
            }
        ]
        with testutils.LogSnatcher(MODPATH) as snatcher:
            res = self.users_plugin.process(fake_data)
        self.assertEqual([], snatcher.output)
        self.assertEqual(res, False)
