"""``enzo``: the one command an installed Enzo needs (#23, ADR 0016).

enzo           the terminal app, in a new chat (the gateway and its database start with it)
enzo -c        the terminal app, in the last chat (--continue)
enzo setup     the guided setup again (the first `enzo` runs it): accounts, then extras
enzo web       the web app in your browser
enzo ask       one message from a shell or script: the reply on stdout, then exit (--json)
enzo doctor    check this installation, with a fix for each problem
enzo logs      what Enzo did, from its log (-f to keep watching; attach it to a bug report)
enzo trace     one task step by step: models, tokens, tools and approvals (last, or a turn id)
enzo eval      measure Enzo on a fixed set of tasks with your models; --compare two runs
enzo verify    run the build checklist end to end and write the evidence report
enzo backup    copy chats, memories, files and settings into one file (never keys or sign-ins)
enzo restore   put a backup back (--replace over an Enzo with chats; --trust for one made elsewhere)
enzo update    update to the latest release
enzo stop      stop Enzo running in the background for reminders
enzo serve     run the gateway in the foreground
enzo service   keep Enzo on at all times on this machine (what `enzo deploy` sets up there)
"""

import argparse
import atexit
import contextlib
import dataclasses
import difflib
import json
import logging
import os
import platform
import re
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Iterator
from importlib import resources
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, NoReturn
from urllib.parse import urlsplit

import httpx2

from enzo import __version__, gateway_token, launcher, logs, rosetta, tui, updates
from enzo.config import Settings
from enzo.deploy import record
from enzo.deploy.remote import DeployError
from enzo.deploy.service import ServiceError
from enzo.deploy.ssh import SshError
from enzo.deploy.tunnel import TunnelError
from enzo.paths import data_dir, private_dir, shown, state_dir
from enzo.store.reach import DatabaseUnreachableError, NewerDatabaseError
from enzo.updates import INSTALL

if TYPE_CHECKING:
    from enzo.backup import Folders

