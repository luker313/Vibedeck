# Controller identity for Vibedeck

With Vibepollo's virtual gamepad setting on **Automatic**, a patched Nonary
Moonlight client reports the vendor and product IDs it sees for each controller.
Vibepollo chooses the profile when it creates that player's virtual controller.
The host log shows the reported IDs and the profile it chose.

| Client controller | Virtual profile on CachyOS |
| --- | --- |
| Sony DualShock 4, including the USB wireless adapter | DualShock 4 |
| Sony DualSense or DualSense Edge | DualSense |
| Nintendo Switch Pro or Switch 2 Pro Controller | Switch Pro |
| Microsoft Xbox 360, One or Series controller | Xbox One |
| Steam Controller (2026) or an unrecognised model | Vibepollo's existing family and capability rules |

A specific virtual gamepad selected in the Vibepollo settings takes precedence.
When a model match fails to create a device, the host can retry with its usual
family or capability selection if it points to a different profile. Existing
clients and hosts use the original controller arrival event automatically.
If Steam Input exposes a virtual Xbox controller to Moonlight, that is the
device Moonlight can identify. Native Steam Controller emulation is currently
available in the Windows driver.

## Apply the patches

Use fresh checkouts at these revisions. Initialise each checkout's submodules
with `git submodule update --init --recursive` before applying the patches.

| Checkout | Tested patch base |
| --- | --- |
| [Nonary/moonlight-qt](https://github.com/Nonary/moonlight-qt) | `d3c96b9fc50d01211b4c29d9068d2698d1799029` |
| [Nonary/Vibepollo](https://github.com/Nonary/Vibepollo) | `227cd5ef792e80fdbaf23a281bd705a392ad67be` |

Set the two checkout paths below and run the commands from this patch folder.
Moonlight's common-code submodule is at `f0de13cb6e6b7ac5b81c91ad4f9107398e86a024`.
Vibepollo's common-code submodule is at `4ea115e8d23d1ca055a2aa8ddcfb601b705b3323`.

```sh
set -e
patches="$(pwd -P)"
moonlight_src="/path/to/moonlight-qt"
vibepollo_src="/path/to/Vibepollo"
client_common="$moonlight_src/moonlight-common-c/moonlight-common-c"
host_common="$vibepollo_src/third-party/moonlight-common-c"

git -C "$client_common" apply --check "$patches/01-controller-identity-protocol.patch" "$patches/02-moonlight-common-client.patch"
git -C "$host_common" apply --check "$patches/01-controller-identity-protocol.patch"
git -C "$moonlight_src" apply --check "$patches/03-moonlight-qt.patch"
git -C "$vibepollo_src" apply --check "$patches/04-vibepollo-linux.patch"

git -C "$client_common" apply "$patches/01-controller-identity-protocol.patch" "$patches/02-moonlight-common-client.patch"
git -C "$host_common" apply "$patches/01-controller-identity-protocol.patch"
git -C "$moonlight_src" apply "$patches/03-moonlight-qt.patch"
git -C "$vibepollo_src" apply "$patches/04-vibepollo-linux.patch"
```

Build the client using the [Moonlight Qt Linux build instructions](https://github.com/Nonary/moonlight-qt#building),
or install one of the Moonlight packages from the
[Vibedeck prerelease](https://github.com/luker313/Vibedeck/releases).

## Install the CachyOS host

The [Vibedeck prerelease](https://github.com/luker313/Vibedeck/releases/tag/v0.1.5-untested) includes an
x86-64 host package built from the pinned Vibepollo 2.18.9-era source with NVIDIA
encoding support. Installing it over a newer nightly switches the host to
this version.

Use the [one-command installer](../../README.md#install) to set up Vibepollo and
MoonDeck Buddy together. For a manual install, run this on the CachyOS host
to download, verify, and install the Vibepollo package.

```sh
curl --fail --location --remote-name-all \
  https://github.com/luker313/Vibedeck/releases/download/v0.1.5-untested/vibepollo-2.18.9-1.1-x86_64.pkg.tar.zst \
  https://github.com/luker313/Vibedeck/releases/download/v0.1.5-untested/vibepollo-2.18.9-1.1-x86_64.pkg.tar.zst.sha256 &&
sha256sum --check vibepollo-2.18.9-1.1-x86_64.pkg.tar.zst.sha256 &&
curl --fail --location --output ./vibepollo-install.sh \
  https://raw.githubusercontent.com/Nonary/Vibepollo/227cd5ef792e80fdbaf23a281bd705a392ad67be/scripts/linux_install.sh &&
sudo bash ./vibepollo-install.sh --package ./vibepollo-2.18.9-1.1-x86_64.pkg.tar.zst
```

Set Vibepollo's virtual gamepad to **Automatic** and connect with either of
the patched Moonlight clients. The package is part of the untested prerelease.
Live streaming and physical controllers still need testing.

## Build the Vibepollo host

The packaged Moonlight client pairs with host patches `01` and `04`. Run
these commands from the patch directory with a fresh Vibepollo checkout at
the listed revision.

```sh
set -e
patches="$(pwd -P)"
vibepollo_src="/path/to/Vibepollo"
git -C "$vibepollo_src" submodule update --init --recursive
git -C "$vibepollo_src/third-party/moonlight-common-c" apply "$patches/01-controller-identity-protocol.patch"
git -C "$vibepollo_src" apply "$patches/04-vibepollo-linux.patch"
```

Follow the [Vibepollo local build and installation instructions for CachyOS](https://github.com/Nonary/Vibepollo/blob/227cd5ef792e80fdbaf23a281bd705a392ad67be/docs/linux/local-development.md).
Set Vibepollo's virtual gamepad to **Automatic**. Keep Moonlight's
multiple-controller option enabled when you want a separate virtual device
for each player.

## Verification

Local tests compiled the production Moonlight sender and fed its packets to the
Vibepollo input validator and Linux profile selection code. They covered
distinct models in separate player slots, controller replacement in the same
slot, the DualSense speaker binding data, legacy arrivals, malformed packet
sizes, manual profile selection and fallback selection. The Vibepollo patch
also adds packet-validation and mapping cases to its unit tests.

A live SteamOS-to-CachyOS stream still needs testing. Start one stream with a
DualShock 4 and a DualSense, then unplug and reconnect a controller. Check the
vendor and product IDs and the selected virtual profiles in the Vibepollo host log.
