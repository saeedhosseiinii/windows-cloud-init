# Copyright 2014 Cloudbase Solutions Srl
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

import ddt


from cloudbaseinit.utils import serialization

YAML_PARSER_ERROR_STRING = b"""
a: b
- c: d
"""


@ddt.ddt
class SerializationUtilsTests(unittest.TestCase):

    @ddt.data((b'', (None, True)),
              (b'{}', ({}, True)),
              (YAML_PARSER_ERROR_STRING, (None, False)),
              (b'{}}', (None, False)),
              (b'---', (None, True)),
              (b'test: test', ({"test": "test"}, True)),
              (b'instance-id: 1.10', ({"instance-id": 1.1}, True)))
    @ddt.unpack
    def test_parse_data(self, stream, expected_parsed_output,
                        ):
        print(expected_parsed_output)
        if expected_parsed_output[1]:
            parsed_output = serialization.parse_json_yaml(stream)
            self.assertEqual(parsed_output, expected_parsed_output[0])
        else:
            with self.assertRaises(serialization.YamlParserConfigError):
                serialization.parse_json_yaml(stream)

    @ddt.data((b'mac: 52:54:00:00:00:01', {"mac": "52:54:00:00:00:01"}),
              (b'name: 2920.3900', {"name": "2920.3900"}),
              (b'{"mtu": 1450}', {"mtu": 1450}),
              (b'[1450, 0x10, true, null]', [1450, 16, True, None]))
    @ddt.unpack
    def test_parse_network_config(self, stream, expected_parsed_output):
        self.assertEqual(expected_parsed_output,
                         serialization.parse_network_config(stream))

    @ddt.data((b'pass: 0123', {"pass": "0123"}),
              (b'pass: 1.10', {"pass": "1.10"}),
              (b'pass: yes', {"pass": "yes"}),
              (b'{"pass": 123}', {"pass": 123}))
    @ddt.unpack
    def test_parse_as_text(self, stream, expected_parsed_output):
        self.assertEqual(expected_parsed_output,
                         serialization.parse_as_text(stream))