OK, BAD, NOTE = "✓", "✗", "·"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        """A mistyped command: the one it could be, not a list of all of them."""
        # Newer Pythons 3.13 list the choices without quotes.
        wrong = re.match(
            r"argument command: invalid choice: '([^']*)' \(choose from (.*)\)", message
        )
        if wrong is None:
            super().error(message)
        near = difflib.get_close_matches(wrong[1], re.findall(r"[\w-]+", wrong[2]), n=1)
        meant = f" Did you mean: enzo {near[0]}?" if near else ""
        self.exit(
            2, f"{BAD} There is no command '{wrong[1]}'.{meant} See them all with: enzo --help\n"
        )


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0915 - one parser for every command
    parser = _Parser(prog="enzo", description="Enzo, your personal AI agent.")
    parser.add_argument("--version", action="version", version=f"enzo {__version__}")
    parser.add_argument(
        "-c", "--continue", dest="last", action="store_true", help="reopen your last chat"
    )
    where = parser.add_mutually_exclusive_group()
    where.add_argument(
        "--remote", metavar="HOST", help="open your always-on Enzo there (enzo deploy)"
    )
    where.add_argument(
        "--local", action="store_true", help="open this computer's own Enzo, even when deployed"
    )
    commands = parser.add_subparsers(dest="command", metavar="command")

    def command(name: str, *, help: str, description: str | None = None) -> argparse.ArgumentParser:
        about = description or f"{help[0].upper()}{help[1:]}."
        return commands.add_parser(name, help=help, description=about)

    chat_parser = command("chat", help="open the terminal app (what `enzo` alone does)")
    chat_parser.add_argument(
        "-c", "--continue", dest="last", action="store_true", help="reopen your last chat"
    )
    connect_parser = command(
        "connect", help="open your always-on Enzo through SSH (what `enzo` does once deployed)"
    )
    connect_parser.add_argument("host", nargs="?", help="where it runs (default: the deployed one)")
    connect_parser.add_argument(
        "-c", "--continue", dest="last", action="store_true", help="reopen your last chat"
    )
    command("setup", help="the guided setup: your model account, then search, Google and GitHub")
    command("web", help="open the web app in your browser")
    ask_parser = command(
        "ask", help="send one message, print the reply and exit (for scripts and other agents)"
    )
    ask_parser.add_argument("words", nargs="*", help="the message (text piped in is added)")
    ask_parser.add_argument("--json", action="store_true", help="print the result as JSON")
    ask_parser.add_argument(
        "--no-stdin", dest="read_stdin", action="store_false", help="ignore piped input"
    )
    ask_chat = ask_parser.add_mutually_exclusive_group()
    ask_chat.add_argument("--chat", metavar="ID", help="continue this chat")
    ask_chat.add_argument(
        "-c", "--continue", dest="last", action="store_true", help="continue your last chat"
    )
    notes_parser = command(
        "notes",
        help="manage folders Enzo can search read-only",
        description="Folders Enzo can search read-only. With no action, lists them.",
    )
    notes_actions = notes_parser.add_subparsers(dest="notes_action")
    notes_actions.add_parser("list", help="show the folders and their numbers")
    notes_add = notes_actions.add_parser("add", help="grant a folder for read-only note search")
    notes_add.add_argument("folder", metavar="FOLDER")
    notes_remove = notes_actions.add_parser("remove", help="revoke access to a folder")
    notes_remove.add_argument("folder", metavar="NUMBER_OR_FOLDER")
    deploy_parser = command(
        "deploy",
        help="keep Enzo working while this computer sleeps: run it on a machine you own (SSH)",
        description=(
            "enzo deploy user@host sets Enzo up there; then: enzo deploy status | logs | update | "
            "move | stop | start | remove"
        ),
    )
    deploy_parser.add_argument(
        "what", metavar="user@host | ACTION", help="where to deploy, or what to do with it"
    )
    deploy_parser.add_argument("--port", type=int, default=None, help="its port (default 8789)")
    deploy_parser.add_argument(
        "--package", metavar="WHEEL", help="install this wheel (built here) instead of a release"
    )
    deploy_parser.add_argument("--yes", action="store_true", help="don't ask (no copy of chats)")
    deploy_parser.add_argument(
        "--move",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="copy chats and memory there (default: ask)",
    )
    deploy_parser.add_argument(
        "--delete-data", action="store_true", help="remove: also delete Enzo's data there"
    )
    deploy_parser.add_argument(
        "-n", "--lines", type=_count, default=40, help="logs: how many lines"
    )
    deploy_parser.add_argument("-f", "--follow", action="store_true", help="logs: keep watching")
    deploy_parser.add_argument("--json", action="store_true", help="logs: the lines as written")
    command("doctor", help="check this installation and say how to fix problems")
    logs_parser = command("logs", help="show what Enzo did, from its log")
    logs_parser.add_argument(
        "-n", "--lines", type=_count, default=40, metavar="N", help="how many lines (default 40)"
    )
    logs_parser.add_argument("-f", "--follow", action="store_true", help="keep showing new lines")
    logs_parser.add_argument("--json", action="store_true", help="the lines as written (JSON)")
    logs_parser.add_argument("--path", action="store_true", help="only say where the log is")
    trace_parser = command("trace", help="one task step by step: models, tokens, tools, approvals")
    trace_parser.add_argument(
        "turn", nargs="?", default="last", help="a turn id from `enzo logs` (t_…); default: last"
    )
    trace_parser.add_argument("--full", action="store_true", help="whole arguments and results")
    trace_parser.add_argument("--json", action="store_true", help="the trace as JSON")
    trace_parser.add_argument("--log", type=Path, metavar="PATH", help="read this log file")
    eval_parser = command("eval", help="measure Enzo on a fixed set of tasks")
    eval_parser.add_argument(
        "--brain",
        action="append",
        default=[],
        metavar="NAME",
        help="a model to test; repeat for more, or 'all' (default: each account's everyday one)",
    )
    eval_parser.add_argument(
        "--task",
        action="append",
        default=[],
        metavar="ID",
        help="only these tasks: an id, a prefix like memory, or a category",
    )
    eval_parser.add_argument(
        "--offline", action="store_true", help="skip the tasks that need the internet"
    )
    eval_parser.add_argument(
        "--compare",
        nargs=2,
        metavar=("BEFORE", "AFTER"),
        help="compare two saved runs (ids, paths, last, previous); exit 1 if the pass rate dropped",
    )
    eval_parser.add_argument("--runs", action="store_true", help="list the saved runs")
    verify_parser = command(
        "verify", help="check that everything Enzo promises works, with evidence"
    )
    verify_parser.add_argument(
        "--brain",
        action="append",
        default=[],
        metavar="NAME",
        help="a model to check; repeat for more, or 'all' (default: each account's everyday one)",
    )
    verify_parser.add_argument(
        "--check", action="append", default=[], metavar="NAME", help="only these checks"
    )
    verify_parser.add_argument(
        "--offline",
        action="store_true",
        help="a scripted brain plays the model: checks Enzo itself, no account or network",
    )
    backup_parser = command(
        "backup", help="copy your chats, memories, files and settings into one file"
    )
    backup_parser.add_argument(
        "--to", type=Path, default=None, help="the folder for it (default ~/Enzo-backups)"
    )
    backup_parser.add_argument(
        "--keep", type=int, default=None, help="keep only this many backups there, newest first"
    )
    restore_parser = command("restore", help="put a backup back")
    restore_parser.add_argument("file", type=Path, help="the backup (.tar.gz)")
    restore_parser.add_argument(
        "--replace",
        action="store_true",
        help="replace what this Enzo has now (it is backed up first)",
    )
    restore_parser.add_argument(
        "--trust",
        action="store_true",
        help=(
            "restore a backup this Enzo did not make (a new computer's first restore). "
            "Only your own: a backup can run programs here"
        ),
    )
    command("token", help="print the token your scripts send to Enzo's gateway")
    command("update", help="update Enzo to the latest release")
    command("stop", help="stop Enzo running in the background (for reminders)")
    serve = command("serve", help="run the gateway in the foreground")
    serve.add_argument("--managed", action="store_true", help=argparse.SUPPRESS)
    serve.add_argument("--service", action="store_true", help=argparse.SUPPRESS)
    service_parser = command("service", help="keep Enzo on at all times on this machine")
    service_parser.add_argument(
        "action", choices=["install", "status", "start", "stop", "remove", "restore"]
    )
    service_parser.add_argument("--port", type=int, default=None, help="the gateway's port")
    service_parser.add_argument("--json", action="store_true", help="answer as JSON")
    service_parser.add_argument(
        "--delete-data", action="store_true", help="remove: also delete Enzo's data here"
    )
    service_parser.add_argument("--replace", action="store_true", help=argparse.SUPPRESS)
    demo_parser = commands.add_parser(  # no `help`: not a user's command, so not in the list
        "demo", description="Run the hosted demo here: one private Enzo per invited visitor."
    )
    demo_parser.add_argument("action", choices=["serve", "invite", "list", "renew", "revoke"])
    demo_parser.add_argument("name", nargs="?", help="invite, renew, revoke: the visitor's name")
    demo_parser.add_argument(
        "--port", type=int, default=8800, help="serve: the front door's port on 127.0.0.1"
    )
    demo_parser.add_argument(
        "--url",
        default=os.environ.get("ENZO_DEMO_URL", ""),
        help="invite, list: the demo's public address, for whole links (or ENZO_DEMO_URL)",
    )
    args = parser.parse_args(argv)
    run: dict[str | None, Callable[[], int]] = {
        None: lambda: chat(last=args.last, remote=args.remote, local=args.local),
        "chat": lambda: chat(last=args.last, remote=args.remote, local=args.local),
        "connect": lambda: chat(last=args.last, remote=args.host or "", local=False),
        "setup": lambda: chat(remote=args.remote, local=args.local, setup=True),
        "web": lambda: web(remote=args.remote, local=args.local),
        "notes": lambda: notes(args),
        "ask": lambda: ask_once(
            " ".join(args.words),
            chat=args.chat,
            last=args.last,
            as_json=args.json,
            remote=args.remote,
            local=args.local,
            read_stdin=args.read_stdin,
        ),
        "deploy": lambda: run_deploy(args),
        "doctor": doctor,
        "logs": lambda: show_logs(
            lines=args.lines, keep=args.follow, as_json=args.json, path_only=args.path
        ),
        "trace": lambda: show_trace(args.turn, full=args.full, as_json=args.json, log=args.log),
        "eval": lambda: evaluate(
            brains=args.brain,
            tasks=args.task,
            offline=args.offline,
            compare_with=args.compare,
            runs=args.runs,
        ),
        "verify": lambda: verify(brains=args.brain, checks=args.check, offline=args.offline),
        "backup": lambda: backup(to=args.to, keep=args.keep),
        "restore": lambda: restore(args.file, replace=args.replace, trust=args.trust),
        "token": show_token,
        "update": update,
        "stop": stop,
        "serve": lambda: serve_gateway(managed=args.managed, service=args.service),
        "service": lambda: run_service(
            args.action,
            port=args.port,
            as_json=args.json,
            delete_data=args.delete_data,
            replace=args.replace,
        ),
        "demo": lambda: run_demo(args.action, args.name, port=args.port, url=args.url),
    }
    try:
        return run[args.command]()
    except KeyboardInterrupt:
        # Ctrl+C before or between the parts that handle it themselves (a download, the first
        # database setup): one plain line, never a traceback (#420).
        print("\nStopped.", file=sys.stderr)
        return 130
    except (
        launcher.LauncherError,
        tui.TuiError,
        ServiceError,
        DeployError,
        SshError,
        TunnelError,
        DatabaseUnreachableError,
        NewerDatabaseError,
    ) as exc:
        print(f"{BAD} {exc}", file=sys.stderr)
        return 1


#: The terminal app's exit code after an update from inside it: start it again (EX_TEMPFAIL).
RESTART = 75


def chat(
    *, last: bool = False, remote: str | None = None, local: bool = False, setup: bool = False
) -> int:
    """The terminal app: a new chat, or with ``last`` the chat used last (#57). Once Enzo is
    deployed (or with ``remote``), the always-on Enzo through SSH; ``local``: this computer's.
    ``setup``: the guided setup first, even when it was finished before (ADR 0048)."""
    dep = _deployment(remote, local=local)  # not deployed, or not there: said before a download
    with httpx2.Client(timeout=httpx2.Timeout(30.0, connect=15.0)) as http:
        app = tui.ensure(data_dir(), http, progress=print)
    on = dep is None and _stay_on()
    with _gateway(dep) as gateway, _ignoring_interrupts():
        env = {**os.environ, "ENZO_GATEWAY_URL": gateway.url}
        if gateway.token:
            env["ENZO_API_TOKEN"] = gateway.token
        argv = [str(app), "--continue"] if last else [str(app)]
        if setup:
            argv.append("--setup")
        code = subprocess.call(argv, env=env)  # noqa: S603 - our own verified binary
        if code == RESTART:
            # Updated from the app (ADR 0054): start again on the new code, which fetches the
            # new terminal app, in the last chat. Same pid: still one of the gateway's apps.
            again = [sys.executable, "-P", "-m", "enzo.cli", "-c", *(["--local"] if local else [])]
            os.execv(sys.executable, again)  # noqa: S606 - Enzo itself
    if on:
        _tell_it_stays()
    return code


