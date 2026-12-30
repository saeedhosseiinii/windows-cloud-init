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

from oslo_log import log as oslo_logging

from cloudbaseinit import exception


LOG = oslo_logging.getLogger(__name__)


def _set_user_authorized_keys(username, public_keys, osutils):
    user_home = osutils.get_user_home(username)
    if not user_home:
        raise exception.CloudbaseInitException("User profile not found!")

    LOG.debug("User home: %s" % user_home)

    user_ssh_dir = os.path.join(user_home, '.ssh')
    if not os.path.exists(user_ssh_dir):
        os.makedirs(user_ssh_dir)

    authorized_keys_path = os.path.join(user_ssh_dir, "authorized_keys")
    LOG.info("Writing SSH public keys in: %s" % authorized_keys_path)
    with open(authorized_keys_path, 'w') as f:
        for public_key in public_keys:
            # All public keys are space-stripped.
            f.write(public_key + "\n")


def _add_administrators_authorized_keys(public_keys, osutils):
    program_data_dir = os.environ.get("ProgramData", r"C:\ProgramData")
    ssh_dir = os.path.join(program_data_dir, "ssh")
    if not os.path.exists(ssh_dir):
        os.makedirs(ssh_dir)
        osutils.set_path_admin_acls(ssh_dir)

    authorized_keys_path = os.path.join(ssh_dir,
                                        "administrators_authorized_keys")
    LOG.info("Adding SSH public keys to: %s" % authorized_keys_path)
    # The file is shared by all the administrators, so the keys that are
    # already there have to be kept.
    with open(authorized_keys_path, 'a+b') as f:
        f.seek(0)
        lines = f.read().splitlines(True)
        if lines and not lines[-1].endswith(b"\n"):
            f.write(b"\n")
        known_keys = {line.strip() for line in lines}
        for public_key in public_keys:
            public_key = public_key.strip().encode()
            if public_key not in known_keys:
                known_keys.add(public_key)
                f.write(public_key + b"\n")

    # The OpenSSH server ignores the file if other users have access to it.
    osutils.set_path_admin_acls(authorized_keys_path)


def set_public_keys(username, public_keys, osutils):
    """Set the SSH public keys of an user.

    The default configuration of the Windows OpenSSH server reads the keys of
    all the members of the Administrators group from a file in ProgramData,
    and not from the profile of the user. Other configurations do not have
    this rule, so the keys of the administrators are set in both places.
    """
    if isinstance(public_keys, str):
        public_keys = public_keys.splitlines()

    try:
        _set_user_authorized_keys(username, public_keys, osutils)
    finally:
        # This file does not need the profile of the user.
        if osutils.is_local_admin(username):
            _add_administrators_authorized_keys(public_keys, osutils)
