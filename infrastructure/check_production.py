# ruff: noqa: S105, S108, S603, S607 -- it starts docker, with a password for a customer who lives for a minute
"""Starts UrbanClime as a server would run it, with HTTPS from a local certificate, and checks what only shows
there: the only way in, private downloads, error mails, and a backup that brings it all back after a disaster.

    uv run --project services/api python infrastructure/check_production.py

It uses its own project name, passwords, volumes and folder, and removes them at the end. Ports 80 and 443 of
this computer must be free.
"""

import json
import re
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2 as httpx

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "urbanclime.localhost"
SITE, FILES = f"https://{DOMAIN}", f"https://files.{DOMAIN}"
PASSWORD = "correct horse battery"
SERVICES = "db redis cache storage mail api web https worker-solar backup".split()
OVERRIDE = """
services:
  https: {ports: !override ["127.0.0.1:80:80", "127.0.0.1:443:443"]}
  mail: {ports: !override []}
"""

LOSE_A_FILE = """
from sqlalchemy import select
from app import storage
from app.db import SessionLocal
from app.models import ProjectFile
storage.delete(SessionLocal().scalar(select(ProjectFile.storage_key)))
"""

FIND_A_FILE = """
import sys
from botocore.exceptions import ClientError
from app import storage
try:
    storage.get(sys.argv[1])
    print("there")
except ClientError as error:
    print("not there" if error.response["Error"]["Code"] == "NoSuchKey" else error)
"""

# Every name under .localhost is this computer, but not every system knows that.
_lookup = socket.getaddrinfo
socket.getaddrinfo = lambda host, *rest, **more: _lookup(
    "127.0.0.1" if str(host).endswith(".localhost") else host, *rest, **more
)


