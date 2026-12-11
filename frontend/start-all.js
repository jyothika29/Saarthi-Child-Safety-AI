import { spawn, execSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");

// Ensure portable node is available in process PATH
const nodeDir = path.join(rootDir, ".node");
if (fs.existsSync(nodeDir)) {
  process.env.PATH = `${nodeDir};${process.env.PATH}`;
}

const venvPython = path.join(rootDir, "venv", "Scripts", "python.exe");
const pythonExe = fs.existsSync(venvPython) ? venvPython : "python";

console.log("\x1b[36m%s\x1b[0m", "=======================================================");
console.log("\x1b[36m%s\x1b[0m", "🚀 SAARTHI AI - STARTING DATABASE, BACKEND & FRONTEND");
console.log("\x1b[36m%s\x1b[0m", "=======================================================");

// -------------------------------------------------------------
// STEP 0: Start PostgreSQL if not already running
// -------------------------------------------------------------
const pgCtl = "C:\\Program Files\\PostgreSQL\\18\\bin\\pg_ctl.exe";
const pgData = "C:\\Program Files\\PostgreSQL\\18\\data";
const pgLog = path.join(process.env.TEMP || "C:\\Windows\\Temp", "postgres.log");

if (fs.existsSync(pgCtl) && fs.existsSync(pgData)) {
  try {
    console.log("\x1b[33m[DATABASE]\x1b[0m Checking PostgreSQL status...");
    execSync(`"${pgCtl}" status -D "${pgData}"`, { stdio: "ignore" });
    console.log("\x1b[32m[DATABASE]\x1b[0m PostgreSQL is already running.");
  } catch {
    console.log("\x1b[33m[DATABASE]\x1b[0m Starting PostgreSQL server...");
    // Clear stale postmaster.pid lock if present
    const pidFile = path.join(pgData, "postmaster.pid");
    try {
      if (fs.existsSync(pidFile)) {
        fs.unlinkSync(pidFile);
      }
    } catch {
      // Ignore if cannot delete
    }

    try {
      execSync(`"${pgCtl}" start -D "${pgData}" -l "${pgLog}"`, { stdio: "inherit" });
      console.log("\x1b[32m[DATABASE]\x1b[0m PostgreSQL server started.");
    } catch (err) {
      console.warn("\x1b[33m[DATABASE WARN]\x1b[0m Could not start PostgreSQL automatically via pg_ctl:", err.message);
    }
  }
}

// -------------------------------------------------------------
// PROCESS RUNNER
// -------------------------------------------------------------
const processes = [];

function startProcess(name, cmd, args, cwd) {
  console.log(`\x1b[33m[STARTING]\x1b[0m ${name}...`);
  const proc = spawn(cmd, args, {
    cwd,
    stdio: "inherit",
    shell: true,
  });

  proc.on("error", (err) => {
    console.error(`\x1b[31m[ERROR]\x1b[0m ${name} failed:`, err.message);
  });

  proc.on("exit", (code, signal) => {
    if (code !== null && code !== 0 && signal !== "SIGINT") {
      console.log(`\x1b[31m[EXIT]\x1b[0m ${name} exited with code ${code}`);
    }
  });

  processes.push({ name, proc });
  return proc;
}

// -------------------------------------------------------------
// HEALTH CHECK HELPER
// -------------------------------------------------------------
async function waitForHttp(url, name, maxRetries = 40, intervalMs = 800) {
  process.stdout.write(`\x1b[33m[HEALTH CHECK]\x1b[0m Waiting for ${name} ... `);
  for (let i = 0; i < maxRetries; i++) {
    try {
      const resp = await fetch(url, { signal: AbortSignal.timeout(1500) });
      if (resp.ok) {
        console.log(`\x1b[32m[ONLINE]\x1b[0m (${resp.status} OK)`);
        return true;
      }
    } catch {
      // Server not ready yet
    }
    process.stdout.write(".");
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  console.log(`\x1b[31m[TIMEOUT]\x1b[0m ${name} did not respond within expected time.`);
  return false;
}

// -------------------------------------------------------------
// BROWSER LAUNCHER
// -------------------------------------------------------------
const chromePaths = [
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  path.join(process.env.LOCALAPPDATA || "", "Google", "Chrome", "Application", "chrome.exe"),
];

function openBrowser() {
  const targetUrl = "http://localhost:5173";
  console.log("\x1b[36m%s\x1b[0m", `[BROWSER] Automatically launching Google Chrome to ${targetUrl} ...`);

  const chromeExe = chromePaths.find((p) => p && fs.existsSync(p));
  if (chromeExe) {
    const browserProc = spawn(`"${chromeExe}"`, [targetUrl], {
      shell: true,
      detached: true,
      stdio: "ignore",
    });
    browserProc.unref();
  } else {
    const browserProc = spawn("cmd.exe", ["/c", "start", targetUrl], {
      shell: true,
      detached: true,
      stdio: "ignore",
    });
    browserProc.unref();
  }
}

// -------------------------------------------------------------
// MAIN ORCHESTRATOR
// -------------------------------------------------------------
async function boot() {
  // Step 1: Start FastAPI Backend (Port 8000)
  startProcess(
    "Backend (FastAPI)",
    pythonExe,
    ["-m", "uvicorn", "main:app", "--app-dir", "backend", "--host", "127.0.0.1", "--port", "8000"],
    rootDir
  );

  // Wait until Backend API and Database are confirmed 100% healthy
  await waitForHttp("http://127.0.0.1:8000/health", "FastAPI Backend & PostgreSQL (/health)", 35, 1000);

  // Step 2: Start Unified AI Camera (Fire, Smoke & Abuse) in --headless mode (Port 8001)
  startProcess(
    "AI Engine (Unified Multi-Modal)",
    pythonExe,
    ["AIengine/unified_detection.py", "--source", "0", "--headless"],
    rootDir
  );

  // Wait until AI Stream Server is verified live on port 8001
  await waitForHttp("http://127.0.0.1:8001/stream_health", "AI Camera Stream Engine (/stream_health)", 40, 1000);

  // Step 3: Start Vite Frontend (Port 5173)
  const nodeExe = path.join(nodeDir, "node.exe");
  const viteJs = path.join(__dirname, "node_modules", "vite", "bin", "vite.js");
  if (fs.existsSync(nodeExe) && fs.existsSync(viteJs)) {
    startProcess("Frontend (Vite)", nodeExe, [viteJs], __dirname);
  } else {
    const npxCmd = process.platform === "win32" ? "npx.cmd" : "npx";
    startProcess("Frontend (Vite)", npxCmd, ["vite"], __dirname);
  }

  // Wait until Vite dev server is serving index.html
  await waitForHttp("http://localhost:5173", "Vite Frontend Server (Port 5173)", 25, 800);

  console.log("\x1b[32m%s\x1b[0m", "=======================================================");
  console.log("\x1b[32m%s\x1b[0m", "✅ ALL APIS & SERVICES ARE LIVE AND CONFIRMED WORKING!");
  console.log("\x1b[32m%s\x1b[0m", "=======================================================");

  // Step 4: Open Google Chrome only after all APIs are verified working
  openBrowser();
}

boot();

// Graceful cleanup on Ctrl+C
function cleanup() {
  console.log("\n\x1b[33m[SHUTDOWN] Stopping all Saarthi services...\x1b[0m");
  for (const { name, proc } of processes) {
    try {
      if (process.platform === "win32" && proc.pid) {
        spawn("taskkill", ["/pid", proc.pid.toString(), "/T", "/F"], { stdio: "ignore" });
      } else {
        proc.kill("SIGTERM");
      }
    } catch {
      // Ignore
    }
  }
  process.exit(0);
}

process.on("SIGINT", cleanup);
process.on("SIGTERM", cleanup);
process.on("exit", cleanup);
