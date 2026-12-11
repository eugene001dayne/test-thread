"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const path = require("node:path");

const root = path.join(__dirname, "..");
const manifest = require("../package.json");

test("the client needs no other packages", () => {
  assert.equal(manifest.dependencies, undefined);
});

test("it declares the Node versions it needs", () => {
  assert.equal(manifest.engines.node, ">=20");
});

test("it points at its own entry file and type declarations", () => {
  assert.equal(manifest.main, "index.js");
  assert.equal(manifest.types, "index.d.ts");
});

test("only the client files are published", () => {
  const output = execFileSync("npm", ["pack", "--dry-run", "--json"], {
    cwd: root,
    encoding: "utf8",
    shell: process.platform === "win32",
  });
  const files = JSON.parse(output)[0].files.map((f) => f.path).sort();
  assert.deepEqual(files, ["README.md", "index.d.ts", "index.js", "package.json"]);
});

test("the package says where its source lives", () => {
  assert.equal(manifest.repository.directory, "testthread-js");
});
