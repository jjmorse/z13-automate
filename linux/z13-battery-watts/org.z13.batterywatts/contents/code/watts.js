// Logic for the Battery Watts panel widget: parses the sysfs readings, decides the sign of the power flow, and formats the panel label and the tooltip.
// main.qml imports this file. The node tests load it through module.exports, so keep it to plain JavaScript that both the QML engine and node run.

var BATTERY_DIR = "/sys/class/power_supply/BAT0";
var POLL_MS = 2000;

// The files readCommand reads, in the order sampleFrom expects them.
var FILES = ["power_now", "energy_now", "status", "capacity"];

// The command the executable data engine runs: one cat of the four files, with no shell syntax needed.
function readCommand() {
    return "cat " + FILES.map(function (name) {
        return BATTERY_DIR + "/" + name;
    }).join(" ");
}

// Turns the output of readCommand into a sample, or returns null when the read failed.
// cat exits non-zero when a file is missing and then prints fewer lines, so both the exit code and the line count are checked.
function sampleFrom(stdout, exitCode) {
    if (exitCode !== 0 || typeof stdout !== "string") {
        return null;
    }
    var text = stdout.endsWith("\n") ? stdout.slice(0, -1) : stdout;
    var lines = text.split("\n").map(function (line) {
        return line.trim();
    });
    if (lines.length !== FILES.length) {
        return null;
    }
    var powerText = lines[0];
    var energyText = lines[1];
    var status = lines[2];
    var capacityText = lines[3];
    if (!/^\d+$/.test(powerText) || !/^\d+$/.test(energyText) || !/^\d+$/.test(capacityText) || status === "") {
        return null;
    }
    return {
        powerUW: parseInt(powerText, 10),
        energyUWh: parseInt(energyText, 10),
        status: status,
        capacity: parseInt(capacityText, 10)
    };
}

// Returns 1 when charging and -1 when draining.
// When energy_now changed since the previous sample, the change decides. Otherwise the status decides, and only "Discharging" means draining. The status is not trusted alone because it can say Charging while the battery drains.
function signFor(previous, current) {
    if (previous && current.energyUWh !== previous.energyUWh) {
        return current.energyUWh > previous.energyUWh ? 1 : -1;
    }
    return current.status === "Discharging" ? -1 : 1;
}

// Whole watts from power_now, which is in microwatts. Math.round picks the nearest watt.
function wattsOf(powerUW) {
    return Math.round(powerUW / 1000000);
}

// The panel label: "42 W", "-16 W", or "0 W". Zero never gets a minus sign.
function formatWatts(signedWatts) {
    if (signedWatts === 0) {
        return "0 W";
    }
    return (signedWatts < 0 ? "-" : "") + Math.abs(signedWatts) + " W";
}

// The panel label and the two tooltip lines for a sample. previous is the sample before it, or null on the first read.
function describe(previous, current) {
    var signed = wattsOf(current.powerUW) * signFor(previous, current);
    var direction = signed > 0 ? "Charging" : (signed < 0 ? "Draining" : "Idle");
    return {
        label: formatWatts(signed),
        tipMain: "Battery " + current.capacity + "%",
        tipSub: direction + ", " + Math.abs(signed) + " W"
    };
}

// The panel label and tooltip shown when the readings could not be taken.
function unavailable() {
    return {
        label: "-- W",
        tipMain: "Battery readings unavailable",
        tipSub: BATTERY_DIR
    };
}

if (typeof module !== "undefined" && module.exports) {
    module.exports = {
        BATTERY_DIR: BATTERY_DIR,
        POLL_MS: POLL_MS,
        FILES: FILES,
        readCommand: readCommand,
        sampleFrom: sampleFrom,
        signFor: signFor,
        wattsOf: wattsOf,
        formatWatts: formatWatts,
        describe: describe,
        unavailable: unavailable
    };
}
