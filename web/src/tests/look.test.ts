import { readFileSync } from "node:fs";

const css = readFileSync("src/app/globals.css", "utf8");
const colors: Record<string, string[]> = {};
for (const [, name, light, dark] of css.matchAll(/--([\w-]+): (?:light-dark\()?(#\w{6})(?:, (#\w{6})\))?;/g)) colors[name!] = [light!, dark ?? light!];

function brightness(color: string): number {
  const [red, green, blue] = [1, 3, 5].map((start) => {
    const part = parseInt(color.slice(start, start + 2), 16) / 255;
    return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function contrast(one: string, other: string): number {
  const [dark, light] = [brightness(one), brightness(other)].toSorted((a, b) => a - b) as [number, number];
  return (light + 0.05) / (dark + 0.05);
}

/** The minimum contrasts of WCAG 2.2 AA: 4.5 for text and 3 for controls and the focus. */
const PAIRS = [
  ...["page", "surface"].flatMap((back) => ["text", "secondary", "action", "danger"].map((front) => [front, back, 4.5] as const)),
  ["on-button", "button", 4.5],
  ["page", "text", 4.5],
  ["control", "page", 3],
  ["control", "surface", 3],
] as const;

test.each(PAIRS)("%s on %s has enough contrast in light and dark", (front, back, least) => {
  for (const mode of [0, 1]) expect(contrast(colors[front]![mode]!, colors[back]![mode]!)).toBeGreaterThanOrEqual(least);
});
