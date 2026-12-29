const dishwasherPrograms = {
  auto1: "Auto 1",
  auto2: "Auto 2",
  auto3: "Auto 3",
  eco50: "Eco 50",
  glas40: ["Glas 40", "Glass 40"],
  intensiv70: ["Intensiv 70", "Intensive 70"],
  machinecare: ["Maschinenpflege", "Machine care"],
  nightwash: ["Nachtprogramm", "Night wash"],
  normal65: "Normal 65",
  prerinse: ["Vorspülen", "Pre-rinse"],
  quick45: ["Schnell 45", "Quick 45"],
  short60: ["Kurz 60", "Short 60"],
};

export function programLabel(value, language = "en") {
  if (typeof value !== "string") return value;
  const key = /^dishcare[._]dishwasher[._]program[._](.+)$/i
    .exec(value)?.[1]
    .toLowerCase();
  if (!Object.hasOwn(dishwasherPrograms, key)) return value;
  const label = dishwasherPrograms[key];
  return Array.isArray(label)
    ? label[/^de(?:-|$)/i.test(language) ? 0 : 1]
    : label;
}
