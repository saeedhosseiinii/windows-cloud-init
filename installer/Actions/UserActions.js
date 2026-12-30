// Copyright (c) 2014 Cloudbase Solutions Srl. All rights reserved.

// Common.js is put in front of this file by the build.

function addUserToWinlogonSpecialAccountsAction() {
    try {
        var userName = Session.Property("CustomActionData");
        addUserToWinlogonSpecialAccounts(userName);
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
