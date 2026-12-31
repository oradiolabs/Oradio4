#!/usr/bin/env bash
#
#  ####   #####     ##    #####      #     ####
# #    #  #    #   #  #   #    #     #    #    #
# #    #  #    #  #    #  #    #     #    #    #
# #    #  #####   ######  #    #     #    #    #
# #    #  #   #   #    #  #    #     #    #    #
#  ####   #    #  #    #  #####      #     ####
#
# Created on November 2, 2025
# @author:		 Henk Stevens & Olaf Mastenbroek & Onno Janssen
# @copyright:	 Stichting Oradio
# @license:		 GNU General Public License (GPL)
# @organization: Stichting Oradio
# @version:	   	 3
# @email:		 info@stichtingoradio.nl
# @status:		 Development
# @purpose:		 Checks/repairs the USB filesystem and synchronizes selected
#				 SharePoint directories to it using rclone.
#
#		Usage: USB_sync.sh [-y|--yes] [-c|--check-only] [-a|--all] [directory ...]
#		  e.g. USB_sync.sh --all              (complete SharePoint tree)
#		       USB_sync.sh Muziek
#		       USB_sync.sh Muziek Speellijsten
#		       USB_sync.sh --yes Muziek/Evergreens
#		       USB_sync.sh --check-only       (health check, no sync)
#
#		Running with no arguments prints the usage and exits: syncing the whole
#		tree deletes USB content that is not on SharePoint, which is too
#		destructive to be what a bare command does. Ask for it with --all.
#
#		This script does both jobs: the USB health check (--check-only) and the
#		SharePoint sync. One implementation of the lock, the unmount and the fsck
#		serves both; --check-only stops after the check.
#
#		The check runs before any dependency or network step, and pkg-helper.sh
#		makes no network calls when the packages it is asked for are already
#		installed. A stick can therefore be checked and repaired on a Pi with
#		no internet connection.
#
#		--check-only does not reboot. Services are stopped for the check and
#		restarted by the cleanup trap.
#
#		For unattended runs, combine --yes with ORADIO_SYNC_PW holding the
#		config decryption password. Keep that password in a root-owned 0600
#		file (systemd EnvironmentFile), never in the crontab itself.
#
#		Each argument is a directory path relative to the SharePoint sync root.
#		Names are case-sensitive and must exist on SharePoint; the script aborts
#		if any of them does not. Directories on the USB that are not listed are
#		left untouched — they are neither updated nor deleted. With --all the whole
#		tree is mirrored and USB content that is not on SharePoint is deleted,
#		except for the Windows System Volume Information folder.
#
#		The usb-drive.sh lock is released once the health check is done, so a
#		stick pulled during the sync is unmounted by the udev handler underneath
#		rclone. That is deliberate - the alternative is blocking the unmount of a
#		device that is already physically gone - and rclone fails visibly.
#
#		The rclone config contains OAuth tokens and is stored AES-256-CBC encrypted
#		in GitHub Releases. It is fetched, decrypted at runtime, and never written to
#		disk in plaintext beyond the /tmp lifetime of this script.
#
#		To update the encrypted config after rclone refreshes its tokens:
#		1. cp /home/pi/.config/rclone/rclone.conf sharepoint.conf
#		2. openssl enc -aes-256-cbc -pbkdf2 -salt -in sharepoint.conf -out rclone.conf.enc -base64
#		3. Upload rclone.conf.enc to GitHub Releases (tag: config)
#		4. shred -u sharepoint.conf
#
#		Run as pi, not root: every privileged step calls sudo on its own.
#		Commands invoked through sudo, here and in pkg-helper.sh: mount, umount,
#		fsck.fat, blkid, badblocks, install, rm, touch, systemctl (stop/start),
#		flock and tee. apt-get is not among them - it runs as a child of
#		"sudo flock ... env ... apt-get", so flock is the command sudo authorises.
#
#		These work through the blanket NOPASSWD rule Raspberry Pi OS ships for the
#		pi user (/etc/sudoers.d/010_pi-nopasswd). Nothing in the Oradio install
#		narrows that, and sudo's secure_path is what makes the /usr/sbin commands
#		above resolve regardless of the caller's PATH.

# Stop on errors (-e), catch unset variables (-u), catch failures in any part of a pipeline (-o pipefail)
set -euo pipefail

# Color definitions
RED='\033[1;31m'
YELLOW='\033[1;93m'
GREEN='\033[1;32m'
NC='\033[0m'

# Require bash — this script uses bash-specific constructs.
# echo -e, not echo: this is the one message that fires when the shell cannot do
# what the rest of the script needs, so it should not print raw escape codes
if [ -z "${BASH:-}" ]; then
	echo -e "${RED}This script requires bash${NC}"
	exit 1
fi

##### Arguments ################################

