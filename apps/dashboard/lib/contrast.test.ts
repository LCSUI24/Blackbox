import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Tokens are read from globals.css so a token change re-checks every pair.
const css = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
const tokens = new Map(
  [...css.matchAll(/--color-([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)].map((m) => [m[1], m[2]]),
);

function hex(name: string): string {
  const value = tokens.get(name);
  if (value === undefined) throw new Error(`token --color-${name} missing from globals.css`);
  return value;
}

// WCAG 2.x relative luminance.
function luminance(color: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = Number.parseInt(color.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(fg: string, bg: string): number {
  const [hi, lo] = [luminance(hex(fg)), luminance(hex(bg))].sort((a, b) => b - a);
  return (hi + 0.05) / (lo + 0.05);
}

// [foreground, background, required ratio, ratio documented in design.md]
const PAIRS: [string, string, number, number][] = [
  ["fg", "canvas", 4.5, 16.0], ["fg", "surface", 4.5, 14.91], ["fg", "raised", 4.5, 13.59],
  ["fg-muted", "canvas", 4.5, 8.12], ["fg-muted", "surface", 4.5, 7.57], ["fg-muted", "raised", 4.5, 6.9],
  ["fg-subtle", "canvas", 4.5, 6.27], ["fg-subtle", "surface", 4.5, 5.84], ["fg-subtle", "raised", 4.5, 5.32],
  ["brand", "canvas", 3, 7.46], ["brand", "surface", 3, 6.95], ["brand", "raised", 3, 6.34],
  ["ok", "canvas", 4.5, 7.66], ["ok", "surface", 4.5, 7.14], ["ok", "raised", 4.5, 6.51],
  ["warn", "canvas", 4.5, 10.0], ["warn", "surface", 4.5, 9.32], ["warn", "raised", 4.5, 8.49],
  ["incident", "canvas", 4.5, 7.01], ["incident", "surface", 4.5, 6.53], ["incident", "raised", 4.5, 5.96],
  ["info", "canvas", 4.5, 7.7], ["info", "surface", 4.5, 7.18], ["info", "raised", 4.5, 6.54],
  ["control", "canvas", 3, 3.72], ["control", "surface", 3, 3.47], ["control", "raised", 3, 3.16],
  ["canvas", "brand", 4.5, 7.46],
  ["canvas", "brand-hover", 4.5, 8.69],
  ["brand-hover", "surface", 3, 8.1],
  ["fg", "brand-tint", 4.5, 13.79],
  ["brand", "brand-tint", 3, 6.43],
  ["incident", "incident-tint", 4.5, 6.25],
  ["fg", "incident-tint", 4.5, 14.27],
  ["fg", "ok-tint", 4.5, 13.44], ["fg", "warn-tint", 4.5, 12.94],
  ["fg-muted", "ok-tint", 4.5, 6.82], ["fg-muted", "warn-tint", 4.5, 6.57], ["fg-muted", "incident-tint", 4.5, 7.25],
  ["ok", "ok-tint", 4.5, 6.43],
  ["warn", "warn-tint", 4.5, 8.08],
  ["info", "info-tint", 4.5, 6.69],
  // visual-redesign layered surfaces
  ["fg", "sunken", 4.5, 16.38], ["fg-muted", "sunken", 4.5, 8.32], ["fg-subtle", "sunken", 4.5, 6.42],
  ["brand", "sunken", 3, 7.64], ["ok", "sunken", 4.5, 7.84], ["warn", "sunken", 4.5, 10.24],
  ["incident", "sunken", 4.5, 7.18], ["info", "sunken", 4.5, 7.89],
  ["fg", "overlay", 4.5, 12.13], ["fg-muted", "overlay", 4.5, 6.16],
  ["canvas", "brand-press", 4.5, 6.02],
];

describe("design token contrast (WCAG 2.x)", () => {
  it("computes the reference ratios exactly", () => {
    tokens.set("t-black", "#000000");
    tokens.set("t-white", "#FFFFFF");
    expect(contrast("t-white", "t-black")).toBeCloseTo(21, 10);
    expect(contrast("t-black", "t-black")).toBe(1);
  });

  it.each(PAIRS)("%s on %s meets %d:1 and matches design.md", (fg, bg, required, documented) => {
    const ratio = contrast(fg, bg);
    expect(ratio).toBeGreaterThanOrEqual(required);
    expect(Math.abs(ratio - documented)).toBeLessThan(0.01);
  });
});
