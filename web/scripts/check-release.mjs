// Stops a release if the contact details are missing.
import { readFile } from "node:fs/promises";

const operator = JSON.parse(await readFile(new URL("../operator.json", import.meta.url), "utf8"));
const missing = ["name", "address", "email"].filter((field) => !operator[field]?.trim());
if (missing.length > 0) {
  console.error(`web/operator.json is not complete. Missing: ${missing.join(", ")}.`);
  process.exit(1);
}
