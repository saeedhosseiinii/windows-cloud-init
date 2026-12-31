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

from cloudbaseinit import conf as cloudbaseinit_conf
from cloudbaseinit.plugins.common import base
from cloudbaseinit.plugins.common import constants
from cloudbaseinit.plugins.common import createuser
from cloudbaseinit.tests import testutils

CONF = cloudbaseinit_conf.CONF


class CreateUserPlugin(createuser.BaseCreateUserPlugin):

    def create_user(self, username, password, osutils):
        pass

    def post_create_user(self, username, password, osutils):
        pass


class CreateUserPluginTests(unittest.TestCase):

    def setUp(self):
        self._create_user = CreateUserPlugin()

    def test_get_password(self):
        password = "fake password"
        mock_osutils = mock.MagicMock()
        max_length = len(password)
        mock_osutils.generate_random_password.return_value = "*" * max_length
        with testutils.ConfPatcher('user_password_length', len(password)):
            response = self._create_user._get_password(mock_osutils)

        mock_osutils.generate_random_password.assert_called_once_with(
            max_length)
        self.assertEqual("*" * max_length, response)
        self.assertEqual(len(response), max_length)

    @testutils.ConfPatcher('groups', ['Admins'])
    @mock.patch('cloudbaseinit.osutils.factory.get_os_utils')
    @mock.patch('cloudbaseinit.plugins.common.createuser.'
                'BaseCreateUserPlugin._get_password')
    @mock.patch.object(CreateUserPlugin, 'create_user')
    @mock.patch.object(CreateUserPlugin, 'post_create_user')
    def _test_execute(self, mock_post_create_user, mock_create_user,
                      mock_get_password, mock_get_os_utils,
                      user_exists=False, group_adding_works=True,
                      rename_admin_user=False, rename_admin_taken=False):
        shared_data = {}
        mock_osutils = mock.MagicMock()
        mock_service = mock.MagicMock()
        mock_service.get_admin_username.return_value = CONF.username
        mock_get_password.return_value = 'password'
        mock_get_os_utils.return_value = mock_osutils
        mock_osutils.user_exists.return_value = user_exists
        if rename_admin_user:
            mock_osutils.is_builtin_admin.return_value = True
            if rename_admin_taken:
                mock_osutils.enum_users.return_value = [CONF.username]
            else:
                mock_osutils.enum_users.return_value = ["fake user name"]
        if not group_adding_works:
            mock_osutils.add_user_to_local_group.side_effect = Exception

        with testutils.ConfPatcher('rename_admin_user', rename_admin_user):
            with testutils.LogSnatcher("cloudbaseinit.plugins.common."
                                       "createuser") as snatcher:
                response = self._create_user.execute(mock_service, shared_data)

        mock_get_os_utils.assert_called_once_with()
        mock_get_password.assert_called_once_with(mock_osutils)

        if user_exists:
            mock_osutils.user_exists.assert_called_once_with(CONF.username)
            mock_osutils.set_user_password.assert_called_once_with(
                CONF.username, 'password')
            expected_logging = ["Setting password for existing user \"%s\""
                                % CONF.username]
        elif rename_admin_user:
            if rename_admin_taken:
                expected_logging = [
                    '"%s" is already the name of the builtin admin '
                    'user, skipping renaming' % CONF.username
                ]
            else:
                expected_logging = [
                    'Renaming builtin admin user "{admin_user_name}" '
                    'to {new_user_name} and setting password'.format(
                        admin_user_name="fake user name",
                        new_user_name=CONF.username)
                ]
        else:
            mock_create_user.assert_called_once_with(
                CONF.username, 'password',
                mock_osutils)
            expected_logging = ["Creating user \"%s\" and setting password"
                                % CONF.username]

        mock_post_create_user.assert_called_once_with(
            CONF.username, 'password',
            mock_osutils)

        self.assertEqual(expected_logging, snatcher.output[:1])
        if not group_adding_works:
            failed = snatcher.output[1].startswith(
                "Cannot add user to group \"Admins\"")
            self.assertTrue(failed)

        mock_osutils.add_user_to_local_group.assert_called_once_with(
            CONF.username, CONF.groups[0])
        self.assertEqual((base.PLUGIN_EXECUTION_DONE, False), response)

    def test_execute_user_exists(self):
        self._test_execute(user_exists=True)

    def test_execute_no_user(self):
        self._test_execute(user_exists=False)

    def test_execute_add_to_group_fails(self):
        self._test_execute(group_adding_works=False)

    def test_execute_rename_admin(self):
        self._test_execute(
            user_exists=False,
            rename_admin_user=True)

    def test_execute_rename_admin_taken(self):
        self._test_execute(rename_admin_user=True,
                           rename_admin_taken=True)

    @testutils.ConfPatcher('groups', [])
    @testutils.ConfPatcher('change_only_provided_settings', True)
    @mock.patch('cloudbaseinit.osutils.factory.get_os_utils')
    @mock.patch.object(CreateUserPlugin, 'create_user')
    @mock.patch.object(CreateUserPlugin, 'post_create_user')
    def _test_only_provided(
            self, mock_post_create_user, mock_create_user, mock_get_os_utils,
            user_exists=True, metadata_password=None, rename_admin_user=False,
            expected_set=False):
        mock_osutils = mock_get_os_utils.return_value
        mock_osutils.user_exists.return_value = user_exists
        mock_osutils.enum_users.return_value = ["Administrator"]
        mock_service = mock.Mock(can_update_password=False)
        mock_service.get_admin_username.return_value = "Admin"
        mock_service.get_admin_password.return_value = metadata_password
        shared_data = {}

        with testutils.ConfPatcher('rename_admin_user', rename_admin_user):
            with testutils.LogSnatcher("cloudbaseinit.plugins.common."
                                       "createuser"):
                self._create_user.execute(mock_service, shared_data)

        self.assertEqual(expected_set, mock_osutils.set_user_password.called)
        self.assertEqual(expected_set or not user_exists,
                         mock_post_create_user.called)
        self.assertEqual(not user_exists, mock_create_user.called)
        self.assertEqual(not user_exists,
                         constants.SHARED_DATA_PASSWORD in shared_data)
        self.assertEqual(rename_admin_user, mock_osutils.rename_user.called)

    def test_only_provided(self):
        self._test_only_provided()

    def test_only_provided_renamed_admin(self):
        self._test_only_provided(rename_admin_user=True)

    def test_only_provided_provided(self):
        self._test_only_provided(
            metadata_password="Passw0rd", expected_set=True)

    def test_only_provided_provided_not_injected(self):
        with testutils.ConfPatcher('inject_user_password', False):
            self._test_only_provided(metadata_password="Passw0rd")

    def test_only_provided_new_user(self):
        self._test_only_provided(user_exists=False)

    @testutils.ConfPatcher('change_only_provided_settings', True)
    @mock.patch('cloudbaseinit.osutils.factory.get_os_utils')
    def _test_only_provided_nothing(self, mock_get_os_utils,
                                    expected_change=False, public_keys=None):
        mock_osutils = mock_get_os_utils.return_value
        mock_osutils.user_exists.return_value = False
        mock_osutils.enum_users.return_value = ["Administrator"]
        mock_service = mock.Mock(can_update_password=False)
        mock_service.get_admin_username.return_value = None
        mock_service.get_admin_password.return_value = None
        mock_service.get_public_keys.return_value = public_keys
        with mock.patch.object(self._create_user, 'create_user') as create:
            with testutils.LogSnatcher("cloudbaseinit.plugins.common."
                                       "createuser"):
                self.assertEqual(
                    (base.PLUGIN_EXECUTION_DONE, False),
                    self._create_user.execute(mock_service, {}))
        self.assertEqual(
            expected_change, create.called or mock_osutils.rename_user.called)
        self.assertEqual(
            expected_change, mock_osutils.add_user_to_local_group.called)

    def test_only_provided_nothing(self):
        self._test_only_provided_nothing()

    def test_only_provided_public_keys(self):
        self._test_only_provided_nothing(
            public_keys=["key"], expected_change=True)

    def test_only_provided_nothing_renamed_admin(self):
        with testutils.ConfPatcher('rename_admin_user', True):
            self._test_only_provided_nothing(expected_change=True)

    def test_only_provided_password_not_consumed(self):
        for changed in (True, False):
            mock_service = mock.Mock(can_update_password=True)
            mock_service.is_password_changed.return_value = changed
            self.assertEqual(
                changed, self._create_user._is_password_provided(mock_service))
            mock_service.get_admin_password.assert_not_called()

    @testutils.ConfPatcher('groups', [])
    @mock.patch('cloudbaseinit.osutils.factory.get_os_utils')
    def _test_enable_user(self, mock_get_os_utils, expected_calls,
                          enabled_option=True, disabled=True, password=None,
                          public_keys=None, can_update_password=False,
                          rename_admin_user=False, admin_name="Administrator",
                          only_provided=False, inject=True,
                          set_password_error=None, enable_error=None):
        """Checks the changes of the user, in their order.

        The random password is "random", "logon" is the logon session.
        """
        calls = []

        def set_user_password(user_name, new_password):
            if new_password == set_password_error:
                raise Exception("password refused")
            calls.append(("password", user_name, new_password))

        def enable_user(user_name):
            if enable_error:
                raise Exception("not enabled")
            calls.append(("enable", user_name))

        osutils = mock_get_os_utils.return_value
        osutils.generate_random_password.return_value = "random"
        osutils.user_exists.return_value = True
        osutils.enum_users.return_value = [admin_name, "Other"]
        osutils.is_builtin_admin.side_effect = lambda u: u == admin_name
        osutils.is_user_disabled.return_value = disabled
        osutils.set_user_password.side_effect = set_user_password
        osutils.enable_user.side_effect = enable_user
        osutils.rename_user.side_effect = (
            lambda old, new: calls.append(("rename", old, new)))
        service = mock.Mock(can_update_password=can_update_password)
        service.get_admin_username.return_value = "Admin"
        service.get_admin_password.return_value = password
        service.is_password_changed.return_value = bool(password)
        service.get_public_keys.return_value = public_keys

        with testutils.ConfPatcher('enable_user_if_disabled',
                                   enabled_option), \
                testutils.ConfPatcher('change_only_provided_settings',
                                      only_provided), \
                testutils.ConfPatcher('inject_user_password', inject), \
                testutils.ConfPatcher('rename_admin_user',
                                      rename_admin_user), \
                testutils.LogSnatcher("cloudbaseinit.plugins.common."
                                      "createuser") as snatcher, \
                mock.patch.object(
                    self._create_user, 'post_create_user',
                    side_effect=lambda user_name, new_password, _:
                    calls.append(("logon", user_name, new_password))):
            response = self._create_user.execute(service, {})

        self.assertEqual((base.PLUGIN_EXECUTION_DONE, False), response)
        self.assertEqual(expected_calls, calls)
        if not enabled_option:
            osutils.is_user_disabled.assert_not_called()
        if can_update_password:
            service.get_admin_password.assert_not_called()
        for line in snatcher.output:
            self.assertNotIn("Passw0rd", line)
        return snatcher.output

    def test_enable_user_if_disabled_default(self):
        self.assertFalse(CONF.enable_user_if_disabled)

    def test_enable_user_if_disabled_off(self):
        self._test_enable_user(
            enabled_option=False, password="Passw0rd",
            expected_calls=[("password", "Admin", "random"),
                            ("logon", "Admin", "random")])

    def test_enable_user_if_disabled_password(self):
        for only_provided in (True, False):
            output = self._test_enable_user(
                password="Passw0rd", only_provided=only_provided,
                expected_calls=[("password", "Admin", "random"),
                                ("password", "Admin", "Passw0rd"),
                                ("enable", "Admin"),
                                ("logon", "Admin", "Passw0rd")])
            self.assertIn('The user "Admin" was disabled, it is enabled now',
                          output)

    def test_enable_user_if_disabled_password_not_consumed(self):
        self._test_enable_user(
            password="Passw0rd", can_update_password=True,
            expected_calls=[("password", "Admin", "random"),
                            ("password", "Admin", "random"),
                            ("enable", "Admin"),
                            ("logon", "Admin", "random")])

    def test_enable_user_if_disabled_public_keys(self):
        # The old password is replaced, also if it would be kept otherwise
        self._test_enable_user(
            public_keys=["key"], only_provided=True,
            expected_calls=[("password", "Admin", "random"),
                            ("enable", "Admin"),
                            ("logon", "Admin", "random")])

    def test_enable_user_if_disabled_password_not_injected(self):
        self._test_enable_user(
            password="Passw0rd", inject=False,
            expected_calls=[("password", "Admin", "random"),
                            ("logon", "Admin", "random")])

    def test_enable_user_if_disabled_nothing_provided(self):
        output = self._test_enable_user(only_provided=True, expected_calls=[])
        self.assertTrue(any("It is not enabled" in line for line in output))
        self._test_enable_user(
            only_provided=False,
            expected_calls=[("password", "Admin", "random"),
                            ("logon", "Admin", "random")])

    def test_enable_user_if_disabled_already_enabled(self):
        self._test_enable_user(
            password="Passw0rd", disabled=False,
            expected_calls=[("password", "Admin", "random"),
                            ("logon", "Admin", "random")])
        self._test_enable_user(
            public_keys=["key"], disabled=False, only_provided=True,
            expected_calls=[])

    def test_enable_user_if_disabled_password_refused(self):
        output = self._test_enable_user(
            password="Passw0rd", set_password_error="Passw0rd",
            expected_calls=[("password", "Admin", "random"),
                            ("logon", "Admin", "random")])
        self.assertTrue(any(line.startswith('Cannot enable the user "Admin"')
                            for line in output))

    def test_enable_user_if_disabled_enable_fails(self):
        output = self._test_enable_user(
            public_keys=["key"], only_provided=True, enable_error=True,
            expected_calls=[("password", "Admin", "random")])
        self.assertTrue(any(line.startswith('Cannot enable the user "Admin"')
                            for line in output))

    def test_enable_user_if_disabled_renamed_admin(self):
        self._test_enable_user(
            password="Passw0rd", rename_admin_user=True,
            expected_calls=[("rename", "Administrator", "Admin"),
                            ("password", "Admin", "random"),
                            ("password", "Admin", "Passw0rd"),
                            ("enable", "Admin"),
                            ("logon", "Admin", "Passw0rd")])

    def test_enable_user_if_disabled_admin_has_the_name(self):
        self._test_enable_user(
            password="Passw0rd", rename_admin_user=True, admin_name="Admin",
            expected_calls=[("password", "Admin", "Passw0rd"),
                            ("enable", "Admin"),
                            ("logon", "Admin", "Passw0rd")])
