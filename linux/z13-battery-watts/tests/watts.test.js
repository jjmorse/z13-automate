"use strict";

// Unit tests for watts.js. Run them from the package folder with: node --test tests/watts.test.js
// They use sample readings only and never read /sys.

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const watts = require(path.join(__dirname, "..", "org.z13.batterywatts", "contents", "code", "watts.js"));

// The stdout that cat prints for the four files, in readCommand order.
function stdout(powerUW, energyUWh, status, capacity) {
    return `${powerUW}\n${energyUWh}\n${status}\n${capacity}\n`;
}

// A parsed sample built from the same values.
function sample(powerUW, energyUWh, status, capacity) {
    return watts.sampleFrom(stdout(powerUW, energyUWh, status, capacity), 0);
}

test("readCommand cats the four BAT0 files in the order sampleFrom expects", () => {
    assert.equal(
        watts.readCommand(),
        "cat /sys/class/power_supply/BAT0/power_now /sys/class/power_supply/BAT0/energy_now /sys/class/power_supply/BAT0/status /sys/class/power_supply/BAT0/capacity"
    );
});

test("sampleFrom reads the four lines of a good cat", () => {
    assert.deepEqual(sample(31461000, 54256000, "Charging", 82), {
        powerUW: 31461000,
        energyUWh: 54256000,
        status: "Charging",
        capacity: 82,
    });
});

test("sampleFrom accepts output without a trailing newline", () => {
    assert.deepEqual(watts.sampleFrom("31461000\n54256000\nCharging\n82", 0), {
        powerUW: 31461000,
        energyUWh: 54256000,
        status: "Charging",
        capacity: 82,
    });
});

test("sampleFrom returns null when cat exits non-zero, even with four lines", () => {
    assert.equal(watts.sampleFrom(stdout(31461000, 54256000, "Charging", 82), 1), null);
});

test("sampleFrom returns null when the line count is wrong", () => {
    assert.equal(watts.sampleFrom("31461000\n54256000\nCharging\n", 0), null);
    assert.equal(watts.sampleFrom("", 0), null);
});

test("sampleFrom returns null for a non-numeric value or an empty field", () => {
    assert.equal(watts.sampleFrom("abc\n54256000\nCharging\n82\n", 0), null);
    assert.equal(watts.sampleFrom("31461000\n-5\nCharging\n82\n", 0), null);
    assert.equal(watts.sampleFrom("31461000\n54256000\n\n82\n", 0), null);
    assert.equal(watts.sampleFrom("31461000\n54256000\nCharging\n\n", 0), null);
});

test("a falling energy_now means draining, even when status says Charging", () => {
    const before = sample(16200000, 54256000, "Charging", 82);
    const after = sample(16200000, 54200000, "Charging", 82);
    assert.equal(watts.signFor(before, after), -1);
});

test("a rising energy_now means charging, even when status says Discharging", () => {
    const before = sample(31000000, 54200000, "Discharging", 82);
    const after = sample(31000000, 54256000, "Discharging", 82);
    assert.equal(watts.signFor(before, after), 1);
});

test("unchanged energy_now falls back to status", () => {
    const before = sample(0, 54256000, "Discharging", 82);
    assert.equal(watts.signFor(before, sample(0, 54256000, "Discharging", 82)), -1);
    assert.equal(watts.signFor(before, sample(0, 54256000, "Charging", 82)), 1);
    assert.equal(watts.signFor(before, sample(0, 54256000, "Full", 100)), 1);
});

test("the first sample has no previous reading, so status decides", () => {
    assert.equal(watts.signFor(null, sample(16200000, 54256000, "Discharging", 82)), -1);
    assert.equal(watts.signFor(null, sample(31461000, 54256000, "Charging", 82)), 1);
});

test("wattsOf rounds microwatts to the nearest whole watt", () => {
    assert.equal(watts.wattsOf(400000), 0);
    assert.equal(watts.wattsOf(500000), 1);
    assert.equal(watts.wattsOf(1499999), 1);
    assert.equal(watts.wattsOf(1500000), 2);
    assert.equal(watts.wattsOf(31461000), 31);
});

test("formatWatts shows a minus sign only when draining and never shows -0", () => {
    assert.equal(watts.formatWatts(42), "42 W");
    assert.equal(watts.formatWatts(-16), "-16 W");
    assert.equal(watts.formatWatts(0), "0 W");
    assert.equal(watts.formatWatts(-0), "0 W");
});

test("describe gives the label, battery percent and tooltip for a charging battery", () => {
    const before = sample(31000000, 54200000, "Charging", 82);
    const after = sample(31461000, 54256000, "Charging", 82);
    assert.deepEqual(watts.describe(before, after), {
        label: "31 W",
        tipMain: "Battery 82%",
        tipSub: "Charging, 31 W",
    });
});

test("describe shows a minus sign while draining, even when status says Charging", () => {
    const before = sample(16200000, 54256000, "Charging", 40);
    const after = sample(16200000, 54200000, "Charging", 40);
    assert.deepEqual(watts.describe(before, after), {
        label: "-16 W",
        tipMain: "Battery 40%",
        tipSub: "Draining, 16 W",
    });
});

test("describe shows 0 W and Idle for a trickle under half a watt", () => {
    const before = sample(400000, 54256000, "Discharging", 90);
    const after = sample(400000, 54256000, "Discharging", 90);
    assert.deepEqual(watts.describe(before, after), {
        label: "0 W",
        tipMain: "Battery 90%",
        tipSub: "Idle, 0 W",
    });
});

test("describe uses status on the first read, when there is no previous sample", () => {
    assert.equal(watts.describe(null, sample(16200000, 54256000, "Discharging", 82)).label, "-16 W");
    assert.equal(watts.describe(null, sample(31461000, 54256000, "Charging", 82)).label, "31 W");
});

test("unavailable gives a placeholder label and names the battery path", () => {
    const view = watts.unavailable();
    assert.equal(view.label, "-- W");
    assert.equal(view.tipSub, "/sys/class/power_supply/BAT0");
});
