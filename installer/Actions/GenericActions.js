// Copyright (c) 2012 Cloudbase Solutions Srl. All rights reserved.
// Modified by the windows-cloud-init contributors.

// Common.js is put in front of this file by the build.

function runCommandAction() {
    var exceptionMsg = null;

    try {
        var data = Session.Property("CustomActionData").split('|');
        var i = 0;
        var cmd = data[i++];
        var expectedRetValue = data.length > i ? data[i++] : 0;
        var exceptionMsg = data.length > i ? data[i++] : null;

        runCommand(cmd, expectedRetValue);
        return MsiActionStatus.Ok;
    }
    catch (ex) {
        if (exceptionMsg) {
            logMessageEx(exceptionMsg, MsgKind.Error + Icons.Critical + Buttons.OkOnly);
            // log also the original exception
            logMessage(ex.message);
        }
        else
            logException(ex);

        return MsiActionStatus.Abort;
    }
}

function replaceVarInFileAction() {
    try {
        var data = Session.Property("CustomActionData").split('|');
        var filePath = data[0];
        var patternStr = data[1];
        var patternOptions = data[2];
        var replacement = data[3];

        logMessage("Replacing \"" + patternStr + "\" with \"" + replacement + "\" in " + filePath);

        var regex = new RegExp(patternStr, patternOptions);
        replaceInFile(filePath, regex, replacement);

        return MsiActionStatus.Ok;
    }
    catch (ex) {
        logException(ex);
        return MsiActionStatus.Abort;
    }
}

function getAdministratorsGroupAction() {
    try{
        var adminGroupProperty = Session.Property("ACCOUNT_ADMINISTRATORS_NAME");

        if (!adminGroupProperty){
            var parts = Session.Property("WIX_ACCOUNT_ADMINISTRATORS").split("\\");
            Session.Property("ACCOUNT_ADMINISTRATORS_NAME") = parts[parts.length == 1 ? 0 : 1];
        }

        return MsiActionStatus.Ok;
    }
    catch (ex) {
        logException(ex);
        return MsiActionStatus.Abort;
    }
}
