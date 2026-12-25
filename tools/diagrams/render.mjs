// Render the Mermaid fences to local SVGs. No CDN or browser is needed at reading time.
import { readdir, readFile, writeFile, mkdir } from "node:fs/promises";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";
import { join, sep } from "node:path";
import mermaid from "mermaid";

const docs = fileURLToPath(new URL("../../docs/", import.meta.url));
const output = join(docs, "assets", "diagrams");
const checking = process.argv.includes("--check");
const expected = new Set();
await mkdir(output, { recursive: true });
mermaid.initialize({ theme: "default", securityLevel: "strict", deterministicIds: true });
for (const file of (await readdir(docs, {recursive:true})).sort()) {
  if (!file.endsWith(".md")) continue;
  const text = await readFile(join(docs, file), "utf8");
  let i = 0;
  for (const match of text.matchAll(/^`{3}mermaid\n([\s\S]*?)\n`{3}$/gm)) {
    const source = match[1];
    const name = file.slice(0, -3).split(sep).join("-") + "-" + ++i;
    const hash = createHash("sha256").update(source).digest("hex");
    const {svg} = await mermaid.render(name, source);
    if (/<script\b|<foreignObject\b|\son[a-z]+\s*=|\shref=["']https?:/iu.test(svg))
      throw new Error("Unexpected active element in " + name);
    // Give text a light outline where a sequence diagram's vertical lifeline passes
    // through a horizontal message. Keep the text selectable and the SVG self-contained.
    const readable = svg.replace(
      /<text class="(messageText|sectionTitle|loopText)" /gu,
      '<text class="$1" paint-order="stroke fill" stroke="white" stroke-width="4" stroke-linejoin="round" ',
    );
    const data = "<!-- sensorflow-source " + hash + " -->\n" + readable.trim() + "\n";
    const path = join(output, name + ".svg");
    if (checking) {
      if (data !== await readFile(path,"utf8")) throw new Error("Stale diagram " + name);
    } else {
      await writeFile(path, data, "utf8");
    }
    expected.add(name + ".svg");
  }
}
for (const file of await readdir(output)) {
  if (file.endsWith(".svg") && !expected.has(file)) throw new Error("Unreferenced diagram " + file);
}
if (!expected.size) throw new Error("No Mermaid diagrams found");
console.log((checking ? "Verified" : "Rendered"), expected.size, "local diagrams.");
