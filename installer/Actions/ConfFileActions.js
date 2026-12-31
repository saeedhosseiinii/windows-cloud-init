// Copyright (c) 2012 Cloudbase Solutions Srl. All rights reserved.
// Modified by the windows-cloud-init contributors.

// Common.js is put in front of this file by the build.

// An upgrade has to keep the options that are already there.
function writeNewConfigFile(path, overwrite, configSections) {
    var fso = new ActiveXObject("Scripting.FileSystemObject");
    if (fso.FileExists(path) && !overwrite) {
        logMessage("Keeping the existing file " + path);
        return;
    }
    writeConfigFile(path, configSections);
}

function writeCloudbaseInitConfFileAction() {
    try {
        logMessage("Writing cloudbase-init.conf file");

        var data = Session.Property("CustomActionData").split('|');

        var i = 0;
        var cloudbaseInitConfFolder = data[i++];
        var binFolder = data[i++];
        var logFolder = data[i++];
        var userName = data[i++];
        var injectMetadataPassword = data[i++];
        var userGroups = data[i++];
        var loggingSerialPortName = data[i++];
        var maasMetadataUrl = trim(data[i++]);
        var maasOAuthConsumerKey = trim(data[i++]);
        var maasOAuthConsumerSecret = trim(data[i++]);
        var maasOAuthTokenKey = trim(data[i++]);
        var maasOAuthTokenSecret = trim(data[i++]);
        var localScriptsFolder = trim(data[i++]);
        var overwriteConfig = trim(data[i++]) == "1";

        var cloudbaseInitConfFile = cloudbaseInitConfFolder + "cloudbase-init.conf";

        var loggingSerialPortSettings = "";
        if (loggingSerialPortName) {
            loggingSerialPortSettings = loggingSerialPortName + ",115200,N,8";
        }

        var bsdtarPath = binFolder + "bsdtar.exe";

        var config = {
            "username": trim(userName),
            "groups": trim(userGroups),
            "inject_user_password": checkBoxValueToBool(injectMetadataPassword),
            "config_drive_raw_hhd": "true",
            "config_drive_cdrom": "true",
            "config_drive_vfat": "true",
            "bsdtar_path": bsdtarPath,
            "mtools_path": binFolder,
            "verbose": "true",
            "debug": "true",
            "log_dir": trim(logFolder),
            "log_file": "cloudbase-init.log",
            "default_log_levels": "comtypes=INFO,suds=INFO,iso8601=WARN,requests=WARN",
            "logging_serial_port_settings": trim(loggingSerialPortSettings),
            "mtu_use_dhcp_config": true,
            "ntp_use_dhcp_config": true,
            "local_scripts_path": localScriptsFolder,
            "check_latest_version": false
        };

        if (maasMetadataUrl) {
            config["metadata_services"] = "cloudbaseinit.metadata.services.maasservice.MaaSHttpService";
            config["maas_metadata_url"] = maasMetadataUrl;
            config["maas_oauth_consumer_key"] = maasOAuthConsumerKey;
            config["maas_oauth_consumer_secret"] = maasOAuthConsumerSecret;
            config["maas_oauth_token_key"] = maasOAuthTokenKey;
            config["maas_oauth_token_secret"] = maasOAuthTokenSecret;
        }

        writeNewConfigFile(cloudbaseInitConfFile, overwriteConfig, { "DEFAULT": config });

        var cloudbaseInitConfFileUnattend = cloudbaseInitConfFolder + "cloudbase-init-unattend.conf";

        if (!maasMetadataUrl) {
            config["metadata_services"] = "cloudbaseinit.metadata.services.configdrive.ConfigDriveService,cloudbaseinit.metadata.services.httpservice.HttpService,cloudbaseinit.metadata.services.ec2service.EC2Service,cloudbaseinit.metadata.services.maasservice.MaaSHttpService";
        }

        config["plugins"] = "cloudbaseinit.plugins.common.mtu.MTUPlugin,cloudbaseinit.plugins.common.sethostname.SetHostNamePlugin,cloudbaseinit.plugins.windows.extendvolumes.ExtendVolumesPlugin";
        config["allow_reboot"] = false;
        config["stop_service_on_exit"] = false;
        config["log_file"] = "cloudbase-init-unattend.log";

        writeNewConfigFile(cloudbaseInitConfFileUnattend, overwriteConfig, { "DEFAULT": config });

        return MsiActionStatus.Ok;
    }
    catch (ex) {
        logException(ex);
        return MsiActionStatus.Abort;
    }
}