class Stack:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        (folder / "override.yml").write_text(OVERRIDE)
        (folder / "backups").mkdir()
        values = {
            "DOMAIN": DOMAIN,
            "POSTGRES_PASSWORD": secrets.token_hex(32),
            "S3_ACCESS_KEY": secrets.token_hex(32),
            "S3_SECRET_KEY": secrets.token_hex(32),
            "SMTP_HOST": "mail",
            "SMTP_PORT": "1025",
            "SMTP_STARTTLS": "false",
            "MAIL_FROM": "UrbanClime <no-reply@example.com>",
            "ERROR_EMAILS_TO": "ops@example.com, second@example.com",
            "BACKUP_FOLDER": str(folder / "backups"),
        }
        (folder / "env").write_text("".join(f"{k}={v}\n" for k, v in values.items()))

    def __call__(self, *command: str, fails: bool = False) -> str:
        files = [
            ROOT / "docker-compose.yml",
            ROOT / "docker-compose.production.yml",
            self.folder / "override.yml",
        ]
        start = ["docker", "compose", "-p", "urbanclime-check", "--profile", "local-mail"]
        start += ["--env-file", str(self.folder / "env"), *(part for f in files for part in ("-f", str(f)))]
        done = subprocess.run([*start, *command], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        said = done.stdout + done.stderr
        if (done.returncode != 0) != fails:
            sys.exit(f"docker compose {' '.join(command)} ended with {done.returncode}:\n{said[-3000:]}")
        return said

    def up(self) -> None:
        self("up", "-d", "--build", "--wait", *SERVICES)

    def mails(self, search: str) -> list[dict]:
        found = json.loads(
            self("exec", "-T", "mail", "wget", "-qO-", "http://127.0.0.1:8025/api/v1/messages")
        )
        return [m for m in found["messages"] if search in m["Subject"]]


def check(what: str, ok: object, said: str = "") -> None:
    print(("ok      " if ok else "FAILED  ") + what, flush=True)
    if not ok:
        raise SystemExit(said[-2000:] or 1)


def until(what: str, ready, seconds: float = 40) -> None:
    deadline = time.monotonic() + seconds
    while not (found := ready()) and time.monotonic() < deadline:
        time.sleep(0.5)
    check(what, found)


def browser(stack: Stack) -> httpx.Client:
    root = stack("exec", "-T", "https", "cat", "/data/caddy/pki/authorities/local/root.crt")
    trust = ssl.create_default_context(cadata=root)
    return httpx.Client(base_url=SITE, verify=trust, headers={"Origin": SITE}, timeout=60)


def the_only_way_in(stack: Stack, web: httpx.Client) -> None:
    open_ports = {
        line.split()[0]
        for line in stack(
            "ps", "--format", "{{.Service}} {{range .Publishers}}{{.PublishedPort}} {{end}}"
        ).splitlines()
        if re.search(r" [1-9]\d*", line)
    }
    check("only the https service can be reached from outside", open_ports == {"https"})
    plain = httpx.get(f"http://{DOMAIN}/o/x")
    check("plain http is sent on to https", plain.headers["location"] == f"{SITE}/o/x")
    page = web.get("/")
    check(
        "the certificate is trusted and the app answers",
        page.status_code == 200 and "UrbanClime" in page.text,
    )
    check(
        "browsers are told to keep using https",
        "max-age=31536000" in page.headers["strict-transport-security"],
    )
    check(
        "the content security policy is there",
        "default-src 'self'" in page.headers["content-security-policy"],
    )
    check("the API's own pages are off", web.get("/api/openapi.json").status_code == 404)
    check("everything the app needs works", all(web.get("/api/v1/health/ready").json().values()))
    web.get("/api/v1/health", headers={"X-Forwarded-For": "203.0.113.9"})
    proxy = stack("exec", "-T", "https", "hostname", "-i").split()[0]

    def visitor() -> list[str]:
        return re.findall(r'(\S+) \[\S+\] "GET /api/v1/health"', stack("logs", "web"))

    until("the visit is in the log", visitor)
    check("visitors can't choose their address", visitor()[-1] != "203.0.113.9")
    check("and aren't mistaken for the proxy", visitor()[-1] != proxy)


def a_customer(web: httpx.Client) -> dict:
    """Someone with a file, a design and a finished simulation."""
    name = "asha@example.com"
    made = web.post("/api/v1/auth/register", json={"name": "Asha", "email": name, "password": PASSWORD})
    cookie = made.headers["set-cookie"].lower()
    check(
        "sign-in is kept in a cookie that only https can carry", "secure" in cookie and "httponly" in cookie
    )
    organization = web.get("/api/v1/auth/me").json()["organizations"][0]["id"]
    project = web.post(f"/api/v1/organizations/{organization}/projects",
                       json={"name": "Patna campus", "type": "building_design"}).json()  # fmt: skip
    at = f"/api/v1/projects/{project['id']}"
    content = b"%PDF-1.7\n" + secrets.token_bytes(5000)
    file = web.post(f"{at}/files", files={"file": ("plan.pdf", content, "application/pdf")}).json()
    ring = [[85.143, 25.617], [85.144, 25.617], [85.144, 25.618], [85.143, 25.618], [85.143, 25.617]]
    web.put(f"{at}/site", json={"boundary": {"type": "Polygon", "coordinates": [ring]}, "origin": "drawn",
                                "base_revision": 0})  # fmt: skip
    design = web.post(f"{at}/designs", json={"name": "Option A"}).json()
    house = json.loads((ROOT / "services/api/tests/data/house.json").read_text())["scene"]
    scene = {**house, "origin": design["scene"]["origin"]}
    web.put(f"{at}/designs/{design['id']}", json={"scene": scene, "base_revision": 1}).raise_for_status()
    settings = {"engine": "solar", "dates": ["2026-06-21"], "step_minutes": 60, "cell_m": 5}
    job = web.post(f"{at}/simulations", json={"design_id": design["id"], "settings": settings}).json()
    until(
        "a simulation runs", lambda: web.get(f"{at}/simulations/{job['id']}").json()["status"] == "completed"
    )
    return {
        "at": at,
        "file": f"{at}/files/{file['id']}",
        "content": content,
        "result": f"{at}/simulations/{job['id']}/outputs/surfaces.json",
    }


def downloads(web: httpx.Client, his: dict) -> None:
    link = web.get(his["file"] + "/download").headers["location"]
    check("a download goes to the files address", link.startswith(FILES + "/"))
    check("a signed link gives the file", web.get(link).content == his["content"])
    check("a changed signature doesn't", web.get(link[:-4] + "0000").status_code == 403)
    path = link.split("?")[0]
    check("neither does a link without one", web.get(path).status_code == 404)
    check("nothing can be written there", web.put(link, content=b"x").status_code == 404)
    check("nor listed", web.get(f"{FILES}/urbanclime?list-type=2").status_code == 404)


def intact(web: httpx.Client, his: dict, result: bytes) -> bool:
    link = web.get(his["file"] + "/download").headers["location"]
    return web.get(link).content == his["content"] and web.get(his["result"]).content == result


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="urbanclime-check-", ignore_cleanup_errors=True) as folder:
        stack = Stack(Path(folder).resolve())
        try:
            stack.up()
            web = browser(stack)
            the_only_way_in(stack, web)
            his = a_customer(web)
            downloads(web, his)
            result = web.get(his["result"]).content

            said = stack("exec", "-T", "backup", "backup", "now")
            check(
                "a backup is made and can be restored",
                re.search(r"1 accounts and all [1-9]\d* files", said),
                said,
            )
            first = stack("exec", "-T", "backup", "backup", "list").split()[-1]
            said = stack("exec", "-T", "backup", "backup", "restore", first, fails=True)
            check("nothing is restored under a running app", "still using the database" in said)
            said = stack("exec", "-T", "backup", "backup", "restore", "../../etc", fails=True)
            check("only a real copy can be named", "no copy called" in said)

            second = web.post(
                f"{his['at']}/files", files={"file": ("b.csv", b"a,b\n1,2\n", "text/csv")}
            ).json()
            link = web.get(f"{his['at']}/files/{second['id']}/download").headers["location"]
            later = link.split("?")[0].split("/urbanclime/")[1]  # its name in the storage
            session = {"Cookie": "; ".join(f"{k}={v}" for k, v in web.cookies.items())}
            check("the session works", web.get("/api/v1/auth/me", headers=session).status_code == 200)
            web.delete(his["file"]).raise_for_status()
            time.sleep(1.1)  # copies are named by the second
            away = [
                "run",
                "--rm",
                "-T",
                "-e",
                "BACKUP_REMOTE=/tmp/away",
                "--entrypoint",
                "sh",
                "backup",
                "-c",
            ]
            said = stack(*away, "backup now && find /tmp/away -type f")
            check("the next copy is complete too, without the deleted file", "can be restored" in said, said)
            kept = [line for line in said.splitlines() if line.startswith("/tmp/away/")]
            check("a second copy goes elsewhere", sum(line.endswith(".dump") for line in kept) == 2, said)
            check(
                "with the files",
                any("/files/" in k for k in kept) and any("/removed/" in k for k in kept),
                said,
            )

            said = stack("exec", "-T", "backup", "backup", "check", first)
            check("but the first copy can still bring it back", "can be restored" in said, said)

            stack("exec", "-T", "api", "python", "-c", LOSE_A_FILE)
            soon = (datetime.now(UTC) + timedelta(seconds=6)).strftime("%H:%M:%S")
            stack("run", "-d", "--name", "urbanclime-check-nightly", "-e", f"BACKUP_AT={soon}", "backup")
            until("a file lost from the storage is noticed the same night, and mailed",
                  lambda: stack.mails("the backup failed"))  # fmt: skip
            to = {a["Address"] for m in stack.mails("the backup failed") for a in m["To"]}
            check("to everybody named", to >= {"ops@example.com", "second@example.com"})
            subprocess.run(["docker", "rm", "-f", "urbanclime-check-nightly"], capture_output=True)
            check("the second file is the one that was lost", second["name"] == "b.csv")

            stack("stop", "storage")
            broken = web.post(f"{his['at']}/files", files={"file": ("c.csv", b"a,b\n1,2\n", "text/csv")})
            check(
                "an error is hidden from the visitor", broken.status_code == 500 and "our side" in broken.text
            )
            until("and mailed to the people who run it", lambda: stack.mails("UrbanClime error: "))

            stack("down", "--volumes")  # the disaster: only the folder with the backups is left
            stack.up()
            web = browser(stack)
            login = {"email": "asha@example.com", "password": PASSWORD}
            check(
                "after a disaster nobody has an account",
                web.post("/api/v1/auth/login", json=login).status_code == 401,
            )
            stack("stop", "api", "worker-solar")
            said = stack("run", "--rm", "--no-deps", "backup", "restore", first)
            check("the copy is restored", f"Restored {first}" in said)
            stack.up()
            said = stack("exec", "-T", "api", "python", "-c", FIND_A_FILE, later)
            check("only files that the copy lists come back", "not there" in said, said)
            check(
                "sessions from before the copy have ended",
                web.get("/api/v1/auth/me", headers=session).status_code == 401,
            )
            check(
                "the customer can sign in again",
                web.post("/api/v1/auth/login", json=login).status_code == 200,
            )
            check("and has the file and the results back, byte for byte", intact(web, his, result))
        finally:
            subprocess.run(["docker", "rm", "-f", "urbanclime-check-nightly"], capture_output=True)
            stack("down", "--volumes", "--rmi", "local")
    print("Everything works.")


if __name__ == "__main__":
    main()
