"""Development server: Caddy serves the development build, rebuilt each time a
source file changes."""

# This does not use "doit auto" from the doit-auto1 plugin since it looks
# unmaintained (no commit since 2022). It also needs pyinotify, which is also
# unmaintained (not working on Python 3.14).

import ctypes
import json
import math
import os
import re
import select
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .. import config
from ..model.blogroll import FEEDS
from . import command, forward

WATCHED = (config.CONTENT, config.LAYOUT, config.ROOT / "ssg")
UNWATCHED = (config.ROOT / "ssg" / "tests",)
UNWATCHED_PARENTS = (config.CONTENT / "media" / "videos",)
# Files outside watched directories
WATCHED_FILES = (FEEDS,)
NIX_PROFILES = next(
    (d for d in (config.ROOT / ".direnv~", config.ROOT / ".direnv") if d.is_dir()),
    config.ROOT / ".direnv",
)
COLORS = {"build": "\033[36m", "caddy": "\033[35m", "search": "\033[33m"}
RESET = "\033[0m"

# Port for reload events, Caddy proxies /_reload to it
RELOAD_PORT = 8081
# Address of the search server, Caddy proxies /api/v0/search to it
SEARCH = ("127.0.0.5", "8089")

# From linux/inotify.h
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_FROM = 0x00000040
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE = 0x00000200
IN_Q_OVERFLOW = 0x00004000
IN_ISDIR = 0x40000000
EVENTS = IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE
EVENT = struct.Struct("iIII")

# Editor lock and backup files, Python cache, and temporary files
IGNORED = re.compile(
    r"^\.#|~$|^__pycache__$|\.tmp\.\d+\.[0-9a-f]+$|\.tmp$|^sed[0-9A-Za-z]{6}$"
)

# Delay without changes before building, after a first change and after
# a change following a recent one
QUIET = (0.05, 1.0)
# Delay without changes before updating the search index
PAGEFIND_QUIET = 5.0


def unwatched(path: Path) -> bool:
    return path in UNWATCHED or path.parent in UNWATCHED_PARENTS


class Watcher:
    """Watch directories for changes with inotify."""

    def __init__(self, directories: Iterable[Path]) -> None:
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self.libc.inotify_init1(os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "cannot initialize inotify")
        self.directories: dict[int, Path] = {}
        # Directories where new subdirectories are watched too
        self.recursive: set[int] = set()
        # Only these names in some directories
        self.only: dict[int, set[str]] = {}
        self.last = float("-inf")
        for directory in directories:
            self.add(directory)

    def add(self, top: Path) -> None:
        """Watch a directory and its subdirectories."""
        if top.name == "__pycache__" or unwatched(top):
            return
        for directory, dirnames, _ in top.walk():
            dirnames[:] = [
                d
                for d in dirnames
                if d != "__pycache__" and not unwatched(directory / d)
            ]
            self.watch(directory, recursive=True)

    def watch(self, directory: Path, recursive: bool = False) -> int | None:
        """Watch a directory, without its subdirectories."""
        wd = self.libc.inotify_add_watch(self.fd, os.fsencode(directory), EVENTS)
        if wd < 0:
            error = os.strerror(ctypes.get_errno())
            print(f"cannot watch {directory}: {error}", file=sys.stderr)
            return None
        self.directories[wd] = directory
        if recursive:
            self.recursive.add(wd)
        return wd

    def watch_file(self, path: Path) -> None:
        """Watch a file. Watch its directory to also see it replaced."""
        wd = self.watch(path.parent)
        if wd is not None:
            self.only.setdefault(wd, set()).add(path.name)

    def changes(self, timeout: float) -> list[str]:
        """Wait for changes and return the changed files. When a change comes
        less than QUIET[1] after the previous one, wait until there are no more
        changes for QUIET[1]. Otherwise, wait only for QUIET[0]."""
        changed: dict[str, None] = {}
        delay = QUIET[1]
        while select.select([self.fd], [], [], timeout)[0]:
            timeout = delay if changed else 0
            names = self.read()
            if not names:
                continue
            now = time.monotonic()
            if not changed and now - self.last >= QUIET[1]:
                delay = QUIET[0]
            self.last = now
            changed |= dict.fromkeys(names)
            timeout = delay
        return list(changed)

    def read(self) -> list[str]:
        """Read pending events. Return the changed files."""
        changed = []
        data = os.read(self.fd, 65536)
        offset = 0
        while offset < len(data):
            wd, mask, _, size = EVENT.unpack_from(data, offset)
            offset += EVENT.size
            name = os.fsdecode(data[offset : offset + size].rstrip(b"\0"))
            offset += size
            if mask & IN_Q_OVERFLOW:
                changed.append("(too many events)")
                continue
            if IGNORED.search(name):
                continue
            if wd in self.only and name not in self.only[wd]:
                continue
            path = self.directories[wd] / name
            if mask & IN_ISDIR and unwatched(path):
                continue
            changed.append(str(path.relative_to(config.ROOT)))
            if (
                wd in self.recursive
                and mask & IN_ISDIR
                and mask & (IN_CREATE | IN_MOVED_TO)
            ):
                self.add(path)
        return changed


