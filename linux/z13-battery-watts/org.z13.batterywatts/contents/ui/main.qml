import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.components as PlasmaComponents3
import org.kde.plasma.plasma5support as Plasma5Support
import "../code/watts.js" as Watts

PlasmoidItem {
    id: root

    // The last good read with the direction it holds, from Watts.withSign. It is null before the first read and after a failed read.
    property var previous: null
    property string panelText: Watts.unavailable().label
    property string tipMain: Watts.unavailable().tipMain
    property string tipSub: Watts.unavailable().tipSub

    preferredRepresentation: fullRepresentation

    toolTipMainText: root.tipMain
    toolTipSubText: root.tipSub

    fullRepresentation: Item {
        Layout.minimumWidth: label.implicitWidth
        Layout.preferredWidth: label.implicitWidth
        Layout.fillHeight: true

        PlasmaComponents3.Label {
            id: label
            anchors.centerIn: parent
            text: root.panelText
        }
    }

    // One cat of the four battery files every POLL_MS. The executable engine runs it without a shell.
    Plasma5Support.DataSource {
        id: reader
        engine: "executable"
        connectedSources: [Watts.readCommand()]
        interval: Watts.POLL_MS
        onNewData: (sourceName, data) => root.handleReading(data)
    }

    function handleReading(data) {
        var sample = Watts.sampleFrom(data["stdout"], data["exit code"]);
        var view;
        if (sample === null) {
            previous = null;
            view = Watts.unavailable();
        } else {
            previous = Watts.withSign(previous, sample);
            view = Watts.describe(previous);
        }
        panelText = view.label;
        tipMain = view.tipMain;
        tipSub = view.tipSub;
    }
}
