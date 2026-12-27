// Confirm declarations with the same JavaScript grammar as the frontend.
// Source text, including test fixtures, is parsed but never executed here.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { parse } from "acorn";

const requested = JSON.parse(readFileSync(0, "utf8"));
const result = {};

for (const path of requested) {
  const text = readFileSync(path, "utf8");
  const ast = parse(text, {
    ecmaVersion: "latest",
    sourceType: "module",
    locations: true,
  });
  const tests = [];
  const signatures = [];
  const symbols = [];
  function visit(node) {
    if (!node || typeof node !== "object") return;
    if (node.type === "CallExpression" && node.callee.name === "test") {
      const arg = node.arguments[0];
      if (!["Literal", "TemplateLiteral"].includes(arg?.type)) {
        throw new Error(
          `${path}:${node.loc.start.line} – dynamischer Test ohne Titel`,
        );
      }
      signatures.push([
        arg.loc.start.line,
        createHash("sha256")
          .update(text.slice(node.start, node.end))
          .digest("hex"),
      ]);
      tests.push([text.slice(arg.start + 1, arg.end - 1), arg.loc.start.line]);
    }
    for (const child of Object.values(node)) {
      if (Array.isArray(child)) child.forEach(visit);
      else if (child?.type) visit(child);
    }
  }
  for (const entry of ast.body) {
    const node = entry.declaration ?? entry;
    if (node.type === "FunctionDeclaration" && node.id) {
      symbols.push([node.id.name, node.loc.start.line]);
    }
    if (node.type === "ClassDeclaration" && node.id) {
      for (const method of node.body.body) {
        if (method.type === "MethodDefinition" && !method.computed) {
          symbols.push([
            `${node.id.name}.${method.key.name}`,
            method.loc.start.line,
          ]);
        }
      }
    }
  }
  if (path.endsWith(".mjs")) visit(ast);
  result[path] = { tests, symbols, signatures };
}
process.stdout.write(JSON.stringify(result));