def caddy_log(line: str) -> str:
    """Format a JSON log line from Caddy."""
    try:
        entry = json.loads(line)
        when = time.strftime("%H:%M:%S", time.localtime(entry["ts"]))
        if "request" not in entry:
            return f"{when} {entry['level']}: {entry['msg']}"
        request = entry["request"]
        return (
            f"{when} {request['client_ip']} {entry['status']} "
            f'"{request["method"]} {request["uri"]}"'
        )
    except ValueError, TypeError, KeyError:
        return line


FORMATS = {"caddy": caddy_log}


def spawn(name: str, args: list[str], **kwargs: Any) -> subprocess.Popen[str]:
    process = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        **kwargs,
    )
    prefix = f"{COLORS[name]}{name:6}{RESET} │ "
    threading.Thread(
        target=forward,
        args=(prefix, process.stdout, FORMATS.get(name, str)),
        daemon=True,
    ).start()
    return process


class Reloader(ThreadingHTTPServer):
    """Tell browsers to reload the page after each build, with server-sent
    events."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", RELOAD_PORT), ReloadHandler)
        self.condition = threading.Condition()
        self.builds = 0
        self.run = time.time_ns()

    def reload(self) -> None:
        with self.condition:
            self.builds += 1
            self.condition.notify_all()


class ReloadHandler(BaseHTTPRequestHandler):
    server: Reloader

    def do_GET(self) -> None:
        if self.path != "/_reload":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        condition = self.server.condition
        with condition:
            seen = self.server.builds
        version = f"{self.server.run}-{seen}"
        try:
            # Browsers send the last ID back when they reconnect
            if self.headers.get("Last-Event-ID", version) != version:
                self.wfile.write(b"data: reload\n\n")
            self.wfile.write(f"id: {version}\n\n".encode())
            self.wfile.flush()
            while True:
                with condition:
                    if self.server.builds == seen:
                        condition.wait(30)
                    builds = self.server.builds
                if builds != seen:
                    seen = builds
                    version = f"{self.server.run}-{seen}"
                    self.wfile.write(f"id: {version}\ndata: reload\n\n".encode())
                else:
                    # Keep the connection open
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except ConnectionError:
            pass

    def log_message(self, *args: Any) -> None:
        pass


def build(target: str) -> bool:
    process = spawn(
        "build",
        [sys.executable, "-m", "doit", target],
        cwd=config.ROOT,
        env=os.environ | {"PYTHONUNBUFFERED": "1"},
    )
    return process.wait() == 0


def status(message: str, color: int = 32) -> None:
    print(f"\033[34;1m▶ \033[{color};1m{message}\033[0m", flush=True)


def profiles() -> dict[str, str]:
    """Targets of the Nix profiles of direnv."""
    return {
        path.name: os.readlink(path)
        for path in NIX_PROFILES.glob("flake-profile-*")
        if path.is_symlink()
    }


def check() -> bool:
    """Check the new code of this command can be imported."""
    process = subprocess.run(
        [sys.executable, "-c", f"import {__name__}"], cwd=config.ROOT, check=False
    )
    return process.returncode == 0


def restart() -> None:
    """Run this command again in a new process, with the environment from
    direnv when available."""
    args = ["-m", "doit", *sys.argv[1:]]
    if os.environ.get("DIRENV_DIR"):
        os.execvp("direnv", ["direnv", "exec", str(config.ROOT), "python", *args])
    os.execv(sys.executable, [sys.executable, *args])


@command()
def serve() -> None:
    """Serve the development build on http://localhost:8080."""
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    output = config.MODES["development"].output
    watcher = Watcher(WATCHED)
    for path in WATCHED_FILES:
        watcher.watch_file(path)
    environment = None
    if os.environ.get("DIRENV_DIR") and NIX_PROFILES.is_dir():
        watcher.watch(NIX_PROFILES)
        environment = profiles()
    myself = {
        str(Path(f).relative_to(config.ROOT)) for f in (__file__, config.__file__)
    }
    restarting = False
    reloader = Reloader()
    threading.Thread(target=reloader.serve_forever, daemon=True).start()
    caddy = None
    search = None
    with tempfile.TemporaryDirectory(prefix="caddy-") as run:
        conf = Path(run) / "Caddyfile"

        def start() -> subprocess.Popen[str]:
            process = spawn(
                "caddy",
                ["caddy", "run", "--config", str(conf)],
                env=os.environ | {"XDG_CONFIG_HOME": run, "XDG_DATA_HOME": run},
            )
            status("serving on http://localhost:8080")
            return process

        def start_search() -> subprocess.Popen[str] | None:
            if search is not None:
                search.terminate()
                search.wait()
            server = output / "search.mjs"
            if not server.exists() or not (output / "pagefind").exists():
                return None
            return spawn("search", ["node", str(server), *SEARCH])

        try:
            # Serve the previous build while building
            previous = output / "Caddyfile"
            if previous.exists():
                conf.write_text(previous.read_text())
                caddy = start()
            search = start_search()
            first = True
            pagefind_at = math.inf
            while True:
                if caddy is not None and caddy.poll() is not None:
                    status("caddy exited", 31)
                    return
                if not first:
                    changed = watcher.changes(1)
                    sources = [
                        c for c in changed if Path(c).parts[0] != NIX_PROFILES.name
                    ]
                    if sources != changed and profiles() != environment:
                        status("environment changed", 33)
                        restarting = True
                        break
                    if not sources:
                        if time.monotonic() >= pagefind_at:
                            pagefind_at = math.inf
                            if not build("pagefind"):
                                status("cannot update search index", 31)
                            search = start_search()
                        continue
                    changed = sources
                    names = ", ".join(changed[:3])
                    if len(changed) > 3:
                        names += f" and {len(changed) - 3} more"
                    status(f"changed: {names}", 33)
                    if myself.intersection(changed):
                        if check():
                            restarting = True
                            break
                        status("cannot restart, waiting for changes", 31)
                        continue
                first = False
                pagefind_at = math.inf
                if not build("prune"):
                    status("build failed, waiting for changes", 31)
                    continue
                new = (output / "Caddyfile").read_text()
                if not conf.exists() or conf.read_text() != new:
                    conf.write_text(new)
                    if caddy is None:
                        caddy = start()
                    else:
                        os.kill(caddy.pid, signal.SIGUSR1)
                        status("caddy reloaded")
                reloader.reload()
                pagefind_at = time.monotonic() + PAGEFIND_QUIET
        except KeyboardInterrupt:
            pass
        finally:
            if caddy is not None:
                caddy.terminate()
                caddy.wait()
            if search is not None:
                search.terminate()
                search.wait()
    if restarting:
        status("restarting", 33)
        restart()
