"""The installer. GunCAD Bench runs it with --json and passes Modal's token in the environment; people without the Mac app run it in a terminal."""

import argparse
import base64
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

PAYLOAD = Path(__file__).resolve().parent / "payload"
PAGE = "https://guncadbench.com/simulate"
WAKE_S = 120
# home.py puts it in the service, so a deploy with a new one always replaces the running container, which holds the old key.
STAMP = "GCBENCH_SIMULATE_STAMP"


class Problem(Exception):
    """Something to tell the user in plain words"""


class Teller:
    """Says what is happening: one JSON object a line for the app, sentences for a person."""

    def __init__(self, as_json: bool):
        self.as_json = as_json

    def step(self, text: str) -> None:
        print(json.dumps({"step": text}) if self.as_json else f"{text}…", flush=True)

    def end(self, text: str, **facts) -> None:
        print(json.dumps({"done": True, **facts}) if self.as_json else text, flush=True)


def _home():
    """The Modal app from this download"""
    if str(PAYLOAD) not in sys.path:
        sys.path.insert(0, str(PAYLOAD))
    from ssim.cloud import home

    return home


def code(address: str, key: str) -> str:
    """What a browser or a phone needs to reach the simulator, as one word"""
    told = json.dumps({"a": address, "k": key}, separators=(",", ":")).encode()
    return "gcs1." + base64.urlsafe_b64encode(told).decode().rstrip("=")


def _signed_in() -> bool:
    from modal.config import config

    return bool(config.get("token_id") and config.get("token_secret"))


def _need_sign_in(tell: Teller) -> None:
    if _signed_in():
        return
    if tell.as_json:
        raise Problem("Sign in to Modal first")
    tell.step("Opening Modal in your browser to sign in")
    if subprocess.run([sys.executable, "-m", "modal", "token", "new"]).returncode:
        raise Problem("Signing in to Modal didn't finish")
    # Modal reads its settings once, as it is imported.
    os.execv(sys.executable, [sys.executable, "-m", "gcbench_simulate", *sys.argv[1:]])


def _put_key(home, key: str) -> None:
    import modal

    modal.Secret.objects.create(home.NAME, {home.KEY: key}, allow_existing=True)
    modal.Secret.from_name(home.NAME).update({home.KEY: key})


def _address(home) -> str | None:
    import modal

    try:
        return modal.Function.from_name(home.NAME, "web").get_web_url()
    except modal.exception.NotFoundError:
        return None


def _version(address: str, key: str) -> dict:
    """Asks the service which version it is. Its first answer waits for a container."""
    ask = urllib.request.Request(f"{address}/version", headers={"authorization": f"Bearer {key}"})
    end = time.monotonic() + WAKE_S
    while True:
        try:
            with urllib.request.urlopen(ask, timeout=60) as answer:
                return json.load(answer)
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            if time.monotonic() > end:
                raise Problem(f"The simulator was installed, but it doesn't answer ({error})") from None
            time.sleep(3)


def _refused(address: str, key: str) -> bool:
    """Whether the service has stopped taking a key: refused several times in a row, as an old container can linger for a moment"""
    ask = urllib.request.Request(f"{address}/version", headers={"authorization": f"Bearer {key}"})
    end, refused = time.monotonic() + WAKE_S, 0
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(ask, timeout=60):
                refused = 0
        except urllib.error.HTTPError as error:
            refused = refused + 1 if error.code == 401 else 0
        except (urllib.error.URLError, TimeoutError):
            refused = 0
        if refused == 3:
            return True
        time.sleep(3)
    return False


# --- commands ---------------------------------------------------------------------------------------------------------

