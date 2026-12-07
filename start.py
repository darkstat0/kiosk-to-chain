import os
import subprocess
import sys
import time
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "services" / "api"
FRONTEND = ROOT / "services" / "web"
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def setup():
    if not PYTHON.exists():
        print("Creating local Python environment…")
        venv.EnvBuilder(with_pip=True).create(VENV)
    subprocess.run(
        [str(PYTHON), "-m", "pip", "install", "-r", str(BACKEND / "requirements.txt")],
        check=True,
    )
    subprocess.run(["npm", "install"], cwd=FRONTEND, check=True)


def stop(processes):
    for process in processes:
        if process.poll() is None:
            process.terminate()
    for process in processes:
        if process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()


def main():
    setup()
    processes = [
        subprocess.Popen(
            [str(PYTHON), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000"],
            cwd=BACKEND,
        ),
        subprocess.Popen(
            ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173"],
            cwd=FRONTEND,
        ),
    ]
    print("\nKiosk2Chain is starting:")
    print("  Game: http://127.0.0.1:5173")
    print("  API:  http://127.0.0.1:8000/docs")
    print("Press Ctrl+C to stop both services.\n")
    try:
        while all(process.poll() is None for process in processes):
            time.sleep(0.25)
        failed = next((process for process in processes if process.returncode not in (None, 0)), None)
        if failed:
            raise subprocess.CalledProcessError(failed.returncode, failed.args)
    except KeyboardInterrupt:
        pass
    finally:
        stop(processes)


if __name__ == "__main__":
    main()
