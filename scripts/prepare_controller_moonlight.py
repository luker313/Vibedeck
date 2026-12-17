"""Prepare the same patched source and release identity for both Linux packages."""

import argparse
import os
from pathlib import Path
import subprocess


MOONLIGHT_BASE = "d3c96b9fc50d01211b4c29d9068d2698d1799029"
COMMON_BASE = "f0de13cb6e6b7ac5b81c91ad4f9107398e86a024"
COMMON_PATH = "moonlight-common-c/moonlight-common-c"


def git(repository, *args, env=None):
    return subprocess.check_output(["git", "-C", str(repository), *args], env=env)


def prepare(checkout, patches):
    common = checkout / COMMON_PATH
    if git(checkout, "rev-parse", "HEAD").decode().strip() != MOONLIGHT_BASE:
        raise SystemExit("Moonlight checkout differs from the pinned patch base.")
    if git(common, "rev-parse", "HEAD").decode().strip() != COMMON_BASE:
        raise SystemExit("Moonlight common-code submodule differs from the pinned patch base.")

    common_patches = [
        str(patches / "01-controller-identity-protocol.patch"),
        str(patches / "02-moonlight-common-client.patch"),
    ]
    qt_patch = str(patches / "03-moonlight-qt.patch")
    git(common, "apply", "--check", "--index", *common_patches)
    git(checkout, "apply", "--check", "--index", qt_patch)
    git(common, "apply", "--index", *common_patches)
    git(checkout, "apply", "--index", qt_patch)

    # Keep the upstream gitlink fetchable. The AppImage uses the patched checkout
    # and Flatpak Builder applies this equivalent patch after fetching submodules.
    flatpak_patch = checkout / "packaging/flatpak/vibedeck-controller-identity.patch"
    flatpak_patch.write_bytes(git(
        common, "diff", "--cached", "--full-index",
        f"--src-prefix=a/{COMMON_PATH}/", f"--dst-prefix=b/{COMMON_PATH}/",
    ))
    git(checkout, "add", str(flatpak_patch))

    # Both CI jobs must produce the same source SHA for the same patch set.
    date = git(checkout, "show", "-s", "--format=%cI", "HEAD").decode().strip()
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="Vibedeck",
        GIT_AUTHOR_EMAIL="vibedeck@users.noreply.github.com",
        GIT_AUTHOR_DATE=date,
        GIT_COMMITTER_NAME="Vibedeck",
        GIT_COMMITTER_EMAIL="vibedeck@users.noreply.github.com",
        GIT_COMMITTER_DATE=date,
    )
    git(checkout, "-c", "commit.gpgsign=false", "commit", "-m", "Apply Vibedeck controller identity patches", env=env)
    return git(checkout, "rev-parse", "HEAD").decode().strip()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("patches", type=Path)
    options = parser.parse_args()
    print(prepare(options.checkout.resolve(), options.patches.resolve()))
