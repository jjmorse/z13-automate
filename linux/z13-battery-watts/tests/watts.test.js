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

// Feeds samples through withSign in order and returns the state after the last one.
function run(samples) {
    return samples.reduce((state, current) => watts.withSign(state, current), null);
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
    const before = watts.withSign(null, sample(16200000, 54256000, "Charging", 82));
    const after = sample(16200000, 54200000, "Charging", 82);
    assert.equal(watts.signFor(before, after), -1);
});

test("a rising energy_now means charging, even when status says Discharging", () => {
    const before = watts.withSign(null, sample(31000000, 54200000, "Discharging", 82));
    const after = sample(31000000, 54256000, "Discharging", 82);
    assert.equal(watts.signFor(before, after), 1);
});

test("before energy_now has ever moved, Charging is positive and every other status is negative", () => {
    const power = 15400000;
    assert.equal(watts.signFor(null, sample(power, 55537000, "Charging", 84)), 1);
    assert.equal(watts.signFor(null, sample(power, 55537000, "Discharging", 84)), -1);
    assert.equal(watts.signFor(null, sample(power, 55537000, "Not charging", 84)), -1);
    assert.equal(watts.signFor(null, sample(power, 55537000, "Full", 100)), -1);
    assert.equal(watts.signFor(null, sample(power, 55537000, "Unknown", 84)), -1);
});

test("a flat energy_now keeps the sign from the first read even when status changes", () => {
    const first = watts.withSign(null, sample(15400000, 55537000, "Charging", 84));
    const flat = sample(15400000, 55537000, "Discharging", 84);
    assert.equal(watts.signFor(first, flat), 1);
});

test("the flat-poll flicker: -15 W then flat stays -15 W", () => {
    const power = 15400000;
    const first = watts.withSign(null, sample(power, 55537000, "Not charging", 84));
    const falling = watts.withSign(first, sample(power, 55521000, "Not charging", 84));
    assert.deepEqual(watts.describe(falling), {
        label: "-15 W",
        tipMain: "Battery 84%",
        tipSub: "Draining, 15 W",
    });
    const flat = watts.withSign(falling, sample(power, 55521000, "Not charging", 84));
    assert.equal(flat.sign, -1);
    assert.deepEqual(watts.describe(flat), {
        label: "-15 W",
        tipMain: "Battery 84%",
        tipSub: "Draining, 15 W",
    });
});

test("a held direction survives several flat polls and a reversal shows on the next move", () => {
    const power = 16000000;
    const state = run([
        sample(power, 55000000, "Charging", 50),
        sample(power, 54984000, "Charging", 50),
        sample(power, 54984000, "Charging", 50),
        sample(power, 54984000, "Charging", 50),
    ]);
    assert.equal(state.sign, -1);
    const rising = watts.withSign(state, sample(power, 55000000, "Charging", 50));
    assert.equal(rising.sign, 1);
    assert.equal(watts.describe(rising).label, "16 W");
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
    const state = run([
        sample(31000000, 54200000, "Charging", 82),
        sample(31461000, 54256000, "Charging", 82),
    ]);
    assert.deepEqual(watts.describe(state), {
        label: "31 W",
        tipMain: "Battery 82%",
        tipSub: "Charging, 31 W",
    });
});

test("describe shows a minus sign while draining, even when status says Charging", () => {
    const state = run([
        sample(16200000, 54256000, "Charging", 40),
        sample(16200000, 54200000, "Charging", 40),
    ]);
    assert.deepEqual(watts.describe(state), {
        label: "-16 W",
        tipMain: "Battery 40%",
        tipSub: "Draining, 16 W",
    });
});

test("a magnitude that rounds to 0 W shows no sign and an Idle tooltip", () => {
    const draining = run([
        sample(400000, 54256000, "Discharging", 90),
        sample(400000, 54256000, "Discharging", 90),
    ]);
    assert.deepEqual(watts.describe(draining), {
        label: "0 W",
        tipMain: "Battery 90%",
        tipSub: "Idle",
    });
    const rising = run([
        sample(400000, 54256000, "Charging", 90),
        sample(400000, 54256000, "Charging", 90),
        sample(400000, 54300000, "Charging", 90),
    ]);
    assert.deepEqual(watts.describe(rising), {
        label: "0 W",
        tipMain: "Battery 90%",
        tipSub: "Idle",
    });
});

test("describe on the first read uses status for the sign", () => {
    assert.equal(watts.describe(watts.withSign(null, sample(16200000, 54256000, "Discharging", 82))).label, "-16 W");
    assert.equal(watts.describe(watts.withSign(null, sample(31461000, 54256000, "Charging", 82))).label, "31 W");
});

test("unavailable gives a placeholder label and names the battery path", () => {
    const view = watts.unavailable();
    assert.equal(view.label, "-- W");
    assert.equal(view.tipSub, "/sys/class/power_supply/BAT0");
});
