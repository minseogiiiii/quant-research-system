// Imported only by the guarded, synthetic collector. No exchange-facing code.
import { renameSync, writeFileSync } from "node:fs";
import process from "node:process";

if (process.env.SOAK_TEST_FIXTURE !== "1") throw Error("F4_FIXTURE_ONLY");
function mark(name) {
  const t = process.hrtime.bigint().toString();
  const path = ".p0f4-clock-" + name;
  writeFileSync(path + ".tmp", t, { flag: "wx", mode: 0o600 });
  renameSync(path + ".tmp", path);
}
mark("start");
process.once("exit", () => mark("exit"));