function usage {
	echo "Usage: $(basename "$0") [-y|--yes] [-c|--check-only] [-a|--all] [directory ...]"
	echo
	echo "  Synchronizes SharePoint content to the USB stick. Name the directories"
	echo "  to synchronize, or use --all for the complete tree. Paths are relative"
	echo "  to the SharePoint sync root and are case-sensitive."
	echo
	echo "  Options:"
	echo "    -a, --all         Synchronize the complete SharePoint tree. USB"
	echo "                      content not present on SharePoint is DELETED,"
	echo "                      except for System Volume Information"
	echo "    -y, --yes         Answer all prompts with their default and do not"
	echo "                      ask for confirmation. Runs a real sync, not a"
	echo "                      dry-run, and skips the optional sector scan"
	echo "    -c, --check-only  Run the USB health check and stop. Nothing is"
	echo "                      synchronized, no network connection is needed."
	echo "                      Exits non-zero if the filesystem was repaired"
	echo "    -h, --help        Show this help"
	echo
	echo "  Environment:"
	echo "    ORADIO_SYNC_PW  Decryption password for the rclone config. When"
	echo "                    set, the password prompt is skipped"
	echo
	echo "  Examples:"
	echo "    $(basename "$0") --all"
	echo "    $(basename "$0") Muziek"
	echo "    $(basename "$0") Muziek Speellijsten"
	echo "    $(basename "$0") --yes Muziek/Evergreens"
	echo "    $(basename "$0") --check-only"
}

# Normalize arguments: strip surrounding slashes and reject unusable paths.
# What to sync must be stated explicitly, either as directory arguments or with
# --all; see the check after this loop
ASSUME_YES=false
CHECK_ONLY=false
SYNC_ALL=false
SYNC_DIRS=()
for arg in "$@"; do

	case "$arg" in
		-h|--help)
			usage
			exit 0
			;;
		-y|--yes)
			ASSUME_YES=true
			continue
			;;
		-c|--check-only)
			CHECK_ONLY=true
			continue
			;;
		-a|--all)
			SYNC_ALL=true
			continue
			;;
		-*)
			echo -e "${RED}Unknown option '$arg'${NC}"
			usage
			exit 1
			;;
	esac
	dir="${arg#/}"		# strip leading slash
	dir="${dir%/}"		# strip trailing slash

	if [ -z "$dir" ]; then
		echo -e "${RED}Empty directory argument${NC}"
		usage
		exit 1
	fi

	# Reject traversal and wildcards: patterns are built from these verbatim
	case "$dir" in
		*..* | *"*"* | *"?"* | *"["*)
			echo -e "${RED}Invalid directory '$arg'${NC}"
			exit 1
			;;
	esac

	SYNC_DIRS+=("$dir")
done

# Contradictory combinations, and a bare invocation, all end the same way: show
# the usage and stop. Exit 0, not 1 - nothing was attempted and nothing failed,
# so this is the same outcome as --help, and a real failure stays
# distinguishable from a misuse. An unknown option still exits 1: a typo'd flag
# in a cron entry must not look like success.
#
# --check-only never synchronizes, so --all and directory arguments cannot mean
# what the caller thinks. --all already covers the whole tree, so naming
# directories alongside it means one of the two is not what was intended.
# Syncing the whole tree deletes USB content that is not on SharePoint, so it
# has to be asked for with --all rather than being what a bare command does.
if $CHECK_ONLY && { $SYNC_ALL || [ "${#SYNC_DIRS[@]}" -gt 0 ]; }; then
	echo "--check-only does not synchronize, so --all and directory arguments have no effect"
	echo
	usage
	exit 0
fi

if $SYNC_ALL && [ "${#SYNC_DIRS[@]}" -gt 0 ]; then
	echo "--all synchronizes everything, so directory arguments have no effect"
	echo
	usage
	exit 0
fi

if ! $CHECK_ONLY && ! $SYNC_ALL && [ "${#SYNC_DIRS[@]}" -eq 0 ]; then
	usage
	exit 0
fi

# Without a terminal the prompts further down cannot be answered. Fail here,
# before services are stopped, rather than part-way through
if ! $ASSUME_YES && [ ! -t 0 ]; then
	echo -e "${RED}No terminal available to answer prompts${NC}"
	echo "Use --yes when running non-interactively"
	exit 1
fi

##### Logging ##################################

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Paths shared with usb-drive.sh and Main/constants.py. Sourced rather than
# copied: a change to USB_MOUNT_POINT must not leave this script operating on a
# path nothing else uses. Literal assignments only, by that file's own contract
CONSTANTS="$SCRIPT_DIR/../constants.env"
if [ ! -f "$CONSTANTS" ]; then
	echo -e "${RED}Cannot read $CONSTANTS${NC}"
	exit 1
fi
# shellcheck source=/dev/null
source "$CONSTANTS"

if [ -z "${USB_MOUNT_POINT:-}" ]; then
	echo -e "${RED}USB_MOUNT_POINT not set in $CONSTANTS${NC}"
	exit 1
fi

if [ -z "${USB_MOUNT_OPTIONS:-}" ]; then
	echo -e "${RED}USB_MOUNT_OPTIONS not set in $CONSTANTS${NC}"
	exit 1
fi

if [ -z "${LOG_DIR:-}" ] || [ -z "${LOG_USB:-}" ]; then
	echo -e "${RED}LOG_DIR or LOG_USB not set in $CONSTANTS${NC}"
	exit 1
fi

if [ -z "${STATE_DIR:-}" ] || [ -z "${STATE_LIBRARY_STICK:-}" ]; then
	echo -e "${RED}STATE_DIR or STATE_LIBRARY_STICK not set in $CONSTANTS${NC}"
	exit 1
fi

