const {copyFileSync, mkdirSync} = require("node:fs");
mkdirSync("public", {recursive: true});
for (const file of ["ui.js", "style.css", "login.js", "demo-a.csv", "demo-b.csv"]) {
  copyFileSync(file, `public/${file}`);
}

const {cpSync} = require("node:fs");
cpSync("fonts", "public/fonts", {recursive: true});
