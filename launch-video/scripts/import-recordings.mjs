// Bundle the real command outputs in public/recordings into src/recordings.json.
// The video draws every Twiggle screen from this file, so text on screen is
// exactly what the recorded run printed. Run after recording/record.sh.
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const dir = new URL("../public/recordings/", import.meta.url).pathname;
const out = {};
for (const name of readdirSync(dir).sort()) {
  const key = name.replace(/\.[^.]+$/, "");
  const text = readFileSync(join(dir, name), "utf8");
  if (name.endsWith(".json")) out[key] = JSON.parse(text);
  else if (/\.(txt|diff|log)$/.test(name)) out[key] = text;
}
writeFileSync(new URL("../src/recordings.json", import.meta.url), JSON.stringify(out, null, 1) + "\n");
console.log("src/recordings.json:", Object.keys(out).join(", "));
