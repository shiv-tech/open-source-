// Include upstream notices and CSS terms outside Vite's JS license collection.
import { URL } from "node:url";
import { appendFile, readFile, copyFile } from "node:fs/promises";

const root = new URL("../../../", import.meta.url);
const output = new URL("src/sensorflow/web/", root);
const licenses = new URL("third-party-licenses.txt", output);
const dependencies = new URL("../node_modules/", import.meta.url);
for (const file of [
  "echarts/NOTICE",
  "echarts/licenses/LICENSE-d3",
  "tailwindcss/LICENSE",
]) {
  const terms = await readFile(new URL(file, dependencies), "utf8");
  await appendFile(licenses, "\n\n## " + file + "\n\n" + terms.trim() + "\n");
}
await copyFile(new URL("LICENSE", root), new URL("LICENSE.txt", output));
await copyFile(new URL("NOTICE.md", root), new URL("NOTICE.txt", output));
