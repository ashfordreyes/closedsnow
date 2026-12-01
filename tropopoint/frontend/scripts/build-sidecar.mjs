// Freezes the FastAPI backend into one executable and places it where Tauri's
// `externalBin` expects it: src-tauri/binaries/tropopoint-api-<target-triple>[.exe].
//
//   python -m venv backend/.venv && backend/.venv/bin/pip install "backend[build]"
//   npm run build:sidecar
//
// PYTHON overrides the interpreter (it must have the backend and pyinstaller installed).
import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, rmSync } from "node:fs";
import { delimiter, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const backend = resolve(here, "../../backend");
const binaries = resolve(here, "../src-tauri/binaries");
const work = resolve(here, "../.sidecar-build");
const windows = process.platform === "win32";

const venvPython = join(backend, ".venv", windows ? "Scripts/python.exe" : "bin/python");
const python = process.env.PYTHON || (existsSync(venvPython) ? venvPython : windows ? "python" : "python3");

// Tauri names the sidecar after the Rust host triple, e.g. x86_64-unknown-linux-gnu.
const triple = /host: (\S+)/.exec(execFileSync("rustc", ["-vV"], { encoding: "utf8" }))?.[1];
if (!triple) throw new Error("Could not read the host target triple from `rustc -vV`.");

const collect = ["xradar", "h5netcdf", "pyproj"].flatMap((name) => ["--collect-all", name]);
const submodules = ["uvicorn", "s3fs"].flatMap((name) => ["--collect-submodules", name]);

execFileSync(python, [
  "-m", "PyInstaller", "--noconfirm", "--onefile", "--name", "tropopoint-api",
  "--distpath", join(work, "dist"), "--workpath", join(work, "build"), "--specpath", work,
  "--paths", backend, ...collect, ...submodules, "--hidden-import", "app.main",
  // Read at import time by app/stations.py; PyInstaller cannot see it. SRC<sep>DEST, sep is : or ;
  "--add-data", `${join(backend, "app", "station_altitudes.json")}${delimiter}app`,
  join(backend, "desktop_entry.py"),
], { stdio: "inherit", cwd: backend });

mkdirSync(binaries, { recursive: true });
const built = join(work, "dist", windows ? "tropopoint-api.exe" : "tropopoint-api");
const target = join(binaries, `tropopoint-api-${triple}${windows ? ".exe" : ""}`);
copyFileSync(built, target);
rmSync(work, { recursive: true, force: true });
console.log(`Sidecar ready: ${target}`);
