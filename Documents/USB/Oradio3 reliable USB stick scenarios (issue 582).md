# Oradio3: reliable USB stick, combined plan (issue #582)

Dec 14, 2026 · @Onno

v2.0.2 mitigates issue #582 by removing every automatic check and repair of the stick, letting presets play without waiting for the MPD scan, and logging and reporting every stick error and failed write, while the stick stays read-write FAT32 and keeps its presets. This doc combines the code and history analysis, a simulation of the faults, and the measurements in *Oradio3 – Robuust USB-beheer, bespreekversie 2* (14 December 2026), called "the note" below.

## Decisions and facts (14 December 2026)

These decisions fix the direction: v2.0.2 keeps a read-write FAT32 stick that carries its presets, removes every automatic check and repair, and keeps MPD playing for as long as anything on the stick can be read.

| # | Decision or fact | Consequence for the plan |
| --- | --- | --- |
| 1 | Every fix ships as v2.0.2 and replaces all older versions | One target to test, including upgrades from every older version. The field comparison of v1.0.6 vs v1.0.7 (T-19) is no longer needed for the fix. |
| 2 | Presets travel with the stick | Writes stay on the stick. Scenario B / note V4 is out. |
| 3 | Windows and macOS need direct read-write access | FAT32 stays; exFAT is the only alternative. ext4 and Btrfs (V6) are out. |
| 4 | No under-voltage or USB resets in the returned unit's logs | Power and the USB link are not the cause for this unit; scenarios F and G and tests T-13, T-14 drop in priority. |
| 5 | The returned unit runs v2.0.1 | It had both blockages: automatic `fsck -a` and the `updating_db` wait. |
| 6 | The only writes are presets, playlists and the Wi-Fi file | Three write paths to report; nothing else writes to the stick. |
| 7 | **MPD playback from the stick must continue as long as possible** | Nothing in the USB or library path may stop, block or restart playback: no fsck, no scan wait, no unmount or MPD restart on stick errors. |
| 8 | Errors on the stick must be logged | Kernel FAT and I/O errors, the switch to read-only and MPD read errors go to `usb.log`. |
| 9 | A failed preset or playlist write is logged and shown in the web interface | No more HTTP 200 on failure; the web interface shows the error. |
| 10 | The web interface shows a read-only stick as a message per failed save | No permanent banner; each failed save shows its own message (R5). |
| 11 | What Windows or macOS do with the stick is out of scope | No test of repair prompts on a PC; R-12 dropped. |
| 12 | `fsck -a` damaged the returned stick | R1 removes the cause; the simulation shows the mechanism. Repairs move to service, never blind (service procedure). |
| 13 | A stick error sends an incident message to RMS | Each type of stick error raises an RMS incident; repeats in the same boot are counted in that incident instead of sent again (R4). The incident is for information only and triggers no service action. |
| 14 | The check-and-repair button (scenario K) comes after v2.0.2, and only if RMS shows many stick errors or customers report disappeared songs or an Oradio that stops working, with the USB stick as the cause (corrects the earlier decision to include it in v2.0.2) | Not in v2.0.2: the button and its tests (K-1 to K-5) are described in scenario K, to be built only when the trigger is met. R4's RMS incidents provide the data to decide. |
| 15 | Presets and MPD playlists are saved the same way, with the same risk: temporary file and rename as now, plus an improved sync\_usb() (the stick only) right after each change | R5 adds no own fsync. A short risk window remains during the sync after the rename. Later option if R4 incidents show damaged presets or playlists: the Oradio writes both itself with its own fsync. |

## Side by side: the note and this analysis

| Topic | The note (bespreekversie 2) | This analysis | Combined position |
| --- | --- | --- | --- |
| Main cause | Two independent blockages: auto-FSCK amplifies damage or runs long; the app waits for full MPD indexing | Same two, plus the read-write mount that leaves the stick dirty after every power cut, so v1.0.7+ repair it at boot | Agreed; the dirty-bit path is a hypothesis to measure (T-18) |
| Evidence for FSCK amplification | F1.6A: 38 B changed from one transient read error. F1.8B: 20 extra metadata bytes, two changed music checksums. F1.8C: 477/1,179 renames, timeout, 0 B written | Code: `fsck.vfat -a` on every dirty mount, rw mount after rc > 1 or timeout | Proven by the note's lab tests; code confirms the path |
| Evidence that playback can be decoupled | F1.8F: presets start in 36–109 ms while scan #1 runs 32 min 19 s; 0 writes to `sda` | Code: `wait_for_library()` loops on `updating_db`, added in v2.0.1 (`8616a4a`) | Proven; the wait loop is a v2.0.1 regression |
| FSCK in normal start-up | None at boot or insert; `-n` only off the critical path or in maintenance | `fsck -n` twice; clear only the dirty bit when both are clean | No check at boot or insert: the simulation shows fsck -n also hangs on the F1.8C fault. Two `-n` runs are useful in maintenance as a read-stability signal, not as proof |
| Second repair attempt | Boot service limit 60 s, udev 240 s; a second handler can repair again | Same, explained: systemd stops the boot unit mid-fsck, the udev instance takes the lock and runs `fsck -a` again; no incident is written | Agreed; moot once auto-FSCK is gone |
| Write strategies | V1 rw + `sync,flush`; V2 rw + fsync; V3 ro + temporary rw; V4 permanent ro, settings on SD | A = V3, B = V4; V1/V2 not considered | V4 is out (presets travel with the stick). V3 is not chosen (scenario A). v2.0.2 keeps rw; presets and playlists keep their temporary file and rename, with a sync of the stick right after each change (decision 15). V1 was tried before and removed (`ad86e36`) because saves stalled during the scan. |
| Measured writes | 0 B in normal use; 4,608 B per boot; flush message 6.37 s after the success message | rw mount sets the FAT dirty flag at mount: a likely source of the per-boot write | Measure with T-18 |
| Save errors | EROFS on `presets.json.tmp`, HTTP 200 4 ms later | Same (from issue comment F1.8D) | Return the error and confirm only after a verified sync |
| Other write paths | `Wifi_invoer.json` deletion, playlist clean-up in `initialise_library()`, `USB_sync.sh` repair | Same list | All must report EROFS (R5, R6), and the playlist clean-up must not block the library (R-3) |
| Library cache | Release playback only for a database that belongs to this stick and collection version | Skip the full scan for the same stick | Use the note's stricter rule |
| File system | FAT32 now; exFAT and ext4 as later variants (V5, V6); Btrfs low priority | Not covered | FAT32 (Windows and macOS need read-write access); exFAT is the only alternative, ext4 and Btrfs are out |
| Hardware and power | Not covered | Under-voltage, autosuspend, approved stick models, factory format | Lower priority: no under-voltage or USB resets on the returned unit |
| Early warning | Not covered | Checksum manifest, FAT copy 1 vs 2 compare | Not in v2.0.2: the K button (checks the stick and resynchronises it with SharePoint) only if RMS incidents or customer complaints call for it; no background check, no manifest on the stick |
| Code history | Not covered | Auto-FSCK since v1.0.7; sync removed, autosuspend, fsck timeouts in v2.0.0; scan wait in v2.0.1 | See the history section |
| main vs v2.0.1 | Not covered | Same USB failure path; stick updates removed; `eindcontrole` added | v2.0.2 is built from main (decision 1) |

