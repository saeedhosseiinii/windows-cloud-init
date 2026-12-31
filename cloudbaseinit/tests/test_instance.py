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

import json
import unittest
import unittest.mock as mock

from cloudbaseinit import init
from cloudbaseinit import instance
from cloudbaseinit.metadata.services import base as services_base
from cloudbaseinit.plugins.common import base
from cloudbaseinit.tests import testutils


class FakeOSUtils(object):
    """Keeps the configuration in memory, as the registry does."""

    def __init__(self):
        self.config = {}
        self.machine_uuid = "UUID1"

    def get_machine_uuid(self):
        return self.machine_uuid

    def get_config_value(self, name, section=None):
        return self.config.get((section, name))

    def set_config_value(self, name, value, section=None):
        self.config[(section, name)] = value

    def delete_config_section(self, section):
        self.config = {
            key: value for key, value in self.config.items()
            if key[0] != section and
            not (key[0] or "").startswith(section + "/")}

    def delete_all_config(self):
        self.config = {}


class TestInstance(unittest.TestCase):

    def setUp(self):
        self._osutils = FakeOSUtils()
        patcher = mock.patch.object(instance, "FINGERPRINT_ITERATIONS", 1)
        patcher.start()
        self.addCleanup(patcher.stop)
        conf_patcher = testutils.ConfPatcher(
            "network_config_update", "on_change")
        conf_patcher.__enter__()
        self.addCleanup(conf_patcher.__exit__, None, None, None)

        # One plugin that is executed once, and one that can be updated
        self._once = mock.Mock()
        self._once.is_update_enabled.return_value = False
        self._network = mock.Mock()
        self._network.is_update_enabled.return_value = True
        self._network.update.return_value = False
        for name, plugin in (("once", self._once),
                             ("network", self._network)):
            plugin.get_name.return_value = name
            plugin.execute.return_value = (base.PLUGIN_EXECUTION_DONE, False)

    @staticmethod
    def _get_service(metadata_id, user_data=b"hostname: a", host_name=None,
                     username=None, password=None, public_keys=None):
        service = mock.Mock(can_update_password=False)
        service.get_instance_id.return_value = metadata_id
        service.get_user_data.return_value = user_data
        service.get_host_name.return_value = host_name
        service.get_admin_username.return_value = username
        service.get_admin_password.return_value = password
        service.get_public_keys.return_value = public_keys
        return service

    def _get_id(self, *args, **kwargs):
        with testutils.LogSnatcher("cloudbaseinit.instance"):
            return instance.get_instance_id(
                self._osutils, self._get_service(*args, **kwargs))

    def _boot(self, *args, **kwargs):
        """Boot, and return which plugins were executed and updated"""
        for plugin in (self._once, self._network):
            plugin.execute.reset_mock()
            plugin.update.reset_mock()
        instance_id = self._get_id(*args, **kwargs)
        manager = init.InitManager()
        for plugin in (self._once, self._network):
            manager._exec_plugin(
                self._osutils, None, plugin, instance_id, {})
        return (self._once.execute.called, self._network.execute.called,
                self._network.update.called)

    ALL = (True, True, False)
    NETWORK_ONLY = (False, False, True)

    def test_disabled(self):
        with testutils.ConfPatcher("network_config_update", "once"):
            self.assertEqual("id1", self._get_id("id1"))
            self.assertEqual("id2", self._get_id("id2"))
        self.assertEqual({}, self._osutils.config)

    def test_no_instance_id(self):
        self.assertIsNone(self._get_id(None))
        self.assertEqual({}, self._osutils.config)

    def test_network_changes(self):
        self.assertEqual(self.ALL, self._boot("id1"))
        self.assertEqual(self.NETWORK_ONLY, self._boot("id1"))
        self.assertEqual(self.NETWORK_ONLY, self._boot("id2"))
        self.assertEqual(self.NETWORK_ONLY, self._boot("id2"))
        self.assertEqual(self.NETWORK_ONLY, self._boot("id3"))
        # Back to the first network configuration
        self.assertEqual(self.NETWORK_ONLY, self._boot("id1"))

    def test_other_metadata_changes(self):
        self.assertEqual(self.ALL, self._boot("id0"))
        for index, change in enumerate((
                {"user_data": b"hostname: b"}, {"user_data": None},
                {"host_name": "b"}, {"username": "b"}, {"password": "b"},
                {"public_keys": ["b"]})):
            metadata_id = "id%d" % (index + 1)
            self.assertEqual(self.ALL, self._boot(metadata_id, **change))
            self.assertEqual(
                self.NETWORK_ONLY, self._boot(metadata_id, **change))

    def test_reverted_user_data(self):
        self.assertEqual(self.ALL, self._boot("id1", user_data=b"a"))
        self.assertEqual(self.ALL, self._boot("id2", user_data=b"b"))
        self.assertEqual(self.ALL, self._boot("id1", user_data=b"a"))

    def test_network_changes_after_user_data(self):
        self.assertEqual(self.ALL, self._boot("id1", user_data="a"))
        self.assertEqual(self.ALL, self._boot("id2", user_data="b"))
        self.assertEqual(self.NETWORK_ONLY, self._boot("id3", user_data="b"))

    def test_network_state_of_new_instance(self):
        for option, machine_uuid, expected in (
                (None, "UUID1", None),
                ("network_apply_dhcp", "UUID1", "fake state"),
                ("network_remove_missing_ip_version", "UUID1", "fake state"),
                ("network_apply_dhcp", "UUID2", None)):
            with self.subTest(option=option, machine_uuid=machine_uuid):
                self._osutils.config = {}
                self._osutils.machine_uuid = "UUID1"
                self._get_id("id1", password="a")
                self._osutils.set_config_value(
                    "NetworkConfig", "fake state", "id1")
                self._osutils.machine_uuid = machine_uuid
                with testutils.ConfPatcher(option or "network_apply_dhcp",
                                           bool(option)):
                    self._get_id("id2", password="b")
                self.assertEqual(expected, self._osutils.get_config_value(
                    "NetworkConfig", "id2"))

    def test_other_machine(self):
        self.assertEqual(self.ALL, self._boot("id1"))
        self._osutils.machine_uuid = "UUID2"
        self.assertEqual(self.ALL, self._boot("id2"))

    def test_same_instance_id_on_other_machine(self):
        # The instance id decides, as it does without the option
        self.assertEqual(self.ALL, self._boot("id1"))
        self._osutils.machine_uuid = "UUID2"
        self.assertEqual(self.NETWORK_ONLY, self._boot("id1"))

    def test_no_machine_uuid(self):
        self._osutils.machine_uuid = None
        self.assertEqual(self.ALL, self._boot("id1"))
        self.assertEqual(self.ALL, self._boot("id2"))
        self.assertNotIn(
            (None, instance.INSTANCE_CONFIG_NAME), self._osutils.config)

    def test_option_enabled_later(self):
        with testutils.ConfPatcher("network_config_update", "once"):
            self.assertEqual(self.ALL, self._boot("id1"))
        self.assertEqual(self.NETWORK_ONLY, self._boot("id1"))
        self.assertEqual(self.NETWORK_ONLY, self._boot("id2"))

    def test_saved_instance_has_no_secrets(self):
        self._get_id("id1", password="Passw0rd", user_data=b"Passw0rd")
        saved = self._osutils.config[(None, instance.INSTANCE_CONFIG_NAME)]
        self.assertNotIn("Passw0rd", saved)
        salt = json.loads(saved)["salt"]

        self._osutils.delete_all_config()
        self._get_id("id1", password="Passw0rd", user_data=b"Passw0rd")
        saved = self._osutils.config[(None, instance.INSTANCE_CONFIG_NAME)]
        self.assertNotEqual(salt, json.loads(saved)["salt"])

    def test_reset(self):
        self.assertEqual(self.ALL, self._boot("id1"))
        with testutils.LogSnatcher("cloudbaseinit.instance"):
            instance.reset(self._osutils)
        self.assertEqual(self.ALL, self._boot("id1"))

    def test_missing_metadata(self):
        self._get_id("id0", user_data=None)
        for index, getter in enumerate((
                "get_user_data", "get_host_name", "get_admin_username",
                "get_admin_password", "get_public_keys")):
            service = self._get_service("id%d" % (index + 1), user_data=None)
            getattr(service, getter).side_effect = (
                services_base.NotExistingMetadataException)
            with testutils.LogSnatcher("cloudbaseinit.instance"):
                self.assertEqual("id0", instance.get_instance_id(
                    self._osutils, service))

    def test_public_keys_order(self):
        self.assertEqual("id1", self._get_id("id1", public_keys=["a", "b"]))
        self.assertEqual("id1", self._get_id("id2", public_keys=["b", "a"]))

    def test_password_not_consumed(self):
        service = self._get_service("id1")
        service.can_update_password = True
        with testutils.LogSnatcher("cloudbaseinit.instance"):
            instance.get_instance_id(self._osutils, service)
        service.get_admin_password.assert_not_called()

    def test_numeric_instance_id(self):
        self.assertEqual("100", self._get_id(100))
        self.assertEqual("100", self._get_id(100))
        self.assertEqual("100", self._get_id(101))
