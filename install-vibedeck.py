#!/usr/bin/env python3
"""Install the Vibedeck host or client for the current desktop user."""

import argparse
import asyncio
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import pwd
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile


RELEASE_TAG = "v0.1.5-untested"
RELEASE = f"https://github.com/luker313/Vibedeck/releases/download/{RELEASE_TAG}"
HOST_VERSION = "2.18.9-1.1"
HOST_PACKAGE = f"vibepollo-{HOST_VERSION}-x86_64.pkg.tar.zst"
HOST_INSTALLER = (
    "https://raw.githubusercontent.com/Nonary/Vibepollo/"
    "227cd5ef792e80fdbaf23a281bd705a392ad67be/scripts/linux_install.sh"
)
BUDDY_PACKAGE = (
    "https://github.com/MoonDeckTeam/moondeck-buddy/releases/download/"
    "v1.11.0/MoonDeckBuddy-1.11.0-x86_64.AppImage"
)
BUDDY_SHA = "ab0e09d2b00f8004ef2c3cdb0ac3f49c85bc0762968168203a3df8c8ec976d47"
DECKY_INSTALLER = (
    "https://github.com/SteamDeckHomebrew/decky-installer/releases/download/"
    "v1.10.3/install_release.sh"
)
DECKY_SHA = "14b06cdcf23b4bc95a3004da474e0b82dbb043524e9a9bf80b7b251c84696500"
MOONLIGHT_ID = "com.moonlight_stream.Moonlight"
DECKY_UNIT = "plugin_loader.service"
HOST_UNIT = "vibepollo-session-controller.service"
HOST_PROFILE = Path("/var/lib/vibepollo")
HOST_POLICY = Path("/etc/vibepollo")
HOST_APPS_DEFAULT = Path("/usr/share/vibepollo/apps.json")
STREAM_NAME = "MoonDeckStream"
STREAM_UUID = str(uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/luker313/Vibedeck#MoonDeckStream")).upper()


def run(*command):
    subprocess.run(command, check=True)


def output(*command):
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def active(unit, *scope):
    return subprocess.run(["systemctl", *scope, "is-active", "--quiet", unit]).returncode == 0


def download(url, target, expected=None):
    run("curl", "--disable", "--fail", "--silent", "--show-error", "--location", "--retry", "3",
        "--proto", "=https", "--proto-redir", "=https", "--output", str(target), url)
    if expected:
        actual = hashlib.sha256()
        with target.open("rb") as payload:
            for block in iter(lambda: payload.read(1024 * 1024), b""):
                actual.update(block)
        if actual.hexdigest() != expected:
            raise ValueError(f"Checksum mismatch for {target.name}")
    return target


def release_file(directory, name, checksums):
    listing = directory / checksums
    if not listing.exists():
        download(f"{RELEASE}/{checksums}", listing)
    pattern = rf"([0-9a-f]{{64}}) [ *]{re.escape(name)}"
    hashes = [match[1] for match in re.finditer(pattern + r"$", listing.read_text(), re.MULTILINE)]
    if len(hashes) != 1:
        raise ValueError(f"Expected one checksum for {name} in {checksums}")
    return download(f"{RELEASE}/{name}", directory / name, hashes[0])


def regular_text(path, missing=None, owner=None):
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        if missing is None:
            raise
        return missing
    with os.fdopen(descriptor, encoding="utf-8") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or (owner is not None and info.st_uid != owner):
            raise ValueError(f"Unexpected file type or ownership at {path}")
        return file.read()


def atomic_text(path, data, uid, gid, mode=0o600):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(data)
            pending.flush()
            os.fchmod(pending.fileno(), mode)
            if os.geteuid() == 0:
                os.fchown(pending.fileno(), uid, gid)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def json_text(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def sudo_self(operation, *args):
    run("sudo", "/usr/bin/python3", "-I", str(Path(__file__).resolve()), operation, *args)


def setting(text, key):
    match = re.search(rf"(?m)^[ \t]*{re.escape(key)}[ \t]*=[ \t]*([^\r\n#]*)", text)
    return match[1].strip() if match else ""


def configure_host(user, stream, image):
    # This profile and the authorization file belong to the pinned native host.
    service = pwd.getpwnam("vibepollo")
    machine_config = HOST_POLICY / "machine.conf"
    if not machine_config.exists():
        run("vibepollo", "configure", user.pw_name)
    if setting(regular_text(machine_config, owner=0), "desktop_user") != user.pw_name:
        raise ValueError("Run the installer from the desktop account configured in Vibepollo.")
    if HOST_PROFILE.is_symlink() or HOST_PROFILE.stat().st_uid != service.pw_uid:
        raise ValueError(f"Unexpected ownership at {HOST_PROFILE}")

    config_path = HOST_PROFILE / "vibepollo.conf"
    config = regular_text(config_path, missing="", owner=service.pw_uid)
    gamepad = r"(?m)^[ \t]*gamepad[ \t]*=[^\r\n]*"
    new_config, replaced = re.subn(gamepad, "gamepad = auto", config)
    if not replaced:
        new_config = config + ("\n" if config and not config.endswith("\n") else "") + "gamepad = auto\n"

    apps_path = HOST_PROFILE / (setting(config, "file_apps") or "apps.json")
    if apps_path.parent != HOST_PROFILE:
        raise ValueError(f"Vibepollo uses a custom app file at {apps_path}. Use its Web UI to register MoonDeckStream.")
    apps_text = regular_text(apps_path, missing="", owner=service.pw_uid)
    catalog = json.loads(apps_text or regular_text(HOST_APPS_DEFAULT, owner=0))
    if not isinstance(catalog.get("apps"), list) or not all(isinstance(app, dict) for app in catalog["apps"]):
        raise ValueError(f"Expected an apps list in {apps_path}")
    existing = next((app for app in catalog["apps"] if app.get("name") == STREAM_NAME), None)
    changed_apps = existing is None
    command = shlex.join([stream, "--exec", STREAM_NAME] if image else [stream])
    if not Path(stream).is_absolute() or any(char in command for char in "\n\r\t$"):
        raise ValueError("MoonDeckStream needs an absolute, shell-safe executable path.")

    # Keep existing app approvals. Only authorize the command installed by this script.
    managed_app = not existing or (existing.get("uuid") == STREAM_UUID and existing.get("cmd") == command)
    if changed_apps:
        catalog["apps"].append({
            "name": STREAM_NAME, "uuid": STREAM_UUID, "cmd": command,
            "auto-detach": False, "allow-client-commands": False,
        })
    manifest_path = HOST_POLICY / "session-commands"
    manifest = new_manifest = ""
    if managed_app:
        header = "# vibepollo-session-commands-v2\n"
        manifest = regular_text(manifest_path, missing=header, owner=0)
        if not manifest.startswith(header):
            raise ValueError(f"Unrecognized app authorization format at {manifest_path}")
        line = f"desktop\t\t{command}"
        lines = manifest.splitlines()
        if any(row.endswith("\t" + command) and row != line for row in lines[1:]):
            raise ValueError("MoonDeckStream already has a different approved working directory.")
        new_manifest = manifest if line in lines else "\n".join([*lines, line]) + "\n"
        if len(new_manifest.encode()) > 1048576:
            raise ValueError("The app authorization file would exceed Vibepollo's size limit.")

    if config == new_config and not changed_apps and manifest == new_manifest:
        return
    was_active = active(HOST_UNIT)
    if was_active:
        run("systemctl", "stop", HOST_UNIT)
    try:
        if config != regular_text(config_path, missing="", owner=service.pw_uid) or (
            changed_apps and apps_text != regular_text(apps_path, missing="", owner=service.pw_uid)
        ) or (managed_app and manifest != regular_text(manifest_path, missing=header, owner=0)):
            raise ValueError("Vibepollo's profile changed during setup. Run the installer again.")
        if manifest != new_manifest:
            atomic_text(manifest_path, new_manifest, 0, service.pw_gid, 0o640)
        if changed_apps:
            atomic_text(apps_path, json_text(catalog), service.pw_uid, service.pw_gid)
        if config != new_config:
            atomic_text(config_path, new_config, service.pw_uid, service.pw_gid)
    finally:
        if was_active:
            run("systemctl", "start", HOST_UNIT)


def install_buddy(directory, state):
    buddy = shutil.which("MoonDeckBuddy")
    stream = shutil.which(STREAM_NAME)
    image = not (buddy and stream)
    if image:
        installed = Path.home() / ".local/share/moondeckbuddy/MoonDeckBuddy.AppImage"
        if not os.access(installed, os.X_OK):
            installed = state / "MoonDeckBuddy.AppImage"
            if not os.access(installed, os.X_OK):
                payload = download(BUDDY_PACKAGE, directory / installed.name, BUDDY_SHA)
                publish_executable(payload, installed)
        if not (shutil.which("fusermount3") or shutil.which("fusermount")):
            run("sudo", "pacman", "-S", "--needed", "fuse3")
        buddy = stream = str(installed)

    if not active("moondeckbuddy.service", "--user") and not output(
        "pgrep", "-u", str(os.getuid()), "-x", "MoonDeckBuddy"
    ):
        subprocess.run([buddy, "--enable-autostart"], check=True, env={**os.environ, "NO_GUI": "true"})
        run("systemctl", "--user", "start", "moondeckbuddy.service")
        if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            run("systemctl", "--user", "start", "moondeckbuddy-gui-session.service")
    return stream, "appimage" if image else "binary"


def install_host(directory, state):
    installed = output("pacman", "-Q", "vibepollo")
    if installed != f"vibepollo {HOST_VERSION}":
        print(f"Installing patched Vibepollo {HOST_VERSION}.", flush=True)
        if installed:
            print(f"The native installer will replace {installed} with this build.", flush=True)
        package = release_file(directory, HOST_PACKAGE, f"{HOST_PACKAGE}.sha256")
        installer = download(HOST_INSTALLER, directory / "linux_install.sh")
        run("sudo", "bash", str(installer), "--package", str(package))
    stream, kind = install_buddy(directory, state)
    sudo_self("--configure-host", stream, kind)
    print("Host ready. Finish any reboot listed by Vibepollo and pair new clients in its Web UI.")
    print("MoonDeck Buddy pairing is available from its tray icon.")


def extract_plugin(archive, directory):
    with zipfile.ZipFile(archive) as package:
        for entry in package.infolist():
            name = PurePosixPath(entry.filename)
            permissions = entry.external_attr >> 16
            if not name.parts or name.parts[0] != "vibedeck" or ".." in name.parts or stat.S_ISLNK(permissions):
                raise ValueError(f"Unexpected entry in the Vibedeck ZIP: {entry.filename}")
            file = Path(package.extract(entry, directory))
            if not entry.is_dir():
                file.chmod(0o755 if permissions & stat.S_IXUSR else 0o644)
    plugin = directory / "vibedeck"
    if json.loads((plugin / "plugin.json").read_text()).get("name") != "Vibedeck":
        raise ValueError("The ZIP does not contain Vibedeck.")
    for file in ("main.py", "dist/index.js", "python/moondeckrun.sh"):
        if not (plugin / file).is_file():
            raise ValueError(f"Vibedeck ZIP is missing {file}.")
    return plugin


def publish_executable(payload, target):
    with tempfile.TemporaryDirectory(dir=target.parent) as stage:
        staged = Path(stage) / target.name
        shutil.copyfile(payload, staged)
        staged.chmod(0o755)
        os.replace(staged, target)


def load_client_settings(plugin):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(plugin / "python"))
    from lib.constants import get_config_file_path
    from lib.plugin.settings import UserSettingsManager

    path = get_config_file_path()
    settings, migrated = asyncio.run(UserSettingsManager(path).read())
    return path, settings, migrated


def write_client_settings(path, settings):
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_text(path.resolve(), json_text(settings), os.getuid(), os.getgid())


def install_moonlight_launcher(command):
    # Desktop entries escape both their string values and quoted Exec arguments.
    def quote(arg):
        safe = arg.replace("%", "%%")
        safe = re.sub(r'([\\\x22\x60$])', r'\\\1', safe).replace("\\", "\\\\")
        return f'"{safe}"'

    if any("\n" in arg or "\r" in arg for arg in command):
        raise ValueError("Moonlight's launcher needs a path without line breaks.")
    data_dir = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    launcher = data_dir / "applications/vibedeck-moonlight.desktop"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    entry = (
        "[Desktop Entry]\nType=Application\nName=Moonlight (Vibedeck)\n"
        f"Exec={' '.join(quote(arg) for arg in command)}\n"
        f"Icon={MOONLIGHT_ID}\nCategories=Game;Network;\n"
    )
    atomic_text(launcher, entry, os.getuid(), os.getgid(), 0o644)


def configure_decky(user, plugin):
    environment = dict(item.split("=", 1) for item in shlex.split(
        output("systemctl", "show", "-p", "Environment", "--value", DECKY_UNIT)
    ) if "=" in item)
    home = Path(user.pw_dir)
    data = Path(environment.get("UNPRIVILEGED_PATH", str(home / "homebrew")))
    privileged = Path(environment.get("PRIVILEGED_PATH", str(data)))
    if not data.resolve().is_relative_to(home.resolve()):
        raise ValueError("Run the installer from the SteamOS account that owns Decky.")
    plugins = privileged / "plugins"
    if plugins.is_symlink() or not plugins.is_dir():
        raise ValueError(f"Decky plugin directory is unavailable at {plugins}")
    path = data / "settings/loader.json"
    path.parent.mkdir(parents=True, exist_ok=True)

    run("systemctl", "stop", DECKY_UNIT)
    try:
        settings = json.loads(regular_text(path, missing="").strip() or "{}")
        disabled = settings.get("disabled_plugins", [])
        if not isinstance(disabled, list) or not all(isinstance(name, str) for name in disabled):
            raise ValueError("Decky's disabled plugin list has an unexpected format.")
        if any(has_plugin_name(file, "MoonDeck") for file in plugins.glob("*/plugin.json")):
            disabled = list(dict.fromkeys([*disabled, "MoonDeck"]))
        settings["disabled_plugins"] = [name for name in disabled if name != "Vibedeck"]
        target = plugins / "vibedeck"
        if target.is_symlink() or (target.exists() and not has_plugin_name(target / "plugin.json", "Vibedeck")):
            raise ValueError(f"Refusing to replace an unrelated directory at {target}")

        with tempfile.TemporaryDirectory(prefix=".vibedeck-", dir=privileged) as working:
            stage, backup = Path(working) / "new", Path(working) / "previous"
            shutil.copytree(plugin, stage)
            for file in stage.rglob("*"):
                os.chown(file, user.pw_uid, user.pw_gid)
            os.chown(stage / "plugin.json", 0, 0)
            stage.chmod(0o755)
            if target.exists():
                os.replace(target, backup)
            try:
                os.replace(stage, target)
                info = path.stat() if path.exists() else path.parent.stat()
                mode = stat.S_IMODE(info.st_mode) if path.exists() else 0o600
                atomic_text(path, json_text(settings), info.st_uid, info.st_gid, mode)
            except BaseException:
                if target.exists():
                    os.replace(target, stage)
                if backup.exists():
                    os.replace(backup, target)
                raise
        run("systemctl", "enable", DECKY_UNIT)
    finally:
        run("systemctl", "start", DECKY_UNIT)


def has_plugin_name(file, name):
    try:
        metadata = json.loads(regular_text(file))
        return isinstance(metadata, dict) and metadata.get("name") == name
    except (FileNotFoundError, OSError, ValueError):
        return False


def install_client(directory, state):
    plugin = extract_plugin(release_file(directory, "vibedeck.zip", "SHA256SUMS"), directory)
    settings_path, settings, migrated = load_client_settings(plugin)
    use_appimage = bool(settings and settings["useMoonlightExec"])
    suffix = "AppImage" if use_appimage else "flatpak"
    name = f"Moonlight-Vibedeck-{RELEASE_TAG}-x86_64.{suffix}"
    payload = release_file(directory, name, "SHA256SUMS")

    if use_appimage:
        target = state / name
        publish_executable(payload, target)
        launcher = [str(target)]
        if settings["moonlightExecPath"] != str(target):
            settings["moonlightExecPath"] = str(target)
            migrated = True
    else:
        run("flatpak", "remote-add", "--user", "--if-not-exists", "flathub",
            "https://flathub.org/repo/flathub.flatpakrepo")
        run("flatpak", "install", "--user", "--assumeyes", "--noninteractive",
            "--bundle", "--reinstall", str(payload))
        run("flatpak", "info", "--user", f"{MOONLIGHT_ID}//master")
        launcher = ["/usr/bin/flatpak", "run", "--user", "--branch=master", MOONLIGHT_ID]

    if output("systemctl", "show", "-p", "LoadState", "--value", DECKY_UNIT) != "loaded":
        installer = download(DECKY_INSTALLER, directory / "install_release.sh", DECKY_SHA)
        run("sudo", "bash", str(installer))
    if migrated:
        write_client_settings(settings_path, settings)
    sudo_self("--configure-decky", str(plugin))
    install_moonlight_launcher(launcher)
    print(f"Vibedeck and patched Moonlight ({suffix}) are installed.")
    print("Use Moonlight (Vibedeck) in the desktop app menu for Moonlight pairing.")
    print("Return to Gaming Mode and open Vibedeck for MoonDeck Buddy pairing.")


def main():
    if len(sys.argv) >= 3 and sys.argv[1] in ("--configure-host", "--configure-decky"):
        if os.geteuid() != 0 or not os.environ.get("SUDO_UID"):
            raise ValueError("Run the installer as your normal desktop user.")
        user = pwd.getpwuid(int(os.environ["SUDO_UID"]))
        if user.pw_uid == 0:
            raise ValueError("Run the installer as your normal desktop user.")
        if sys.argv[1] == "--configure-host" and len(sys.argv) == 4:
            configure_host(user, sys.argv[2], sys.argv[3] == "appimage")
        elif sys.argv[1] == "--configure-decky" and len(sys.argv) == 3:
            configure_decky(user, Path(sys.argv[2]))
        else:
            raise ValueError("Invalid installer arguments.")
        return

    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if os.geteuid() == 0:
        raise ValueError("Run as your normal desktop user. The installer invokes sudo when needed.")
    distro = setting(Path("/etc/os-release").read_text(), "ID").strip('"')
    if distro not in {"cachyos", "steamos"} or os.uname().machine != "x86_64":
        raise ValueError("This release supports x86-64 CachyOS hosts and SteamOS clients.")
    state = Path.home() / ".local/share/vibedeck"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state / "install.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another Vibedeck installer is running.") from None
        with tempfile.TemporaryDirectory(prefix="vibedeck-") as temporary:
            install = install_host if distro == "cachyos" else install_client
            install(Path(temporary), state)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Vibedeck install: {error}") from None
