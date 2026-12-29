// Parse test/source snapshots with Acorn, as in check_javascript.mjs.
// Project JavaScript is input text and is never executed.
import { readFileSync } from "node:fs";
import { parse } from "acorn";

const request = JSON.parse(readFileSync(0, "utf8"));
const result = Object.create(null);

function signature(node) {
  return JSON.stringify(node, (key, value) => {
    if (["start", "end"].includes(key)) return undefined;
    return typeof value === "bigint" ? String(value) : value;
  });
}

function visit(node, callback) {
  if (!node?.type) return;
  callback(node);
  for (const child of Object.values(node)) {
    if (Array.isArray(child)) {
      for (const item of child) visit(item, callback);
    } else {
      visit(child, callback);
    }
  }
}

for (const [key, text] of Object.entries(request)) {
  // Only numbered before/after snapshots need detailed AST signatures.
  // The live import graph needs bindings, test names and references.
  const snapshot = /#\d+$/.test(key);
  const tree = parse(text, { ecmaVersion: "latest", sourceType: "module" });
  const testFile = /(?:\.test|\.spec)\.mjs(?:#\d+)?$/.test(key);
  const tests = Object.create(null);
  const testRefs = Object.create(null);
  const aliases = Object.create(null);
  const symbols = Object.create(null);
  const context = [];
  const sources = new Set();

  visit(tree, (node) => {
    if (
      node.type === "ImportDeclaration" ||
      node.type === "ExportNamedDeclaration" ||
      node.type === "ExportAllDeclaration" ||
      node.type === "ImportExpression"
    ) {
      if (typeof node.source?.value === "string") {
        sources.add(node.source.value);
        if (node.type === "ImportDeclaration") {
          aliases[node.source.value] = Object.fromEntries(
            node.specifiers
              .filter((specifier) => specifier.type === "ImportSpecifier")
              .map((specifier) => [
                specifier.imported.name,
                specifier.local.name,
              ]),
          );
        }
      }
    }
    if (!testFile || node.type !== "CallExpression") return;
    if (
      (node.callee.object?.name === "test" ||
        node.callee.object?.object?.name === "test") &&
      ["only", "skip", "fixme", "todo", "fail"].includes(
        node.callee.property?.name,
      )
    ) {
      throw new Error(`${key}: focused or skipped test`);
    }
    if (node.callee.name !== "test") return;
    const [arg] = node.arguments;
    if (!["Literal", "TemplateLiteral"].includes(arg?.type)) {
      throw new Error(`${key}: dynamic test title`);
    }
    const title = text.slice(arg.start + 1, arg.end - 1);
    if (!title || Object.hasOwn(tests, title)) {
      throw new Error(`${key}: duplicate or empty test title`);
    }
    tests[title] = snapshot ? signature(node) : "";
    const refs = new Set();
    visit(node, (child) => {
      if (child.type === "Identifier") refs.add(child.name);
    });
    testRefs[title] = [...refs];
    // Keep surrounding setup/parameter generation in the module signature.
    for (const key of Object.keys(node)) delete node[key];
  });

  for (const entry of snapshot ? tree.body : []) {
    const node = entry.declaration ?? entry;
    if (entry.type === "ExpressionStatement" && !entry.expression.type)
      continue;
    if (node.type === "ClassDeclaration" && node.id) {
      const descriptors = [];
      for (const member of node.body.body) {
        if (member.type === "MethodDefinition" && !member.computed) {
          const key = `${node.id.name}.${member.key.name ?? member.key.value}`;
          symbols[key] = (symbols[key] ?? "") + signature(member);
        } else {
          descriptors.push(member);
        }
      }
      symbols[node.id.name] = signature({ ...node, body: descriptors });
    } else if (node.type === "FunctionDeclaration" && node.id) {
      symbols[node.id.name] = signature(node);
    } else {
      context.push(signature(entry));
    }
  }

  result[key] = [tests, symbols, context, [...sources], testRefs, aliases];
}
process.stdout.write(JSON.stringify(result));
