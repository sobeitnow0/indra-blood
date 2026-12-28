// The same as worker.py for pdf-lib: does one task and prints the seconds it took, start-up left out.
//
//   node worker.mjs MODULES TASK SMALL_FILE FOLDER FILE...
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const [modules, task, small, folder, ...paths] = process.argv.slice(2);
const { PDFDocument, degrees } = createRequire(join(modules, "here.js"))("pdf-lib");

const open = (path) => PDFDocument.load(readFileSync(path));
const save = async (pdf, name) => writeFileSync(join(folder, name), await pdf.save());

const work = {
  async merge(...paths) {
    const all = await PDFDocument.create();
    for (const path of paths) {
      const pdf = await open(path);
      for (const page of await all.copyPages(pdf, pdf.getPageIndices())) all.addPage(page);
    }
    await save(all, "new.pdf");
  },
  async split(path) {
    const pdf = await open(path);
    for (const i of pdf.getPageIndices()) {
      const one = await PDFDocument.create();
      one.addPage((await one.copyPages(pdf, [i]))[0]);
      await save(one, `${i}.pdf`);
    }
  },
  async rotate(path) {
    const pdf = await open(path);
    for (const page of pdf.getPages()) page.setRotation(degrees((page.getRotation().angle + 90) % 360));
    await save(pdf, "new.pdf");
  },
}[task];

await work(small);
await work(small);
for (const made of readdirSync(folder)) rmSync(join(folder, made));
const start = performance.now();
await work(...paths);
console.log(`\n${JSON.stringify({ seconds: (performance.now() - start) / 1000 })}`);
