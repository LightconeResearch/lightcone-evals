#!/usr/bin/env node
// Print an agent-skills hook spec (tests/<plugin>.yaml) with its tool pins
// filled in, exactly as agent-skills scripts/e2e-hooks.mjs does: the
// `<tool>@x.y.z` / `<tool>==x.y.z` placeholders get the plugin's pinned
// versions from skills.config.json, and `{pin:<tool>}` the bare version.
// The pins come from agent-skills' own scripts/lib.mjs, so they cannot drift.
//
//   node resolve_spec.mjs <agent-skills checkout> <spec file>
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [root, specFile] = process.argv.slice(2);
if (!root || !specFile) {
  console.error("usage: resolve_spec.mjs <agent-skills checkout> <spec file>");
  process.exit(2);
}
const lib = await import(pathToFileURL(join(resolve(root), "scripts", "lib.mjs")).href);
const model = lib.loadModel();
const byName = Object.fromEntries(model.config.plugins.map((p) => [p.name, p]));
const text = readFileSync(specFile, "utf8");
const plugin = text.match(/^plugin:\s*([\w.-]+)\s*$/m)?.[1];
if (!plugin || !byName[plugin]) {
  console.error(`${specFile}: \`plugin\` must name a plugin from skills.config.json`);
  process.exit(1);
}
const tools = lib.pluginTools(plugin, byName);
process.stdout.write(
  lib.applyPins(text, tools).replace(/\{pin:([\w.+-]+)\}/g, (_, tool) => {
    if (!tools[tool]) {
      console.error(`${specFile}: {pin:${tool}} names no tool pinned by plugin \`${plugin}\``);
      process.exit(1);
    }
    return tools[tool];
  }),
);