def _stay_on() -> bool:
    """Turn Enzo's service on where it is not yet (ADR 0134). True: Enzo runs without this app."""
    from enzo.deploy import stay_on  # noqa: PLC0415

    return stay_on.ensure()


def _tell_it_stays() -> None:
    from enzo.deploy import stay_on  # noqa: PLC0415

    stay_on.tell()


def _deployment(remote: str | None, *, local: bool) -> record.Deployment | None:
    """The always-on Enzo to open, or None for this computer's own."""
    from enzo.deploy.remote import check_destination_matches  # noqa: PLC0415

    if local:
        return None
    saved = record.load(Settings().config_dir)
    if remote is None:
        return saved
    return check_destination_matches(saved, remote or None)


def run_deploy(args: argparse.Namespace) -> int:  # noqa: PLR0911 - one return per action
    """`enzo deploy user@host`, and what to do with it afterwards."""
    from enzo.deploy import remote  # noqa: PLC0415

    saved = record.load(Settings().config_dir)
    action = args.what
    if action not in ("status", "logs", "update", "move", "stop", "start", "remove"):
        if saved is not None and action not in (saved.destination, saved.name):
            msg = (
                f"Enzo is already deployed to {saved.destination}. One always-on Enzo per "
                "person: remove it first (enzo deploy remove), or update it (enzo deploy update)."
            )
            raise DeployError(msg)
        port = args.port or (saved.port if saved else None) or remote.DEFAULT_PORT
        opts = remote.Options(port=port, package=args.package, assume_yes=args.yes, move=args.move)
        return remote.deploy(action, opts)
    dep = remote.check_destination_matches(saved, None)
    if action == "status":
        return remote.status(dep)
    if action == "logs":
        return remote.logs(dep, lines=args.lines, follow=args.follow, as_json=args.json)
    if action == "update":
        return remote.update(dep, remote.Options(port=dep.port, package=args.package))
    if action == "move":
        url = remote.move.database_url(create=False)
        if url is None:
            print(f"{NOTE} This computer's Enzo has nothing to copy yet.")
            return 0
        remote.copy(remote.Remote(dep.destination), dep, url, say=print)
        return 0
    if action == "stop":
        return remote.stop(dep)
    if action == "start":
        return remote.start(dep)
    return remote.remove(dep, delete_data=args.delete_data, assume_yes=args.yes)


def web(*, remote: str | None = None, local: bool = False) -> int:
    dep = _deployment(remote, local=local)
    if dep is None and not web_bundled():
        print(f"{BAD} This copy of Enzo has no web app built in. From a clone: scripts/dev.sh web")
        return 1
    on = dep is None and _stay_on()
    with _gateway(dep) as gateway:
        print(f"Enzo is open at {gateway.url}" + ("" if on else "  (Ctrl+C here stops it)"))
        address = _web_address(gateway)
        if not webbrowser.open(address):
            # Over SSH, in WSL or with no desktop: without the link there is no way to sign in.
            print("No browser opened here. Open this link within a minute, it signs you in once:")
            print(f"  {address}")
        if on:  # it runs without this window
            _tell_it_stays()
            return 0
        with contextlib.suppress(KeyboardInterrupt):
            while True:
                time.sleep(3600)
    return 0


def _web_address(gateway: launcher.Gateway) -> str:
    """Where to open the browser: a link that signs it in with a one-time code (ADR 0097)."""
    if not gateway.token:
        return gateway.url
    with _gateway_client(gateway) as http:
        code = http.post("/auth/web-code").raise_for_status().json()["code"]
    return f"{gateway.url}/auth/web?code={code}"


def show_token() -> int:
    """`enzo token`: this installation's gateway token, for the user's own scripts."""
    print(gateway_token.serving_token(state_dir()).get_secret_value())
    return 0


def _ready_to_migrate(url: str, log: logging.Logger) -> bool:
    """Before the migrations: a restore that was cut is settled, then the database is backed up
    if they will change it. False, with the reason said, when either fails: nothing may change."""
    from enzo import backup as backups  # noqa: PLC0415

    try:
        if (said := backups.settle(url, _backup_folders())) is not None:
            log.warning("restore.settled", extra={"said": said})
            print(said, file=sys.stderr)
    except backups.BackupError as e:
        print(f"{BAD} {e}", file=sys.stderr)
        return False
    # A new version about to change the database backs it up first (the last two are kept):
    # going back to the older Enzo must never depend on the user having made a backup.
    try:
        before = backups.before_update(url, _backup_folders())
    except backups.BackupError as e:
        log.error("database.backup_before_update_failed")
        print(f"{BAD} {e}", file=sys.stderr)
        return False
    if before is not None:
        line = (
            f"Enzo {__version__} changes its database on this start: backed it up first to"
            f" {shown(before.path)} ({backups.size_words(before.size)})."
        )
        log.info("database.backed_up_before_update", extra={"bytes": before.size})
        print(line, file=sys.stderr)
    return True


def serve_gateway(*, managed: bool, service: bool = False) -> int:
    """The gateway in this process, on the bundled database unless ENZO_DATABASE_URL is set.

    ``service``: started by the service manager of an always-on machine (`enzo service`): it
    logs to its file only and never stops on its own."""
    import uvicorn  # noqa: PLC0415 - only the gateway process needs the server stack

    from enzo import bundled_db  # noqa: PLC0415
    from enzo.deploy.service import terminal_env  # noqa: PLC0415
    from enzo.gateway.app import create_app  # noqa: PLC0415
    from enzo.store.migrate import upgrade  # noqa: PLC0415

    # Uvicorn shuts down on SIGTERM, then raises the signal again. Python's default action would
    # end the process on the spot and skip the exit hooks that stop the bundled Postgres: exit
    # normally instead, so they run. Set first: a stop can come while the database starts.
    signal.signal(signal.SIGTERM, _exit_normally)
    kept = terminal_env() if service else None
    if service and (code := _not_now()) is not None:
        return code
    if kept is not None:
        os.environ.update(kept)
    # An installed gateway (started by the apps) writes only its log file (#48); `enzo serve`
    # also shows it on screen.
    logs.configure(file=log_file(), stream=None if managed or service else sys.stderr)
    log = logging.getLogger("enzo.cli")
    began = time.perf_counter()
    url = os.environ.get("ENZO_DATABASE_URL")
    watch: bundled_db.Watch | None = None
    if url is None:
        first = not bundled_db.set_up(data_dir())
        url = bundled_db.start(data_dir())
        watch = bundled_db.Watch(data_dir())
        log.info("database.ready", extra={"first_start": first, "ms": _ms_since(began)})
    if not _ready_to_migrate(url, log):
        return 1
    upgrade(url)  # every start: `enzo update` needs no separate migration step
    settings = Settings(database_url=url, api_token=gateway_token.serving_token(state_dir()))
    if managed or service:  # `enzo stop` finds either
        launcher.write_own_pid(state_dir())
        atexit.register(launcher.forget_own_pid, state_dir())
    log.info(
        "gateway.start",
        extra={"version": __version__, "port": settings.port, "ms": _ms_since(began)},
    )
    # Kept on for reminders after the last app closed: stop once none is left (spec §9.2).
    on_idle = (lambda: _stop_if_idle(state_dir())) if managed else None
    app = create_app(settings, on_idle=on_idle, web_sessions=state_dir() / "web-sessions.json")
    # log_config=None: uvicorn keeps the logging set up above instead of installing its own.
    # A stream an app keeps open (/events) would hold a stop forever: close it after 5 s.
    config = uvicorn.Config(
        app, settings.host, settings.port, log_config=None, timeout_graceful_shutdown=5
    )
    server = uvicorn.Server(config)
    restart = False

    def restart_soon() -> None:
        """After an update from the apps (ADR 0054): stop serving, then start again below."""
        nonlocal restart
        restart = server.should_exit = True

    # On another machine: updated from the user's computer, never from an app.
    app.state.always_on = service and kept is None
    app.state.restart = restart_soon
    app.state.database = watch  # what the apps say while it is down
    try:
        server.run()
    except KeyboardInterrupt:
        # Ctrl+C is how `enzo serve` stops: uvicorn has already shut down cleanly, then Python
        # raises the interrupt again. Say so in one line instead of a traceback (#420).
        log.info("gateway.stopped", extra={"by": "ctrl+c"})
        if not managed and not service:
            print("Enzo stopped.", file=sys.stderr)
        return 0
    if restart:
        _restart_on_new_code(log)
    return 0