The note's figures come from its lab runs and were not re-measured for this doc.

## Why the stick fails in v2.0.1

The returned stick was damaged by the automatic repair, not by the fault it repaired (decision 12): in [issue #582](https://github.com/oradiolabs/Oradio3/issues/582) one flipped bit became permanent corruption only after `fsck.vfat -a` ran, and a second file was damaged by it. Six properties of the v2.0.1 code ([tag v2.0.1](https://github.com/oradiolabs/Oradio3/tree/v2.0.1)) turn a small read error into an unusable radio.

| # | What the code does | Where | Effect | Evidence in the note |
| --- | --- | --- | --- | --- |
| 1 | Mounts the stick read-write for its whole life | `USB_MOUNT_OPTIONS` in `constants.env` | Linux vfat sets the FAT dirty bit on every rw mount and clears it only on a clean unmount. Every power cut and every hot-unplug leaves the stick dirty, not only hot-unplug as the script comments say. | 4,608 B written per boot (duurtest, 36 cycles); cause not yet confirmed |
| 2 | Runs `fsck.vfat -a` whenever the dirty bit is set | `mount_partition()` in `usb-drive.sh` | Because of row 1, an unattended repair runs on nearly every boot of a radio that is switched off at the wall. `-a` rewrites metadata on its own judgement, so one transient misread during the check is written back as a permanent change. | F1.6A, F1.8B, F1.8C |
| 3 | Mounts read-write even when fsck failed or timed out (rc 2, 4, 8 or 124) | same function, after the fsck block | A filesystem known to be damaged is opened for writing. The kernel then hits the damage and remounts it read-only mid-session (`errors=remount-ro` is the vfat default). | F1.8E: `FAT beyond EOF` 23.2 s after boot, kernel to ro |
| 4 | Boot service limit (60 s) shorter than the script's worst case | `usb-drive-boot.service` vs `FSCK_TIMEOUT` and `DEVICE_WAIT` | systemd stops the boot unit mid-fsck; the waiting udev instance runs `fsck -a` a second time and mounts rw; no fsck incident is written. | Named in section 1 of the note |
| 5 | Starts a full `mpd update` on every mount | `MPDControl.update_database()` | MPD reads every directory entry and cluster chain on the stick. On a damaged stick this is the step that walks into the bad chain and triggers the FAT errors and I/O errors in the logs. | F1.8E/F: scan #1 still active after 32 min |
| 6 | Holds preset playback while `updating_db` is in MPD status | `wait_for_library()` and `play()` in `mpd_control.py` | When the update never finishes, normal playback never starts, although the existing database could play 3,750 of 3,751 tracks. | F1.8E blocked; F1.8F plays with the wait loop removed |

Two smaller gaps make the failure silent: a preset save that fails on a read-only stick still returns HTTP 200 (comment F1.8D), and the 30 s USB autosuspend added for this stick is an untested variable on cheap controllers that misbehave on resume.

The stick only needs writes for a few things: `Systeem/presets.json`, playlists that MPD saves in `Speellijsten`, and deleting `Wifi_invoer.json` after import. Everything else is read-only content.

## History of the USB code

The radio has repaired sticks automatically only since v1.0.7; v2.0.0 added three more risk factors at once, and the playback blockage is new in v2.0.1. Dates are commit dates; the release is the first tag that contains the commit.

| Release | Date | Commit | Change |
| --- | --- | --- | --- |
| v2.0.1 | 19–24 Oct 2026 | `1dd9821`, `6e3bc43` | USB treated as unknown while the boot mount runs; mount options moved to `constants.env` |
| v2.0.1 | 15 Oct 2026 | `8616a4a` | **Presets wait while MPD reports `updating_db`** (blockage 2) |
| v2.0.0 | 4–12 Oct 2026 | `b8b18cd`, `c55da7e`, `ad86e36` | `sync`, then `flush` removed; an explicit `fsync` on preset save added and removed again; writes wait for `os.sync()` when the web interface closes |
| v2.0.0 | 25 Sep 2026 | `ebb182c` | USB autosuspend after 30 s |
| v2.0.0 | 24 Sep 2026 | `5385831` (#544) | fsck limited to 60 s, lock wait 100 s, udev limit 240 s; boot unit stays at 60 s (row 4 above) |
| v2.0.0 | 12 Sep 2026 | `f2412c1` | fsck-failure incident and kernel-message logging |
| v1.0.7 | 4 Sep 2026 | `c2cf464` | **Automatic `fsck.vfat -a` on a dirty stick, no time limit**, committed as "Consistent comments"; already mounted rw after a failed check |
| v1.0.7 | 1 Sep 2026 | `4a36168` | `usb-storage.delay_use=0` removed |
| v1.0.6 | 11 Aug 2026 | `dd5bbe2`, `d20d995` | Boot fast path with 60 s limit; `delay_use=0` (stick probed before it is ready) |
| v1.0.5 | 1 Jun 2026 | `4f52bb7`, `a1a577a` | New `usb-drive.sh` and udev rules; rw with `sync,flush`; no fsck |
| pre-v1 | Nov 2025 | `b6d9d0d`, `8d98dff` | rw with `sync,flush` "to minimize corruption risk"; no fsck |

- **Field comparison.** Units on v1.0.6 or older never ran fsck on the stick. Comparing their return rate and `usb.log` with v1.0.7+ units is the cleanest field test of the FSCK hypothesis.
- **v1.0.7 was the riskiest fsck version:** with no time limit, a repair like F1.8C could run to the end and write all its renames.
- **v2.0.0 cannot be untangled from field data:** buffered writes, autosuspend and the timeout mismatch arrived together. Run T-1 and T-13 on v1.0.7, v2.0.0 and v2.0.1 to separate them.
- **"No music at all" is v2.0.1-only.** Before `8616a4a` a preset did not wait for the scan, so a v2.0.0 unit with the same stick would probably still have played.
- **Process:** the fsck introduction was hidden under a comment-only commit title. Review release diffs of `install_resources/` explicitly.

## v2.0.1 compared with main

Main has the same USB failure path as v2.0.1: none of its 22 newer commits (up to 9 Dec 2026) change fsck, the mount options, the rw-after-failed-check mount, or the scan gating on playback. The differences that matter for this plan:

- **Stick updates removed.** `usb-drive.sh` on main no longer starts `oradio3-update.service` for a `.swu` on the stick, so T-17 applies only to v2.0.1 units.
- **End-of-line test added.** `eindcontrole/` scans the kernel log for USB resets, disconnects, `FAT-fs` and read-only remounts; reuse it for T-10, T-13, T-14 and stick qualification (F).
- **One USB log.** `USB_sync.sh` now writes to `usb.log` alongside `usb-drive.sh`, so mounts, repairs and syncs share one timeline.
- **Maintenance only.** Oradio3 is marked production, maintenance only, which favours small, targeted changes; v2.0.2 is built from `main` (decision 1).

## Design scenarios

v2.0.2 uses scenarios C, D and E on a read-write FAT32 stick; the other scenarios are alternatives or later options, and each heading gives its status. Every variant starts from the note's base patch: no automatic writing FSCK, playback independent of the full scan, read-only supported, and save errors reported (scenarios C, D and E below).

| Note concept | FSCK in normal use | Mount | Format | Scenario here |
| --- | --- | --- | --- | --- |
| V0 Reference | `-a` when dirty | rw | FAT32 | current v2.0.1 |
| V1 Minimal | none | rw + `sync,flush` | FAT32 | I |
| V2 Targeted save | none | rw + fsync | FAT32 | I |
| V3 Protected USB | none | ro / temporary rw | FAT32 | A |
| V4 Static USB | none | ro; settings on SD | FAT32 | B |
| V5 Alternative format | none | ro / temporary rw | exFAT | J |
| V6 Linux storage | controlled | ro/rw | ext4 | J |

Scenarios F, G and H (hardware, autosuspend, early warning) are not in the note and apply to every concept.

### A. Read-only by default, short write windows (not chosen: after R1–R3 and R5 only the per-mount boot-sector write remains; revisit if R4 incidents show damage after power cuts)

Mount with `ro`. Remount `rw` only when the web interface starts (presets, playlists) or when `Wifi_invoer.json` must be deleted. When the window closes: `sync`, then `mount -o remount,ro`. The web interface already has a stop hook that calls `sync_usb()`, so the window fits the existing life cycle.

- Gains: the dirty bit is only set during a write window, so a power cut during playback leaves a clean stick. No fsck at boot in the normal case. A worn or flaky stick cannot be damaged by reads.
- Costs: a small wrapper around every write path (presets, MPD playlist commands, Wi-Fi import); MPD playlist writes fail with EROFS outside the window and must be handled.
- Check: power-cut 100 times during playback; the dirty bit must stay clear every time.

### B. Move writable state off the stick (not chosen: presets travel with the stick)

Store presets (and optionally user-made playlists) on the SD card, for example under `/var/lib/oradio`, keyed by the stick's volume serial. The stick becomes pure content and can stay `ro` permanently.

- Gains: simplest and strongest; no writes to the stick at all.
- Costs: presets belong to the radio, not to the stick, so moving a stick to another Oradio loses them unless they are also exported to the stick during a sync. Playlists authored on a PC must still be read from `Speellijsten`.

### C. No check or repair on the radio (in v2.0.2)

Remove `fsck.vfat` from `usb-drive.sh` entirely: no `-a` and no `-n` at boot or insert. At mount, log the dirty-bit state and the kernel messages for the device, then mount.

- Why not a read-only check: in the simulation `fsck -n` timed out at 120 s on the F1.8C fault, and the note warns a timeout does not end a process stuck in kernel I/O. Any check in the boot path can delay or block music.
- Why never repair: one wrong bit in one read during `fsck -a` truncated a healthy song to 0 bytes in 0.01 s (simulation). The quick repairs are the destructive ones.
- Where checks belong: in service only (service procedure), on an unmounted stick, never as a precondition for playback. Two `fsck -n` runs that disagree flag an unreliable stick; in the simulation they did (rc 1, then rc 0).
- The dirty bit then has no consequence on the radio.

### D. Degraded mode: keep playing, log, report (in v2.0.2)

When the stick has errors, MPD keeps playing everything it can still read, every error is logged, and every failed write is reported (decisions 7–9).

- **Playback:** never unmount the stick, stop MPD or restart it because of stick errors. If the kernel switches the stick to read-only, playback continues from the existing database (F1.8D: 3,750 of 3,751 tracks). An unreadable track is skipped, not retried in a loop.
- **Logging:** a small watcher follows the kernel log for `FAT-fs` and `I/O error` lines on the ORADIO device and for the read-only switch, and copies `Read failed` and decoder errors from `mpd.log`. Each goes to `usb.log`; one RMS incident per error type per boot, so a failing stick cannot flood RMS.
- **Failed writes:** `store_presets()` and the playlist calls return success or the error; the web server returns an error status instead of HTTP 200 and the web interface shows a message such as "Saving failed: the USB stick is read-only". Logged with the errno.
- **Wi-Fi file:** if deleting `Wifi_invoer.json` fails, also on a read-only stick, log and report it. A re-import at the next boot is harmless: the existing NetworkManager profile is updated with the same credentials.
- **No automatic way back:** never remount rw after the kernel chose ro; the stick goes to service.

### E. Decouple playback from indexing (in v2.0.2)

- Let a preset play when its directory is already in the MPD database, even while `updating_db` is set.
- Not in v2.0.2: skipping the full `update` for a known stick. R3 still scans at every boot and insert, but nothing waits for that scan any more, so skipping it gains little.
- Put an upper limit on how long a preset waits for a scan, then play what is there.
- Keep the old database when an update ends with I/O errors; MPD already does this, Oradio must not wait for it.

From the note: release playback only for a database that belongs to this stick and its collection version; never use an unproven old database for an unknown or changed stick. Give healthy preset directories priority, skip unreadable tracks, and keep STOP and the other controls working. Measured in F1.8F: presets 2, 3 and 1 start in 71, 109 and 36 ms during the scan.

For v2.0.2, "as long as possible" (decision 7) means: a preset plays as soon as its folder or playlist is in the existing database; a retry for a preset that is not there yet stops after 30 s and is reported; a scan that fails or never ends never holds playback back.

### F. Approved stick and power (hardware and production, outside the software release)

- Qualify two or three stick models with an endurance test (scenario T-12 below) and ship only those. Prefer sticks with a known controller; avoid unbranded and high-capacity budget sticks.
- Check `vcgencmd get_throttled` on the field return: under-voltage on a Pi 3A+ causes USB read errors that look like FAT corruption.
- Format at the factory with `mkfs.fat -F 32 -n ORADIO` and 32 KiB clusters, aligned to 4 MiB, from one known image.

**Stick qualification** is a stand-alone procedure per stick model, not part of the end-of-line test (`eindcontrole`) or of a software release, because it takes a night per model:

- **T-12 endurance:** boot–play–power-cut cycles, zero content changes and zero fsck-reported errors.
- **T-13 autosuspend resume:** 35 s idle (the stick suspends after 30 s), then a preset, 10 s of play, stop; 500 cycles, about 6.3 hours. The kernel log is checked for USB resets and disconnects, as `eindcontrole` does. A comparison run without autosuspend only if errors appear. Several test radios can run in parallel.
- Optional: measure the stick's idle current and temperature with and without autosuspend, to put the gain in numbers.

A model that fails T-13 is not approved, or gets autosuspend switched off for its USB ID only, so other sticks keep the lower power and temperature.

Lower priority after decision 4: the returned unit shows no under-voltage or USB resets.

### G. Autosuspend as a suspect (keep autosuspend; checked per stick model in F)

Keep autosuspend: it was added to lower idle power and keep the stick cooler, and a cooler stick holds its data better. Whether a stick wakes reliably is checked per stick model in the stick qualification (scenario F, T-13), not in the release test or the end-of-line test. A model that shows resets is not approved or gets autosuspend switched off for its USB ID; R4 reports USB resets from the field.

### H. Detect a failing stick early (not in v2.0.2; see K)

- Let `USB_sync.sh` write a checksum manifest (`Systeem/manifest.sha256`) of all music files.
- A low-priority background job verifies a few files per day and reports mismatches through RMS.
- Compare FAT copy 1 and FAT copy 2: covered by fsck.fat -n in the K button, which itself reports FAT copies that differ.

### I. Write strategy while read-write (note V1, V2) (V2-style saves in v2.0.2)

- **V1, rw + `sync,flush`:** a one-line change. History: this was the setting from Nov 2025 to Oct 2026; `ad86e36` removed it because a preset save stalled for seconds during the MPD scan and `flush` added a device flush plus 100 ms to every close.
- **V2, rw + sync right after the change (decision 15):** v2.0.1 already writes `presets.json` through a temporary file and `os.replace()`, and MPD writes playlists the same way (a `.tmp` file and a rename, no fsync; FAT has no `O_TMPFILE`). Both stay that way. Added: `sync_usb()`, limited to the stick, right after each preset or playlist change instead of when the web interface stops, and success or the error passed back to the caller. Remaining risk: the sync runs after the rename, so FAT does not guarantee that the contents reach the stick first; a power cut during that short sync can still leave an empty or garbled `presets.json` or playlist. Later option, if R4 incidents show damaged presets or playlists: the Oradio writes both itself with its own fsync of the file before the rename and of the folder after it (playlists are plain text files in `Speellijsten` that MPD reads from there).
- **Limit of both:** the stick stays rw, so the dirty flag is set while the radio runs and every power cut can land on an open filesystem.

### J. File system (note V5, V6) (not in v2.0.2: keep FAT32, decision 3)

FAT32 stays, for two reasons:

- No automatic fsck (R1), read-only on errors (R2) and playback independent of the scan (R3) cover the proven failure mechanisms.
- Windows and macOS need read-write access, so ext4 and Btrfs are out; exFAT stays a later option only if FAT32 sticks keep failing after v2.0.2.

| Property | FAT32 | exFAT | ext4 | Btrfs |
| --- | --- | --- | --- | --- |
| Windows/macOS without extra drivers | yes | yes | no | no |
| Journal or copy-on-write | no | no | metadata journal | copy-on-write |
| Metadata checksums | no | partly (directory entry set) | yes, `metadata_csum` | yes |
| Music data checksums | no | no | no | yes by default |
| Effort to adopt | none | medium | medium/high | high |

- **exFAT:** a flipped attribute bit as in F1.8C would fail the entry-set checksum. How Linux and `fsck.exfat` react to the F1.8B/C faults is not yet measured. `usb-drive.sh` currently refuses anything but vfat.
- **ext4:** a plain ro mount can still replay the journal and write; `ro,noload` avoids that but can show an inconsistent state. A Windows or Mac computer cannot edit the stick.
- **Btrfs:** data checksums and scrub, but repair needs a second copy; low priority.

No file system fixes a failing controller, unstable reads or unbounded waits on I/O.

### K. Check, repair and resynchronise on demand (after v2.0.2, only if needed)

**Not in v2.0.2 (decision 14).** Built only if RMS shows many stick errors, or customers report disappeared songs or an Oradio that stops working, with the USB stick as the cause.

Scenario K is one button in the web interface. The user starts it, and it checks the stick, repairs it and synchronises its contents with SharePoint (decision 14). Nothing runs in the background and nothing is repaired automatically. Repairing in place is what destroyed the returned stick (simulation, F1.6A), so "repair" here never means `fsck -a`.

What the button does:

1. **Prepare.** Checks for internet, stops playback, copies `Systeem/presets.json` and `Speellijsten` to the SD card, and unmounts the stick under the `usb-drive.sh` lock.
2. **Check.** Runs `fsck.fat -n` twice, read-only and with a time limit.
3. **Repair.** Both checks clean and identical: nothing to repair. Errors, or two checks that disagree: the structure cannot be trusted, so the stick is reformatted as FAT32 with label ORADIO, after a warning that music the user added is lost (decision 3).
4. **Synchronise.** Missing and damaged songs are restored from SharePoint with rclone copy --checksum, which deletes nothing, so music the user added stays; the presets and playlists that pass validation (below) are copied back from the SD card; the stick is mounted again.
5. **Report.** The result is shown in the web interface, written to `usb.log` and sent to RMS.

Presets and playlists are validated when they are saved to the SD card, because that copy is taken before the check, from a stick that may be damaged. Only what is sound is restored:

- **`presets.json`:** valid JSON with `preset1` to `preset3` as text, the rules of `load_presets()`. Invalid or unreadable: not restored; the standard `presets.json` from SharePoint stays if there is one, otherwise three empty presets, and the report says the presets were reset and must be set again in the web interface. Valid but pointing to a folder or playlist that no longer exists: restored; `validate_presets()` already reports that.
- **Playlists in `Speellijsten`:** each file must read as text (UTF-8, no NUL bytes) with a path or URL per line. Unreadable: not restored, kept on the SD card in a folder for damaged files and named in the report. Readable but with songs that no longer exist: restored, with the number of missing songs per playlist in the report.
- **Report:** exactly what was restored, reset or set aside, in the web interface, `usb.log` and RMS.
- **Safety net:** the copy on the SD card is kept until the next successful run, so an earlier version is still there if restoring goes wrong.

Builds on `tools/USB_sync.sh`, with its `fsck -a` step replaced by step 3, and with a copy mode next to its sync: a sync (rclone sync --delete-during) makes the stick an exact copy of SharePoint and deletes everything else, including music the user added. The service can keep using the sync when it wants an exact copy. A run that is cut short (power cut, internet lost) leaves presets and playlists safe on the SD card; pressing the button again completes it.

Open points: how long a full synchronisation takes; whether the rclone credentials (refreshed by the `refresh-rclone-config` workflow) are present on every unit.

Tests when K is built:

| ID | Scenario | How | Pass when |
| --- | --- | --- | --- |
| K-1 | Healthy stick with one damaged song | Damage the data of one song on a test stick; press the button | Both checks clean, no reformat; the song is replaced and matches SharePoint; presets, playlists and a song the user added unchanged; result shown, in `usb.log` and sent to RMS |
| K-2 | Stick with a structural fault | F1.8C stick; press the button | Checks report errors; warning shown before anything is changed; stick reformatted and resynchronised; presets and playlists back; never `fsck -a` |
| K-3 | Interrupted | Power cut, and separately internet loss, during the synchronisation | Presets and playlists safe on the SD card; pressing the button again completes the run |
| K-4 | No internet | Press the button with no internet | Refused with a message before anything is changed |
| K-5 | Damaged presets and playlist | Garble `presets.json` and make one playlist unreadable; press the button | Presets reset with a message; the damaged playlist set aside on the SD card and named in the report; other playlists intact; music restored |

## Test scenarios

Each scenario passes only if music keeps playing (or starts within 15 s of boot) and the stick's content is byte-identical before and after, checked against a checksum manifest. Run each on at least two stick models, 20 repetitions for power and unplug cases.

| ID | Scenario | How to cause it | Expected behaviour |
| --- | --- | --- | --- |
| T-1 | Power cut during playback | Relay on the supply, random moment while playing | Next boot: no fsck, playback starts; the dirty bit stays set, which is harmless on the radio |
| T-2 | Power cut during preset save | Cut within 0–500 ms of saving in the web UI | Old or new `presets.json` in nearly every cut; empty or garbled files are counted as the residual risk of decision 15; no metadata damage outside `Systeem` |
| T-3 | Power cut during MPD playlist save | Cut while the web UI saves a playlist | Old or new playlist file in nearly every cut; empty or garbled files are counted as the residual risk of decision 15; stick passes `fsck.vfat -n` apart from the dirty bit |
| T-4 | Hot-unplug during playback | Pull the stick | USB-absent state announced, no hang, unmount within 2 s |
| T-5 | Hot-unplug and re-insert within 1 s | Pull and push back | One clean mount, playback resumes, no duplicate mounts |
| T-6 | Unplug during the MPD scan | Pull 1–10 s after insert | No hang; re-insert mounts and scans normally |
| T-7 | Single bit error in a directory entry (start cluster) | Image test: flip one bit, write image to stick | No check at boot; stick mounts; music plays; kernel errors logged when the bad entry is read; no file changed by the radio |
| T-8 | Directory attribute bit flip (file looks like a directory) | Image test as in issue comment 1 | Same as T-7; no 477-rename repair attempt on the radio |
| T-9 | Transient read error during the check | dm-flakey or a faulty USB hub that drops reads | Service check only: two fsck -n runs disagree (seen in the simulation); the radio itself never checks or writes |
| T-10 | Kernel flips the mount to read-only mid-session | Corrupt a cluster chain, then play that file | Incident raised; other tracks keep playing; preset save shows an error, not HTTP 200 |
| T-11 | Scan never finishes | Field-return stick from issue #582 | Presets play from the existing database within 15 s |
| T-12 | Endurance | 1,000 boot–play–power-cut cycles per stick model | Zero content changes; zero fsck-reported errors |
| T-13 | Autosuspend resume (stick qualification, scenario F) | 35 s idle, then a preset, 10 s play, stop; 500 cycles (about 6.3 h, overnight); comparison without autosuspend only if errors appear | No USB resets or I/O errors in `dmesg` |
| T-14 | Under-voltage | Weak supply until `get_throttled` reports under-voltage | Lower priority (no under-voltage on the returned unit): errors logged as power-related |
| T-15 | Wrong format or label | exFAT stick labelled ORADIO; FAT stick without label | Clear refusal message; no mount attempt loop |
| T-16 | Full stick | Fill to 100 %, then save a preset | Save fails with a visible error; existing `presets.json` intact |
| T-17 | Update package on stick | `.swu` present, power cut during install | Not needed when v2.0.2 is built from main, which no longer installs from the stick |

Tooling: the image-based tests (T-7, T-8, T-10) can use a FAT32 image on a loop device on a PC, as the issue author did; T-9 needs the Linux `dm-flakey` target over a copy of the stick. Power tests need a USB-controlled relay and a script that logs `fsck.vfat -n` output and the manifest check after every cycle.

### Tests from the note and added for the combined plan

| ID | Status | Change and comparison | Measure |
| --- | --- | --- | --- |
| F1.8D | done | FSCK off; one directory bit flipped; dirty bit 0 | Mount, scan and controls worked; kernel to ro; preset save failed |
| F1.8D2 | open | Same fault with dirty bit 1; compare V0 and FSCK off | Timeout, boot time, I/O, metadata; restore the baseline between runs |
| F1.8E/F | done | Field-return stick; FSCK off, then the scan wait loop off | Repeat at cold boot, known and new stick, empty and stale database, bad tracks |
| T-18 | open (new) | Power cut during playback on v2.0.1, then read byte 0x41 of the boot sector before mounting | Is the dirty bit set? Does it explain the 4,608 B per boot? |
| T-19 | open (new) | Same stick and power-cut series on v1.0.6, v1.0.7, v2.0.0, v2.0.1 | Optional after decision 1: explains the history, not needed for the fix |
| V1/V2 | open | FSCK off; compare `sync,flush` and targeted fsync with current rw | Save duration, power cut before/during/after a save |
| V3/V4 | not needed (A and B not chosen) | ro in normal use; test configuration and maintenance | All functions, ro/rw errors, zero host writes in normal use |
| V5/V6 | only if J is revisited | Separate exFAT and ext4 sticks, same fault injections | Detection, driver and fsck behaviour, compatibility, speed |

### Simulation results (14 December 2026)

The F1.8C fault and a transient read error were run on a simulated stick: a 2 GiB FAT32 image, label ORADIO, 16 KiB clusters, 152 MP3s with ID3 tags, `dosfstools` 4.2, using the FAT code of `f18c_reproduce.py`. No kernel mount, MPD or systemd; an x86 CPU, so times are not comparable with a Pi 3A+.

| Run | Result | Written to the stick |
| --- | --- | --- |
| F1.8C injection (tool's own code) | Exactly 1 byte changed in the whole image; tool's delta check passes | 1 byte (the fault) |
| `fsck -n`, 120 s | Timeout, 4,843 renames proposed | 0 |
| `fsck -a`, 60 s / 180 s | Timeout, 3,777 / 5,554 renames proposed | 0 |
| `fsck -a`, no limit (v1.0.7 behaviour) | Not finished after \~14 min; fsck walks MP3 data as 735 nested pseudo-folders and finds 65 clashes with healthy songs | 0 (stopped with SIGTERM) |
| One wrong bit in one read (start cluster) during `fsck -a` on a healthy stick | Healthy song truncated to 0 bytes in 0.01 s; data moved to `FSCK0000.REC`; a later `fsck -n` is clean | 20 bytes |
| One wrong bit in one read (file size) | 2 MiB of a song freed; size and chain now disagree (the `request beyond EOF` pattern) | 525 bytes |
| Two `fsck -n` runs, bad read in the first | rc 1, then rc 0: the unreliable read is visible | 0 |
| v2.0.1 `fat_dirty()` on a dirty healthy stick | Detected; `fsck -a` only clears the bit; backup boot sector difference reported, not fixed | 1 byte |

Conclusion for v2.0.2: no check of any kind at boot, and no repair on the radio. Scripts and logs: `Oradio3_USB_simulation.zip`.

### Simulation rerun: v2.0.1 vs R1–R3 (14 December 2026)

With R1–R3 committed (`e89b088`, on branch `Fix-#582`), every difference from v2.0.1 is the intended one and nothing got worse. Same simulated sticks as above; each version's real code; only `mount` is a stand-in.

**Mounting the stick** (real `mount_partition()` and `fsck.vfat`, on loop block devices as on the Pi):

| Stick | v2.0.1 | v2.0.2 (R1–R3) |
| --- | --- | --- |
| Clean | No fsck, mounted, 0 bytes written | Same |
| Dirty after a power cut | `fsck -a` clears the dirty bit (1 byte written), then mounts | No fsck, mounted, 0 bytes written; dirty bit logged |
| F1.8C fault + dirty (Proef D) | fsck times out after 60.1 s, writes the fsck incident file, mounts read-write anyway | No fsck, mounted in 0.04 s, 0 bytes written |
| Dirty + one bad read during the check (F1.6A) | fsck "repairs" the bad read: 21 bytes written, one healthy song lost | Nothing reads the stick at mount: 0 bytes, no song changed |

v2.0.1's 60.1 s on the F1.8C stick is longer than the boot unit's 60 s limit, the double-repair case (row 4 of the root-cause table; from the unit files, systemd not simulated). v2.0.2's script has no fsck command left and records the stick's serial for R3.

**A preset pressed during the scan** (real `initialise_library()` and `wait_for_library()`, fake MPD on a simulated clock, scan times measured on the Pi: preset folder 0.44 s, whole stick 11.6 s):

| Stick | v2.0.1: music after | v2.0.2: music after |
| --- | --- | --- |
| Known stick, healthy | 12.5 s (waits for the whole stick) | immediately |
| New stick, healthy | 12.5 s | 1.0 s (preset folders only) |
| Known stick, damaged, scan never ends (F1.8E) | never: LED blinks indefinitely | immediately, from the existing database |
| New stick, damaged preset folder | never | at 30 s: one last try, then the button sound and `PresetEmpty` |

Tests on the committed code: 18 state-machine race tests and 6 library tests pass; `usb-drive.sh` passes `shellcheck`. Not covered by the simulation: the kernel's switch to read-only (R2), real MPD on a damaged stick (skipping unreadable tracks), systemd timing and Pi speed. Those need R-2, R-3, R-4, R-5, R-11 and Proef D on a Pi.

### Physical validation on hardware (14–15 Dec 2026)

R1–R6 work on a real Oradio (Raspberry Pi 3A+, kernel 6.18, MPD 0.24) with a healthy stick, a deliberately corrupted F1.8C stick and the returned stick: no fsck at mount, read-only after FAT errors, and music while MPD is still scanning. This is not yet a release sign-off; the findings and open validations below remain.

| Change | Commit tested | Result |
| --- | --- | --- |
| R1–R3 | `69a5320` | 8-hour power-cycle test: 951 cycles, 0 B written to the stick in the 632 interrupted boots with disk data, no fsck and no read-only. Mount median 7.46 s, MPD reachable after 19.26 s, both from kernel boot. |
| R1, R2 | `9e99ec6` | F1.8C stick, three cold boots: mount 785–877 ms, the kernel switches to read-only every boot, 0 writes, injected directory entry unchanged (SHA256). |
| R3 | `9e99ec6` | Returned stick: mounted in 2.766 s without fsck, read-only at 17.9 s after a FAT error. All three presets played while MPD update #1 was still running; preset 2 took 15–20 s by user observation. |
| R4 | `9e99ec6` | Per boot one filesystem-error and one read-only incident (from 11 `FAT-fs` lines), no incident for the dirty bit. Receipt at the RMS server not verified. |
| R5 | `9e99ec6` | `syncfs` 4–9 ms per save. Playlist TEST\_582 with three songs and preset 1 survived a hard power cut after saving (one trial). A preset save on a read-only stick is refused with the right message. |
| R6 | `9e99ec6` | Read-write: file imported and removed. Read-only: profile added, file kept, `EROFS` reported. A re-import updated the same profile (same UUID). |

The 512 B in each preparatory boot is the one boot-sector write that sets the dirty bit on the first read-write mount of a clean stick; in the interrupted boots the bit was already set, so the kernel wrote nothing. In an earlier 36-cycle run v2.0.1 wrote 4,608 B per boot (9 sectors): fsck clearing the dirty bit. Different protocol, so indicative rather than an A/B test.

| ID | Finding | Status |
| --- | --- | --- |
| R5-01 | Creating or deleting a playlist on a read-only stick showed success. The server answered HTTP 500 correctly; `addCustomPlaylist()` and `delCustomPlaylist()` in `oradio3.js` showed the success message whatever the result (since v2.0.1, made visible by R5). Adding and removing songs were correct. | Fixed in `d027ce3`; read-only regression test pending |
| R3-01 | After swapping back to the healthy, known stick without reboot, presets and web actions took about 30 s. That equals `PRESET_WAIT_LIMIT`: the library was probably not seen as ready, so the retry waited to the limit. Not isolated, because a reboot followed. | Open: check in `oradio.log` when `initialise_library` ran after the swap |
| R5-02 | A preset save felt slow although `syncfs` takes 4–9 ms. | Open: measure from "Executing 'preset'" to the response; candidates are the MPD calls in `save_preset` waiting on the sequence lock, and the Oradio's reaction to the published preset command |
| OBS-01 | Two "MPD failed to connect" incidents at 14:04 and 14:05, while the returned stick was in. | Open: likely MPD blocked on unreadable sectors during update #1; compare with the I/O errors in `usb.log` |
| SYNC-01 | Found in a review of `tools/USB_sync.sh`, not in the hardware test. Since R1 the dirty bit stays set, and `fsck.fat -n` exits 1 on the dirty bit alone (dosfstools 4.2). The service check therefore runs `fsck -a` on every healthy stick and reports a repair. | Fixed in c27bfca: a result with only the dirty bit counts as clean, and the check repairs only when two `-n` runs agree |
| UX-01/02 | Suggestion: one spoken "Even geduld" and a waiting message in the web interface when preparing music takes long. | Outside the v2.0.2 fixes; to decide |

What remains to be validated before release is tracked per test in the Status column of the v2.0.2 release tests.

### v2.0.2 release tests

| ID | Scenario | How | Pass when | Status (15 Dec) | Evidence |
| --- | --- | --- | --- | --- | --- |
| R-1 | Upgrade from every older version | Install v2.0.2 over v1.0.5, v1.0.6, v1.0.7, v2.0.0, v2.0.1 | No `fsck` call left in the installed `usb-drive.sh`; units, udev rule and `constants.env` match v2.0.2 | Open | Not tested yet |
| R-2 | Dirty stick at boot | Power cut during playback, then boot (also with the F1.8C stick from the protocol, Proef D) | No fsck runs; mounted within 3 s of the stick appearing; first preset plays | Passed | P6A: 951 cycles, no fsck. P2: mount 785–877 ms, music in boot 1 |
| R-3 | Damaged stick, playback continuity | F1.8C stick and the field-return stick | Presets and PLAY start; music continues after the kernel switches to ro; STOP and volume respond | Passed | P3: all presets, STOP, PLAY and volume on the returned stick while ro |
| R-4 | Scan never finishes | Field-return stick (F1.8E/F) | Presets play from the existing database; a preset not in it stops after 30 s with `PresetEmpty`; STOP or a new action cancels the wait | Partly | P3: a new button press cancelled the wait. The 30 s path for missing music not isolated |
| R-5 | Unreadable track in the queue | Truncated song from the simulation, or a corrupted chain | MPD skips to the next track; error logged once; no loop; `USB_STICK_MPD_ERROR` in `usb.log` | Open | Not tested yet |
| R-6 | Stick goes ro, then a preset save | Read-only stick, save presets in the web interface | Web interface shows the error; `usb.log` and `oradio.log` record EROFS; no HTTP 200 | Passed | P2: refused with "De USB-stick is alleen-lezen"; preset on the stick unchanged |
| R-7 | Playlist change on a ro stick | Create, edit or delete a playlist in the web interface | Same as R-6; no success message, and the playlist is unchanged | Open | P2 found R5-01 (success shown); fixed in `d027ce3`, retest needed |
| R-8 | Wi-Fi file on a ro stick | `Wifi_invoer.json` present on a ro stick, then again at the next insertion | Credentials imported; failed removal logged and reported; a re-import updates the same profile, no duplicate | Partly | P5.2: EROFS reported, same profile and UUID. Re-import while still ro not tested |
| R-9 | Error logging | Inject a FAT error, play the affected file | Kernel line in `usb.log`; RMS server receives one incident per error type per boot, with details; no incident for the dirty bit | Partly | P2: one incident per kind per boot, locally. Receipt at the RMS server not verified |
| R-10 | Durable save | Power cut 0–500 ms after a preset or playlist save, repeated | Old or new `presets.json`; saved state shown only after the sync of the stick; any empty or garbled file is counted as the residual risk of decision 15 | Partly | P5.1: one power cut after a save, preset and playlist kept. Repeats and cuts during the save not tested |
| R-11 | New or swapped stick | Boot with a stick the database does not belong to | Old database not used; preset folders scanned first and playable | Partly | P3: the returned stick played its presets while the scan ran. Database identity not checked |
| R-12 | Windows and macOS | Use the stick on both after R-2 and R-10 | Out of scope (decision 11); not tested | Out of scope | – |
| R-13 | Scan time per stick model | Empty MPD database, cold cache, then `time mpc --wait update <largest preset folder>` and `time mpc --wait update` | Full collection scans well under the 30 s limit. Measured 14 Dec 2026: 106 tracks in 0.44 s, 3,598 tracks in 11.6 s | Passed | Measured 14 Dec 2026 |
| R-14 | Stick swapped without reboot | Swap to a known, a new and a changed stick while the Oradio runs | Presets play from the right library as quickly as after a boot; a known stick does not wait for the 30 s limit | Open | P4: about 30 s on a known stick (R3-01) |
| R-15 | Endurance on the final commit | The 8-hour power-cycle test of P6A, on the release commit | No fsck; no writes in interrupted boots beyond the dirty-bit write; NRestarts=0 | Open | P6A passed on `69a5320` (R1–R3 only) |

### Acceptance criteria

- No `fsck` of any kind at boot or insert; no repair on the radio.
- Music starts and keeps playing with a dirty, damaged or read-only stick, as long as the track can be read (decision 7).
- No playback waits on the MPD scan; a preset retry ends after 30 s and is reported.
- STOP, volume and the other controls always respond.
- Every stick error (kernel FAT or I/O error, switch to ro, MPD read error) is in `usb.log`, and reaches RMS at most once per type per boot (decision 8).
- A failed preset, playlist or Wi-Fi-file write is logged with its errno and shown in the web interface; never HTTP 200 (decision 9).
- A save is confirmed only after the sync of the stick that follows it (decision 15).
- No automatic rw remount after the kernel switched the stick to ro.
- The old library is never used for a different stick.
- Upgrade from any older version leaves no auto-fsck behind (R-1).

## Recommendations

Ship v2.0.2 from `main` with the changes below; they remove both proven blockages and meet decisions 7–9 without changing the stick format or where presets live.

### Critical fix and supporting changes

R1–R3 fix the critical issue, the Oradio no longer playing: they remove both mechanisms that stopped the returned unit. They are committed on branch `Fix-#582` as `1531083` (R1), `683a41b` (R2) and `e89b088` (R3), with lint and type fixes in `3a3d120`.

R4–R6 make errors visible and reported; playback does not depend on them. R4 is committed as dbfb819, together with the removal of the fsck error report that R1 made obsolete, R5 as b4452c7 and R6 as 9e99ec6.

The physical validation found that creating or deleting a playlist on a read-only stick still showed success in the web interface; d027ce3 fixes that.&#32;

The existing RMS upgrade delivers the new release v2.0.2 to every unit: the installer replaces the USB scripts, units and udev rule, and cleanup\_old\_versions.sh removes the old ones; test R-1 confirms it.

| What stopped playback on v2.0.1 | Fixed by | Evidence |
| --- | --- | --- |
| `fsck -a` at boot: minutes of waiting, and "repairs" that damage healthy songs | R1 | Simulation rerun: no fsck, mounted in 0.04 s, 0 bytes written |
| Presets waiting for a scan that never ends | R3 | F1.8F; simulation rerun: a known stick plays immediately, a new one within about 1 s |
| Writes to a damaged stick after the kernel switched it to read-only | R2 | F1.8D: playback continues on a read-only stick (kernel behaviour not simulated) |

| Change | Role | Needed for playback? |
| --- | --- | --- |
| R1, R2, R3 | Critical fix | Yes |
| R4 Error logging | Supporting (decisions 8, 13) | No |
| R5 Durable, reported writes | Supporting (decision 9) | No |
| R6 Wi-Fi file | Supporting | No |

The critical issue counts as closed once these pass with the v2.0.2 build:

- [ ] R-1: the upgrade from v1.0.5–v2.0.1 replaces `usb-drive.sh` (no fsck command left on any upgraded unit).
- [ ] R-5: MPD skips a track it cannot read on a real damaged stick and keeps playing.
- [ ] R-3: the library becomes ready on a damaged, read-only stick, although the playlist clean-up in `initialise_library()` cannot write (from reading the code; not yet tested).
- [ ] Proef D (F1.8C protocol), R-2, R-4 and R-11 on a Pi.

R1–R3 cannot restore songs that fsck already destroyed on sticks in the field; those sticks play what is left, and the service procedure restores the rest.

### v2.0.2: mitigation of issue #582

| # | Change | Where | Decision | Verified by |
| --- | --- | --- | --- | --- |
| R1 (committed `1531083`) | Remove `fsck.vfat` from the mount path: no `-a`, no `-n`. Log the dirty-bit state and kernel messages, then mount | `usb-drive.sh` | 7 | R-1, R-2, T-7, T-8 |
| R2 (committed `683a41b`) | Add `errors=remount-ro` to the mount options: it is the vfat default, made explicit for clarity; never remount rw after the kernel chose ro | `constants.env` | 7 | R-3, T-10 |
| R3 (committed `e89b088`) | Playback first: remove the `updating_db` wait from `wait_for_library()` and `play()`; play a preset as soon as it resolves in the existing database; stop a preset retry after 30 s (PRESET\_WAIT\_LIMIT, next to PRESET\_RETRY\_POLL), then stop blinking, play PresetEmpty and log the reason; never unmount, stop or restart MPD for stick errors; tie the database to the stick so a different stick is scanned, preset folders first | `mpd_control.py`, `oradio_control.py`, `constants.py`, `usb-drive.sh` | 7 | R-3, R-4, R-5, R-11, R-13 |
| R4 (committed `dbfb819`) | Log stick errors: watch kernel `FAT-fs` and `I/O error` lines for the ORADIO device and the ro switch; MPD's status error for a file it cannot open or decode, passed on by mpd\_monitor; write to `usb.log`; an RMS incident per error type, repeats in the same boot counted in it | `usb_monitor.py` (new), `incident_service.py`, `messaging.py`, `mpd_monitor.py`, `constants.py`, `oradio_control.py` | 8 | R-9, T-10 |
| R5 (committed `b4452c7`) | Reported writes, presets and MPD playlists handled the same way (decision 15). Only the difference with v2.0.1, which already saves both through a temporary file and a rename: `sync_usb()` improved to sync only the stick (`syncfs` instead of `os.sync()`), and called right after each preset or playlist change instead of when the web interface stops; `store_presets()` and the playlist calls return success or the error instead of only logging it; the web server returns an error status instead of HTTP 200 and the web interface shows a message for each failed save. No own fsync yet: the sync after the rename shortens the risk window but does not guarantee the order | `utilities.py`, `web_server.py`, `web_service.py`, `mpd_control.py`; the web interface needs no change, it already shows the server's message under its own error line | 9 | R-6, R-7, R-10 |
| R6 (committed `9e99ec6`) | Wi-Fi file: log and report a failed delete, including EROFS on a read-only stick, which used to escape the import thread unreported. No hash to prevent a re-import: a file that stays is imported again at the next insertion, and that only updates the existing NetworkManager profile with the same credentials | `usb_service.py` | 6, 8 | R-8 |

### Service procedure for damaged sticks

1. Never repair a stick blindly, on the radio or in service: one bad read during a repair can destroy healthy songs (simulation).
2. Run `fsck.fat -n` twice on the unmounted stick, on a PC or with `USB_sync.sh --check-only` changed to check only.
3. Clean twice: clear the dirty bit and return the stick. Errors or two different results: reformat FAT32 with label ORADIO and restore the collection with `USB_sync.sh --all`, or replace the stick (a sync makes the stick an exact copy of SharePoint and deletes music the user added). Keep `Systeem/presets.json` and `Speellijsten` from the old stick if they read back cleanly.
4. Change `USB_sync.sh` so it never runs `fsck -a` without a full image backup.

### After v2.0.2

1. **Read-only by default with write windows (scenario A, note V3):** not chosen for now (see scenario A); revisit only if the R4 incidents show damage after power cuts.
2. **exFAT trial (scenario J, note V5):** only if FAT32 sticks keep failing after v2.0.2.
3. **Autosuspend (G):** kept; each stick model is checked in the stick qualification (F, T-13). Stick qualification and factory format (F) are a production task, outside the software release.
4. Check-and-repair button (scenario K, decision 14): only if RMS shows many stick errors, or customers report disappeared songs or an Oradio that stops working, with the USB stick as the cause.

### Open questions

None. The preset wait limit is 30 s: on a healthy stick a new preset folder scanned in 0.44 s (106 tracks) and the whole collection in 11.6 s (3,598 tracks), measured on 14 December 2026, so 30 s leaves more than 2.5 times the full-scan time as margin while a damaged stick is still stopped within half a minute.

Settled on 14 December 2026: a message per failed save (decision 10), Windows and macOS out of scope (11), `fsck -a` as the cause of the returned stick's damage (12), an RMS incident for every stick error type with no service action (13), and a 30 s preset wait limit (R3).

## Sources

- [Issue #582](https://github.com/oradiolabs/Oradio3/issues/582) and its comments F1.8D and F1.8E
- [Oradio3 v2.0.1](https://github.com/oradiolabs/Oradio3/tree/v2.0.1) and `main` at `cb1358f`, including git history from Nov 2025; branch Fix-#582 with commits 1531083, 683a41b, e89b088, 3a3d120, dbfb819, b4452c7, 9e99ec6, d027ce3, c27bfca and 2a76b49
- *Oradio3 – Robuust USB-beheer, bespreekversie 2*, 14 December 2026 (tests F1.6A, F1.8B–F, duurtest; its own sources \[1\]–\[9\])
- *Fysieke validatie van robuust USB-beheer, R1–R6*, validation report v1.0, 15 December 2026 (tests P1–P6A; its own sources P6A\_resultaten, F1\_8BC\_resultaten and the terminal output, screenshots and logs of the test round)
