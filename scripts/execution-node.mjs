import { relative, sep } from "node:path";

// Run alongside Node's JUnit reporter, preserving the file lost in its output.
export default async function* (events) {
  for await (const { type, data } of events) {
    if (!["test:pass", "test:fail"].includes(type)) continue;
    if (data.details?.type === "suite") continue;
    const file = data.file
      ? relative(process.cwd(), data.file).split(sep).join("/")
      : "";
    yield JSON.stringify({
      file,
      title: data.name,
      passed: type === "test:pass" && !data.skip && !data.todo,
    }) + "\n";
  }
}