def _not_now() -> int | None:
    """Why the service does not start, as its exit code (0: for good); None: it does."""
    port = _service_port()
    if port is None:
        return 0  # turned off since: only the service manager starts it again, after a crash
    os.environ["ENZO_PORT"] = str(port)
    if launcher.health(port) is None:
        return None
    # One Enzo runs already: never two on one database. Another user's: tried again later.
    return 0 if launcher.listener_is_mine(port) else 1


def _restart_on_new_code(log: logging.Logger) -> None:
    """Start this gateway again on the code just installed, in the same process: the launcher
    keeps tracking it by its pid, and the apps reconnect. The pid file stays (another app
    starting meanwhile must not start a second gateway on the same database); the other exit
    hooks run first (the bundled Postgres stops, and starts again with the new code)."""
    atexit.unregister(launcher.forget_own_pid)
    log.info("gateway.restart", extra={"version": __version__})
    atexit._run_exitfuncs()  # what a normal exit runs (logging's flush last), before the exec
    alone = "-I" if sys.flags.isolated else "-P"  # -P: not from its folder
    # Turned off meanwhile (ADR 0134): it goes on as an app's own gateway.
    off = _service_port() is None
    args = ["--managed" if off and a == "--service" else a for a in sys.argv[1:]]
    again = [sys.executable, alone, "-m", "enzo.cli", *args]
    os.execv(sys.executable, again)  # noqa: S606


def run_demo(action: str, name: str | None, *, port: int, url: str) -> int:
    """`enzo demo`: the hosted demo on this machine (ADR 0103, docs/ops/demo.md)."""
    from enzo.demo import invites  # noqa: PLC0415

    root = data_dir() / "demo"
    if action == "serve":
        import uvicorn  # noqa: PLC0415

        from enzo.demo.door import door  # noqa: PLC0415

        logs.configure(file=log_file(), stream=sys.stderr)
        # No access log: an invite link's path is the visitor's key.
        uvicorn.run(door(root), host="127.0.0.1", port=port, log_config=None, access_log=False)
        return 0
    if action == "list":
        for invite in invites.load(root).values():
            ends = "expired" if invite.expired() else f"works until {invite.expires[:10]}"
            print(f"{invite.name}  {url.rstrip('/')}/i/{invite.token}  ({ends})")
        return 0
    if not name:
        print(f"{BAD} enzo demo {action} needs the visitor's name", file=sys.stderr)
        return 2
    try:
        if action == "invite":
            invite = invites.create(root, name)
            print(f"{OK} Invited {name}. Their link: {url.rstrip('/')}/i/{invite.token}")
            print(
                f"{NOTE} It works until {invite.expires[:10]} (enzo demo renew {name} extends it)."
            )
            if not url:
                print(f"{NOTE} Put the demo's public address in front (or set ENZO_DEMO_URL).")
        elif action == "renew":
            invite = invites.renew(root, name)
            print(f"{OK} {name}'s link works again, until {invite.expires[:10]}.")
        else:
            invites.remove(root, name)
            print(f"{OK} {name}'s invite is gone: the demo stops their Enzo and deletes its data.")
    except invites.InviteError as exc:
        print(f"{BAD} {exc}", file=sys.stderr)
        return 1
    return 0


def run_service(
    action: str,
    *,
    port: int | None,
    as_json: bool,
    delete_data: bool = False,
    replace: bool = False,
) -> int:
    """`enzo service`: Enzo always on, on this machine (`enzo deploy` runs it over SSH)."""
    from enzo.deploy import service, stay_on  # noqa: PLC0415

    if action == "install":
        # Asked for JSON it is `enzo deploy`, setting up another machine of the user's.
        usual = service.DEFAULT_PORT if as_json else Settings().port
        done = service.install(
            service.this_enzo(),
            port or service.recorded_port() or usual,
            terminal=None if as_json else os.environ,
        )
        stay_on.chosen(on=done.ok)
        if as_json:
            print(service.to_json(done))
        elif done.ok:
            print(f"{OK} Enzo {done.version} is always on here, on 127.0.0.1:{done.port}.")
            for note in done.notes:
                print(f"{NOTE} {note}")
        else:
            print(f"{BAD} {done.problem}")
        return 0 if done.ok else 1
    if action == "status":
        found = service.status()
        print(service.to_json(found) if as_json else service.describe(found))
        return 0
    if action == "restore":
        from enzo.deploy import move  # noqa: PLC0415

        moved = move.restore(sys.stdin.buffer, replace=replace)
        print(moved.to_json() if as_json else moved.words())
        return 0 if moved.ok else 1
    return _switch_service(action, delete_data=delete_data)


def _switch_service(action: str, *, delete_data: bool) -> int:
    """`enzo service start`, `stop` or `remove`. With no service here they say so: systemctl
    would fail on a unit that isn't there, and "Removed" would be untrue."""
    from enzo.deploy import service, stay_on  # noqa: PLC0415

    if action == "remove":
        stay_on.chosen(on=False)
    if not delete_data and not service.installed():
        if action == "start":
            print(f"{BAD} {service.NOT_HERE}")
            return 1
        service.record_path().unlink(missing_ok=True)
        print(f"{NOTE} {service.NOT_HERE[:-1]}, so there is nothing to {action}.")
        return 0
    if action == "start":
        up = service.start()
        print(f"{OK} Enzo is on." if up else f"{BAD} Enzo did not start: `enzo service status`.")
        return 0 if up else 1
    if action == "stop":
        service.stop()
        print("Stopped Enzo here. It stays off, even after a restart, until `enzo service start`.")
        return 0
    deleted = service.remove(delete_data=delete_data)
    print("Enzo no longer stays on here." + (" Deleted: " + ", ".join(deleted) if deleted else ""))
    return 0


def _ms_since(began: float) -> int:
    return round((time.perf_counter() - began) * 1000)


def log_file() -> Path:
    return logs.log_dir(state_dir()) / logs.LOG_FILE


def _count(given: str) -> int:
    """A number of lines: 0 or more (``-n -3`` would show nothing and say nothing)."""
    try:
        n = int(given)
    except ValueError:
        n = -1
    if n < 0:
        msg = f"{given!r} is not a number of lines: use 0 or more"
        raise argparse.ArgumentTypeError(msg)
    return n


def show_logs(
    *, lines: int = 40, keep: bool = False, as_json: bool = False, path_only: bool = False
) -> int:
    """The end of Enzo's log, readable (or as written, to attach to a bug report)."""
    path = log_file()
    if path_only:
        print(path)
        return 0
    if not path.exists() and not keep:
        print(f"{NOTE} No log yet: Enzo writes {path} once it has started.")
        return 0

    def show(raw: str) -> str:
        return raw.rstrip("\n") if as_json else logs.readable(raw)

    if not keep:
        for raw in logs.last_lines(path, max(lines, 0)):
            print(show(raw))
        return 0
    with contextlib.suppress(KeyboardInterrupt):
        for raw in logs.follow(path, lines=max(lines, 0)):
            print(show(raw), flush=True)
    return 0


