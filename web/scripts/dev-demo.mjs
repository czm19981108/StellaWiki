import {spawn} from "node:child_process";
import {createRequire} from "node:module";

const require = createRequire(import.meta.url);
const next = require.resolve("next/dist/bin/next");
const forwardedArgs = process.argv.slice(2);
const devArgs = forwardedArgs.length > 0 ? ["dev", ...forwardedArgs] : ["dev", "-p", "3200"];
const child = spawn(process.execPath, [next, ...devArgs], {
  stdio: "inherit",
  env: {...process.env, STELLAWIKI_PORTAL_DEMO: "1"},
});

child.on("exit", code => process.exit(code ?? 0));
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => child.kill(signal));
}
