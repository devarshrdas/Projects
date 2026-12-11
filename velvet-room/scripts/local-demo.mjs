import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { readdir, readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { PGlite } from "@electric-sql/pglite";
import { vector } from "@electric-sql/pglite/vector";
import { PGLiteSocketServer } from "@electric-sql/pglite-socket";

const path = (relative) => fileURLToPath(new URL(relative, import.meta.url));
const root = path("../");
const interpreter = path(process.platform === "win32" ? "../.venv/Scripts/python.exe" : "../.venv/bin/python");
const python = process.env.VELVET_PYTHON ?? interpreter;
if (!process.env.VELVET_PYTHON && !existsSync(interpreter)) {
  throw new Error("Create .venv and install the Python package before starting the demo.");
}
const next = path("../frontend/node_modules/next/dist/bin/next");
if (!existsSync(next)) throw new Error("Run npm ci --prefix frontend before starting the demo.");

function port(name, fallback) {
  const value = Number(process.env[name] ?? fallback);
  if (!Number.isInteger(value) || value < 1024 || value > 65535) throw new Error(`Invalid ${name}.`);
  return value;
}

function launch(command, args, options) {
  const child = spawn(command, args, { stdio: "inherit", ...options });
  const finished = new Promise((resolve, reject) => {
    child.once("exit", (code, signal) => resolve(code ?? (signal ? 1 : 0)));
    child.once("error", reject);
  });
  return { child, finished };
}

const frontendPort = port("VELVET_DEMO_FRONTEND_PORT", 3000);
const apiPort = port("VELVET_DEMO_API_PORT", 8000);
if (frontendPort === apiPort) throw new Error("The demo frontend and API need different ports.");

const db = await PGlite.create({ extensions: { vector } });
const socket = new PGLiteSocketServer({ db, port: 0, host: "127.0.0.1" });
const running = [];
let stopping = false;
let resolveStop;
const interrupted = new Promise((resolve) => { resolveStop = resolve; });
function stop() {
  stopping = true;
  resolveStop();
}
process.once("SIGINT", stop);
process.once("SIGTERM", stop);

try {
  await db.exec("create role anon; create role authenticated; create role service_role bypassrls");
  for (const migration of (await readdir(path("../supabase/migrations/"))).sort()) {
    await db.exec(await readFile(path(`../supabase/migrations/${migration}`), "utf8"));
  }
  await socket.start();
  const dsn = `postgresql://postgres:postgres@${socket.getServerConn()}/postgres?sslmode=disable`;
  const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => !key.startsWith("VELVET_")));
  const packs = await readdir(path("../data/packs/"), { withFileTypes: true });
  for (const folder of packs.filter((entry) => entry.isDirectory())) {
    const loader = launch(python, ["-m", "backend.data_loaders.cli", path(`../data/packs/${folder.name}`), "--apply"], {
      cwd: root,
      env: { ...env, VELVET_INGEST_DATABASE_URL: dsn },
    });
    running.push(loader);
    const result = await Promise.race([loader.finished, interrupted]);
    if (result === undefined) break;
    if (result !== 0) throw new Error("The local data pack install failed.");
  }
  const origin = `http://127.0.0.1:${frontendPort}`;
  if (!stopping) {
    running.push(launch(python, ["-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", String(apiPort)], {
      cwd: root,
      env: { ...env, VELVET_DATABASE_URL: dsn, VELVET_FRONTEND_ORIGIN: origin },
    }));
    running.push(launch(process.execPath, [next, "dev", "--hostname", "127.0.0.1", "--port", String(frontendPort)], {
      cwd: path("../frontend/"),
      env: {
        ...env,
        VELVET_API_ORIGIN: `http://127.0.0.1:${apiPort}`,
        NEXT_PUBLIC_SUPABASE_URL: "",
        NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: "",
      },
    }));
    console.log(`Velvet Room local demo at ${origin}. Press Ctrl+C to exit.`);
    const code = await Promise.race([interrupted, ...running.slice(-2).map(({ finished }) => finished)]);
    if (code) process.exitCode = code;
  }
} finally {
  const stillRunning = running.filter(({ child }) => child.exitCode === null && child.signalCode === null);
  for (const { child } of stillRunning) child.kill();
  await Promise.allSettled(stillRunning.map(({ finished }) => finished));
  await socket.stop();
  await db.close();
}