def show_trace(
    turn: str = "last", *, full: bool = False, as_json: bool = False, log: Path | None = None
) -> int:
    """`enzo trace`: one task from the ledgers, with what the log adds (spec §13.3, §15.4)."""
    import asyncio  # noqa: PLC0415 - only this command needs the store stack

    from enzo import bundled_db, tracing  # noqa: PLC0415
    from enzo.store.repository import Store  # noqa: PLC0415

    if log is not None and not log.is_file():
        print(f"{BAD} There is no log file at {shown(log)}. See where Enzo's is: enzo logs --path")
        return 1
    if turn != "last" and not tracing.TURN_ID.match(turn):
        # Said the same with or without a database: a fresh install must not hide a typo.
        print(f"{BAD} {turn!r} is not a turn id: they look like t_9f2c41aa01bc (see `enzo logs`)")
        return 1
    url = bundled_db.url_for_command(data_dir(), create=False)
    if url is None:
        print(f"{NOTE} Nothing to trace yet: Enzo has no database until it first starts.")
        return 0
    lines = log_lines(log)

    async def load() -> tracing.Trace:
        store = Store.from_url(url)
        try:
            return await tracing.load(store.engine, turn, log_lines=lines, full=full)
        finally:
            await store.close()

    try:
        found = asyncio.run(load())
    except tracing.TraceNotFoundError as exc:
        print(f"{BAD} {exc}")
        return 1
    print(found.model_dump_json(indent=2) if as_json else tracing.render(found))
    return 0


def log_lines(path: Path | None = None) -> list[str]:
    """Every line of the gateway's log, oldest file first (rotated ones included)."""
    current = path or log_file()
    files = [current.with_name(f"{current.name}.{n}") for n in range(logs.BACKUPS, 0, -1)]
    out: list[str] = []
    for file in [*files, current]:
        with contextlib.suppress(OSError):
            out.extend(file.read_text(encoding="utf-8", errors="replace").splitlines())
    return out


def verify(*, brains: list[str], checks: list[str], offline: bool) -> int:
    """`enzo verify` (``enzo.verify.command``): imported only when used, like `enzo eval`."""
    from enzo.verify import command  # noqa: PLC0415

    return command.main(brains=brains, checks=checks, offline=offline)


def evaluate(
    *,
    brains: list[str],
    tasks: list[str],
    offline: bool,
    compare_with: list[str] | None,
    runs: bool,
) -> int:
    """`enzo eval` (``enzo.evals.command``): imported only when used, it pulls in the gateway."""
    from enzo.evals import command  # noqa: PLC0415

    return command.main(
        brains=brains, tasks=tasks, offline=offline, compare_with=compare_with, runs=runs
    )


def _stop_if_idle(state: Path) -> None:
    if launcher.idle(state):
        logging.getLogger("enzo.cli").info("gateway.idle_stop")
        os.kill(os.getpid(), signal.SIGTERM)  # uvicorn shuts down cleanly, then the database


def stop() -> int:
    """`enzo stop`: turn off a gateway left on in the background for reminders."""
    from enzo.deploy import service  # noqa: PLC0415

    if service.here():
        if not launcher.stop_background(state_dir()):
            print("Enzo is not running.")
            return 0
        print(
            "Stopped Enzo. It comes back when you open it or restart this computer. "
            "To turn that off: enzo service remove"
        )
        return 0
    if launcher.stop_background(state_dir()):
        print(
            "Stopped Enzo. Reminders wait until you open Enzo again; any missed meanwhile "
            "arrive then, marked late."
        )
        return 0
    own = service.recorded_port()
    if own is not None and launcher.health(own) is not None:
        print(f"{BAD} Enzo runs as a service on this machine. To stop it: enzo service stop")
        return 1
    if launcher.health(Settings().port) is not None:
        print(
            f"{BAD} Enzo is running, but it was started by hand (enzo serve), so it was not "
            "stopped. Press Ctrl+C in the terminal it runs in."
        )
        return 1
    print("Enzo is not running in the background.")
    return 0


def _backup_folders() -> "Folders":
    from enzo import backup as backups  # noqa: PLC0415

    cfg = Settings()
    return backups.Folders(workspace=cfg.workspace_dir, data=data_dir(), config=cfg.config_dir)


def backup(*, to: Path | None = None, keep: int | None = None) -> int:
    """`enzo backup`: everything that is the user's, in one file (EZ-02, ADR 0068)."""
    from enzo import backup as backups  # noqa: PLC0415
    from enzo.deploy import move  # noqa: PLC0415

    url = move.database_url(create=False)
    if url is None:
        print(f"{NOTE} Enzo has nothing to back up yet: it has never been started here.")
        return 0
    try:
        made = backups.make(url, _backup_folders(), to=to, keep=keep)
    except backups.BackupError as e:
        print(f"{BAD} {e}", file=sys.stderr)
        return 1
    lines = made.words()
    print(f"{OK} {lines[0]}")
    for line in lines[1:]:
        print(f"  {line}")
    return 0


def restore(file: Path, *, replace: bool = False, trust: bool = False) -> int:
    """`enzo restore FILE`: checked whole before anything changes."""
    from enzo import backup as backups  # noqa: PLC0415
    from enzo.deploy import move  # noqa: PLC0415

    try:
        url = move.database_url(create=True)
        assert url is not None  # noqa: S101 - create=True always gives one
        done = backups.restore(
            file.expanduser(), url, _backup_folders(), replace=replace, trust=trust
        )
    except backups.BackupError as e:
        print(f"{BAD} {e}", file=sys.stderr)
        return 1
    lines = done.words()
    print(f"{OK} {lines[0]}")
    for line in lines[1:]:
        print(f"  {line}")
    return 0


def _exit_normally(_signum: int, _frame: object) -> None:
    raise SystemExit(0)


def doctor() -> int:
    """Each check: ✓ fine, · worth knowing, ✗ a problem with how to fix it."""
    print(f"Enzo {__version__} · Python {platform.python_version()} · {_platform()}")
    results = [
        _check_terminal_app(),
        _check_web_app(),
        _check_folders(),
        _check_vault(),
        _check_database(),
        _check_search(),
        _check_gateway(),
        *_check_connectors(),
        _check_log(),
        _check_always_on(),
        *_check_desktop(),
    ]
    for mark, line in results:
        print(f"{mark} {line}")
    return 1 if any(mark == BAD for mark, _ in results) else 0


def update() -> int:
    from enzo.deploy import service  # noqa: PLC0415 - before the files under it change

    if updates.upgrade_argv() is None:
        print(f"Update by running the install command again:\n  {INSTALL}")
        return 0
    with httpx2.Client() as http:
        newest = updates.newest_release(http)
    if newest is None:
        print("Enzo could not ask PyPI for the newest release. Check your connection, try again.")
        return 1
    moving = rosetta.under_rosetta()
    if not moving and not updates.newer(newest):
        print(f"Enzo {__version__} is already the latest.")
        return 0
    if moving:
        print("Moving Enzo to a native Apple Silicon Python (search by meaning needs it)…")
    print(f"Downloading Enzo {newest} and checking every file against the SHA-256 it pins…")
    done = updates.upgrade(newest, move_to_arm64=moving)
    if not done.ok:
        print(done.output, file=sys.stderr)
        return 2
    now = done.version
    if now == __version__:
        print(
            f"Enzo {now} now runs on your Mac's own Python."
            if moving
            else f"Enzo {__version__} is already the latest."
        )
    else:
        print(
            f"Updated Enzo {__version__} → {now}. The next `enzo` fetches the matching terminal "
            "app and updates your data."
        )
        _move_service_on(service)
    return 0


