# Stichting Oradio - Oradio4 sources

> [!WARNING]
> **Status: RESEARCH.** This repository is in its study and experiment phase.
> The code is not ready for use, and anything in it can change or disappear.
> For the Oradio in use today, see [Oradio3](https://github.com/oradiolabs/Oradio3).

Oradio4 is the successor of [Oradio3](https://github.com/oradiolabs/Oradio3).
It started as a copy of Oradio3 `main` at commit `084f719`, without its history.
Oradio3 continues to exist and is maintained separately.

### How we work: the test is the agreement

There are no separate requirement or test-plan documents. The agreement about what
Oradio4 does is the functional test itself. A wish goes from the longlist via one
issue, one branch and one pull request to `main`; a verified `main` is a release.
Why we work this way: see [Oradio4: De test is de afspraak](https://stichtingoradio.sharepoint.com/sites/StichtingOradioOneDrive/_layouts/15/Doc.aspx?sourcedoc=%7BF20BBF2D-F64E-494D-9086-1422879FC13F%7D) (in Dutch).
The purpose, users, design principles and constraints of Oradio4 are in
[Oradio4: Doel en uitgangspunten](https://stichtingoradio.sharepoint.com/:w:/r/sites/StichtingOradioOneDrive/Shared%20Documents/Docs_StichtingOradio/Oradio4/Oradio4_Doel_en_uitgangspunten_voorstel.docx?d=w3145fc81d46d41faa4314096826d5fa6&csf=1&web=1&e=2fbwOc)
(in Dutch); the longlist works them out.

1. **Pick.** Take an item from the longlist, a bug or an idea. Open an issue with the
   *Change* template (or *Bug report*). An issue nobody is assigned to is the backlog.
2. **Scope.** Two sentences in the issue: the problem we solve, and what we
   deliberately do *not* do. In doubt? Ask for a reaction in the issue before building.
3. **Build.** Assign yourself to the issue, then work in your own branch, with AI where
   it helps. Keep it small: two pull requests of a few days rather than one of a month.
4. **Deliver.** The pull request holds the code *and* the functional test, new or
   changed (see [`tests/README.md`](tests/README.md) and
   [`oradiotest/README.md`](oradiotest/README.md)). The description follows the
   pull request template: what changed, what the risk is and how to test it.
   CI runs the lint check and the regression test (the code from `Main/` against a
   simulated Oradio, the unit tests and the self test of the test library); a
   colleague reviews, and a tester looks at the functional test.
5. **Merge.** Green and approved goes to `main` (squash, with the title of the PR).
   The regression test runs again on `main`; when it turns red, the workflow opens an
   issue "Regression test red on main" (or adds to the one that is still open).
6. **Verify.** After every merge a *Verify main* issue appears. A tester, or otherwise
   any team member other than the maker, runs the functional tests on a real Oradio4
   and closes the issue with the report; the report names the commit. A merge that
   changes only documentation, CI or the regression test needs no functional test: the
   issue says so, and the verifier checks only what the pull request asks.
   If the test fails because of one pull request: revert it and reopen its issue.
   No single cause: open a bug issue, which starts again at step 1. After three days
   without verification the team gets a reminder.
7. **Release.** A verified `main` gets a tag (`vX.Y.Z`); the tag is the approval of
   that version. The acceptance test of a produced Oradio4 runs from that tag (see
   [`oradiotest/README.md`](oradiotest/README.md)). Publish the release on GitHub as a
   *pre-release*: the image and update package are then built and attached to it (see
   [Images](#images-experimental)). When the acceptance test on that image passes, clear
   *pre-release*; the files stay the same, nothing is built again.
   <ins>Note</ins>: the install script and the update command of RMS go by the highest tag, so
   without an argument they already install a pre-release.

Research experiments may still live in an `exp/<topic>` branch (use the *Experiment*
template); whatever goes to `main` follows the steps above.

## Installation

This repo contains an install script that loads and configures the software
required to prepare an SD card for an Oradio4.

> [!IMPORTANT]
> Install Oradio4 on a **freshly flashed SD card** only. Oradio4 uses the same
> service names and paths as Oradio3; the install script stops when it finds an
> Oradio3 installation on the card.

Create an SD card using the Trixie 64bit Lite image (in Raspberry Pi Imager: *Raspberry Pi OS
(other)* → *Raspberry Pi OS Lite (64-bit)*; the installation stops on any other version):

- Set hostname (e.g. oradio)
- Enable SSH with password authentication
- Configure SSH username and password (e.g. pi and oradio)
- Optionally you can provide wifi SSID and password for your network with internet access, and Wifi country: NL

Load the SD card in your Oradio4 (Raspberry Pi 3A+).

Connect the Oradio4 to your network with internet access using a USB hub with Ethernet dongle.<br>
<ins>Note</ins>: This is optional if you provided wifi SSID and password when creating the SD card.

Start the Oradio4 with the SD card inserted.

When the Oradio4 has configured itself after first boot SSH into the Oradio4 with your login and password.<br>
<ins>Note</ins>: If you provided a hostname when creating the SD card you can ssh to &lt;hostname&gt;.local

At the prompt, to install the _main branch_, execute command:

    bash <(curl -fsSL https://oradiolabs.nl/Oradio4/install) main

Or, at the prompt, to install _your branch_ (e.g. an experiment), execute command:

    bash <(curl -fsSL https://oradiolabs.nl/Oradio4/install) <branch name>

Or, at the prompt, to install the _latest release_, execute command:

    bash <(curl -fsSL https://oradiolabs.nl/Oradio4/install)

<ins>Note</ins>: during the research phase there are no releases yet. Without an
argument the script then installs the main branch.

The script will install and configure required packages and services.<br>
<ins>Note:</ins> The script may prompt you for the Oradio password.

Wait for the installation to finish.<br>
<ins>Note</ins>: this can take up to half an hour.

The Oradio4 reboots during the installation, so your SSH session is closed
partway through. This is expected: the installation continues by itself after
the reboot, without you logging in again. To follow it, SSH back in and run:

    journalctl -fu oradio-install-continue.service

or:

    tail -f ~/Oradio4/logging/install.log

When everything is installed the Oradio4 reboots once more to start.<br>
<ins>Note</ins>: the reboot halfway is skipped when the boot configuration is
already up to date, for example when you install again on the same SD card.

## Finish

The Oradio4 is ready for use when you hear the startup tune (harp).

## Images (experimental)

The workflow *Build image* makes a flashable A/B image (`.img.xz`) and a signed update
package (`.swu`). It exists next to the install script above, which stays the way to work
on a branch on an ordinary card. The install script refuses to run on an A/B image.

| | Start | Version | Where |
|---|---|---|---|
| Release | Publish a (pre-)release with tag `vX.Y.Z` on a commit of `main` | `X.Y.Z` | Files of the release |
| `main` | Every merge | `<run number>` | [Latest build of main](https://github.com/oradiolabs/Oradio4/releases/tag/main-build), until the next merge |
| Any branch | Actions → *Build image* → *Run workflow*, fill in the branch | `<run number>` | [The run](https://github.com/oradiolabs/Oradio4/actions/workflows/build-image.yml), 14 days |
| Change to the build itself | Open the pull request | `<run number>` | [The run](https://github.com/oradiolabs/Oradio4/actions/workflows/build-image.yml), 14 days |

A version with dots is a release; a version without dots is a test build. The list of runs shows
the build number and the branch. Open a run for its files; downloading them needs a GitHub account.

Flash the image with Raspberry Pi Imager **without** customisation, on a card of 32 GB
(16 GB is the minimum). The image has no wifi settings: hold *Play* until the Oradio opens its
own network `OradioAP` and choose your network there, or connect a USB hub with Ethernet dongle.

Update an Oradio4 that already runs an image:

    sudo ab-update install <file or http(s) URL>
    sudo ab-update status

The update package of the latest `main` always has the same address:

    sudo ab-update install https://github.com/oradiolabs/Oradio4/releases/download/main-build/oradio4-main.swu

Log in with SSH as `pi`. To log in without the password, run `ssh-copy-id pi@oradio.local`
once; the key stays on the Oradio after an update.

The workflow needs these repository settings (Settings → Secrets and variables → Actions):

| Name | Kind | Content |
|---|---|---|
| `PI_PASSWORD` | Secret | Hash of the password of user `pi`, made with `openssl passwd -6`; not the password itself |
| `SWU_SIGNING_KEY` | Secret | Private signing key, `swu-private.pem` |
| `SWU_SIGNING_CERT` | Variable | Matching certificate, `swu-cert.pem` |

<ins>Note</ins>: every image has the same password for `pi`, and everyone with write access to this
repository can sign a package. Settle both before the first Oradio4 goes to a customer.
