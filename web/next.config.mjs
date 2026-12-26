import { mkdirSync, copyFileSync } from "node:fs";
mkdirSync("public", { recursive: true });
copyFileSync("../data/clean.pdf", "public/clean.pdf");
export default { output: "export", devIndicators: false, images: { unoptimized: true } };