def _move_service_on(service: ModuleType) -> None:
    """After an update: the Enzo that stays on starts again on the new version, unless it works on
    something: then the next app that opens does it (``_bring_up``)."""
    port = service.recorded_port()
    if port is None or not service.here() or launcher.health(port) is None:
        return
    if launcher.working(port, launcher.auth_headers(state_dir(), port)):
        print("Enzo is working on something: it moves to the new version when you next open it.")
        return
    launcher.stop_background(state_dir())
    service.start()


@contextlib.contextmanager
def _gateway_client(gateway: launcher.Gateway) -> Iterator[httpx2.Client]:
    token = gateway.token
    port = urlsplit(gateway.url).port
    if token and (port is None or not launcher.listener_is_mine(port)):
        msg = "Enzo could not verify who owns the gateway listener. The token was not sent."
        raise launcher.LauncherError(msg)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with httpx2.Client(
        base_url=gateway.url,
        headers=headers,
        timeout=httpx2.Timeout(None, connect=15.0),
        trust_env=False,
    ) as http:
        yield http


def notes(args: argparse.Namespace) -> int:
    if args.notes_action in ("add", "remove") and not args.folder.strip():
        print(f"{BAD} Name a folder: enzo notes {args.notes_action} FOLDER", file=sys.stderr)
        return 1
    dep = _deployment(args.remote, local=args.local)
    folder = getattr(args, "folder", "")
    if args.notes_action == "add" and dep is None and not folder.startswith("~"):
        folder = str(Path(folder).resolve())  # `.` here is this shell's folder, not the gateway's
    try:
        with _gateway(dep) as gateway, _gateway_client(gateway) as http:
            if args.notes_action == "add":
                result = http.post("/note-folders", json={"folder": folder}).raise_for_status()
                item = result.json()
                print(f"{OK} Read-only notes: {item['folder']} (#{item['id']})")
            elif args.notes_action == "remove":
                items = http.get("/note-folders").raise_for_status().json()
                item = _note_folder(items, args.folder)
                if item is None:
                    print(
                        f"{BAD} No notes folder {args.folder}. See them with: enzo notes",
                        file=sys.stderr,
                    )
                    return 1
                http.delete(f"/note-folders/{item['id']}").raise_for_status()
                print(f"{OK} Enzo can no longer search {item['folder']}.")
            else:
                items = http.get("/note-folders").raise_for_status().json()
                for item in items:
                    print(f"{item['id']}  {item['folder']}")
                if not items:
                    print("No notes folders yet. Use enzo notes add FOLDER.")
    except httpx2.HTTPStatusError as exc:
        try:
            detail = exc.response.json()["detail"]
        except (KeyError, ValueError, TypeError):
            detail = None
        if not isinstance(detail, str):  # a validation list is not for people
            detail = "Enzo could not update notes folders."
        print(f"{BAD} {detail}", file=sys.stderr)
        return 1
    except httpx2.HTTPError:
        print(f"{BAD} Could not reach Enzo.", file=sys.stderr)
        return 1
    return 0


def _note_folder(items: list[dict[str, object]], given: str) -> dict[str, object] | None:
    """The granted folder the user named, by its number (``3`` or ``#3``) or its path."""
    number = given.removeprefix("#")
    if number.isdigit():
        return next((i for i in items if i["id"] == int(number)), None)
    names = {given, shown(Path(given).expanduser().resolve())}
    return next((i for i in items if i["folder"] in names), None)


def ask_once(
    words: str,
    *,
    chat: str | None = None,
    last: bool = False,
    as_json: bool = False,
    remote: str | None = None,
    local: bool = False,
    read_stdin: bool = True,
) -> int:
    """``enzo ask``: one message, the reply on stdout, an exit code for scripts (EZ-14)."""
    from enzo import ask  # noqa: PLC0415 - only this command needs it
    from enzo.schedule.recurrence import local_zone  # noqa: PLC0415

    chat_id = None
    output = sys.stdout
    try:
        piped = (
            sys.stdin.buffer.read(ask.MAX_PIPED + 1)
            if read_stdin and not sys.stdin.isatty()
            else None
        )
        message = ask.message_of(words, piped)
        with (
            contextlib.redirect_stdout(sys.stderr),
            _gateway(_deployment(remote, local=local)) as gateway,
            _gateway_client(gateway) as http,
        ):
            chat_id = ask.chat_for(http, chat, last=last)
            asked = ask.ask(
                http,
                chat_id,
                message,
                timezone=local_zone().key,
                out=None if as_json else output,
            )
    except (ask.AskError, launcher.LauncherError, DeployError, SshError, TunnelError) as exc:
        asked = ask.Asked(str(exc), chat_id, None, None, "failed")
    except (httpx2.HTTPError, json.JSONDecodeError):
        asked = ask.Asked("Could not read a reply from Enzo.", chat_id, None, None, "failed")
    except KeyboardInterrupt:
        asked = ask.Asked("Stopped.", chat_id, None, None, "stopped")
    if as_json:
        print(asked.json(), file=output)
    elif asked.status == "waiting_for_approval":
        for summary in asked.approvals:
            print(f"Waiting for your approval in Enzo: {summary}", file=sys.stderr)
        print(f"Open chat {asked.chat_id} in Enzo to decide.", file=sys.stderr)
    elif asked.status != "done":
        print(f"{BAD} {asked.reply}", file=sys.stderr)
        if asked.status == "not_connected":  # the reply's /login works only inside the app
            print("From this shell, connect a model account with: enzo setup", file=sys.stderr)
    else:  # apart from the reply, so a pipe gets only the reply (ADR 0079, 0080)
        for line in ask.source_lines(asked.sources):
            print(line, file=sys.stderr)
        if asked.unchecked:
            print(ask.unchecked_words(asked.unchecked), file=sys.stderr)
    return ask.EXIT[asked.status]


def web_bundled() -> bool:
    return (resources.files("enzo") / "webapp" / "index.html").is_file()


@contextlib.contextmanager
def _gateway(dep: record.Deployment | None = None) -> Iterator[launcher.Gateway]:
    """The gateway for this app, released however the app ends: quitting, Ctrl+C, a closed
    terminal window (SIGHUP) or a plain kill (SIGTERM). Otherwise it would run on unseen.

    ``dep``: the always-on Enzo, through the shared SSH forward. On the always-on machine
    itself, its service (never a second gateway on the same database)."""
    from enzo import bundled_db  # noqa: PLC0415

    state = state_dir()
    if dep is not None:
        with _through_ssh(state, dep) as gateway:
            yield gateway
        return
    own = _service_port()
    if own is not None:
        _bring_up(own)
        if not launcher.listener_is_mine(own):
            msg = f"What answers on port {own} is not one of your programs; the token was not sent"
            raise launcher.LauncherError(msg)
        token = gateway_token.known_token(state)
        yield launcher.Gateway(launcher.url_for(own), started=False, token=token)
        return
    first = "ENZO_DATABASE_URL" not in os.environ and not bundled_db.set_up(data_dir())
    port = Settings().port
    gateway = launcher.attach(state, port, first_start=first)
    gateway = dataclasses.replace(gateway, token=gateway_token.known_token(state))
    previous = {sig: signal.signal(sig, _exit_on_signal) for sig in (signal.SIGHUP, signal.SIGTERM)}
    done = threading.Event()
    watcher = threading.Thread(target=_keep_alive, args=(state, port, done), daemon=True)
    watcher.start()
    try:
        yield gateway
    finally:
        done.set()
        watcher.join(timeout=KEEP_ALIVE_EVERY_S * 2)
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        launcher.release(state, port)