# Persistent log, on the SD card rather than the journal: journald is configured
# with Storage=volatile and RuntimeMaxUse=8M, so an unattended run leaves no
# trace after a reboot. Appended, not truncated, so a stick that needs repairing
# repeatedly is visible as a pattern. Rotation is left to logrotate, which globs
# *.log in this directory.
#
# LOG_USB in LOG_DIR, both from constants.env: the same log as usb-drive.sh,
# which records the mounts, unmounts and repairs of the stick. A sync unmounts
# and remounts it, so its lines and those of usb-drive.sh belong in one
# timeline. Every line of this script is prefixed with a timestamp and
# 'USB_sync:', so its lines stand apart from those of usb-drive.sh. The rclone
# stats lines come every 30s (see the sync below), so a long sync adds tens of
# lines, not enough to push the mount history out of the 250k logrotate keeps.
#
# Next to this script when LOG_DIR does not exist, as in a checkout that was
# never installed.
LOGDIR="$SCRIPT_DIR/../$LOG_DIR"
[ -d "$LOGDIR" ] || LOGDIR="$SCRIPT_DIR"
LOGFILE="$LOGDIR/$LOG_USB"

# Whether stdout was a terminal, recorded before it is replaced by the pipe below
INTERACTIVE=false
[ -t 1 ] && INTERACTIVE=true

# Send every line to both the terminal and the log. On the way to the file
# only, the sed strips colour escapes, so the log stays greppable, and a leading
# timestamp, which lines meant for the terminal carry; the read loop then puts
# its own timestamp and 'USB_sync:' in front of every line. Both run inside
# the one process substitution on fd 5, so fd 5 has a single writer for
# cleanup to close and wait for.
#
# The two writers are set up as separate process substitutions rather than
# nesting sed inside tee. Nested, sed is a grandchild of this shell and `wait`
# cannot reach it, so the script can exit before the last lines have been
# written and the log ends up short — or, if the reader is quick, empty.
# As siblings both are direct children, and cleanup closes stdout and fd 5 in
# that order before waiting: tee sees EOF first, then sed
if touch "$LOGFILE" 2>/dev/null; then
	exec 3>&1 4>&2
	exec 5> >(
		sed -u -e 's/\x1b\[[0-9;]*m//g' \
			-e 's/^[0-9]\{4\}-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]:\{0,1\} //' \
			| while IFS= read -r line; do
				printf '%(%F %T)T USB_sync: %s\n' -1 "$line"
			done >> "$LOGFILE"
	)
	exec > >(tee /dev/fd/5) 2>&1
	echo "$(date +'%Y-%m-%d %H:%M:%S') $(basename "$0") ${*:-(no arguments)}"
else
	echo -e "${YELLOW}Cannot write $LOGFILE; continuing without a log file${NC}"
	LOGFILE=""
fi

# Set when fsck repaired the filesystem, so the run can report it at the end
REPAIRED=false

# Set when this run changed the stick's contents: a repair, or a sync that was
# not a dry run. The Oradio's MPD database then no longer matches the stick.
STICK_CHANGED=false

# Where the Oradio remembers which stick its MPD database belongs to (issue
# #582, R3; LIBRARY_STICK_FILE in Main/constants.py). Removed when the stick
# changed, so the Oradio treats it as a new stick: it scans the preset folders
# first instead of playing presets from a database that lists files the sync
# just deleted.
LIBRARY_STICK_FILE="$SCRIPT_DIR/../$STATE_DIR/$STATE_LIBRARY_STICK"

function report_repair {
	echo
	echo -e "${YELLOW}NOTE: the filesystem was repaired during this run${NC}"
	echo "Corruption is usually a failing stick or an unclean removal."
	if [ -n "$LOGFILE" ]; then
		echo "Check $LOGFILE for how often this happens."
	fi
	echo "Any recovered fragments are in FSCK*.REC at the root of the USB."
}

##### Cleanup / restore on exit ################

# Global flag to indicate cleanup already done
CLEANUP_DONE=false

