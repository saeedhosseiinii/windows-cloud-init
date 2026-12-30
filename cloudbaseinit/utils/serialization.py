# Copyright 2020 Cloudbase Solutions Srl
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

import json
import yaml


class YamlParserConfigError(Exception):
    """Exception for Yaml parsing failures"""
    pass


class _NetworkConfigLoader(getattr(yaml, 'CLoader', yaml.Loader)):
    """Keeps as strings the values that YAML 1.1 reads as other numbers

    An unquoted 52:54:00:00:00:01 (MAC address) is an integer in base 60 and
    2920.3900 (interface name) is the float 2920.39.
    """

    def resolve(self, kind, value, implicit):
        tag = super(_NetworkConfigLoader, self).resolve(
            kind, value, implicit)
        if (tag == 'tag:yaml.org,2002:float' or
                tag == 'tag:yaml.org,2002:int' and ':' in value):
            return self.DEFAULT_SCALAR_TAG
        return tag


def parse_json_yaml(raw_data, loader=None):
    """Parse data as json. Fallback to yaml if json parsing fails"""

    try:
        return json.loads(raw_data)
    except (TypeError, ValueError, AttributeError,
            json.decoder.JSONDecodeError):
        loader = loader or getattr(yaml, 'CLoader', yaml.Loader)
        try:
            return yaml.load(raw_data, Loader=loader)
        except (TypeError, ValueError, AttributeError,
                yaml.parser.ParserError, yaml.scanner.ScannerError):
            raise YamlParserConfigError("Invalid yaml data provided.")


def parse_as_text(raw_data):
    """Parse data without converting the scalars of a yaml document

    An unquoted 0123 is the number 83 in YAML, here it stays "0123".
    """
    return parse_json_yaml(
        raw_data, loader=getattr(yaml, 'CBaseLoader', yaml.BaseLoader))


def parse_network_config(raw_data):
    """Parse a network config, see :class:`~_NetworkConfigLoader`"""
    return parse_json_yaml(raw_data, loader=_NetworkConfigLoader)
