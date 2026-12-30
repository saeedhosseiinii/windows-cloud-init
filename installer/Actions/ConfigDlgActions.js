// Copyright (c) 2012 Cloudbase Solutions Srl. All rights reserved.
// Modified by the windows-cloud-init contributors.

// Common.js is put in front of this file by the build.

function getSerialPortNames() {
    var serialPortNames = [];

    var wmiSvc = getWmiCimV2Svc();

    var serialPorts = wmiSvc.ExecQuery("SELECT * FROM Win32_SerialPort");
    for (var e = new Enumerator(serialPorts) ; !e.atEnd() ; e.moveNext()) {
        var serialPort = e.item();
        serialPortNames.push(serialPort.DeviceID);
    }

    return serialPortNames;
}

function setupLoggingSerialPortsComboBox() {
    var property = "LOGGINGSERIALPORTNAME";
    var view = getComboBoxView(property);

    deleteViewRecords(view);

    serialPortNames = getSerialPortNames();
    var index = 1;

    for (var i in serialPortNames) {
        serialPortName = serialPortNames[i];
        addComboBoxEntry(view, property, index++, serialPortName, serialPortName);
    }

    view.Close();
}

function initConfigDlgAction() {
    try {
        logMessage("Initializing ConfigDlg");

        setupLoggingSerialPortsComboBox();

        return MsiActionStatus.Ok;
    }
    catch (ex) {
        Session.Property("CA_EXCEPTION") = ex.message;
        logException(ex);
        return MsiActionStatus.Abort;
    }
}
