import test from "node:test";
import assert from "node:assert/strict";

const { bindThousandsInput, formatThousands, parseFormattedNumber } = await import("../../app/static/js/number-format.js");

test("formats prices with comma groupings while keeping decimal values", () => {
  assert.equal(formatThousands("1234"), "1,234");
  assert.equal(formatThousands("1234567.89"), "1,234,567.89");
  assert.equal(formatThousands("1,234,567"), "1,234,567");
  assert.equal(formatThousands(""), "");
});

test("parses formatted prices into numbers", () => {
  assert.equal(parseFormattedNumber("1,234"), 1234);
  assert.equal(parseFormattedNumber("1,234,567.89"), 1234567.89);
  assert.equal(parseFormattedNumber(""), null);
  assert.equal(parseFormattedNumber("."), null);
});

test("formats a price as the user types and preserves the caret", () => {
  const listeners = new Map();
  const input = {
    value: "1234",
    selectionStart: 4,
    addEventListener: (name, callback) => listeners.set(name, callback),
    setSelectionRange(start, end) {
      this.selectionStart = start;
      this.selectionEnd = end;
    },
  };
  bindThousandsInput(input);
  input.value = "1234";
  input.selectionStart = 4;
  listeners.get("input")();
  assert.equal(input.value, "1,234");
  assert.equal(input.selectionStart, 5);
});
