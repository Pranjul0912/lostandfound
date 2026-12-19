import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const finditDir = path.join(__dirname, 'findit');
const venvDir = path.join(finditDir, '.venv');
const pythonBin = path.join(venvDir, 'bin', 'python');
const pipBin = path.join(venvDir, 'bin', 'pip');

function resolvePort() {
  const args = process.argv.slice(2);
  for (let i = 0; i < args.length; i++) {
    if (args[i] === '--port' && args[i + 1]) return args[i + 1];
    if (args[i].startsWith('--port=')) return args[i].split('=')[1];
  }
  return process.env.PORT || '3000';
}

function hasWorkingDjangoEnv() {
  if (!fs.existsSync(pythonBin)) return false;
  try {
    execFileSync(
      pythonBin,
      ['-c', 'import django, rest_framework, PIL, dotenv, whitenoise, psycopg'],
      { cwd: finditDir, stdio: 'ignore' }
    );
    return true;
  } catch {
    return false;
  }
}

function bootstrapPythonEnv() {
  console.log('[FindIt] Bootstrapping Python virtual environment...');
  if (!fs.existsSync(pythonBin)) {
    try {
      execFileSync('python3', ['-m', 'venv', venvDir], {
        cwd: finditDir,
        stdio: 'inherit',
      });
    } catch {
      execFileSync('python3', ['-m', 'venv', '--without-pip', venvDir], {
        cwd: finditDir,
        stdio: 'inherit',
      });
    }
  }

  if (!fs.existsSync(pipBin)) {
    const getPipPath = '/tmp/findit-get-pip.py';
    execFileSync('curl', ['-fsSL', 'https://bootstrap.pypa.io/get-pip.py', '-o', getPipPath], {
      stdio: 'inherit',
    });
    execFileSync(pythonBin, [getPipPath], { cwd: finditDir, stdio: 'inherit' });
    fs.rmSync(getPipPath, { force: true });
  }

  execFileSync(pipBin, ['install', '--no-cache-dir', '-r', 'requirements.txt'], {
    cwd: finditDir,
    stdio: 'inherit',
  });

  if (!fs.existsSync(path.join(finditDir, 'db.sqlite3'))) {
    execFileSync(pythonBin, ['manage.py', 'migrate', '--noinput'], {
      cwd: finditDir,
      stdio: 'inherit',
    });
  }

  if (!fs.existsSync(path.join(finditDir, 'staticfiles'))) {
    execFileSync(pythonBin, ['manage.py', 'collectstatic', '--noinput'], {
      cwd: finditDir,
      stdio: 'inherit',
    });
  }
}

if (!hasWorkingDjangoEnv()) {
  bootstrapPythonEnv();
}

const port = resolvePort();
const child = spawn(
  pythonBin,
  ['manage.py', 'runserver', `0.0.0.0:${port}`, '--noreload'],
  {
    cwd: finditDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      PYTHONUNBUFFERED: '1',
    },
  }
);

const shutdown = (signal) => {
  if (!child.killed) {
    child.kill(signal);
  }
};

process.on('SIGINT', () => shutdown('SIGINT'));
process.on('SIGTERM', () => shutdown('SIGTERM'));

child.on('exit', (code, signal) => {
  if (signal) {
    process.kill(process.pid, signal);
  } else {
    process.exit(code ?? 0);
  }
});