#: How often an open app checks that the gateway it started still runs, and how many times one
#: app starts a crashed gateway again before it leaves it to the user (a gateway that keeps
#: crashing would otherwise restart forever).
KEEP_ALIVE_EVERY_S = 3.0
KEEP_ALIVE_TRIES = 3


def _keep_alive(state: Path, port: int, done: threading.Event) -> None:
    """While an app is open: start the gateway again if it crashed (#421). The app shows
    "offline · retrying" meanwhile and "Connected to Enzo again" once it answers. Nothing is
    printed here: the terminal app owns the screen."""
    log = logging.getLogger("enzo.cli")
    tries = 0
    while not done.wait(KEEP_ALIVE_EVERY_S) and tries < KEEP_ALIVE_TRIES:
        try:
            if launcher.revive(state, port, done):
                tries += 1
                log.info("gateway.revived", extra={"port": port, "try": tries})
        except launcher.LauncherError as exc:
            tries += 1
            log.info("gateway.revive_failed", extra={"port": port, "error": str(exc)[:500]})


def _bring_up(port: int) -> None:
    """The service on this machine, answering: started when it was stopped, and on this version."""
    from enzo.deploy import service  # noqa: PLC0415

    found = launcher.health(port)
    if found is not None and (found.get("version") == __version__ or not service.here()):
        return
    print("Starting Enzo…" if found is None else f"Restarting Enzo for version {__version__}…")
    up = False
    if found is None:
        with contextlib.suppress(service.ServiceError):
            up = service.start()
    if not up and service.here():  # another version, or a part of the service is gone
        up = service.install(service.this_enzo(), port, terminal=os.environ, boot=False).ok
    if not up:
        msg = "Enzo doesn't start here. See why: enzo service status"
        raise launcher.LauncherError(msg)


def _service_port() -> int | None:
    from enzo.deploy.service import recorded_port  # noqa: PLC0415

    return recorded_port()


@contextlib.contextmanager
def _through_ssh(state: Path, dep: record.Deployment) -> Iterator[launcher.Gateway]:
    from enzo.deploy import tunnel  # noqa: PLC0415

    print(f"Connecting to your always-on Enzo on {dep.name}…")
    answered = tunnel.attach(state, dep)
    previous = {sig: signal.signal(sig, _exit_on_signal) for sig in (signal.SIGHUP, signal.SIGTERM)}
    try:
        theirs = answered.get("version")
        if theirs != __version__:
            fix = "enzo deploy update" if theirs and theirs < __version__ else "enzo update"
            msg = f"Enzo on {dep.name} runs {theirs} and this computer {__version__}. Run: {fix}"
            raise launcher.LauncherError(msg)
        token = _remote_token(dep)
        with tunnel.Keeper(state, dep):
            url = launcher.url_for(tunnel.local_port(dep))
            yield launcher.Gateway(url, started=False, token=token)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        tunnel.release(state)


def _remote_token(dep: record.Deployment) -> str:
    """The always-on machine's gateway token, asked over SSH and kept in memory only (ADR 0097)."""
    from enzo.deploy.ssh import Remote  # noqa: PLC0415

    done = Remote(dep.destination).run([dep.enzo, "token"], timeout=30)
    token = done.out.strip()
    if done.code != 0 or not token:
        msg = f"Could not read the gateway token on {dep.name}. Try: enzo deploy update"
        raise launcher.LauncherError(msg)
    return token


def _exit_on_signal(signum: int, _frame: object) -> None:
    raise SystemExit(128 + signum)


@contextlib.contextmanager
def _ignoring_interrupts() -> Iterator[None]:
    """Ctrl+C belongs to the terminal app while it runs, not to this launcher."""
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)


def _platform() -> str:
    try:
        return tui.current_platform()
    except tui.TuiError:
        return f"{platform.system()} {platform.machine()} (not supported)"


def _check_terminal_app() -> tuple[str, str]:
    try:
        target = tui.current_platform()
    except tui.TuiError as exc:
        return BAD, str(exc)
    binary = tui.path(data_dir())
    if binary.is_file():
        return OK, f"Terminal app: {binary}"
    if tui.release_assets() is None:
        return NOTE, "Terminal app: not part of this copy (a source checkout: use scripts/dev.sh)"
    return NOTE, f"Terminal app: downloads on the first `enzo` ({target})"


def _check_web_app() -> tuple[str, str]:
    if web_bundled():
        return OK, "Web app: built in (`enzo web`)"
    return NOTE, "Web app: not built into this copy (from a clone: scripts/dev.sh web)"


def _check_folders() -> tuple[str, str]:
    try:
        for folder in (data_dir(), state_dir(), Settings().config_dir):
            probe = private_dir(folder) / ".enzo-doctor"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
    except OSError as exc:
        return BAD, f"Folders: cannot write ({exc}). Check the permissions of {exc.filename}."
    return OK, f"Folders: data {data_dir()} · settings {Settings().config_dir}"


def _check_vault() -> tuple[str, str]:
    from enzo.accounts.vault import (  # noqa: PLC0415
        EncryptedFileVault,
        VaultUnavailableError,
        makes_key_on_start,
        open_vault,
    )

    cfg = Settings()
    key = cfg.vault_key.get_secret_value() if cfg.vault_key else None
    try:
        vault = open_vault(cfg.config_dir, key)
    except VaultUnavailableError as exc:
        if makes_key_on_start(cfg.config_dir, key):
            # A fresh install with no keychain (Linux, WSL, a container): nothing is wrong yet.
            return NOTE, (
                "Credential vault: not made yet. There is no keychain here, so Enzo makes a "
                "private key file (vault.key) on its first start."
            )
        return BAD, f"Credential vault: {exc}"
    if not isinstance(vault, EncryptedFileVault):
        return OK, "Credential vault: system keychain"
    if bad := vault.unreadable():
        # Every account in it would fail: a new or lost key, not something to wait out.
        given = "ENZO_VAULT_KEY" if key else "vault.key"
        return BAD, (
            f"Credential vault: this key can't open {len(bad)} saved "
            f"credential{'s' * (len(bad) > 1)} ({', '.join(bad)}). Use the {given} they "
            "were saved with, or connect those accounts again."
        )
    if key is None:
        # The key is the file vault.key beside the vault: fine, but weaker than a keychain.
        return OK, "Credential vault: encrypted file, key in vault.key (less safe than a keychain)"
    return OK, "Credential vault: encrypted file"


def _check_database() -> tuple[str, str]:
    """Which pgvector the database uses, and for the bundled one whether it is Enzo's portable
    build (the wheel's own can crash Postgres on another processor; ADR 0016)."""
    from enzo import bundled_vector  # noqa: PLC0415

    if url := os.environ.get("ENZO_DATABASE_URL"):
        return _check_own_database(url)
    try:
        status = bundled_vector.inspect(bundled_vector.bundled())
    except bundled_vector.PgvectorError as exc:
        return BAD, f"Database: {exc} Reinstall Enzo: {INSTALL}"
    where = f"Database: bundled Postgres {bundled_vector.POSTGRES}"
    if status.state == "portable":
        return OK, f"{where} · {status.detail}"
    words = "until then search by meaning is off (Enzo finds things by their words)"
    if status.state == "pending":
        return NOTE, f"{where} · {status.detail}; {words}"
    if status.state == "source":
        return NOTE, f"{where} · pgvector off: {status.detail}"
    return BAD, f"{where} · pgvector off: {status.detail}"


def _check_own_database(url: str) -> tuple[str, str]:
    """The user's own Postgres: connect once and look for pgvector (changes nothing)."""
    import asyncio  # noqa: PLC0415

    from enzo.store import reach  # noqa: PLC0415

    usable, words = asyncio.run(reach.check(url))
    if not usable:
        return BAD, f"Database: {words}"
    return OK, f"Database: your own Postgres (ENZO_DATABASE_URL), {words}"


