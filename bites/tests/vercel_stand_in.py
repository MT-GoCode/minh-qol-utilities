"""The Vercel CLI as bites uses it, on a folder: FAKE_VERCEL_ROOT holds the project's env and its deploys.

It does what the real CLI did when we tried it: link writes .env.local and .gitignore, env pull writes KEY="value"
lines, and deploy --json prints the deployment with its productionUrl.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT, URL = Path(os.environ["FAKE_VERCEL_ROOT"]), os.environ["FAKE_VERCEL_URL"]
ENV = ROOT / "env.json"
args = sys.argv[1:]
if args[:1] == ["--token"]:
    args = args[2:]
env = json.loads(ENV.read_text()) if ENV.exists() else {}
here = Path.cwd()

match args:
    case ["link", "--yes", "--project", "bites"]:
        (here / ".vercel").mkdir(exist_ok=True)
        (here / ".vercel/project.json").write_text(json.dumps({"projectName": "bites"}))
        (here / ".env.local").write_text("VERCEL_OIDC_TOKEN=\"t\"\n")
        (here / ".gitignore").write_text(".env*.local\n")
    case ["env", "pull", file, "--environment", "production", "--yes"]:
        Path(file).write_text("# Created by Vercel CLI\n" + "".join(f'{k}="{v}"\n' for k, v in env.items()))
    case ["env", "add", name, "production", "--value", value, "--no-sensitive", "--force", "--yes"]:
        ENV.write_text(json.dumps({**env, name: value}))
    case ["blob", "create-store", "bites", "--access", "private", "--yes", "--environment", "production"]:
        ENV.write_text(json.dumps({**env, "BLOB_READ_WRITE_TOKEN": "blob"}))
    case ["deploy", "--prod", "--yes", "--json"]:
        if (ROOT / "fail").exists():
            sys.exit("Error: the deployment failed")
        deploys = ROOT / "deploys"
        out = deploys / str(len(list(deploys.glob("*"))) if deploys.exists() else 0)
        shutil.copytree(here, out, ignore=shutil.ignore_patterns(".vercel"))
        (out / ".deployed").write_text(str(time.time()))
        print(json.dumps({"status": "ok", "deployment": {"url": f"{URL}/{out.name}", "productionUrl": URL, "readyState": "READY"}}))
    case _:
        sys.exit(f"vercel stand-in: no {args}")