function cleanup {

	local signal="${1:-EXIT}"	# trap signal: EXIT, INT, TERM
	local exitcode="${2:-0}"	# optional exit code for EXIT

	# Run only once (guards against overlapping trap signals). Everything below
	# is inside the guard, including the terminal reset: INT runs cleanup and
	# then exits, which fires the EXIT trap, so an unguarded statement here runs
	# twice on every Ctrl-C
	if $CLEANUP_DONE; then
		return
	fi
	CLEANUP_DONE=true

	# Reset terminal state if running interactively
	if [ -t 0 ]; then
		stty sane
	fi

	# Handle signal messages
	case "$signal" in
		INT)
			echo -e "\n${RED}CTRL-C: Cleanup on exit:${NC}"
			;;
		TERM)
			echo -e "\n${RED}SIGNAL: Cleanup on exit:${NC}"
			;;
		EXIT)
			echo "Cleanup on exit (code $exitcode)"
			;;
	esac

	# Wipe decryption password from memory
	unset PW

	# Remove the /tmp files this script creates. Named explicitly rather than
	# globbed from RCLONE_*: that also matched RCLONE_ARGS, an array whose first
	# element would be deleted if it ever happened to be a path
	removed=false
	for var in RCLONE_ENC RCLONE_CFG; do
		val="${!var:-}"
		if [ -n "$val" ] && [ -f "$val" ]; then
			rm -f "$val" && echo " - Removed $val"
			removed=true
		fi
	done
	$removed || echo "No temporary files removed"

	# Already mounted (the remount below ran): force everything rclone wrote
	# onto the stick before handing it back. The stick is mounted without sync,
	# so without this the last of the sync could sit in memory for another
	# half minute, and a stick pulled the moment this script reports done
	# would be left inconsistent. Also on an interrupt, for what was written
	# up to then.
	if [[ -n "${MOUNTPOINT:-}" ]] && mountpoint -q "$MOUNTPOINT" 2>/dev/null; then
		echo " - Flushing writes to USB..."
		sync -f "$MOUNTPOINT" || echo -e "${RED}Failed to flush writes to $MOUNTPOINT${NC}"

	# Mount the USB again if this script left it unmounted (an error or an
	# interrupt between the unmount and the remount below). Always with the
	# standard options from constants.env, the same set usb-drive.sh uses.
	elif [[ -n "${DEVICE:-}" && -b "${DEVICE:-}" && -n "${MOUNTPOINT:-}" ]]; then

		# Hold the usb-drive.sh lock across the remount too. Re-locking an fd
		# this shell already holds returns immediately, so this is safe whether
		# or not the lock was released before the sync
		flock -x -w 10 9 2>/dev/null || true

		if sudo mount -t vfat -o "$USB_MOUNT_OPTIONS" "$DEVICE" "$MOUNTPOINT"; then
			sudo touch "${USB_FLAG:-/run/usb_present}"
			echo " - USB device successfully remounted"
		else
			# Leave no flag claiming a mount that is not there
			sudo rm -f "${USB_FLAG:-/run/usb_present}"
			echo -e "${RED}Failed to mount $DEVICE to $MOUNTPOINT${NC}"
		fi
	else
		echo "USB not remounted"
	fi

	# Before the services start again: the Oradio reads this file when it
	# starts. See LIBRARY_STICK_FILE above
	if ${STICK_CHANGED:-false} && [ -n "${LIBRARY_STICK_FILE:-}" ] && [ -f "$LIBRARY_STICK_FILE" ]; then
		if rm -f "$LIBRARY_STICK_FILE"; then
			echo " - Oradio will scan the preset folders before playing from the changed USB"
		fi
	fi

	# Restart services in reverse stop order, rather than rebooting: it takes
	# seconds instead of a minute, keeps the log context of this run, and cannot
	# turn a failing stick into a reboot loop
	if [ "${STOPPED_SERVICES+set}" = set ] && [ "${#STOPPED_SERVICES[@]}" -gt 0 ]; then
		for (( idx=${#STOPPED_SERVICES[@]}-1; idx>=0; idx-- )); do
			service="${STOPPED_SERVICES[idx]}"
			if sudo systemctl start "$service" >/dev/null 2>&1; then
				echo " - $service service started successfully"
			else
				echo -e "${RED}Failed to start $service${NC}"
			fi
		done
	else
		echo "No services restarted"
	fi

	# A repair may have moved orphaned clusters into FSCK*.REC, leaving mpd's
	# database out of step with the stick. Cheap insurance
	if $REPAIRED && command -v mpc >/dev/null 2>&1; then
		if mpc update >/dev/null 2>&1; then
			echo " - mpd database update triggered"
		fi
	fi

	# Last: stop logging and wait for the writers to drain. Nothing may echo
	# after this point, or it misses the log file. Closing stdout lets tee see
	# EOF, closing fd 5 then lets sed see it; `wait` returns once both are gone.
	# Guarded on fd 5 being open, since the log setup is skipped when $LOGFILE
	# is not writable
	if [ -e /proc/self/fd/5 ]; then
		exec 1>&3 2>&4
		exec 5>&-
		wait || true
	fi
}

trap 'EXITCODE=$?; cleanup EXIT $EXITCODE' EXIT		# Normal exit
trap 'cleanup INT; exit 130' INT					# Ctrl+C
trap 'cleanup TERM; exit 143' TERM					# Kill command
trap '' HUP  										# Keep running if SSH session disconnects

##### Dependencies for the health check ########

# Before the check, not before the sync: fsck.fat, badblocks and fuser are what
# the check needs, and none of them is guaranteed on a Lite image. pkg-helper.sh
# makes no network call when these are already installed, so an offline Pi still
# gets its check. rclone is requested later, only when there is a sync to do
bash "$SCRIPT_DIR/pkg-helper.sh" dosfstools e2fsprogs psmisc

##### Stop services using the USB ##############

# Services to stop for the check, in stop order. Restarted in reverse.
#
# mpd.socket is here because stopping mpd.service alone leaves the socket
# listening, and any connection would socket-activate mpd while the stick is
# unmounted and fsck is running. Reverse order also puts it back before
# mpd.service, which is the order mpd expects: started first, mpd inherits the
# listening fds instead of binding the ports itself
SERVICES=("oradio" "mpd" "mpd.socket")

# Initialize array to track which services were stopped
STOPPED_SERVICES=()

# Stop running services
for service in "${SERVICES[@]}"; do
	if systemctl is-active --quiet "$service"; then
		if sudo systemctl stop "$service" >/dev/null 2>&1; then
			echo -e "${YELLOW}$service service stopped. Will be restarted later.${NC}"
			STOPPED_SERVICES+=("$service")
		else
			echo -e "${RED}Failed to stop $service service${NC}"
			exit 1
		fi
	fi
done

##### USB checks ###############################

# Define USB location, from constants.env above
MOUNTPOINT="$USB_MOUNT_POINT"

# Filesystem label of the stick, used when it is too damaged to be mounted.
# Check with: lsblk -o NAME,LABEL,FSTYPE
USB_LABEL="ORADIO"

# Flag file that usb-drive.sh maintains: present = mounted, absent = unmounted.
# This script unmounts the USB for the health check, so it owns the flag for
# the duration and must keep it truthful
USB_FLAG="/run/usb_present"

# Lock used by usb-drive.sh (started from the udev rules for label ORADIO).
# Without it, an 'add' event during the health check would mount the
# filesystem underneath a running fsck. usb-drive.sh's own guard does not
# help: it tests mountpoint, which is false exactly because we unmounted
USB_LOCK="/run/usb_mount.lock"

# usb-drive.sh runs as root and creates the lock with 'exec 9>', leaving it
# root-owned 0644. Opening it for writing as pi fails, so open it read-only:
# flock() locks the open file description regardless of access mode, and an
# exclusive lock taken this way still blocks the root-owned handler
if [ ! -e "$USB_LOCK" ]; then
	sudo install -m 0644 /dev/null "$USB_LOCK"
fi
exec 9<"$USB_LOCK"

if ! flock -x -w 30 9; then
	echo -e "${RED}Timed out waiting for $USB_LOCK${NC}"
	echo "Another USB add/remove handler is still running"
	exit 1
fi

# Find the device. -M matches the mountpoint exactly: --target would resolve the
# path to whatever filesystem contains it, which for an unmounted stick is the
# SD card holding /
if mountpoint -q "$MOUNTPOINT"; then

	# Save the mount device for the unmount, the checks and the remount.
	# The read itself is the condition: with '|| true' inside the process
	# substitution, empty output leaves read returning 1 and set -e ends
	# the script before the checks below can explain why
	if ! read -r DEVICE < <(findmnt -n -o SOURCE -M "$MOUNTPOINT"); then
		echo -e "${RED}Could not determine device for $MOUNTPOINT${NC}"
		exit 1
	fi

else

	# A FAT too corrupt to mount is exactly the case the check below exists for,
	# so fall back to finding the stick by its filesystem label rather than
	# reporting it as missing
	echo -e "${YELLOW}Nothing mounted at $MOUNTPOINT; looking for a device labelled '$USB_LABEL'${NC}"
	DEVICE="$(sudo blkid -L "$USB_LABEL" 2>/dev/null || true)"

	if [ -z "$DEVICE" ]; then
		echo -e "${RED}USB is missing${NC}"
		exit 1
	fi

	echo "Found $DEVICE by label"
fi

# Ensure DEVICE is set and exists
if [[ -z "${DEVICE:-}" || ! -b "${DEVICE:-}" ]]; then
	echo -e "${RED}USB device not found or invalid${NC}"
	exit 1
fi

# Unmount before checking. fsck.fat has no mounted-filesystem guard of its own
# (unlike e2fsck), so repairing a still-mounted volume is how small
# inconsistencies become large ones
sync
sudo umount "$MOUNTPOINT" 2>/dev/null || true

# Verify it is really gone, by device rather than by mountpoint: usb-drive.sh
# falls back to 'umount -l' on its remove path, and a desktop session or udisks
# may have auto-mounted the stick somewhere else entirely
if findmnt -n -S "$DEVICE" >/dev/null; then
	echo -e "${RED}$DEVICE is still mounted, cannot check safely${NC}"
	findmnt -n -S "$DEVICE" | sed 's/^/  /'
	echo "Find what is holding it with:"
	fuser -vm "$MOUNTPOINT" 2>&1 | sed 's/^/  /' || true
	# Nothing was modified and the filesystem is still mounted and usable, so
	# there is no unknown state to reboot out of: cleanup restarts the services
	exit 1
fi

# The USB is now unmounted: keep the flag file honest for as long as that lasts
sudo rm -f "$USB_FLAG"

# Run 'fsck.fat -n' on $DEVICE and sort out its result. Prints what fsck found,
# leaving out the dirty bit, and returns:
#   0  clean, or nothing but the dirty bit
#   1  errors (printed)
#   2  fsck could not check the filesystem (its output printed)
#
# The dirty bit alone is routine on an Oradio since issue #582 (R1): the stick is
# mounted read-write without fsck, so every power cut leaves the bit set, and
# fsck.fat -n then exits 1 although nothing is wrong (dosfstools 4.2). The kernel
# sets the bit in the primary boot sector only, so it also shows as a difference
# with the backup boot sector at offset 65 (0x41). Repairing that would run
# fsck -a on every healthy stick and report a repair that was not one. Left as
# it is: the next read-write mount sets the bit again anyway.
function fat_check {
	local out findings rc=0
	out="$(sudo fsck.fat -n "$DEVICE" 2>&1)" || rc=$?
	if [ "$rc" -ge 2 ]; then
		printf '%s\n' "$out"
		return 2
	fi
	findings="$(printf '%s\n' "$out" | grep -v -E \
		-e '^fsck\.fat [0-9]' \
		-e '^There are differences between boot sector and its backup\.$' \
		-e '^This is mostly harmless\. Differences: \(offset:original/backup\)$' \
		-e '^ +65:0[01]/0[01]$' \
		-e '^ +Not automatically fixing this\.$' \
		-e '^Dirty bit is set\. Fs was not properly unmounted' \
		-e '^ +Automatically removing dirty bit\.$' \
		-e '^Leaving filesystem unchanged\.$' \
		-e ': [0-9]+ files, [0-9]+/[0-9]+ clusters$' \
		-e '^[[:space:]]*$' || true)"
	if [ "$rc" -eq 0 ] || [ -z "$findings" ]; then
		return 0
	fi
	printf '%s\n' "$findings"
	return 1
}

# Filesystem check
echo "USB Health Check for $DEVICE"

# 1. Quick scan (read-only)
CHECK_RC=0
CHECK_OUT="$(fat_check)" || CHECK_RC=$?
if [ "$CHECK_RC" -eq 0 ]; then
	echo -e "${GREEN}Quick scan: no errors found${NC}"
elif [ "$CHECK_RC" -ge 2 ]; then
	printf '%s\n' "$CHECK_OUT"
	echo -e "${RED}Quick scan could not check $DEVICE${NC}"
	exit 1
else
	printf '%s\n' "$CHECK_OUT"
	echo -e "${YELLOW}Quick scan: errors found, scanning again before repairing${NC}"

	# 2. Second quick scan. A read error that comes and goes makes fsck see
	# damage that is not there, and repairing that damages healthy files (the
	# F1.6A simulation of issue #582). Repair only what two scans agree on.
	RECHECK_RC=0
	RECHECK_OUT="$(fat_check)" || RECHECK_RC=$?
	if [ "$RECHECK_RC" -ne 1 ] || [ "$RECHECK_OUT" != "$CHECK_OUT" ]; then
		[ "$RECHECK_RC" -eq 0 ] || printf '%s\n' "$RECHECK_OUT"
		echo -e "${RED}The two scans disagree: the USB reads differently each time${NC}"
		echo "Not repairing: a repair on unstable reads damages healthy files."
		echo "The USB is probably failing: replace it."
		exit 1
	fi

	# 3. Repair.
	# No -f: in fsck.fat that means "salvage unused chains to files", not
	# "force". Auto mode writes orphaned clusters to FSCK0000.REC at the volume
	# root either way, so the flag only adds confusion. No -w either: -a already
	# writes its corrections. Exit code 1 means errors were found and corrected;
	# 2 or more means fsck could not proceed
	echo -e "${YELLOW}Both scans found the same errors, repairing${NC}"
	REPAIRED=true
	STICK_CHANGED=true
	sudo fsck.fat -a "$DEVICE" || rc=$?
	rc=${rc:-0}
	if [ "$rc" -ge 2 ]; then
		echo -e "${RED}Repair failed (code $rc)${NC}"
		exit 1
	fi

	# 4. Re-check (must be clean)
	CHECK_RC=0
	CHECK_OUT="$(fat_check)" || CHECK_RC=$?
	if [ "$CHECK_RC" -ne 0 ]; then
		printf '%s\n' "$CHECK_OUT"
		echo -e "${RED}Errors found, please repair with (low level) format${NC}"
		exit 1
	fi

	echo -e "${GREEN}Filesystem OK after re-check${NC}"
fi

# Optional sector scan (~20 min)
if $ASSUME_YES; then
	# Skipped rather than assumed: a 20 minute scan is not what an unattended
	# run wants, and its own prompt defaults to no anyway
	answer="N"
else
	read -r -p "Do you want to do a sector scan for bad blocks? (~20 min) [y/N]: " answer
fi
if [[ "$answer" =~ ^[yY]$ ]]; then

	# badblocks exits 0 even when it finds bad blocks: the count appears only in
	# its output. Write the block list to a file and judge on that instead
	BADBLOCKS_LIST="/tmp/oradio-badblocks.lst"
	sudo rm -f "$BADBLOCKS_LIST"

	if ! sudo badblocks -sv -o "$BADBLOCKS_LIST" "$DEVICE"; then
		echo -e "${RED}Sector scan could not run on $DEVICE${NC}"
		sudo rm -f "$BADBLOCKS_LIST"
		exit 1
	fi

	if [ -s "$BADBLOCKS_LIST" ]; then
		echo -e "${RED}$(wc -l < "$BADBLOCKS_LIST") bad blocks found, please repair with (low level) format${NC}"
		sudo rm -f "$BADBLOCKS_LIST"
		exit 1
	fi

	sudo rm -f "$BADBLOCKS_LIST"
	echo -e "${GREEN}Sector scan completed, no bad blocks found${NC}"
elif $ASSUME_YES; then
	echo "Skipping sector scan (--yes)"
else
	echo "Skipping sector scan"
fi

# Remount with the standard options from constants.env for consistency.
# Also under --check-only, which keeps this to a single code path.
if ! sudo mount -t vfat -o "$USB_MOUNT_OPTIONS" "$DEVICE" "$MOUNTPOINT"; then
	echo -e "${RED}Failed to mount $DEVICE to $MOUNTPOINT${NC}"
	exit 1
fi

# Mounted again: restore the flag before anything else can read it
sudo touch "$USB_FLAG"

# No chown here. vfat has no on-disk ownership: it comes from the uid= and gid=
# mount options above. The kernel only permits a chown that matches those
# values, so 'chown -R root:users' walked every file on the stick to achieve
# nothing, and would fail hard under set -e if the options ever changed.

# The health check is done, so let usb-drive.sh handle add/remove events again
flock -u 9

##### Stop here if only checking ###############

# Everything below needs the network. Cleanup restores the original mount
# options and restarts the services
if $CHECK_ONLY; then
	echo
	if $REPAIRED; then
		report_repair
		exit 1
	fi
	echo -e "${GREEN}Health check complete: filesystem is clean${NC}"
	exit 0
fi

##### Dependencies for the sync ################

bash "$SCRIPT_DIR/pkg-helper.sh" rclone

##### rclone config ############################

RCLONE_ENC="/tmp/rclone.conf.enc"
RCLONE_CFG="/tmp/rclone.conf"

# Fetch the encrypted config from Oradio3 GitHub Releases
# Do not duplicate the Oradio3 CI action here to ensure there is a single source of truth
curl -fsSL "https://github.com/oradiolabs/Oradio3/releases/download/config/rclone.conf.enc" -o "$RCLONE_ENC"

# Obtain the decryption password.
# ORADIO_SYNC_PW allows unattended runs; otherwise prompt interactively
PW=""
if [ -n "${ORADIO_SYNC_PW:-}" ]; then

	PW="$ORADIO_SYNC_PW"
	echo "Using decryption password from ORADIO_SYNC_PW"

	# Drop it from the environment so it is not inherited by rclone, curl or
	# any other child process, where it would be visible in /proc/<pid>/environ
	unset ORADIO_SYNC_PW

elif [ ! -t 0 ]; then

	# No terminal to prompt on: fail with a clear message instead of hanging
	echo -e "${RED}No terminal available to ask for the decryption password${NC}"
	echo "Set ORADIO_SYNC_PW when running non-interactively"
	exit 1

else

	# Prompt for password, show * for entered characters, supporting backspace.
	# Written straight to the terminal: the masking must not be buffered through
	# the log pipe, and a row of asterisks in the log file helps nobody
	{
		echo -n "Enter decryption password for sharepoint.conf.enc: "
		while IFS= read -r -s -n1 char; do

			# Break on Enter (newline or carriage return)
			[[ -z "$char" || $char == $'\n' || $char == $'\r' ]] && break

			if [[ $char == $'\177' ]]; then
				# Handle backspace
				if [ -n "$PW" ]; then
					PW=${PW%?}
					echo -ne "\b \b"
				fi
			else
				PW+="$char"
				echo -n "*"
			fi
		done
		echo
	} >/dev/tty
fi

# An empty password decrypts nothing; catch it before OpenSSL does
if [ -z "$PW" ]; then
	echo -e "${RED}No password entered${NC}"
	exit 1
fi

# Use password securely with OpenSSL.
# Passed via the environment, not -pass pass:, which would expose it in the
# process list to any user running ps. The assignment prefix limits the export
# to this one command
if ! PW="$PW" openssl enc -d -aes-256-cbc -pbkdf2 -base64 -in "$RCLONE_ENC" -out "$RCLONE_CFG" -pass env:PW 2>/dev/null; then
	echo -e "${RED}Decryption failed — wrong password or corrupted input${NC}"
	exit 1
fi

# Verify the decrypted config actually connects to SharePoint before proceeding
if rclone --config "$RCLONE_CFG" lsd stichtingsharepoint: >/dev/null; then
	echo "SharePoint connection verified successfully"
else
	echo -e "${RED}Could not verify SharePoint connection. Check credentials or network${NC}"
	exit 1
fi

##### Determine what to sync ###################

# Define source (TODO: Oradio4)
SHAREPOINT="stichtingsharepoint:Docs_StichtingOradio/Music_Read_Only/Oradio3USB"

FILTER=()

if $SYNC_ALL; then

	# --all: sync the complete tree. List the top-level directories so the
	# summary below can show what that actually covers
	mapfile -t ROOT_DIRS < <(rclone --config "$RCLONE_CFG" lsf --dirs-only "$SHAREPOINT")
	ROOT_DIRS=("${ROOT_DIRS[@]%/}")

	if [ "${#ROOT_DIRS[@]}" -eq 0 ]; then
		echo -e "${RED}No directories found at the SharePoint source${NC}"
		echo "Syncing now would delete all USB content. Aborting"
		exit 1
	fi

	# Windows creates this folder on the USB; it is not on SharePoint, so
	# without this exclude a full sync would delete its contents
	FILTER+=(--exclude "/System Volume Information/**")

else

	# Check every requested directory exists, then turn it into an rclone filter.
	# A filter that matches nothing is not an error to rclone: it would sync zero
	# files and report success, so the existence check has to happen up front.
	for dir in "${SYNC_DIRS[@]}"; do

		parent="$(dirname "$dir")"
		name="$(basename "$dir")"

		# dirname returns "." for a top-level name; list the sync root in that case
		if [ "$parent" = "." ]; then
			remote="$SHAREPOINT"
			location="sync root"
		else
			remote="$SHAREPOINT/$parent"
			location="$parent"
		fi

		# List subdirectories of the parent; lsf appends a trailing slash.
		# An unreadable or non-existent parent yields an empty list, not a failure
		mapfile -t entries < <(rclone --config "$RCLONE_CFG" lsf --dirs-only "$remote" 2>/dev/null || true)
		entries=("${entries[@]%/}")

		# Case-sensitive match: SharePoint is case-insensitive, rclone filters are not
		found=false
		for entry in "${entries[@]}"; do
			if [ "$entry" = "$name" ]; then
				found=true
				break
			fi
		done

		if ! $found; then
			echo -e "${RED}'$dir' not found on SharePoint${NC}"
			if [ "${#entries[@]}" -gt 0 ]; then
				echo "Available in $location: ${entries[*]}"
			else
				echo "Nothing found in $location"
			fi
			exit 1
		fi

		# Leading slash anchors the pattern to the sync root, so a directory of the
		# same name nested elsewhere in the tree is not matched as well
		FILTER+=(--include "/$dir/**")
	done
fi

##### Sync #####################################

# Prompt for overwrite or check only
if $ASSUME_YES; then
	answer="N"
else
	read -r -p "Do you only want to check for differences? [y/N]: " answer
fi
if [[ "$answer" =~ ^[Yy]$ ]]; then
	DRYRUN_FLAG="--dry-run"
	echo -e "${YELLOW}Dry-run mode enabled: USB will not be updated${NC}"
else
	DRYRUN_FLAG=""
	echo -e "${YELLOW}Dry-run mode disabled: USB content will be overwritten${NC}"
fi

# Summarize what is about to happen, so the scope is visible before any change
echo
echo "About to synchronize:"
echo "  From: $SHAREPOINT"
echo "  To:   $MOUNTPOINT"
echo

if $SYNC_ALL; then
	echo "  Complete SharePoint tree:"
	for dir in "${ROOT_DIRS[@]}"; do
		echo "    - $dir"
	done
	echo
	echo -e "  ${YELLOW}USB content not present on SharePoint will be DELETED${NC}"
	echo "  Kept: System Volume Information"
else
	echo "  Selected directories:"
	for dir in "${SYNC_DIRS[@]}"; do
		echo "    - $dir"
	done
	echo
	echo "  Within these, USB content not present on SharePoint will be deleted"
	echo "  Everything else on the USB is left untouched"
fi

if [ -n "$DRYRUN_FLAG" ]; then
	echo -e "  ${YELLOW}Dry-run: nothing will actually be changed${NC}"
fi
echo

if $ASSUME_YES; then
	echo "Continuing without confirmation (--yes)"
else
	read -r -p "Continue? [y/N]: " answer
	if [[ ! "$answer" =~ ^[Yy]$ ]]; then
		echo "Aborted by user"
		exit 0
	fi
fi

echo "$(date +'%Y-%m-%d %H:%M:%S'): Start synchronizing SharePoint content to USB"
if $SYNC_ALL; then
	echo "Directories: complete tree (${ROOT_DIRS[*]})"
else
	echo "Directories: ${SYNC_DIRS[*]}"
fi

# Common rclone options:
#   --checksum			Compares by content, not just size/mtime
#   --delete-during		Deletes obsolete files during transfer (faster than after)
#   filters				Either --include patterns limiting the sync to the
#						requested directories, or --exclude for the Windows
#						metadata folder on a full sync. Deletions respect
#						filters, so excluded paths are never removed
RCLONE_ARGS=(
	sync "$SHAREPOINT" "$MOUNTPOINT"
	--config "$RCLONE_CFG"
	--checksum
	--delete-during
	"${FILTER[@]}"
)
[[ -n "$DRYRUN_FLAG" ]] && RCLONE_ARGS+=("$DRYRUN_FLAG")

SYNC_RC=0

# From here the stick's contents can change, also when rclone fails halfway
[[ -n "$DRYRUN_FLAG" ]] || STICK_CHANGED=true

if $INTERACTIVE; then

	# On a terminal, keep the live single-line display. It needs rclone's stdout
	# to BE a terminal, which it is not any more: the logging pipe replaced it.
	# Writing straight to /dev/tty gives rclone its terminal back, at the cost of
	# rclone's own chatter not reaching the log file. Only the start and finish
	# lines are logged in this mode; use the unattended path below for a full
	# record
	#   --progress		In-place redraw of transfer progress
	#   --stats=1s		Refresh the display every second
	rclone "${RCLONE_ARGS[@]}" --progress --stats=1s >/dev/tty 2>&1 || SYNC_RC=$?

else

	# Unattended: no terminal to redraw on, so emit periodic one-line stats that
	# read sensibly in the log file. 30s rather than 1s to keep a long sync from
	# writing thousands of lines
	#   --stats-one-line	Condenses stats to a single line, without timestamp
	#   --stats-log-level	Forces a final summary even when non-interactive
	rclone "${RCLONE_ARGS[@]}" \
		--stats=30s \
		--stats-one-line \
		--stats-log-level NOTICE || SYNC_RC=$?
fi

if [ "$SYNC_RC" -eq 0 ]; then
	if [[ -n "$DRYRUN_FLAG" ]]; then
		echo -e "${GREEN}$(date +'%Y-%m-%d %H:%M:%S'): Finished check${NC} — ${YELLOW}dry-run, no changes made${NC}"
	else
		echo -e "${GREEN}$(date +'%Y-%m-%d %H:%M:%S'): Finished sync${NC}"
	fi
else
	echo -e "${RED}$(date +'%Y-%m-%d %H:%M:%S'): rclone sync failed with exit code $SYNC_RC${NC}"
fi

##### Result ###################################

# A repair means the stick had corruption. The sync heals file content within
# the synced directories, but the cause is not addressed, so say so plainly and
# exit non-zero: under --yes this is the only thing that will draw attention
if $REPAIRED; then
	report_repair
	exit 1
fi

exit "$SYNC_RC"