def _check_search() -> tuple[str, str]:
    """Search by meaning (ADR 0030): the local model, and whether it can run here."""
    from enzo.semantic.embedder import no_runtime_telemetry  # noqa: PLC0415
    from enzo.semantic.model import MINILM, installed  # noqa: PLC0415

    if Settings().embeddings == "off":
        return (
            NOTE,
            "Search by meaning: off (ENZO_EMBEDDINGS=off): Enzo finds things by their words",
        )
    if rosetta.under_rosetta():  # #84: ONNX Runtime has no build for darwin-x64
        return BAD, (
            "Search by meaning: off, because Enzo runs on the Intel (x86_64) build of Python "
            "under Rosetta on this Apple Silicon Mac; Enzo finds things by their words. Fix: run "
            "`enzo update` (it moves Enzo to a native Apple Silicon Python; your data stays)"
        )
    no_runtime_telemetry()
    try:
        import onnxruntime  # noqa: F401, PLC0415 - is there a build for this computer?
    except ImportError:
        return NOTE, (
            "Search by meaning: does not run on this computer (no ONNX Runtime build): Enzo "
            "finds memories and past chats by their words"
        )
    if installed(data_dir() / "models", MINILM):
        return OK, (
            f"Search by meaning: {MINILM.name}, on this computer (nothing is sent anywhere), "
            f"in {data_dir() / 'models'}"
        )
    return NOTE, (
        f"Search by meaning: the model ({MINILM.size // 1_000_000} MB) downloads once when "
        "Enzo starts; until then Enzo finds things by their words"
    )


def _check_gateway() -> tuple[str, str]:
    port = Settings().port
    info = launcher.health(port)
    if info is None:
        if launcher.port_taken(port):
            return BAD, f"Port {port} is used by another program: close it or set ENZO_PORT."
        return NOTE, "Gateway: not running (it starts with `enzo` or `enzo web`)"
    headers = launcher.auth_headers(state_dir(), port)
    try:
        rows = httpx2.get(
            f"{launcher.url_for(port)}/connections", headers=headers, timeout=2.0
        ).json()
        connected = [r["provider"] for r in rows if r.get("connected")]
    except (httpx2.HTTPError, ValueError, KeyError, TypeError):
        connected = []
    accounts = ", ".join(connected) if connected else "none yet (/login chatgpt in the app)"
    where = f"{info.get('version')} at {launcher.url_for(port)}"
    waiting = launcher.upcoming(port, headers)
    scheduled = f" · scheduled: {waiting[0]}, next {waiting[1]}" if waiting else ""
    if watches := launcher.watching(port, headers):
        scheduled += f" · watches on: {watches}"
    if held := launcher.quiet_held(port, headers):
        scheduled += f" · quiet digest: {held[0]} at {held[1]}"
    return OK, f"Gateway: running {where} · accounts: {accounts}{scheduled}"


def _check_connectors() -> list[tuple[str, str]]:
    """The user's own MCP servers (ADR 0062), each connected and listed again (§8.2)."""
    cfg = Settings()
    if launcher.health(cfg.port) is None:
        return []
    base = launcher.url_for(cfg.port)
    headers = launcher.auth_headers(state_dir(), cfg.port)
    if gateway_token.known_token(state_dir()) and not headers:
        why = f"what answers on port {cfg.port} is not one of your programs; the token was not sent"
        return [(BAD, f"Connectors: not checked ({why})")]
    try:
        listed = httpx2.get(f"{base}/connectors", headers=headers, timeout=2.0)
        if listed.status_code != httpx2.codes.OK:
            return [(BAD, f"Connectors: could not list them ({_detail(listed)})")]
        names = [r["name"] for r in listed.json()]
    except (httpx2.HTTPError, ValueError, KeyError, TypeError):
        return []
    out: list[tuple[str, str]] = []
    for name in names:
        try:
            checked = httpx2.post(f"{base}/connectors/{name}/check", headers=headers, timeout=30.0)
            row = checked.json() if checked.status_code == httpx2.codes.OK else None
        except (httpx2.HTTPError, ValueError) as exc:
            out.append((BAD, f"Connector {name}: could not check ({type(exc).__name__})"))
            continue
        if row is None:
            out.append((BAD, f"Connector {name}: could not check ({_detail(checked)})"))
        elif row.get("state") == "working":
            out.append((OK, f"Connector {name}: working · {len(row.get('tools', []))} tools"))
        else:
            why = row.get("detail") or row.get("state")
            out.append((BAD, f"Connector {name}: {why}. Fix it, then: /connectors check {name}"))
    return out


def _detail(response: httpx2.Response) -> str:
    """The gateway's own words for a refusal, else its status code."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    return str(detail) if isinstance(detail, str) else f"HTTP {response.status_code}"


def _check_always_on() -> tuple[str, str]:
    """The always-on Enzo this computer deployed (over SSH), or this machine's own service."""
    from enzo.deploy import remote, service  # noqa: PLC0415

    dep = record.load(Settings().config_dir)
    if dep is None:
        port = service.recorded_port()
        if port is None:
            return NOTE, (
                "Always on: off (`enzo service install` keeps Enzo on while this computer is "
                "awake; `enzo deploy user@host` on one that never sleeps)"
            )
        found = service.status()
        # The user's own Enzo starts at login; one on a server has to start with nobody logged in.
        mark = OK if found.state == "running" and (found.boot or service.here()) else BAD
        return mark, f"Always on here: {found.state} ({found.manager}), port {port}"
    try:
        good, line = remote.summary(remote.remote_status(dep, timeout=20), dep)
    except (SshError, DeployError) as exc:
        return BAD, f"Always-on Enzo on {dep.name}: {exc}"
    return (OK if good else BAD), f"Always-on Enzo: {line}"


def _check_desktop() -> list[tuple[str, str]]:
    """Desktop control (ADR 0035): on a Mac, Screen Recording and Accessibility, with where to
    turn them on; on Linux, the X display and the accessibility bus."""
    from enzo import desktop  # noqa: PLC0415
    from enzo.browser.session import has_display  # noqa: PLC0415

    if Settings().desktop is False:
        return [(NOTE, "Desktop apps: off (ENZO_DESKTOP=0)")]
    if Settings().desktop is None and not has_display():
        return [(NOTE, "Desktop apps: no screen here (a server): Enzo uses apps only on a desktop")]
    # macOS asks what each program was started from: the Enzo that stays on answers for itself.
    port = _service_port() if sys.platform == "darwin" else None
    if port is not None:
        headers = launcher.auth_headers(state_dir(), port)
        try:
            asked = httpx2.get(
                f"{launcher.url_for(port)}/setup/desktop", headers=headers, timeout=20
            )
            checks = [(c["ok"], c["line"]) for c in asked.raise_for_status().json()["checks"]]
        except (httpx2.HTTPError, ValueError, KeyError):
            return [(NOTE, "Desktop apps: open Enzo first, then run `enzo doctor` again")]
        return [(OK if ok else NOTE, f"Desktop apps (macOS): {line}") for ok, line in checks]
    ready = desktop.readiness()
    return [
        (OK if c.ok else BAD, f"Desktop apps ({ready.backend}): {c.line}") for c in ready.checks
    ]


def _check_log() -> tuple[str, str]:
    path = log_file()
    if path.exists():
        return OK, f"Log: {path} (`enzo logs` shows it; attach it to a bug report)"
    return NOTE, f"Log: none yet (Enzo writes {path} once it has started)"


if __name__ == "__main__":
    sys.exit(main())