def sign_in(tell: Teller, args) -> None:
    """For the app: gets a token and prints it, so the app can keep it in the Keychain. Nothing is written to disk."""
    if not tell.as_json:
        raise Problem("Use `install`. It signs you in if it needs to")
    import modal
    from modal.config import config
    from modal.token_flow import TokenFlow

    with modal.Client.anonymous(config["server_url"]) as client:
        flow = TokenFlow(client)
        with flow.start("guncadbench") as (_, url, shown):
            print(json.dumps({"open": url, "code": shown}), flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            end = time.monotonic() + 600
            while (got := flow.finish()) is None:
                if time.monotonic() > end:
                    raise Problem("Signing in to Modal took too long. Try again")
    tell.end("", token_id=got.token_id, token_secret=got.token_secret, workspace=got.workspace_username)


def install(tell: Teller, args) -> None:
    """Also repairs: the runs and files stay, and devices connected with the old key have to connect again."""
    import modal

    _need_sign_in(tell)
    home = _home()
    given = os.environ.get(home.KEY)
    if given is not None and len(given) < 32:
        raise Problem(f"{home.KEY} must be at least 32 characters")
    key = given or secrets.token_urlsafe(32)
    tell.step("Setting up the key")
    _put_key(home, key)
    _deploy(tell, home, modal)
    address = _address(home)
    tell.step("Checking that it answers")
    version = _version(address, key)
    word = code(address, key)
    tell.end(f"\nInstalled. Open this link on each device you want to run simulations from:\n\n  {PAGE}#{word}\n\n"
             "Keep it private: anyone with it can start runs that you pay for. Runs need a payment method on your Modal account.",
             address=address, key=key, code=word, version=version)


def update(tell: Teller, args) -> None:
    import modal

    _need_sign_in(tell)
    home = _home()
    if _address(home) is None:
        raise Problem("The simulator isn't installed in this Modal account")
    _deploy(tell, home, modal)
    tell.end("Updated. Connected devices keep working.", address=_address(home), version=home.about())


def reset_key(tell: Teller, args) -> None:
    """Disconnects every device. Runs and files stay, and a run that is going goes on."""
    import modal

    _need_sign_in(tell)
    os.environ[STAMP] = secrets.token_hex(8)
    home = _home()
    address = _address(home)
    if address is None:
        raise Problem("The simulator isn't installed in this Modal account")
    old, key = os.environ.get(home.KEY), secrets.token_urlsafe(32)
    tell.step("Changing the key")
    _put_key(home, key)
    _deploy(tell, home, modal, "Restarting the simulator with the new key")
    tell.step("Checking that the old key no longer works")
    version = _version(address, key)
    # Without the old key there is nothing to try.
    off = _refused(address, old) if old else None
    word = code(address, key)
    warning = "\n\nThe old key still worked a moment ago. Run this again if it matters." if off is False else ""
    tell.end(f"\nEvery device is disconnected. Open this link on each one you want to connect again:\n\n  {PAGE}#{word}{warning}",
             address=address, key=key, code=word, version=version, old_key_off=off)


def _deploy(tell: Teller, home, modal, doing: str = "Installing the solver. The first time takes a few minutes") -> None:
    tell.step(doing)
    if tell.as_json:
        home.app.deploy()
    else:
        with modal.enable_output():
            home.app.deploy()


def status(tell: Teller, args) -> None:
    _need_sign_in(tell)
    home = _home()
    address = _address(home)
    tell.end(f"Installed at {address}" if address else "Not installed in this Modal account", address=address, latest=home.about())


def remove(tell: Teller, args) -> None:
    import modal

    _need_sign_in(tell)
    home = _home()
    if args.files and not args.yes:
        if tell.as_json or not sys.stdin.isatty():
            raise Problem("Add --yes to delete every run and its files")
        if input("This deletes every run and its files for good. Type delete to go on: ").strip() != "delete":
            raise Problem("Nothing was removed")
    if _address(home):
        tell.step("Stopping the simulator and any runs")
        stopped = subprocess.run([sys.executable, "-m", "modal", "app", "stop", home.NAME, "--yes"], capture_output=True, text=True)
        if stopped.returncode:
            raise Problem(f"Modal couldn't stop it: {(stopped.stderr or stopped.stdout).strip()[-300:]}")
    modal.Secret.objects.delete(home.NAME, allow_missing=True)
    if args.files:
        tell.step("Deleting the runs and files")
        modal.Volume.objects.delete(home.NAME, allow_missing=True)
    tell.end("Removed, with every run and file." if args.files else "Removed. Your runs and files are still in your Modal account, and installing again brings them back.", files=args.files)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gcbench-simulate", description="Sets up GunCAD Bench's suppressor simulator in your own Modal account.")
    parser.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    for name, run, about in (("install", install, "install or repair it, and print the link that connects a device"), ("update", update, "install this version, keeping connected devices"),
                             ("reset-key", reset_key, "change the key, which disconnects every device"),
                             ("status", status, "say whether it is installed"), ("remove", remove, "remove it"), ("sign-in", sign_in, None)):
        command = commands.add_parser(name, **({"help": about} if about else {}))
        command.set_defaults(run=run)
        if run is remove:
            command.add_argument("--files", action="store_true", help="also delete every run and its files")
            command.add_argument("--yes", action="store_true", help="don't ask")
        if run is sign_in:
            command.add_argument("--no-browser", action="store_true")
    return parser


def main() -> int:
    args = _parser().parse_args()
    tell = Teller(args.json)
    try:
        args.run(tell, args)
        return 0
    except KeyboardInterrupt:
        why, kind = "Stopped", None
    except Problem as problem:
        why, kind = str(problem), None
    except Exception as error:
        import modal

        if isinstance(error, modal.exception.AuthError):
            why, kind = "Modal didn't accept the sign-in. Sign in again", "auth"
        else:
            why, kind = f"{type(error).__name__}: {error}", None
    print(json.dumps({"error": why, "code": kind}) if args.json else f"\n{why}", file=sys.stdout if args.json else sys.stderr, flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
