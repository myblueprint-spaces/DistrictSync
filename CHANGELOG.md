# Changelog

All notable changes to DistrictSync are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Per-release download links and auto-generated commit notes live on the
[GitHub Releases](https://github.com/myblueprint-spaces/DistrictSync/releases) page.

## [Unreleased]

## [3.32.1] - 2026-12-15

### Added

- **Golden output snapshots for every bundled config** (DSYNC-131, developer-facing): each district's CSV values are pinned in `tests/snapshots/golden/`.

### Changed

- **The installer's last page says what to do next:** open DistrictSync from the Start menu to set up your district
  and nightly sync (DSYNC-128).

### Fixed

- **The pre-push check can no longer rewrite the repository's git settings** (DSYNC-142, developer-facing): git's
  hook variables are dropped before any test runs, so a test's scratch `git init` stays in its own folder.
- **The first-run setup window shows the myBlueprint icon.** On a new machine-wide install, the "Set up DistrictSync
  on this computer" window showed a generic icon on its title bar and taskbar button. It now shows the same icon
  as the main window, and so do the access and error windows (DSYNC-129).

## [3.32.0] - 2026-12-14

### Added

- **The installer is branded** (DSYNC-125). `DistrictSync.msi` shows the myBlueprint banner and welcome art,
  the DistrictSync icon, and `myBlueprint Corp.` as the Publisher in Apps & features.

### Removed

- **The single-file `DistrictSync-windows.exe` and the per-user `DistrictSync-Setup.exe` downloads** (DSYNC-105,
  DSYNC-104). Windows now ships only the machine-wide `DistrictSync.msi`. A copy you already run keeps
  working, nightly sync included; to move, install the MSI and see "Moving an existing copy" in the IT deployment
  guide. Older releases keep their assets. Linux and macOS downloads are unchanged.

## [3.31.1] - 2026-12-10

### Fixed

- **SD74: students now appear under their usual name everywhere.** SpacesEDU names a student's account from the
  Preferred First Name and Preferred Last Name fields, which SD74's sync filled from the legal name, so a student
  whose legal and usual names differ saw their legal name. Both Preferred fields now carry the usual name, the
  same as First Name and Last Name. The legal name is used only for a student who has no usual name, so they
  are still sent. Only SD74's output changes (DSYNC-124). District mappings can now name a `fallback` column
  that is read only where the main column is blank (mapping format 1.17).

## [3.31.0] - 2026-12-09

### Added

- **A machine-wide installer for district servers.**
  `DistrictSync.msi` installs DistrictSync for every
  account on the computer, in `C:\Program Files\myBlueprint.DistrictSync\`, so a service account or a managed
  service account can run the nightly sync. The first time an administrator opens it, one step sets the computer up
  (settings, run history and the delivery password move to one shared folder) and asks how new versions are handled:
  tell me (the default), install automatically, or never check (update checks start when a later release switches
  the update service on, and automatic installing on these installs comes after that). Group Policy can set this for the whole district,
  and DistrictSync cannot override it. Server Core and scripted installs use `--machine-setup`,
  `--configure --sis <district> --input <folder> --output <folder>` (the district and folders, with the window's
  rules), `--schedule-register` and `--schedule-remove` instead of the window, and `--migrate` reports what moving an existing copy involves.
  `--migrate --apply` then moves the nightly to the installed copy behind one Windows permission prompt: it tests
  delivery first, checks that Windows can start the installed copy as the nightly's account, schedules the nightly again
  with the same time, account and settings, and puts the old one back if that fails (DSYNC-116).
  `--diagnose` gains an Installation block. DistrictSync is built not to write Windows account names into its logs,
  log file names or run history: it tells accounts apart with a short code. Districts already using `DistrictSync-windows.exe` or `DistrictSync-Setup.exe` did not
  need to change anything (3.32.0 then retired both downloads). See the IT deployment guide (plan 0055).

- **The release now carries `DistrictSync.msi` and the Group Policy templates.** Each release attaches the signed
  machine-wide installer as `DistrictSync.msi` and the templates as `DistrictSync-GroupPolicy.zip`
  (`DistrictSync.admx` and `en-US/DistrictSync.adml`), each with its line in `SHA256SUMS.txt`. The MSI is installed and
  checked on a build machine before it is attached. Automatic updates are not switched on yet: to update, run the newer
  release's `DistrictSync.msi`. See the IT deployment guide (DSYNC-103).

### Fixed

- **Setting up a server over remote PowerShell or SSH now works.** On Server Core managed over remote
  PowerShell (WinRM) or SSH, `DistrictSync.exe --machine-setup` stopped with "Could not start the shared-settings
  change", and every later step was refused because the computer was not set up. When you run DistrictSync from an
  administrator session (an elevated PowerShell or command prompt, or a remote PowerShell or SSH session as an
  administrator), it now makes the change with no permission prompt: machine setup, `--schedule-register`,
  `--schedule-remove`, `--migrate --apply` and the update setting. The change runs in a separate background
  process, so pressing Ctrl+C or closing the window cannot stop it halfway, and neither can a dropped remote
  session where Windows lets that process leave the session (otherwise DistrictSync warns you to keep the session
  open). If the change takes longer than expected, DistrictSync lets it finish and says to check again in a few
  minutes; if another DistrictSync change is still running, it starts nothing and says to wait for it.
  From a session that is not elevated and cannot show the permission prompt, it now says to run DistrictSync.exe
  from an elevated PowerShell or command prompt, or to connect as an administrator, and exits 1. DistrictSync still
  never asks to run as administrator by itself (DSYNC-119).
- **`--migrate --apply` no longer says an old copy it removed was "left where it is".** When the nightly ran the
  copy installed for the signed-in Windows account (`DistrictSync-Setup.exe`), the report said that copy was removed
  and then also said the old program was left in place. The "Left" line now follows what the old program was: a
  one-file `DistrictSync.exe` or a copy in another folder is left where it is; a copy installed for another Windows
  account gets the command to uninstall it as that account; the signed-in account's own removed copy gets no "Left"
  line. The wording "a copy in another folder, such as the one-file DistrictSync.exe" replaces nested brackets in
  `--migrate` and `--migrate --apply` (DSYNC-118).
- **`--machine-setup` names the folder it refused.** When `C:\ProgramData\DistrictSync` or
  `C:\ProgramData\DistrictSync-Updater` already exists but its owner or permissions are not the ones DistrictSync
  expects (for example a folder or link created by another account, or DistrictSync's own folder after its permissions
  were changed), the message now names that folder and says what to do. For `C:\ProgramData\DistrictSync`: if it holds
  DistrictSync's settings, repair its permissions rather than removing it (or send `--diagnose` output to support), and
  remove it only if it is not DistrictSync's. For the updater folder, which holds no settings, an administrator should
  check what is in it and who created it, then remove it. Then run `--machine-setup` again (or press Try again in the
  first-run setup window, which shows the same words). It said only "see the log" before (DSYNC-118).
- **A Windows account that is not an administrator is no longer offered "Ask Windows for permission".** On a shared
  install, that prompt can only give access to an administrator's own account. DistrictSync now tells a standard
  account to ask an administrator on the computer to give it access, or to open DistrictSync signed in as an
  administrator (after being made an administrator, sign out of Windows and back in first). When DistrictSync cannot
  tell, it still offers the button (DSYNC-118).
- **The window fits a 1024x768 screen.** At 1024 pixels wide the right edge of every page was cut off (on the
  first-run setup steps, "Start over with a different address" and the longer lines). Pages now shrink to the window
  and wrap. In the permission and first-run setup windows, the Close link always shows at the bottom (DSYNC-118).
- **A second administrator on a shared install can now open DistrictSync after giving their account
  access.** On a computer where DistrictSync's settings are shared (the machine-wide installer, or the
  `DistrictSync-windows.exe` scheduled for a service account), the "Ask Windows for permission" step gave
  the account access to `C:\ProgramData\DistrictSync` but not to its `runs` folder, so DistrictSync then
  stopped with a "Permission denied" error window. The step now covers every folder, and an account
  given access by an earlier version is asked once more the next time it opens DistrictSync, which
  completes the access. If the log file still cannot be opened, DistrictSync keeps running and writes
  its log to that account's own DistrictSync folder instead. The nightly sync was not affected
  (DSYNC-117).

- **The nightly sync no longer fails with "Access is denied" on a machine-wide install where no
  custom mapping was ever saved.** When the nightly ran as a service account before an
  administrator had opened DistrictSync's window, it tried to create the
  `C:\ProgramData\DistrictSync\mappings` folder, which that account is not allowed to do, and
  the run failed with 0 rows. DistrictSync now creates that folder only when an administrator
  saves a custom mapping; reading the mappings never creates it. Nothing needs to change on the
  server (DSYNC-110).

- **Removing the nightly sync now also removes the scheduled account's access to the shared
  settings folder, whatever kind of account it was.** On a machine-wide install, a nightly sync
  scheduled to run as a service account with a password (local or domain) kept read access to
  `C:\ProgramData\DistrictSync` and write access to its `runs` folder after Remove nightly sync
  or `--schedule-remove`; only a managed service account lost it. Both now remove that access in
  the same permission prompt, and so does scheduling the nightly for a different account.
  DistrictSync only ever removes the access it granted itself: permissions someone added by hand,
  and those of Administrators, SYSTEM and the administrators who use DistrictSync, are left
  alone. If it keeps access in place, Remove says so. On a computer scheduled before this
  version, the account it scheduled is removed when its access is exactly what DistrictSync
  gave it (DSYNC-115).

- **The installed copy can no longer be scheduled to run as a service account or managed service
  account.** It is installed for one Windows account only, so another account cannot run it and
  such a nightly sync registered fine but never started. Setup now says so before any permission
  prompt and points to the single-file `DistrictSync-windows.exe` for those setups (plan 0055 G0).
- **Scheduling as a service account now checks 'Log on as a batch job'.** Before, `--schedule-register` with a
  stored-password or managed service account said "Scheduled" even when that account lacked the right, and the
  nightly sync then silently never ran. Now, after scheduling, it lists what the account needs and checks the right.
  When the account is denied it, when it is a local account of the computer and neither it nor any of its groups
  (Everyone and Administrators included) holds the right, or when Windows refuses that logon type when it tests a
  managed service account, the nightly stays scheduled, the command explains how to grant the right, and it **exits with code 4**: once your IT
  team grants it, the next nightly runs with nothing to schedule again. When DistrictSync cannot tell (a domain account
  may get the right through a domain group or policy), it prints a "Not confirmed" line and exits 0. Setup shows the same
  warning after scheduling with an account and its Windows password. DistrictSync never grants the right itself
  (DSYNC-111).

- **A settings file edited by hand in Windows PowerShell is read again.** Saving `config.json` with
  `Set-Content -Encoding UTF8` (Windows PowerShell 5.1) adds a byte-order mark at the start of the file.
  DistrictSync reported such a file as "truncated or corrupt" and ran on default settings; it now reads
  it normally, including during computer setup and `--migrate`. Files DistrictSync saves itself still have
  no byte-order mark (DSYNC-112).

- **"Set up this computer" no longer stays on "Working…" after it succeeds.** On the machine-wide install
  (`C:\Program Files\myBlueprint.DistrictSync\`), DistrictSync restarted itself with its folder name split at
  the space, so the new copy stopped at once and the setup window never closed. It now closes the window and
  starts DistrictSync correctly. The same fix applies to the window that gives a second administrator access to
  the shared settings (DSYNC-114).

## [3.30.0] - 2026-11-20

### Added

- **A Windows installer.** Each release now also has `DistrictSync-Setup.exe`, signed by
  myBlueprint Corp. It installs DistrictSync for the signed-in Windows user without
  administrator rights, adds a Start menu entry, and can be removed from Windows Settings ›
  Apps. Your settings, run history and saved SFTP password stay where they are, so a computer
  that used the single-file `DistrictSync-windows.exe` keeps them; schedule the nightly sync
  again from the installed app so it runs the installed copy. **Automatic updates are not
  switched on yet:** to update, download the newer release's `DistrictSync-Setup.exe` and run
  it. When a later release switches updates on, run that release's installer once and it
  will keep itself up to date from then on. The single-file `DistrictSync-windows.exe` was
  still published beside it; 3.32.0 retired both (DSYNC-60 to DSYNC-68, DSYNC-87).

### Changed

- **SD74: every teacher MyEd lists on a class is enrolled.** A class can have more than one
  teacher, and SD74 lists teachers it adds to existing classes without marking them as the
  class's primary teacher. For SD74 those teachers are now enrolled as teachers of the class
  in SpacesEDU, the same as the primary teacher. Students, class IDs and class names do not
  change, and every other district's files are unchanged. A new mapping setting,
  `coteachers_include_non_primary` (`none`, `blank` or `all`), turns this on for a district (output contract 4.2.0,
  DSYNC-86).

- **Co-taught classes keep every teacher.** When MyEd lists more than one primary teacher on
  the same regular class (one section, two teachers), every one of them is now enrolled as a
  teacher of that class in SpacesEDU. Before, only the teacher on the student schedule was
  enrolled and the other was left out. Class IDs, class names and student enrollments do not
  change, and blended classes work as before. Other districts' files came out the same
  before and after this change (output contract 4.1.0, DSYNC-59).

## [3.29.0] - 2026-11-09

### Changed

- **The output folder is ready to import.** Every conversion now zips the roster files
  (Students, Staff, Family, Classes, Enrollments) into one file in your output folder,
  `acsv_<district>_<date>.zip` (for example `acsv_sd40_2026-11-06.zip`), so a manual Advanced
  CSV import no longer means zipping by hand. Attendance and the myBlueprint+ course files
  stay beside it as separate files, because SpacesEDU imports them on their own. The
  separate roster CSVs move into a `csv` folder inside the output folder, for checking.
  The Convert result lists which files to upload. Delivery to SpacesEDU sends that same zip,
  which replaces the old `districtsync_<district>_<date>.zip` name; an earlier day's zip is
  moved into an `archive_` folder, never deleted. A folder last built by an older version
  needs one conversion before "deliver files already on disk" offers it (DSYNC-57).

- **Pull-request checks.** Checks on a pull request now run on Linux only, to save the
  organization's GitHub Actions minutes. The Windows and macOS checks still run on every
  change merged to main and on every release, before anything is published. No change to
  the app (DSYNC-56).

## [3.28.1] - 2026-11-04

No change to the app: the download works exactly like 3.28.0. This release changes only
how releases are built.

### Changed

- **Release builds.** Pull-request test builds no longer keep a copy of the app, which
  had filled the organization's GitHub Actions storage. A release now checks that CI passed
  on its commit instead of running the test suite a second time, and the macOS disk image
  sets its own size (an automatic size estimate had failed the build). Release downloads
  are unchanged and stay on the Releases page (DSYNC-54).

## [3.28.0] - 2026-10-30

### Fixed

- **Attendance: absences of students in grade 8 and above are no longer shown at half their
  length.** SpacesEDU counts each attendance row by the student's grade: half a day for
  kindergarten to grade 7, a quarter of a day for grade 8 and above. DistrictSync sent the same
  number of rows for every grade, so a grade 8+ student's full-day absence showed as half a day,
  and partial days as less again. The daily absence rows now follow the student's grade: a grade
  8+ full day is sent as four rows, and a partial day as the nearest number of quarter days.
  Kindergarten to grade 7 attendance is sent exactly as before, and a late arrival is still one
  row at every grade. A row whose grade DistrictSync cannot read is counted the way it was before,
  and the sync log says how many there were. No district setup needs to change (output contract
  3.0.0).

### Added

- **Unity Christian: attendance is sent.** The school's nightly sync now also builds
  `StudentAttendance.csv` from its two absence exports, `StudentDailyAbsences.txt` and
  `StudentPeriodAbsencesEnhanced.txt`. **The school must send both files every night**: a drop
  missing either one stops that night's sync (nothing is sent, and SpacesEDU keeps the last good
  data). A file with no absences in it is fine.

## [3.27.4] - 2026-10-26

### Added

- **Scheduling the nightly sync as a managed service account (gMSA) now checks that Windows can
  actually start it.** Straight after it registers the nightly task — inside the same Windows
  permission prompt — DistrictSync runs a one-off test as the account and then removes it. Setup
  confirms when it worked, or shows "Windows couldn't start DistrictSync as that account" with the
  reason and the Windows code, so a missing 'Log on as a batch job' right or a computer that
  cannot retrieve the account's password shows up at setup time instead of as a 3 AM run that
  never starts. The nightly task stays scheduled either way. DistrictSync also looks the account
  up before the permission prompt and stops, changing nothing, when Windows cannot find it or
  cannot reach a domain controller to ask.
- **The nightly sync can wake the computer to run.** Setup's schedule section has a new tick box,
  "Wake this computer to run the sync", on by default for a new schedule. With it on, Windows
  wakes a sleeping or hibernating computer at the run time instead of missing the sync. It can't
  start a computer that is shut down, and it only works while "Allow wake timers" is turned on in
  the Windows power plan. A schedule set up with an earlier version keeps working as it did (it
  does not wake the computer) until it is scheduled again from Setup, and Setup now shows whether
  the current schedule wakes the computer.

### Changed

- **SD67 (Okanagan Skaha): student demographics are read from `StudentDemographicEnhanced.txt`.**
  This is the name the district's enhanced demographic export arrives under; the mapping looked for
  `StudentDemographicEnh.txt`. Students, Classes and Enrollments all read the new name. Student
  emails are still generated as `<student number>@sd67.bc.ca`, and Family still comes from
  `ParentInformation.txt`. **The district must send `StudentDemographicEnhanced.txt`**: a folder
  holding only the old name stops at the input check ("incomplete input").
- **Removing a nightly sync that runs as a managed service account also removes that account's
  access to the shared settings folder**, once Windows confirms the task is gone — in the same
  permission prompt. If the removal cannot be confirmed, the access is left in place and Setup
  says so.

### Fixed

- **Nightly SFTP uploads now wait out a short network outage instead of giving up within a
  minute.** Scheduled runs that cannot reach the server now retry up to 5 times, waiting 30
  seconds, 2, 5 and then 10 minutes between tries (about 17 minutes in all, well inside the
  task's 2-hour limit). Runs started by hand, from the Convert screen or a terminal, still retry
  quickly so nobody waits. Wrong-password and unrecognised-server failures are still never
  retried, and a delivery that still fails is reported the same way as before.

## [3.27.3] - 2026-10-26

### Changed

- **Setup's "Set up my district" button is now "My district isn't listed", with a note under
  it.** The note says the button is only for a district missing from the list, and that a listed
  district's mapping is already built in — so an admin whose district is listed no longer walks
  into a mapping setup they never needed.
- **The "Your files" step names each file by its MyEd BC export name** (for example "Student
  Schedule" instead of "Student timetables"), so the rows match the exports the admin picks in
  MyEd BC.

### Fixed

- **Nightly SFTP uploads now retry a connection that drops mid-transfer, and no longer hang for
  an hour opening the transfer channel.** A dropped connection used to fail the whole run at once
  with a blank error; it is now retried (up to 3 attempts) like other network errors, and the
  log names the error type. Opening the channel, the SSH banner and sign-in are each limited to
  30 seconds. Wrong-password and unrecognised-server failures are still never retried.
- **Unity Christian: student emails now come from the school's own data.** The district's setup built
  every student address as the student number at the school's domain, which was never confirmed with the
  school, and students signing in by QR code never noticed. It now reads the real `Student email address`
  from the school's Enhanced demographic export (`StudentDemographicEnhanced.txt`) and never makes an
  address up.
- **Students with no email address are sent again.** Since v3.27.0 a student whose email was blank
  was left out of the sync, along with their family contacts and class enrollments, and the run showed
  amber. SpacesEDU accepts a student with no address — younger students often have none and sign in
  another way, such as a QR code — so the student is now sent. The sync log says once how many
  students have no email address; Home is not amber for it. Staff and family contacts with no email
  are still left out (SpacesEDU does not accept them), and a student missing a student number, name,
  grade or school is still left out. DistrictSync never makes up an email address: a district whose
  address format is confirmed can still have one generated. Output contract 2.11.0.
- **Home now warns when a nightly sync is scheduled but has never recorded a run.** If the
  schedule was set up and the computer has no run history at all, Home used to keep saying "No
  runs recorded yet" indefinitely. It now shows "We expected a nightly sync that didn't arrive"
  once more than a day has passed since the schedule was created. Schedules created before this
  update carry no creation time, so they stay quiet until the schedule is next set up.
- **A nightly sync that fires but records nothing now shows the reason Windows gave.** When the
  scheduled task ran but DistrictSync never started — most often because Windows could not sign
  in a managed service account — Home used to suggest the app had been moved or deleted. It now
  names the problem Windows reported, with its result code (for example `0x8007052E`, a rejected
  sign-in), and only suggests re-registering when the scheduled program really is missing or is a
  different copy. Home and Run History offer the log folder and a copy of the schedule's details
  for your IT team (no account names or folder paths), and Setup shows when Windows last ran the
  task and with what result. The managed-service-accounts guide gains a "Registered, but the
  nightly never runs" section.

## [3.27.2] - 2026-10-15

### Fixed

- **SD45 (West Vancouver): co-teachers from the district's Class Information export are no
  longer left out.** The district now sends `ClassInformationEnhanced.csv`; its mapping listed the
  base's `ClassInformationEnh.txt` instead, so every night warned "co-teachers left out". The
  mapping now reads the district's file: a co-teacher it marks as a primary teacher of a homeroom
  section is enrolled in that homeroom class (and, with no other teaching record, now appears in
  Staff). Blended-class detection stays off, so no Class ID changes, and a night without the file
  still runs with the same warning. A drop without the emergency-contact file still only leaves
  Family out.
- **SD45 (West Vancouver): class enrollments come from the real timetable, not from dropped
  sections.** The mapping read `StudentScheduleDrops.csv`, MyEd BC's "Drops only" extract (each
  row is a section the student DROPPED), so subject enrollments were built from dropped sections.
  It now reads the standard Student Schedule extract, `StudentSchedule.csv`, with the same columns
  every other MyEd BC district uses, so class names also carry their section and primary teacher
  again. **The district must send `StudentSchedule.csv`**: a drop without it stops at the input
  check ("incomplete input") rather than rostering dropped sections.
- **SFTP delivery can no longer hang forever on a half-dead network.** Only the connect step
  was time-limited, so a connection that went silent mid-upload stalled the night until the task
  scheduler killed it, leaving no run record. The connection now sends keepalives and every
  read/write on the SFTP channel is time-limited; a stalled upload fails, is retried like any
  other transient network error, and, if it still fails, ends as the usual "SFTP delivery
  failed" (exit code 3) with the output files kept.
- **A Windows user name with an apostrophe (for example `O'Brien`) or a `%` no longer stops
  DistrictSync before it can log anything.** The log file path was spliced into the logging
  configuration and evaluated as code, so such a profile path crashed startup, and a crafted one
  could run code. The log file is now opened directly; levels, format, 5 MB x 3 rotation and the
  console output are unchanged.

### Changed

- **SD67 (Okanagan Skaha): Family is built from the district's parent export.** The district's
  emergency-contact export is the version with no email column, so every contact was left out for
  a blank email and no `Family.csv` was produced. The mapping now reads `ParentInformation.txt`,
  which carries each parent's email. **The district must send `ParentInformation.txt`**: without
  it, the sync still runs but Family is left out, as before.
- **Run history can now be upgraded safely in future releases.** The run-history database
  gained a built-in, step-by-step upgrade mechanism so a future release that adds a field no
  longer risks run history silently stopping. Nothing changes today: no field is added and
  existing history is untouched. If an upgrade step ever fails, it is rolled back, logged as
  an error naming the step, and the run itself is unaffected.

## [3.27.1] - 2026-10-10

### Fixed

- **SD45 (West Vancouver): the night no longer stops at Enrollments.** The district's schedule
  export (`StudentScheduleDrops.csv`) identifies students by `Student Number`; its mapping
  inherited the standard one's `Student ID`, so the night stopped with "column(s) ['Student ID']
  not found in the source" after Students, Staff, Family and Classes were built. The mapping now
  reads the student from `Student Number`, the column the student file already uses. The
  schedule has no `Section Letter` or `Primary Teacher` column either, so class names carry no
  section letter; the run log and Run History say so, and Home stays green.

## [3.27.0] - 2026-09-30

A night with a problem no longer sends half-right data. If an export your mapping needs is
missing or empty, or a required file would come out empty, the night stops and SpacesEDU
keeps the last good sync; if only the family contacts export has a problem, everything else
is still delivered and Home shows amber. Rows missing a value SpacesEDU requires — most
often a staff member's email address — are left out and counted, and Home shows amber until
they are filled in. Home, Run History and the Convert screen now say which file or column
caused it. A district with blended-class detection off (SD45, SD51) may go without its Class
Information export; those nights deliver without co-teachers and show amber.

### Changed

- **A district with blended-class detection switched off no longer needs its Class
  Information export.** Since the change below that stops the night for a missing file, a
  district whose mapping lists the Class Information export but switches blended-class
  detection off — SD45 (West Vancouver), which sends no such export, and SD51 (Boundary) —
  would have stopped every night it went without it. Now that export is optional for such a
  district: when it is missing, or has only a header row, the night runs and delivers as
  normal, and only the co-teachers it would have linked to their classes (teachers who never
  appear in the student timetable) are left out of the enrollments — and of the staff file
  too, for one whose staff record doesn't mark them as teaching staff — with the co-teacher
  warning on Home, in Run History and on the Convert screen every night until it is back
  (SD45: every night). A district that detects blended classes from the export still needs
  it, and its night still stops without it. The Convert screen's list of files not found in
  the folder says which files a district may go without, and the explanations of a stopped
  night no longer claim the family contacts file is the only one. On v3.26.0's own SD45 test
  export the five files delivered are unchanged; every other district export measured is
  unchanged.
- **A student, staff member, family contact, class or enrollment missing a value SpacesEDU
  requires is now left out — counted, with a warning — and so is everything that points at
  it.** SpacesEDU's Advanced CSV format requires certain values on every row of the five
  roster files: for example an email address for every student, staff member and family
  contact, a first and last name, and a school. A row missing one used to be sent anyway — a
  student with no email address deliberately so. Now DistrictSync leaves that row out,
  counts it, and shows a warning on Home, in Run History and on the
  Convert screen naming what was left out, every night until the values are filled in in
  MyEd BC. A left-out student's enrollments and family contacts, a left-out staff member's
  class enrollments and a left-out class's enrollments go with them, so SpacesEDU never
  receives a link to someone or something it was not sent. Family contacts without an email
  address, already left out, now show the same warning. A staff member the export gives no
  role is still simply not sent, and not counted here. If EVERY row of a required file would
  be left out — usually a column missing from the export — the night stops rather than send
  an empty file, and the explanation says every one was missing a value SpacesEDU requires;
  family contacts are only left out, as before. The run log carries one line per file with
  how many rows were missing which value (never a name or an address). On the district
  exports measured, the staff records with no email address are now left out at SD40, SD51,
  SD60 and SD74 (63, 3, 10 and 9), and SD40 leaves out 3 family contacts with no first name
  and the 3 class enrollments of its left-out staff; everything else is unchanged.
- **Only family contacts can be left out of a night's sync — anything else that is missing
  or empty now stops the night.** Every export file your district's mapping lists must be in
  the input folder with its rows. When one is missing, or is present with only a header row,
  the night stops before anything is built: nothing new is written or sent, SpacesEDU keeps
  the last successful sync. Home and Run History report the night as failed and name the
  file in the explanation when DistrictSync can tell which one; on the Convert screen the
  error card's headline reads "A file your sync needs is missing or empty". The one exception
  is the family contacts (emergency contact) export: missing or empty, only family contacts
  are left out, with a warning, as before (and, for a district with blended-class detection
  switched off, the Class Information export — see the entry above). An attendance file may be present with no rows —
  a night without absences — but a missing attendance file stops the night. An output that
  would come out with no rows — for example every student filtered out — now stops the
  night too, and the explanation names that output (on the Convert screen, for example:
  "No classes came out of your export"): DistrictSync never sends an empty file. And a
  problem with the course list, student courses or attendance exports now stops the night
  as well, instead of leaving that one file out. Such a night ends with exit code 1. The Convert screen's list of files not found in the folder now says so before you
  convert. DistrictSync sends no email or alert when a night stops — check Home and Run
  History after any change to your exports. Every district export measured carries all its
  files with rows, and their output is unchanged.
- **A schedule export missing its School Year column is now named.** Home and Run History
  name the “School Year” column in the explanation, the Convert screen's error card reads
  "An export file is missing its “School Year” column", and the run record names the column,
  instead of a general "missing a column" message.
- **Class Information's school-number column: needed for blended classes, optional for
  co-teachers.** For a district that detects blended classes from its Class Information
  export (every shipped district that reads one, except SD51 and SD45, which have blended
  detection switched off, and SD40, whose export has no timetable ID), a missing school-number column stops the night — blended
  classes are matched by school — and Home, Run History and the Convert screen now name the
  “School Number” column instead of a general "missing a column" message. For a district
  with blended detection off, a missing one only leaves co-teachers out of the enrollments
  file, with the standing warning on Home and in Run History, like the other columns
  co-teachers are linked by. And when a Class Information export without its timetable-ID or
  teacher-ID column leaves blended detection to a schedule file that cannot stand in for it,
  the explanation now names both: the Class Information column and the schedule columns
  missing, rather than the schedule's columns alone.
- **An attendance-only district's night without absences is a good night.** When every
  absence file is in the input folder but none has any rows, the sync now ends
  successfully with nothing to send: nothing is written or delivered, the last output
  stays as it was, and Home and Run History stay green and say no absences were recorded
  (the Convert screen says the same). It used to stop as if the input folder were empty. A
  missing absence file still stops the night.
- **A self-service mapping can't be switched on while its test conversion leaves a file
  empty,** and a test that passes with a warning — for example co-teachers left out — now
  shows that warning before you switch the mapping on (it does not stop you).
- **A misspelled key in a district mapping is no longer silently ignored.** A mapping
  file in DistrictSync's own mappings folder that carries a key DistrictSync does not
  know — in its `global_config` section, in an entity block, or as a `source_columns`
  column role — now logs one warning per key naming the nearest correct key (for
  example "did you mean 'enabled_entities'?"); the sync still runs, ignoring the key,
  as it always did. A misspelled key inside one field's mapping (for example
  `transfrom:` for `transform:`) now stops the run, and Home, Run History and the
  Convert screen say the district mapping couldn't be read, where it used to send that
  field untransformed or blank with no sign anywhere — fix the spelling and the next
  sync runs. Replacing a field the shipped mapping defines with a different kind of
  mapping (for example a fixed value where it reads a column) is not a misspelling and
  keeps working. A mapping set up in DistrictSync itself never carries such a key (setting
  one up refuses it). The mappings shipped with DistrictSync carry none, so their output
  is unchanged.
- **Run History now says when a safety check could not run.** When an export is missing a
  column one of DistrictSync's safety checks relies on, the sync still sends what it always
  sent — but the run's row in Run History now carries a short note saying so: that no
  enrollment-status column was found and withdraw dates decided who is active; that
  students with neither a status nor a withdraw date were sent as active; that family
  contacts without an email were left out; that departed staff could not be told apart;
  that the configured course exclusions could not be applied; or that class names or
  blended-class details are missing a part. These notes appear in Run History only and do
  not change the Home screen. One is serious enough to warn: when the student export has
  neither an enrollment-status nor a withdraw-date column, every student is sent as active,
  and Home and Run History now show a warning every sync until the export carries one of
  them. The run log names the missing column, and the run record counts the rows
  concerned. Nothing that is sent has changed.
- **A missing column that links records now stops the run instead of sending a
  file with rows quietly missing.** When an export is missing a column DistrictSync
  needs to link records — a student, teacher, class or school ID, the homeroom
  column, or the term, semester, day or period column blended classes are detected
  on — the students, staff, classes or enrollments file that needs it is no longer
  built with those rows left out: the whole run stops, nothing new is written or
  sent that night (SpacesEDU keeps the last successful sync), the run log names the
  missing column, and Home, Run History and the Convert screen say an export file is
  missing a column the district's mapping needs. It used to send, for example, an
  enrollments file with every timetable student or every homeroom teacher left out —
  which, depending on the district's SpacesEDU import settings, can remove those
  people from their classes — a roster whose students had no IDs, or classes from
  different terms merged into one blended class, and a missing homeroom or course
  column used to fail with an unexplained error. A mapping set up in DistrictSync
  itself over a schedule whose student column is not the standard `Student ID` now
  stops here too, where it used to send its enrollments without any timetable
  student.
- **A schedule export missing its School Year column now stops the night instead of
  silently using the calendar year.** The school year comes from the School Year
  column of the export the district's mapping names for it (the student schedule for
  every shipped mapping), and every class ID and every class start and end date is
  built from it. When that export arrived without the column, DistrictSync used to
  work the year out from today's date instead, with no warning — and when the two
  disagreed, every class ID changed. Now the run stops, nothing new is written or
  sent that night (SpacesEDU keeps the last successful sync), the run log names the
  missing column, and Home, Run History and the Convert screen say an export file is
  missing a column the district's mapping needs. Every shipped mapping's exports
  carry the column, so their output is unchanged; today's date is still used where
  that is the intended way to find the year — when no export is named for it, or
  its School Year cells are blank.
- **When the daily absences export is missing its "authorized" column, the night now
  stops and names the column.** Attendance can no longer be left out of a night on its own
  (see the first entry), so nothing new is sent that night, and Home, Run History and the
  Convert screen say the export file is missing the column (for example “authorized am”)
  and to re-export it, where they used to say only that something went wrong while
  building attendance.
- **Co-teachers a Class Information export cannot link are left out with a
  warning, never in silence.** When a Class Information file is present but missing
  a column co-teachers are linked by — the primary-teacher flag (the basic report
  lacks it), or the Master Timetable ID when blended classes exist — the enrollments
  file is built and delivered without those co-teachers, as before, but the run log
  now names the missing column and Home and Run History show a warning ("Your roster
  synced without some co-teachers", "co-teachers left out") every night until the
  export carries the column again — except on a night that also sees an unusual drop,
  when the drop's warning shows instead, so this one can never hide it. It used to
  happen with no sign anywhere. The run record carries it as a `notes` entry on the
  enrollments outcome.
- **A missing homeroom teacher-name column no longer stops the run.** Homeroom
  classes are named without the teacher's name, and the run log carries one warning
  saying how many. It used to fail the whole run.
- **A district mapping can now say which class-time columns its export has**
  (config format 1.15): the Classes `session_components` list names the ones blended
  classes are keyed on, when an export genuinely lacks one. The SD40 (New
  Westminster) mapping declares its three — its schedule has no Term column — so its
  classes and enrollments files are unchanged.
- **Home now warns when family contacts come out empty.** When family contacts end up
  with nothing in them — every contact had a blank email address, or the contact export
  is missing a column the district's mapping reads, or it was missing or empty — Home,
  Run History and the Convert screen now show the same warning as a file left out by a
  problem, counting it as skipped in Run History, every night until the export produces
  it again, with what to do next. It used to stay green, with the missing file visible
  only as a smaller count and, on the first night only, a smaller-than-usual warning. Any
  other output that would come out empty now stops the night instead (see the first
  entry); an attendance file present with no rows is a normal night and stays green. A
  district whose contact export has no email column will now see this warning every night
  until its mapping or its export changes.
- **The SD51 (Boundary) mapping no longer produces the family-contacts file,**
  because the district's contact export has no email column, so the file could
  never be built.
- **A failed Convert now appears in Run History.** When a conversion started from
  the Convert screen fails — for example because an export file is missing a column
  the district's mapping needs, or the district's mapping cannot be read — Run History
  now lists it as a "Manual" run reading "Failed"; it used to leave no trace there. The
  cause is named on the Convert screen's error card as the conversion fails. **A failed
  Convert does not change Home's verdict:** Home keeps answering from the most recent run that did
  not fail on the Convert screen — the last nightly sync, command-line run or
  successful Convert — because one failed hand-run attempt does not make the nightly
  sync unhealthy, and the Convert screen already showed the failure as it happened. A
  successful Convert still counts on Home, as before, and a failed nightly sync still
  turns Home red. A conversion the Convert screen refuses because the student export
  is missing is treated the same way: it is listed in Run History and no longer turns
  Home red. If every run recorded so far is a failed Convert, Home and Run History say
  "No completed sync recorded yet".
- **A problem with the family-contacts export no longer stops the whole roster
  sync.** When the emergency-contact export arrives in a shape DistrictSync cannot
  use — for example the basic *Emergency Contact Information* report saved under the
  Enhanced report's filename, which lacks the guardian column a district's family
  filter reads — family contacts are now left out of that night's sync and
  everything else (students, staff, classes and enrollments) is built and delivered
  as normal. The whole run used to fail and deliver nothing. Contacts are never sent
  unfiltered: the family file is left out whole, and the previous one is moved into
  an `archive_<date>` subfolder of the output folder so it cannot be sent by
  mistake. Home, Run History and the Convert screen show a warning every night until
  a correct export arrives, and the next good export is picked up automatically,
  with nothing to change. Family contacts are the only file this applies to: a problem
  with any other export — student, staff, class, enrollment, course list, student courses
  or attendance — still stops the whole run. Such a run ends with exit code 0.
  What happens to family links from an earlier delivery while the family file is
  missing depends on import settings SpacesEDU keeps for each district: SpacesEDU
  sets them, they are usually off, and with them off those links stay as they were.
  The nightly sync runs the `.exe` saved when the schedule was set up, so it behaves
  this way once that file is replaced with this version (or the schedule is saved
  again in Settings).
- **A self-service mapping can no longer be switched on while it leaves a file
  out.** The test conversion on the *Your files* step now fails when any file the
  mapping produces could not be built, naming which ones, instead of passing.
- **`--dry-run` now names a file it could not build** on a line of its own, after
  the files it would write.
- **Failure messages now say what kind of problem it was instead of always pointing
  at the input folder.** When a nightly sync or a command-line run fails, Home and Run
  History now name the cause, and when a conversion fails the Convert screen's error card
  does — an export file missing a column the district's mapping needs, an export file
  that could not be read, the output
  folder, the district mapping, or no usable input at all — with a next step to
  match, in the same words on all three. Only a missing or unreadable input tells you
  to check the input folder. On the Convert screen the message ends by saying nothing
  was sent to SpacesEDU when you asked for delivery, and that nothing new was saved to
  your output folder when you did not. Home and Run History say nothing was sent only
  when the run's record shows an upload that failed; otherwise they say nothing new was
  saved to your output folder. Run History's row for a failed run still reads "Failed".
- **A failed run now records its cause more precisely.** When an export
  file is missing a column the mapping needs to decide who may be delivered or to
  link records (for example the role column a staff filter reads), the run
  record now says `source_schema` instead of the generic `data`; when an export
  file exists but cannot be read, it says `input_unreadable` instead of `unknown`.
  You see this in the `--diagnose` support report's "problem" line, and it is the
  category the new failure messages above are worded from. These runs still fail;
  the family-contact export is the one exception, described below. A run stopped for a
  missing or empty export file records `incomplete_input`, and one stopped for an output
  that came out empty `empty_required_output`.

- **The "synced without family contacts" warning now names the file and the column.**
  When family contacts are left out because the contacts export is missing a column the
  district's mapping needs, Home, Run History and the Convert screen now say which file and
  which column, using the names in the district's mapping — for example
  `EmergencyContactInformation.txt` and its `Parent Auth / Guardian` column. Only names the
  district's mapping declares are ever shown — never a column name read from the export
  itself — and a name that looks like an email address or a folder path is not shown at all.
  The run record's `entity_outcomes` entry carries the same names (`labels`, `file_label`),
  also for a file that came out empty because a mapped column was missing (for example a
  contacts export with no email column); a file type built from several exports (classes,
  enrollments) is recorded with the column only, and attendance with neither.

### Privacy

- **Column names read from an export file no longer appear in error messages or
  the log.** Four "column not found" messages used to list every column the file
  contained. For a file without a header row, that "column list" is the first
  pupil's data. They now name only the column the mapping expected and say how many
  columns the file had.
- **An attendance code the district's mapping does not list is shown in the log only
  when it looks like a code.** When the daily absences file's columns do not line up
  with the mapping, the value in the code's place can be anything — a pupil's name
  included — so only an upper-case code or a Y/N flag is shown; any other value — even a short
  name — is now described by its length only.

### Added

- **Each run now records what happened to every file it was set up to build.** The
  run record (in `history.db` and the `__DISTRICTSYNC_RUN__` log line) gains an
  `entity_outcomes` entry that says, for each of the district's files — Students,
  Staff, Family contacts and so on — whether it was built (and how many rows), left
  empty (and why: no source file, an empty export, or no usable rows), failed (a
  missing column, or another error), or was not reached because the run stopped
  first. Home, Run History and Convert read it: a run that finished with a file left
  out shows the warning described under *Changed*. An older DistrictSync sharing the
  same history simply ignores the new entry, and shows such a run as a plain success.
- **The log now names a column the district's mapping reads but an export file does
  not have.** Before building, each run checks every file type — Students, Staff,
  Family contacts and so on — against the columns the district's mapping reads from
  that file type's own export, and `etl_tool.log` gets one `MAPPED COLUMNS MISSING`
  warning per file type naming the missing columns as the mapping spells them. The run
  record's `entity_outcomes` entry carries the same names (`missing_mapped`), and when
  family contacts come out empty because of it (for example a contacts export with no
  email column), the record now says a mapped column was missing
  (`missing_source_column`) instead of "no usable rows". The check itself changes
  nothing about the run — the same files are written and sent,
  with the same result; Home, Run History and the Convert screen look the same as
  before. The check is skipped for a file type when one of its export files is
  missing, and for attendance.
- **Six more export columns can be renamed in a district's mapping,** through the
  mapping's `source_columns` block: the four columns blended-class detection reads to
  tell class times apart (Classes roles `session_term`, `session_semester`,
  `session_day`, `session_period`) and the primary-teacher and section-letter columns of
  the class-information export (Enrollments roles `class_info_primary_teacher`,
  `class_info_section_letter`). The schedule's grade column is now read from the Classes
  mapping's `Grade` entry everywhere it is used, not only for the class's grade. A mapping
  that sets none of these roles and keeps the standard Classes `Grade` builds exactly what
  it did before.

### Fixed

- **A district mapping that renames the student-number, grade or homeroom column is now
  honoured everywhere.** A mapping could rename these columns for the Students file, but
  the homeroom classes and homeroom enrollments ignored the rename and kept looking for
  MyEd BC's standard names (`Student Number`, `Grade`, `Homeroom`) — so, depending on the
  column, a withdrawn pupil could get a homeroom class of their own, homeroom enrollments
  could go missing, or the run failed.
  They now read the columns the district's mapping names. A column name written as plain
  text in a mapping (rather than as `column: …`) is now honoured for the class ID, the
  school ID and the student grade scope as well. No mapping that ships with DistrictSync
  renames these columns, so their files do not change. When a district's own mapping has
  a rename that now takes effect, `etl_tool.log` says so once per run, with a temporary
  `[columns] '<key>' now reads source column …` warning naming the mapping key and both
  column names.

## [3.26.0] - 2026-09-30

West Vancouver (SD45) can now run DistrictSync. Their existing classes keep their
IDs, so teachers see no change in the classes they have been using since September.
No other district's output changes.

### Added

- **SD45 – West Vancouver** mapping (`sd45myedbc`). It reads the district's own
  `.csv` Enhanced extracts (`StudentDemographicEnhanced.csv`,
  `StaffInformationEnhanced.csv`, `EmergencyContactInfoEnhanced.csv`,
  `StudentScheduleDrops.csv`, `CourseInformationEnhanced.csv`). No
  ClassInformation file is needed yet; blended classes stay off until one is
  sent. Compared with the district's previous converter: inactive students no
  longer reach SpacesEDU, and staff who do not teach are no longer sent as
  administrators.
- **A setting to keep a district's existing Class IDs** (`class_id_year`, config
  version 1.14). A district whose previous feed ended Class IDs with the
  school year's *start* year (2026-27 → `_2026`) keeps them, so switching to
  DistrictSync does not recreate every class. Off by default; only SD45 uses it.

## [3.25.0] - 2026-09-23

Staff who do not teach are no longer delivered to SpacesEDU as administrators.
A MyEd BC teaching flag of anything other than `Y` used to mean "administrator"
— a real permission level — so education assistants, secretaries and support
staff were swept into it at every district using the default mapping. **Please
read the note about existing accounts below before you upgrade**: staff this
release stops delivering are marked Inactive in SpacesEDU on the next sync.

### Fixed

- **Staff who do not teach are no longer imported as administrators.** Until
  now, anyone whose MyEd BC `Teaching Staff` flag was not `Y` was given the
  **administrator** role — a real permission level in SpacesEDU. That flag only
  ever answered *does this person teach*, so education assistants, school
  secretaries, custodial and support staff were all swept into it. In the
  districts we have data for this was between 19% and 60% of the staff actually
  being delivered. One school's network administrator found it in their own
  tenant.

  From this release, nobody is made an administrator unless the district's own
  export says they are one. Staff whose role the file does not state are left
  out of `Staff.csv` entirely rather than guessed at. For most districts that
  means only teachers are delivered; a district whose export states roles
  outright keeps delivering both.

  **Teachers whose flag is out of date are still delivered.** Some districts'
  exports mark a teacher `N` by mistake — at one school three such people were
  teaching 68 classes between them. Anyone listed as the teacher of a class,
  homeroom included, is delivered as a teacher regardless of the flag. Across
  every district export we hold, this left the number of classes without a
  teacher exactly where it was before the change.

  **Please read this before you upgrade.** SpacesEDU marks a user **Inactive**
  when they stop appearing in `Staff.csv`, matching on User ID, Role and School
  ID. So the staff this change stops delivering — at most districts a large
  share of the file — **will be deactivated on the next sync**, and that
  includes anyone who is genuinely an administrator today but whose role your
  export does not state. They are deactivated, not deleted.

  **If you need administrators in SpacesEDU**, tell us how your export
  identifies them before your next sync. The simplest answer is a column
  holding the word `Teacher` or `Administrator`, which is how one district
  already does it — we map it and those accounts keep working. If your export
  cannot say, the accounts can be created by hand instead, but create them
  before the first sync after upgrading rather than after.

  **Your first conversion will warn about the drop.** `Staff.csv` shrinking by
  more than a fifth trips the usual large-change warning. On the scheduled
  nightly that is logged and the sync continues; in **Convert** it pauses and
  asks you to confirm before writing. Expect it once, and it is safe to
  confirm.

## [3.24.0] - 2026-09-22

A conversion is no longer decided by files your mapping doesn't use. Point
Convert at your full MyEd BC export folder and it reads only the extracts your
district's mapping actually names — the same files the nightly sync has always
read. Two district mappings are updated (SD67, SD75). Nothing needs
reconfiguring: installing this version changes no setting you have chosen.

### Fixed

- **A file the mapping doesn't use can no longer stop a conversion.** Convert read
  every `.csv`/`.txt` file in the input folder and tried to make sense of all of
  them, so an extract DistrictSync has no use for could fail the whole run — SD67
  hit this on an empty `AccidentInformation.txt`, which MyEd BC produces when a
  district has no accident records to report. The nightly sync was never affected:
  it has always read only the files the district's mapping names, and Convert now
  does the same. You can point Convert at your full MyEd BC export folder.
- **Convert now finds a file whose name is in a different case.** If your export is
  `studentdemographicenh.txt` and the mapping spells it `StudentDemographicEnh.txt`,
  Convert reads it — as the nightly sync already did. Before, it quietly found
  nothing and reported an incomplete roster.
- **An export with nothing in it no longer fails the sync.** A source file that is
  present but empty — no records at all — used to stop the whole run, even though a
  file that is simply *missing* has always been handled gracefully. A district with
  no family contacts to send, or an attendance export covering a week with no
  absences, now converts normally and that one entity is skipped. A file with
  content that genuinely cannot be read still stops the run, and an empty *student*
  export is still refused rather than delivered as an empty roster.
- **SD75 (Mission) homerooms now stop at grade 6.** Grade 7 moves from a
  homeroom class to its timetabled classes, at the district's request; grades K-6
  are unchanged.
- **SD67 (Okanagan Skaha) reads the enhanced demographic export**
  (`StudentDemographicEnh.txt`), and its student email addresses are now
  generated as `<student number>@sd67.bc.ca` rather than read from the export,
  whose own email entry is inconsistent.

### Changed

- **Two input-folder problems now stop a conversion instead of passing quietly.**
  If a source file appears twice in different cases (`Students.txt` *and*
  `students.txt`) and the mapping matches neither exactly, Convert stops rather than
  guessing which one to load — picking wrong would convert the wrong roster. And a
  file that cannot be read because another program is holding it open now reports an
  error, where it used to be skipped and its students silently left out. Both match
  what the nightly sync has always done.


## [3.23.0] - 2026-09-21

A district can now run the nightly sync as a service account without anyone
signing in as it first, and — where a district's IT policy forbids storing a
task password — as a managed service account (gMSA) instead. Both work by
moving this computer's DistrictSync settings into one shared folder that the
nightly task's account can read. Nothing changes unless you choose it:
installing this version switches nothing on its own, and a nightly sync
already scheduled under an earlier version keeps running exactly as it is.

### Added

- **The nightly sync can run as a managed service account (gMSA).** Setup can
  now schedule it as a group managed service account — type the account with
  its trailing `$` into **Windows account for the nightly task** and tick
  **This is a managed service account (gMSA)**. The Windows password box
  disappears, because the directory holds that credential: there is nothing
  for you to type, and nothing stored on this computer that can go stale. Two
  districts will want this — one whose security policy refuses to store a
  task's password (Windows code `0x80070520`), and one whose service-account
  password rotation keeps breaking the nightly task. **A failed attempt still
  changes this computer:** scheduling the nightly sync as any account other
  than your own also moves this computer's settings to a shared folder, which
  this version cannot undo, and that part can succeed even if the gMSA
  registration then fails — DistrictSync asks you to confirm the move first,
  as it already does for a service account. Every failure message the option
  can produce carries the Windows code your IT team needs. The three things
  they must do first, and what DistrictSync can and cannot undo, are in
  *Managed service accounts (gMSA) — what your IT team needs to do*. The
  option is on the Setup screen of a configured install only; first-run setup
  does not offer it.

- **A service account no longer needs its delivery password set up by hand.**
  Scheduling the nightly sync to run as another Windows account used to mean
  first running `--sftp-configure` as that account from a command prompt: the
  delivery password is kept per Windows account, and a service account could
  not read yours. DistrictSync now offers to change this computer over to
  **settings for this computer** — your district, folders, delivery password
  and run history move into one shared folder (`C:\ProgramData\DistrictSync`)
  that the nightly task's account can read, so the manual step is no longer
  needed. It lists exactly what will move and asks you to confirm first, and
  Windows asks for permission before anything changes. Two things are worth
  weighing before you say yes. Afterwards, any administrator of this computer
  can open DistrictSync and change these settings, while an account that is not
  an administrator cannot open it at all. And **this version cannot change it
  back** — "Remove nightly sync" removes the scheduled task, it does not undo
  this. Nothing changes unless you choose it: installing this version switches
  nothing on its own, and a nightly sync already scheduled under an earlier
  version keeps running exactly as it is.

- **Home and Setup now say whose settings you are looking at.** On a computer
  that has been changed over, both screens carry a line reading
  *"Shared settings on this computer"*, naming who set it up and when where
  DistrictSync has that on record — so a second administrator is not left
  wondering why the app behaves differently from the one their colleague
  described. An ordinary install shows no line there; that is the normal state,
  not a fault. Your setup guide explains both, and
  `DistrictSync-windows.exe --diagnose` prints the same answer from a terminal.
### Fixed

- **DistrictSync no longer refuses to start after its settings folder is
  recreated.** An install whose data had been moved from the older
  `~/.districtsync` location kept a `MOVED.txt` note in that old folder. If the
  current settings folder was later removed — an IT profile reset, a roaming
  profile rebuild, or deleting it to start fresh — the app copied that old note
  into the new folder, then read it as "this folder has been superseded" and
  refused to save anything, failing at startup with no way to recover from
  inside the app. The note is no longer copied forward. An install already
  showing this error is fixed by deleting `MOVED.txt` from the settings folder
  named in the message.

## [3.22.0] - 2026-09-18

An attendance extract that has started carrying a heading row now loads
correctly instead of stopping the conversion, and a problem with your output
folder is caught before any work is done and named for what it is.

### Fixed

- **An attendance extract that has gained a heading row now loads correctly.**
  Some MyEd BC absence extracts are supposed to arrive with no heading line, so
  DistrictSync labels their columns by position. If your export later started
  including a heading row, that row was read as though it were a pupil's
  absence, and the conversion stopped with a message about a missing "category
  mapping" that quoted a column heading. DistrictSync now recognises a heading
  row in those files and reads it as one, so the same extract works whether or
  not it has one — no setting to change. If the headings are present but in a
  different order from the one your district's configuration expects, nothing is
  skipped and the log says so, because in that case the columns themselves would
  be read wrongly.

- **A problem with your output folder is now caught first, and named.** A folder
  that had gone away (an unmapped network drive), a path too long for Windows,
  or a folder DistrictSync is not allowed to write to all used to let the whole
  conversion run and then fail with a message about your *input* folder. The
  output folder is now checked before any work starts, and the message says
  what is actually wrong and points at the output folder in Settings. A nightly
  sync that fails this way is recorded as an output problem rather than a
  configuration one.

- **Trying to schedule the nightly sync again now always shows what happened.**
  When a scheduling attempt failed, its red message stayed on screen — so if the
  next attempt was refused before it started (say, because the nightly sync is
  already scheduled to run as a different Windows account, or that account's
  password box is empty), nothing on screen changed and the button looked dead.
  A fresh attempt now always replaces that message: with the reason it was
  refused, including the "choose **Remove nightly sync**, then schedule it
  again" step where that is the fix — or with nothing at all when the missing
  answer is sitting empty in the run time box just above. Nothing about when a
  schedule is allowed has changed — only what you are told.

### Added

- **`--diagnose`, a read-only support report.** Running
  `DistrictSync.exe --diagnose` prints where DistrictSync is keeping its
  settings, logs and run history, and whether delivery is configured, so a
  support question can be answered without hunting through folders. It changes
  nothing and carries no passwords, but it does name Windows accounts and
  folders, so treat it as you would any other support detail — its own header
  says so.

## [3.21.0] - 2026-09-17

### Added

- **The nightly sync can run as a service account.** The Daily schedule section
  now has a **Windows account for the nightly task** box, filled in with your own
  account. Leave it alone and nothing changes. To use a service account instead,
  type its name (`DOMAIN\name` if it has one) and enter **that account's**
  Windows password — DistrictSync still never stores it. If the account name is
  wrong, Windows now says so in plain words instead of asking you to retype the
  password, and the confirmation names the account the task was actually
  registered to. An existing nightly sync can't be re-pointed at a different
  account in place — choose **Remove nightly sync**, then schedule it again;
  what you typed stays in the box. Delivery passwords are stored per Windows
  account, so a service account needs its own set up once, with
  `--sftp-configure` run as that account; the schedule section says so when
  delivery is switched on, and your DistrictSync setup guide has the full steps.
  This does not change what your district's security policy allows.

- **Windows' own result for last night's run is now on screen.** The schedule
  readout says what Task Scheduler reported for the task's most recent run —
  that it hasn't run yet, that it ended with an error, or that Windows returned
  a logon-type result (what Windows returns when an account has not been granted
  the "Log on as a batch job" right, which your IT team can confirm and grant).
  A result we can't name is reported as a problem without a guessed cause. This
  is a reading of Windows' own record, so it works even when the run records
  themselves are written somewhere this account can't see. Note this is about
  the task's last **run** — the "Log on as a batch job" advice that was removed
  from scheduling failures below was about **setting the schedule up**, where it
  did not apply.

### Fixed

- **A nightly sync running as a service account no longer reports a nightly
  false alarm.** Run records are saved under the Windows account the sync runs
  as, so a service account's records never reach the account you sign in with.
  Home, Run History and the Setup badge used to read that empty history as a
  fault — "we expected a nightly sync that didn't arrive", "no recent sync", or
  a prompt to re-register a schedule that was working perfectly. They now say
  plainly where the records went instead, and use Windows' own result for the
  task to tell you if something really did go wrong. Nothing changes for a sync
  running as your own account: a genuinely missed run still raises the same
  warning it always has. The summer pause also stops claiming to be in force
  for a service account, because it isn't — the schedule section now says so,
  and the only way to pause that sync for the break is to remove the nightly
  schedule.

- **Scheduling the nightly sync: five failures now name the cause instead
  of "try again in a moment".** The status Windows returns when it will not store the task
  password (Microsoft documents this under a security-hardening policy) ·
  missing saved account information for the task · a wrong password · Task
  Scheduler unreachable from this build · and administrator credentials typed
  at the Windows prompt that belong to a different account (previously a
  misleading "the elevated request was missing"). Each says what happened and
  what to do next, instead of "try again in a moment". Every scheduling or
  removal failure now logs one line with the Windows code, when Windows
  supplies one; error-card details are selectable, so you can copy the code
  into an email to your IT team. And a failed removal can no longer read as
  "nothing to remove" because Windows' own error text happened to contain
  "does not exist". This does not change what Windows allows: a district whose
  policy blocks stored passwords still needs the policy lifted for that
  computer, a logged-on-only schedule, or a manual run from the Convert page.
  The Task Scheduler section of the troubleshooting guide is rewritten to
  match, and the retired advice about Windows Hello PINs and the "Log on as a
  batch job" right is gone.

- **Blended classes are no longer named identically to one another.** A blended
  class was named from its course titles, grade range and year alone — so a
  teacher running the same course pair in two different blocks saw two classes
  with the same name, and on one district's delivery 68 of 98 blended classes
  shared a name with another blend. The name now carries the teacher and the
  block it runs in: `Clark Carol Business 11 / PHE 9 (Block 1 2 1 2) (08/11)
  2026`. The block values come from the district's own timetable columns and
  are shown as the export spells them, so they read the way that district's
  staff already read a timetable; a district whose export carries none of them
  is named exactly as before. Long names are now shortened by trimming the
  course-title list instead of the end of the name, so the block and the grade
  range are kept whenever they fit — previously 22 of those 98 names lost their
  grade range, which on a blended class is the only place a grade appears.
  Subject, homeroom and co-teacher class names are unchanged, and the class IDs
  do not change, so the new names are expected to appear on your existing
  classes rather than creating new ones. Worth a quick look at your class list
  after the first run following this update.

### Changed

- **Unity Christian School: family contacts are now delivered.** The school's
  2026-09-14 extract switched to the Enhanced emergency-contact report, which
  carries guardian email addresses — the field a SpacesEDU family account is
  keyed on — and a parent/guardian flag. `Family.csv` was switched off for this
  school because the earlier extract had neither. It is now produced, filtered
  to the contacts the school itself marks as an authorized parent or guardian,
  so emergency-only contacts (doctors, aunts, family friends) are not turned
  into parent accounts. No other file changed, and the school does not need to
  rename anything.

## [3.20.0] - 2026-09-16

Districts can now be told to never merge sections into a blended class —
needed for an export whose day rotation can't tell two courses apart. SD51
is the first district to use it, and the scheduler now refuses to register
a task to the wrong Windows account.

**If you are SD51, run this build or newer.** Your MyEd BC export carries no
day rotation, so once your Class Information Enhanced extract fills out with
secondary sections, earlier builds would merge unrelated courses into one
class. This build switches that merging off for your district. Today's
output is byte-identical to v3.19.0's.

### Added

- **`blended_classes` config key.** When a district's export doesn't rotate
  through days (its `Day` column reads the same value on every row), the
  detection that merges same-teacher, same-time sections spanning multiple
  grades into one "blended" class can no longer tell genuinely different
  courses apart, and starts merging sections that were never meant to be
  merged. Setting `blended_classes: false` in a district's config turns that
  detection off entirely: `ClassInformation` is still read and still produces
  co-teacher enrollment rows, only the merging step is skipped. Every
  district's config defaults to blending switched on, unchanged from today.

### Changed

- **SD51 is the only district that sets it.** Boundary's export has no day
  rotation, so its section-merging is not trustworthy; `blended_classes` is
  now `false` for SD51 specifically. SD51's delivered output today is
  **byte-identical** either way — its current class-info extract is an early,
  10-row K-7 file with nothing that would have blended — but as the district's
  export fills out through the school year, this setting is what stops
  unrelated secondary courses from being wrongly merged into one class.

### Fixed

- **A scheduled task can no longer be registered to the wrong Windows
  account.** If a run-as account other than the signed-in user is supplied
  without a password, registration is now refused with a clear message
  before any elevation prompt, instead of silently registering the task to
  the current user and reporting success. A blank password is treated as no
  password on both halves of the scheduler, so a blank credential can never
  register an unattended task. Not reachable from the current Setup screen,
  which always passes no account; fixed ahead of the service-account work
  that will make it reachable. No district's output changes.
- **SD10 Arrow Lakes now receives class, enrollment, family and staff
  rostering.** The district previously got the student roster plus the two
  course feeds; it now gets all seven CSVs. Classes follow the standard split —
  Kindergarten through grade 7 are rostered by homeroom, grades 8-12 by their
  timetable. `Staff.csv` is included because `Enrollments.csv` always lists the
  teacher of each class, and without it those teachers would not exist in the
  upload; it needs no additional file from the district, since the class feed
  already reads the staff export. Generated student emails
  (`{student number}@sd10.bc.ca`) are unchanged. No other district is affected.

## [3.19.0] - 2026-09-14

SD83's staff roles now come from the column the district actually records them
in, and no other district's output changes.

**If you are running v3.18.1, upgrade.** That release was tagged on the wrong
commit — its tag points at v3.18.0's, so the binaries published under it do not
contain the SD51 attendance fix its own notes describe. v3.19.0 is the first
build that carries it. No earlier release is affected.

### Changed

- **SD83 staff roles now come from the district's own `Prefix` column.**
  K̓wsaltktnéws ne Secwepemcúl’ecw records each person's role ("Teacher" /
  "Administrator") in the `Prefix` column of their staff export rather than
  relying on the teaching-staff Y/N flag, so `Staff.csv` now reads it from
  there. Anyone whose `Prefix` holds something else — a courtesy title, say —
  is left out of the file rather than published under a guessed role. If a role
  value ever appears that the file's own rules did not already exclude, that one
  person's Role is left blank and counted on the run's data-error line; the run
  still completes and still delivers. **SD83 only** — no other district's
  `Staff.csv` changes. Departed staff were already excluded for every district
  in 3.17.0 and are unaffected by this.

### Fixed

- **SD51's 8-12 attendance band reaches a shipped build at last.** The fix
  itself landed for [3.18.1] and is described in that section — nothing about it
  has changed. What went wrong was the release, not the fix: the `v3.18.1` tag
  was created on the previous release's commit, so every binary published under
  it still names the standard `StudentPeriodAbsences.txt` and still drops the
  district's entire 8-12 band. Any district that took v3.18.1 for this fix did
  not receive it.

## [3.18.1] - 2026-09-13

A one-district fix, shipped on its own because SD51's nightly attendance
delivery has been missing its entire 8-12 band and the district is picking
up this build. No other district's output changes.

### Fixed

- **SD51's 8-12 attendance band was silently empty in every delivery.** Their
  mapping named the standard `StudentPeriodAbsences.txt`, but the district's
  MyEd job emits `StudentPeriodAbsencesEnhanced.txt` and never emitted the
  standard file. A missing source file resolves to an empty frame by design, so
  the whole 8-12 period band was dropped with no error — their
  `StudentAttendance.csv` carried daily-band rows only. The config now names the
  Enhanced export, which also gives it the correct header handling for free (the
  base's `headers:` block is keyed by filename, so the headerful Enhanced file is
  read with its own header row rather than the standard's 17 positional names).
  Verified against the district's 2026-09-11 drop: attendance rows 33,809 →
  80,146, with zero student-day overlap between the two bands, so nothing is
  double-counted. No other district is affected — the base keeps the standard
  file and its injected headers.

## [3.18.0] - 2026-09-10

A wrong-year delivery can now be diagnosed from a run's own output, instead
of a source-code read. This came out of a real multi-day investigation into
a district's `Classes.csv` shipping the wrong term window, where nothing in
DistrictSync's own logs or reports said whether the raw export was stale or
the fallback logic had picked the wrong year.

### Added

- **`--quality` now explains how the school year was determined.** A new
  `--- School Year Determination ---` section names the exact mechanism —
  the source file, column and raw value that was read, or the calendar
  fallback's rollover date and today's date when no usable source column was
  found — so a wrong-year delivery can be diagnosed from that report alone.
  The same detail is now logged at INFO on every run.
- **A new warning catches a stale or wrong-year source value on its own.**
  Previously, DistrictSync only warned when two *different* configured
  sources disagreed with each other — a case that has never occurred in any
  shipped district. It did not check a single source's value against what
  today's date would independently suggest, which is exactly the shape that
  silently produced a wrong term window. That check now runs on every
  district, every time, with no configuration required.

No column, output, chosen school year, or exit code changes for a
correctly-configured district — this release only makes the "why did this
happen" question answerable without reading source code.

## [3.17.0] - 2026-09-10

A district can now set itself up. Until now, a district DistrictSync did not
ship a mapping for had to wait for one to be built, reviewed and released.
Now a district technician answers a few questions in the app, tests the
result against their own export, and switches the computer over themselves —
no ticket and no new version. Two roster-correctness fixes ship alongside it,
both found and verified against real district exports: a staff member who has
left the district no longer appears as an active SpacesEDU user, and a
student absence recorded in two different attendance files is no longer
counted twice. Around it: every link on the Help screen did nothing when
clicked, mapping files with non-ASCII district names were garbled on
Windows, and one output change carried over from the owner's live-data
review lands here rather than in 3.14.0 where it was first noted.

**Three output-contract changes, for every district** (contract `2.4.0`):
family contacts with no email address are no longer written to `Family.csv`;
a staff member the source marks as departed is no longer written to
`Staff.csv`; and a student absence reported in both attendance files is now
reported once, by the daily one. None change a column, order, filename or
encoding, and none invalidate a previously confirmed row.

### Added

- **Set up a district that isn't listed — in the app.** Two ways in: the
  first-run wizard's District step (**Set up my district**) and, on an
  installation that is already running, the Mapping screen (**Set up a district
  that isn't listed**). Four short questions — a starting point among the
  standard MyEd BC mappings, the district's number, name and staff email
  domains, which CSV files to produce, and which grades to roster (with which
  of those get a homeroom class instead of timetable classes) — then a
  **Your files** step where the district gives its own name for any MyEd BC
  file it receives under a non-standard one. **Run a test conversion** reads
  the real input folder, writes nothing and sends nothing, and shows how many
  rows each file would hold; **Save district mapping** then makes it the
  district this computer converts. The result is one small text file,
  `sd<number>custom_mapping.yaml`, in the `mappings` folder of the DistrictSync
  data folder. It carries only what differs from the standard mapping it builds
  on, so fixes shipped to that mapping in later versions apply to it too.
  - **Marked, editable, and showable.** A mapping added this way is labelled
    **Added on this computer** in every district list and on Mapping's card,
    which also offers **Edit mapping** (re-opens the same questions) and
    **Show mapping file** (the path, a copy button, and Open folder — support
    may ask for the file).
  - **Nothing switches onto an untested mapping.** Every place that can make a
    district the active one — the wizard's District step, the self-service
    finish, Mapping's Apply, and the Settings folders-card Save — refuses a
    mapping added on this computer until it has passed a test conversion as it
    currently reads. Editing it, or an update that changes the standard mapping
    it builds on, asks for the test again; the refusal says so and points at the
    fix. Convert is deliberately unaffected — it converts whatever you pick and
    never changes your district. This guards against a mistake, not tampering:
    a hand-edited settings file or mapping file is outside it.
  - **Missing columns are named before you commit.** If a column the mapping
    expects is in none of your files — usually a renamed header in a
    pre-processed export — the test conversion lists it, under a heading that
    says the test still passed, so the fault is found at setup rather than as a
    blank column in SpacesEDU months later.
  - **Discarding asks first**, and is refused while the mapping is the one this
    computer converts with. An unwritten draft still goes on one press.
  - **What it does not do:** change column names. The column layer stays with
    the standard mappings; a district whose export uses different headers is
    told which ones and can still ask for a mapping built to its files.
  - The launch page's "My district isn't listed yet" path, which used to end at
    a support card, now leads here.
- **The district number does the typing.** Entering a BC district number fills
  in its name and public staff email domain from a table of 60 districts
  shipped with the program (placeholder-quality prefill, correctable, never
  overwriting something you typed). A district in neither the table nor a
  shipped mapping opens blank rather than guessed.
- **Family contacts without an email address are no longer sent.** SpacesEDU does
  not import a family contact without an email address, so those rows are now
  excluded from `Family.csv` and the run log records how many were left out — a
  count only, never a name or an address. A district that supplies an email for
  every contact sees no change; the SD74 reference output is byte-identical.
- **A count of students with no email address** is now written to the run log
  after every conversion. Those students are still sent — SpacesEDU imports
  them — but they cannot be invited by email, so the number is visible instead
  of silent. A count only, with no student details.

### Fixed

- **Every link on the Help screen did nothing when clicked** — "Open the Help
  Centre", the support email button, "See what's new" — and so did Home's
  support button. The UI toolkit's link-opening call is asynchronous, so each
  click built the request without ever sending it (the first fix attempt turned
  the silent dead click into a visible error, which is how it was caught). All
  of them open now, and a test pins the working form.
- **Mapping files are read as UTF-8.** They were written as UTF-8 and read back
  in the platform's own encoding, which on Windows silently turned any non-ASCII
  district name into garbage in every district list.
- **A mapping file that will not parse now records a failed run with a
  configuration reason** in Run History, instead of an unexplained failure. This
  is the shape a half-written or hand-edited self-service mapping can arrive in
  at 2 a.m., where no release check can see it.
- **Staff on the conventional `sd##.bc.ca` address now match their district**
  even where the district's shipped mapping lists only its own custom staff
  domain — SD60 (`prn.bc.ca`) and SD75 (`mpsd.ca`) both gain `sd60.bc.ca` /
  `sd75.bc.ca`. Matching stays exact: never a subdomain or a suffix.
- **A departed staff member no longer appears as an active user in
  `Staff.csv`.** MyEd BC's staff export is unfiltered — it carries former
  employees right alongside current ones, and DistrictSync had no active-staff
  check at all. Real exports affected: SD74 (14 of 163), SD40 (32 of 1129),
  SD60 (2 of 82), and Unity Christian (206 of 306). A district whose export
  doesn't spell status the recognized way, or where the filter would empty the
  file, ships every row rather than risk deleting a real staff roster.
- **A student absence recorded in both attendance files was counted twice.**
  Some districts also take attendance in a dedicated attendance-only period
  alongside the daily homeroom check, and MyEd BC's export then reports the
  same absence in both files. `StudentAttendance.csv` carries no marker for
  which file a row came from, so SpacesEDU added the two together and turned a
  half-day absence into a full day. The daily record now wins; a district
  whose 8-12 attendance is genuinely per-period, with no matching daily
  record, is unaffected.

### Changed

- The installation guide now tells district IT how to skip the SmartScreen
  screen on managed machines: host the release on an internal share (Windows
  does not SmartScreen-check trusted-intranet files) or submit the signed
  `.exe` to Microsoft for review. Neither is required — **Run anyway** with
  the publisher reading **myBlueprint Corp.** remains the documented path.
- **Mission (SD75) student email addresses are now generated by DistrictSync**
  as `<student number>@learn75.ca`, instead of being read from the MyEducation
  BC demographic export. MyEd BC holds non-district addresses for some of
  Mission's students, and an address the district does not control cannot be
  the key a SpacesEDU student account is created against. Nothing else about
  the district changes — its homeroom split and its file names are untouched —
  and no other district is affected.
- **Peace River North (SD60) reads its own export filenames directly** — the
  `Spaces_*` files it actually ships — so its GDEs no longer need to be
  hand-renamed into a working folder before a run, **and it now delivers
  attendance in the same drop as rostering**, joining SD51 in producing
  `StudentAttendance.csv`.
- **Richmond (SD38) narrows to the myBlueprint+ core shape** — `Students.csv`,
  `CourseInfo.csv` and `StudentCourses.csv` only — widened from grades 8-12 to
  7-12, with a student's duplicate cross-school rows collapsed to one. Its
  student email now reads from the district's actual `Student Email` column
  rather than the standard MyEd BC field name.
- **SD83 is named K̓wsaltktnéws ne Secwepemcúl’ecw** (formerly North
  Okanagan-Shuswap) in every district list, spelled as the district spells it.
- **A mapping added on this computer is always shown** in the wizard, Settings,
  Convert and Mapping district lists — even when the stored work email matches a
  different district and the list is otherwise scoped to that one. Previously
  an admin could author a mapping and then not be able to see it.
- **The self-service vocabulary is "mapping" throughout** — "Edit mapping",
  "Show mapping file", "Discard this mapping", "Save district mapping" — because
  the earlier wording ("Change this district's setup") read as the rail's
  **Setup** item, which is a different screen about folders and schedules.

## [3.16.0] - 2026-09-02

The Windows download is now code-signed as **myBlueprint Corp.** Districts
downloading DistrictSync see a named publisher instead of an unknown one, and
district IT can verify where the file came from before allowing it onto a
server. Nothing about how the tool converts or delivers data changed — this
release is entirely about the first mile, getting the app onto the machine.

**Windows only.** The macOS and Linux downloads are unchanged and still
unsigned. Signing those needs an Apple Developer ID and notarization, which is
a separate enrolment.

**One honest limit:** the signature covers the file you download. On first
launch the app still unpacks an unsigned helper into your user profile, so a
district antivirus that inspects behaviour rather than publisher can still
object. Signing narrows the "unknown publisher" problem; it does not by itself
close the antivirus one.

### Added

- **The Windows download is code-signed.** `DistrictSync-windows.exe` is now
  signed as **myBlueprint Corp.** through Azure Trusted Signing, so Windows names
  the publisher on first run instead of warning about an unknown one, and district
  IT can verify where the file came from before allowing it. SmartScreen builds its
  download reputation separately, so a brand-new version can still show a warning
  for a while — the signature is what lets that reputation accumulate against a
  real identity rather than starting from nothing every release.
- The signed executable is verified in CI before it is published (`signtool verify`
  plus an explicit timestamp check), and the conversion and window smokes are
  re-run against the **signed** bytes, so what is tested is what districts download.

### Changed

- The macOS and Linux downloads are **still unsigned** — signing those needs an
  Apple Developer ID and notarization, which is a separate purchase. The release
  page now says which platforms are signed instead of stating that none are.

## [3.15.0] - 2026-09-02

A distribution fix, a new school, and a guard against a silent class merge.
Mac districts could not open the app at all — the download arrived as a bare
file that macOS opened in a text editor — and now get a normal `.dmg` to drag
into Applications. Unity Christian School (Chilliwack) ships built in, the
first configuration built from a real MyEd BC extract rather than assumed file
naming. And when one school has two homerooms with the same label but
different teachers, the run now reports the clash instead of merging them
without a word.

**No CSV output changes for existing districts** — the output contract stays
`2.1.0` and the SD74 reference output is byte-identical.

### Added

- **Unity Christian School (Chilliwack) ships built in** as
  `unitychristianmyedbc` — the 20th bundled configuration, and the first built
  against a real MyEd BC extract instead of assumed file naming. Homerooms
  cover kindergarten through grade 8, because the school's timetable export
  only covers grades 9-12 and without it the grade-8 pupils would arrive with
  no classes at all. Student emails are generated as
  `<student number>@unitychristian.ca`, since the extract carries no student
  email column. The family file is deliberately **not** produced: the school's
  emergency-contact export has no email column whatsoever, so it could only
  have emitted contact details for roughly 1,700 non-guardians — doctors,
  aunts, friends of the family — with the one field a SpacesEDU family account
  needs left blank on every row. It turns on once the school exports Parent
  Information.

### Fixed

- **macOS downloads open the app instead of a text editor.** The macOS release now
  ships `DistrictSync-macos.dmg` — double-click it and drag **DistrictSync** into
  **Applications**. The previous macOS asset was a bare, extension-less binary that
  Finder could only open as text, because a browser download does not carry the
  executable bit and there was no file extension to go on. Reported by a district.
- **A homeroom class-ID clash is reported instead of passing silently.** When one
  school has two homerooms with the same label but different teachers, both
  collapse onto a single class ID: one teacher's class never reaches
  `Classes.csv`, and both cohorts of students are enrolled into the one that
  survives. Nothing said so. The merge itself is unchanged — widening the class
  ID with the teacher would re-key every homeroom in every district and make
  SpacesEDU treat them all as brand-new classes — but the run now records the
  clash as a data error, visible in the log and in Run History, so it can be
  corrected in the source roster instead of going unnoticed. Districts with no
  such clash see no change.

### Changed

- **The macOS download link has moved** to
  `releases/latest/download/DistrictSync-macos.dmg`. The old `DistrictSync-macos`
  URL still resolves, but now to the bare command-line binary, which is kept for
  headless Macs and needs `chmod +x` like the Linux build. Update any saved links
  or partner emails to the `.dmg`.
- macOS release builds are now verified by mounting the built disk image and
  launching the app inside it, so the artifact that is tested is the artifact
  districts download.

## [3.14.0] - 2026-08-31

The release that makes myBlueprint+ transcript delivery actually land, and
makes the app honest about delivery. The headline fix: course data was
delivered inside the rostering zip, which SpacesEDU silently never imports —
both course CSVs now ship standalone. Around it: a hands-on live-data review
by the owner caught and fixed four transcript-content faults (collapsed module
courses, missing course names, standing-granted credits, a wall of false
"data warnings"), two trust bugs (runs claiming "Delivered" without an upload;
a save race that quietly produced a nightly task without delivery), and seven
new districts ship built-in for the phase-2 migration.

**Output changes for myBlueprint+ districts** (output contract `2.1.0`; the
delivery envelope change is `2.0.0`): transcript course codes lose their
padding and keep their module suffixes, selection rows gain course names,
`SG`/`TS` rows gain credits. Rostering-only districts see no CSV change — the
SD74 reference output is byte-identical.

### Added

- **Seven phase-2 migration district configurations ship in the program:**
  SD10 (Arrow Lakes — Students + course feeds, generated student emails),
  SD27 (Cariboo-Chilcotin) and SD38 (Richmond) — full myBlueprint+ tier scoped
  to grades 8-12, SD67 (Okanagan Skaha), SD69 (Qualicum — course feeds from
  grade 9), SD71 (Comox Valley), and SD75 (Mission) — full myBlueprint+ tier.
  All assume standard MyEd BC file naming until real extracts are checked.
  SD27/SD38 are the first configurations to scope the student roster by grade
  (`student_rostering_grades`): students outside grades 8-12 don't reach any
  output CSV for those districts. Note for SD75: a district that created its
  own `sd75myedbc` mapping with the retired v2.x Mapping Editor still has that
  file in its per-user mappings folder, and it takes precedence over the new
  built-in one (the log names the shadowing file) — remove the local copy to
  use the shipped configuration.

### Fixed

- **myBlueprint+ transcript data was silently never imported.** `CourseInfo.csv`
  and `StudentCourses.csv` were delivered inside the rostering zip, and SpacesEDU
  imports nothing from `StudentCourses.csv` when it arrives that way — **without
  raising an error**, so the delivery looked healthy in DistrictSync and in the
  run history while no course data ever landed. Both files are now uploaded as
  standalone CSVs into the same remote folder as the zip, alongside
  `StudentAttendance.csv`, which already worked this way. Confirmed against the
  live importer in both shapes on 2026-08-27.

  **Affects myBlueprint+ districts only**, on any version up to and including
  v3.13.0. The five rostering CSVs (`Students`, `Staff`, `Family`, `Classes`,
  `Enrollments`) still ship together in `districtsync_<district>_<date>.zip` under
  the unchanged name, so **districts that produce only rostering CSVs see no
  change at all**. Affected districts should expect their first delivery after
  upgrading to import a full course history that had never arrived before.

- **Runs that never attempted a delivery no longer read as "Delivered".** A run
  that completed with data warnings but had no SFTP delivery configured into the
  nightly task showed "Delivered · N data warnings" in Run History and "the sync
  still delivered" on Home. Both now say "Completed" and that the files were
  written to the output folder — "Delivered" appears only when an upload
  actually succeeded.

- **Saving delivery settings while the nightly schedule was still being set up
  silently produced a task without delivery.** If you saved SFTP credentials in
  the short window while a schedule registration was still applying (its Windows
  permission prompt up), the save concluded there was no task to update, and the
  registration then completed without `--sftp` — the nightly built the roster
  but never uploaded it, while Settings showed delivery on. Both save notes now
  say the change isn't included yet and to save again once the schedule
  finishes, and a completed registration warns when settings changed while it
  was applying.

- **The data quality report no longer flags deliberately-blank columns.**
  Columns a district's configuration fixes to blank (a withheld Date of Birth,
  "Literacy Test Completed", CourseInfo's unused descriptor columns) were listed
  as "missing/empty" with 100%-missing warnings on every run, burying the real
  findings. Blank-by-design columns are now excluded from the missing-field
  check; duplicate and orphan checks are unchanged.

- **Course selections no longer ship without a course name.** Rows sourced from
  `StudentCourseSelection` looked their course's name up with a raw-code,
  exact-only, same-school match — so a course cataloged under a padded code or
  at a different school came through nameless (about a quarter of the real
  sample's transcript rows). The selection pass now resolves names through the
  same exact-then-7-character-prefix chain the history pass has always used;
  a name stays blank only when the course truly has no catalog entry.

- **BC letter and status marks are no longer counted as per-row data errors.**
  A district whose course history carries proficiency-scale marks (`PRF`, `DEV`,
  `EXT`, `EMG`), letter grades, or administrative statuses saw every such row
  counted as a "data warning" — tens of thousands per run on real data. These
  are recognized BC mark shapes now: logged once as counts, never flagged as
  errors. Only a value that reads as neither a number nor a letter/status code
  (data landed in the wrong column) still counts as a data error.

### Changed

- **Hyphen runs in course codes are treated as MyEd BC's fixed-width padding,
  not as a course "flavor".** Two visible fixes on real data: (1) distinct
  module courses that share a base code (`MADGE09---EX1`, `---EX2`, … — each a
  different ADST course in the catalog) are no longer collapsed into one
  transcript code, which removed thousands of duplicate `StudentCourses.csv`
  rows; (2) trailing padding is stripped everywhere (`MAPPR12---` →
  `MAPPR12`), so `CourseInfo.csv` carries clean codes, padded and unpadded
  rows of the same course de-duplicate, and transcript rows exact-match the
  catalog instead of relying on the 7-character-prefix fallback. Internal
  hyphen runs (`MSC--09`) are positional and are never touched. The `HUB` /
  `HOL` / `DL` delivery-mode flavors still truncate exactly as before.

- **Standing Granted (`SG`) and Transfer Standing (`TS`) marks now earn course
  credits on grade-10+ courses.** Both codes grant credit per the BC transcript
  legend; previously every non-numeric mark scored as not-passing, so `SG`/`TS`
  rows shipped with empty `Credits Earned` in `StudentCourses.csv`. Grade 9 and
  below stay non-credit, and a course code whose grade can't be read stays
  not-passing. Affects myBlueprint+ districts whose history carries these codes;
  a course selection matching an `SG`/`TS` history row is now deduplicated the
  same way as after a numeric pass.

- **A course-only configuration (`mbponly`) now delivers two standalone files and
  no zip**, since the archive is built only when a run produces at least one
  rostering CSV. Output CSVs themselves — columns, order, filenames and encodings
  — are untouched; only the delivery envelope changed (output contract `2.0.0`).

## [3.13.0] - 2026-08-18

Fixes a rostering bug that silently emptied `Enrollments.csv` for any district
whose export has no student timetable, plus five interface fixes found by a
hands-on walkthrough of the built program. **Output changes only for districts
with an empty or absent `StudentSchedule.txt`** — for everyone else the CSVs are
byte-identical.

**This release ran the certification pass.** The audit, product-gap review and
26-row manual QA walkthrough that `docs/DECISIONS.md` (D-0037-6)
reserves were all completed against this build — the first release since 3.8.x
to do so, after three consecutive releases shipped ahead of it.

### Fixed

- **Homeroom enrollments no longer disappear when there is no student timetable.**
  If a district's export had an empty or missing `StudentSchedule.txt`,
  DistrictSync produced a completely empty `Enrollments.csv` — including the
  homeroom rows, which do not come from the timetable at all and should always
  have shipped. Districts rostering by homeroom only (SD83 is the first) were
  getting classes with no students in them. Co-teacher rows from
  `ClassInformationEnh.txt` were dropped by the same fault. All three kinds of
  enrollment are now built regardless of whether a timetable is present.

  Districts whose export *does* include a timetable are unaffected — the SD74
  reference output is byte-identical.

- **Convert no longer asks homeroom-only districts for files they don't need.**
  A district that rosters by homeroom only was warned that `StudentSchedule.txt`
  and `ClassInformationEnh.txt` were missing from its input folder, when neither
  contributes anything to its output. The files are still read when present.

- **Long messages stay inside their box.** Text in a status band ran past the
  coloured panel instead of wrapping onto a second line — most visibly on the
  delivery "Test connection" result and the "You're set up" summary. Every
  status band in the program wraps correctly now.

- **Continuing past the schedule step no longer breaks the schedule.** Pressing
  Continue while Windows was still asking permission abandoned the request
  half-finished. Worse, the step stayed marked "set up later" permanently — so
  going back and scheduling successfully still ended with a summary claiming the
  nightly sync was not set up. Continue is now unavailable until the permission
  prompt is answered, and a schedule confirmed as live clears the "later" mark.

- **The sync window fields say what they mean.** Renamed to "Sync starts (MM-DD)"
  and "Sync ends (MM-DD)", and their explanatory captions are no longer cut off
  mid-sentence. Under the old "Season starts/ends" labels an administrator could
  reasonably type the *shutdown* dates into fields that meant the *active*
  period, turning the nightly sync off for months with no warning.

- **A failed conversion now leaves a diagnostic trail.** The Convert screen
  deliberately shows a plain-language message rather than the raw error, but
  nothing was writing the technical detail to the log file either — so the
  screen's own "Open log folder" button led to a file with nothing useful in it.
  A conversion that fails because an output CSV is open in Excel is the case that
  exposed this.

### Added

- **Start over with a different address, part-way through setup.** The opening
  question ("who looks after this sync?") could only be answered once: after
  that, the only place to change the address was in Settings, which you cannot
  reach until setup is finished. A "Start over with a different address" link now
  sits above the setup steps and returns you to that first question. It clears
  the stored address and district number and nothing else — your other settings,
  including any recovery copies, are untouched.

### Changed

- **MyEducationBC is spelled as one word and listed first.** The general-purpose
  mapping was buried fourth in every district list, behind three myBlueprint+
  options that far fewer districts want.

- **Clearer message when we don't recognise your district.** Every place the
  program says it cannot match your email or district number now gives the same
  answer: try one of the default configurations, and contact
  `hello@spacesedu.com` if your data doesn't fit it. Previously three different
  screens gave three different answers, one of which implied a custom mapping was
  already being built.

## [3.12.0] - 2026-08-17

Adds SD83 (North Okanagan-Shuswap) as an eighth district config, plus two new
opt-in `global_config` keys that let a district license a grade subset for
class- and student-level rostering. Also fixes a studentless duplicate-class
bug that could affect every district. **No output change for any district
that doesn't set the new keys** — SD83 is the only shipped config that does.

**Released ahead of the certification pass by owner decision (2026-08-17).**
The audit + product-gap + QA-checklist walk that `docs/DECISIONS.md`
(D-0037-6) reserves has **not** run against this build — the third consecutive
release to skip it; see that decision log for what this release is and is not
evidence of.

### Added

- **SD83 (North Okanagan-Shuswap) district config.** New `sd83myedbc` mapping opts
  into the full myBlueprint+ tier (rostering plus CourseInfo/StudentCourses),
  extends self-contained homeroom classes through grade 8, and starts
  course/transcript data at grade 9. Date of Birth is withheld from the output
  (the column stays, every value is blank). Standard MyEd BC file naming is
  assumed for now, pending real GDE samples from the district.
- **Opt-in grade-scoped rostering.** Two new district-config settings let a
  config restrict rostering to a licensed subset of grades:
  `class_rostering_grades` bounds which grades get class rostering (homeroom,
  timetable, and blended classes together); `student_rostering_grades` is the
  outer bound — which grades' students reach the output at all, narrowing
  Students, Family, Classes, Enrollments, and StudentCourses together. Both are
  absent by default, so every existing district's output is unchanged. SD83 is
  the first config to use one of them (`class_rostering_grades: "homeroom"`,
  shorthand for "classes only for the grades that get a homeroom" — grades 9-12
  still appear in `Students.csv` so their myBlueprint+ transcripts work, just
  without class enrollments).

### Changed

- **Empty duplicate classes are no longer sent.** DistrictSync could send SpacesEDU a
  blended class that had a teacher and no students at all. It happened when one teacher
  ran two split-grade sections at the same period and *every* pupil involved was in a
  grade that gets rostered through their homeroom — so the blended class it created
  could never contain anybody. Those pupils were, and still are, correctly rostered in
  their homeroom classes; the blended class beside them was a duplicate with nobody in
  it. It is no longer produced, and neither is its teacher enrollment row.

  This rule already applied to districts that had opted into grade-scoped class
  rostering. It now applies to every district.

  A blend that mixes a homeroom grade with a timetabled grade is **unaffected** — it
  still ships and still carries its timetabled pupils. Class names are unchanged.

  **What districts should expect on the first run after upgrading.** Class and
  enrollment counts drop by the number of these empty classes, once. That may trip
  DistrictSync's own anomaly check (it warns on a >20% drop), which shows up in three
  places:

  - **Convert** (manual run) — the run stops and asks an administrator to acknowledge
    the anomaly **before anything is written**. This is existing behaviour working
    correctly, but it means a manual conversion will pause until someone ticks the box.
  - **Home** — the nightly run's health verdict shows a WARNING once.
  - **Run History** — that run is listed with the anomaly as its reason.

  Scheduled runs still complete and still deliver; only the verdict wording changes.
  Exit codes are unchanged.

  Output contract `1.1.0` (row-set change, MINOR — no column, order, filename or
  encoding changed, and nothing the partner had confirmed is affected). See
  `docs/developer/output-contract.md` and `docs/partner/how-classes-work.md`.

## [3.11.0] - 2026-08-05

The nightly-schedule machinery no longer runs PowerShell. **No CSV output changes** —
the SD74 golden and every district contract test pass untouched; this release is
internals plus three interface fixes.

**Why it exists:** on 2026-08-04 Bitdefender's behaviour engine blocked DistrictSync
on a district machine. What it saw was the app launching `powershell.exe` with a
base64-encoded command, under an administrator prompt, to create a scheduled task —
a sequence that is legitimate here and also exactly what malware does to make itself
persistent. That whole sequence is gone.

### Changed

- **Scheduling talks to Windows directly.** Creating, reading, updating and removing
  the nightly task now use the Windows Task Scheduler programming interface in-process
  — the same one PowerShell's own commands drive — instead of launching PowerShell.
  DistrictSync starts **no child programs at all** for scheduling now, and both
  `powershell.exe` and `schtasks.exe` were removed from the list of Windows programs
  the app is permitted to launch.

  Every existing guarantee was carried across and re-checked: no catch-up run after a
  server was off, tasks still run on battery, the two-hour run limit, the
  stored-password logon that keeps the nightly working while you are logged off with
  network access for delivery, and the honest "we could not confirm" state that never
  claims a schedule is missing when the check itself failed.

- **The administrator prompt now names DistrictSync** instead of Windows PowerShell,
  because the app performs the privileged step itself. Your password still travels
  only inside an encrypted file that only your Windows account can open, and a prompt
  approved by a *different* administrator still safely refuses.

- **Checking the schedule is quicker and quieter.** That check runs almost every time
  you change screens; each one used to start a PowerShell process.

### Fixed

- **The window contents stay centred when you maximise.** They were centred within a
  fixed-width column that stopped growing, so a maximised window left everything
  hugging the left.
- **The email box no longer suggests a `.bc.ca` address.** The example presupposed a
  British Columbia domain, which is wrong for partners elsewhere; the field is now
  empty and the label carries the instruction.

### Known issues

- **Antivirus may still flag the download.** This release removes the *scheduling*
  behaviour that was flagged. The remaining pattern — a single-file program that
  unpacks itself into a temporary folder on launch, and extracts the window component
  into your user profile the first time it runs — is unchanged, and is what the coming
  installer removes. If the window ever fails to open after an antivirus block, delete
  `%USERPROFILE%\.flet\client\` and start the app again. **Your nightly scheduled sync
  is unaffected either way — it runs the command-line path and never opens a window.**
- **Keep the program somewhere permanent.** A single-file program registers the
  scheduled task against wherever it currently sits, so a copy left in `Downloads` (or
  anywhere a server's cleanup touches) can leave the nightly pointing at a file that is
  no longer there. The app warns when it detects this. The installer will make it moot.
- **Re-registering a schedule with the password box empty** reports that you should run
  as administrator, when what it should say is "enter your Windows password to keep this
  running unattended". Removing the schedule and creating it again with the password
  works. Unchanged from earlier releases.

### Notes for anyone reading the code

Three facts about the Windows interface were established by probing a live Task
Scheduler, because no documentation states them, and each would have been a silent
field defect: the real error status hides behind a generic wrapper; the "never ran"
placeholder date is `1999-11-30` and not the value the PowerShell commands report; and
the returned times are local wall-clock stamped misleadingly as UTC. The project's
continuous integration caught two further defects that the Windows development machine
structurally could not see.

**Not certified.** The audit and quality walk this project reserves before a release
have not been run against this build (see `docs/DECISIONS.md`, 2026-08-05).
What *did* run: the full automated suite on three operating systems, and an owner walk
of the real scheduling paths on a real machine.

## [3.10.1] - 2026-08-04

Fixes a bug that made the **Continue button on the launch page do nothing**, found by
owner field-testing. Present since 3.9.0. **No CSV output changes.**

### Fixed

- **Clicking Continue on the launch page did nothing.** Clicking the button first
  moved focus off the email field, and the resulting blur rebuilt the card — including
  the button being pressed — between the mouse going down and coming back up. The
  press was delivered to a control that no longer existed, so nothing happened, every
  time. Pressing **Enter** always worked, because that path never blurs first.

  Blur handlers now update the inline error and the district-number note in place, and
  repaint only when the text actually changes, so a click is never disturbed.
- **The same bug on Home's "who looks after this sync" card** — its Save button lost
  clicks the same way, for the same reason. It was less visible only because that field
  is not auto-focused, so an admin who never clicked into it never triggered it.
- **The Continue button now re-checks its enabled state on blur**, not only on
  keystrokes, so a value that arrives without a change event (some autofill and paste
  paths) can no longer leave the button greyed out.

### Notes for anyone reading the code

The existing tests passed throughout, because they invoke `on_click` directly — which
skips focus, blur, and the frame the rebuild happened in. A scripted browser click
passed too, because a synthetic press and release land in one frame. Only a *held*
click reproduced it. The regression test added here pins the structural invariant a
unit test can hold: **a blur may not replace the controls its card is built from.**

## [3.10.0] - 2026-08-04

A focused follow-up to 3.9.0's front door, driven by owner field-testing of that
build. **No CSV output changes** — the SD74 golden and every district contract
test pass untouched; everything here is UI.

### Changed

- **District lists stay scoped to your district.** 3.9.0 shipped the scoping with
  a "Show all districts" row one click away on every list; that row is gone from
  all four surfaces (the setup wizard's District step, Settings → Folders &
  district, Convert, and Mapping). An admin whose address matches a district now
  sees that district's options and no other district's.

  What has *not* changed: nothing is withheld. Every mapping still ships inside
  the executable, an address that matches no district still shows all of them, and
  a broken or unclaimed mapping can still only ever *widen* a list — your own
  district can never disappear from the surface that edits it. The way to see
  every district again is to clear the stored address in **Settings → Who looks
  after this sync** (blank the field, Save); every list widens on the next visit.

  This narrows *visibility*, not access — the district domains it matches on are
  public, so typing one has never been a claim anybody checked.
- **The launch page is centred and asks one plain question.** It was the only
  surface in the app without a navigation rail and was still pinned to the left
  edge; it now sits in the middle of the window, the heading card and the form
  card share one width, and the field and its button run that full width. The
  explanation of how the email is matched, and the character counter under the
  field, are both gone — it asks for a work email and nothing else. The promise
  that the address stays on this computer is still made where it is being edited
  (Settings) and where the app interrupts you to ask for it (Home).

### Removed

- The `Show all districts` / `Showing all districts · Show only mine` list-scope
  row and its shared component, along with the internal `show_all` and
  `can_filter` plumbing behind it. Removed rather than disabled, so it cannot
  quietly return.

### Known issues

- **Some antivirus products flag the Windows exe as suspicious.** Bitdefender's
  Advanced Threat Control blocked it during field-testing of 3.9.0. The exe is an
  unsigned one-file PyInstaller build that unpacks itself into `%TEMP%` and, on
  first launch, extracts and starts the Flet desktop client from
  `%USERPROFILE%\.flet\` — behaviour that resembles what heuristic engines look
  for. If the client executable is quarantined, DistrictSync will fail to open a
  window on every later launch (the failure dialog names the log); deleting
  `%USERPROFILE%\.flet\client\` lets it re-extract from the executable, offline.
  **Your nightly scheduled sync is unaffected — it runs the command-line path and
  never opens a window.** Code signing and a non-self-extracting installer are the
  real fixes and are tracked in `docs/ROADMAP.md`.

## [3.9.0] - 2026-07-31

Phase 1 of the front-door programme (plan 0038, nine slices, PRs #67–#75). The
first-run experience and the Home dashboard were both rewritten. **No CSV output
changes** — the SD74 golden and every district contract test pass untouched.

**Released ahead of the certification pass by owner decision (2026-07-31).** The
audit + product-gap + QA-checklist walk that `docs/DECISIONS.md`
(D-0037-6) reserves for after Phase 2 has **not** run against this build; see that
decision log for what this release is and is not evidence of.

### Added

- **A launch page that asks who looks after this sync.** One work email, matched
  against the district's public staff domain, before the app opens. Every path
  leads into the app — a match, no match, a typo, skipping it entirely, or a crash
  on the page itself. The answer is changeable and clearable any time in Settings
  and echoed on Help; it is never sent anywhere.
- **District pickers scoped to your district.** Once an address is on file, the
  wizard, Settings, Convert and Mapping lists show just that district's options,
  with "Show all districts" one click away. A district is hidden only when some
  other district's list claims it, so a broken or unclaimed config only ever
  *widens* a list — your own district can never disappear from the surface that
  edits it.
- **Convert names the district this run will actually use.** A "This run: …" pill
  plus a one-click route to Mapping, shown only when the run's district differs
  from the saved one. A label, never a gate.
- **Home carries one roster-size number** on a healthy sync ("It included 4,812
  students"), so a suspiciously tiny sync cannot look fine. It names whatever the
  district actually produces — students, attendance rows or courses — and says
  nothing at all rather than guess when it cannot tell.
- **A quick-action strip on Home** (Convert now / Run History / Settings).

### Changed

- **Setup now happens on Home.** A new install opens straight into the wizard
  instead of a hero page pointing at another tab. The welcome line knows the
  difference between a brand-new install and one that has been running for months
  but never finished setup.
- **Home is slimmer after setup:** the metric-tile row is gone, replaced by one
  plain-language verdict, the size number, and the actions you would actually
  take. The "will it run again?" schedule card is unchanged.
- **The finish line saves before it hands you anywhere.** If saving fails, the
  summary stays on screen with an honest note and a retry, instead of silently
  bouncing you back to step 1.
- **Smaller downloads on Windows and macOS** — the packaged app drops an unused
  media engine (light Flet flavour).

### Fixed

- **An install that has synced for months is no longer greeted as new.** Run
  history has only been recorded since 3.5.0, so an upgrade from an earlier
  version arrives with an empty ledger; Home and Run History now say "No runs
  recorded yet" — a claim about the ledger — rather than "No sync has run yet".
- **No empty-state sentence names a nightly sync that was never set up.**
- **The roster-size number can no longer describe the wrong district.** Switching
  district in Mapping does not re-register the nightly task, and Convert can run a
  one-off district without saving it, so a stored run can predate the district
  now saved. The number is suppressed rather than computed from a mismatch.
- Attendance dates: the importer requires ISO `yyyy-MM-dd`, confirmed against the
  live importer (contract question Q1a). The `dd-MMM-yyyy` shape the published
  BC/Aspen document describes is **not** accepted.

### Documentation

- **`docs/developer/output-contract.md`** — a per-column contract for every file
  DistrictSync emits, with the honest provenance of each claim (confirmed against
  the live importer, or pending), a divergence register against the published
  partner docs, and three open owner questions each carrying the bench check that
  would settle it.

## [3.8.1] - 2026-07-27

A field-test patch. Owner testing of the packaged Windows exe surfaced a crash
the whole static gate suite is structurally blind to — the native folder
dialog — plus the first-mile gaps a brand-new district hits before the window
even opens. No CSV output changes; the SD74 golden and the district contract
tests pass untouched.

### Fixed

- **Clicking Browse no longer crashes the app when a previously saved folder
  is invalid.** A folder path stored with forward slashes (written by older
  releases) or a folder that no longer exists was handed straight to the
  Windows folder dialog, which rejects it (`0x80070057` / `0x80070002`) and
  took the whole session down with "The application encountered an error".
  Stored paths are now reduced to a provably-valid starting folder first — and
  when there isn't one, the dialog simply opens at the OS default. Any future
  dialog failure now degrades to "no folder chosen" instead of a crash.
- The packaging smoke script's failure diagnostic read the retired
  `~/.districtsync` log path; it now probes the real per-OS app-data location
  first.

### Added

- **Every launch now logs a one-line banner naming the running version and the
  data folder in use** — field forensics found the logs could not tell which
  exe version produced them.
- A committed pre-release QA checklist (`docs/developer/qa-checklist.md`) —
  a ~10-minute hands-on pass over the built exe (fresh profile, both Browse
  pickers, a fixture conversion, the upgrade-in-place path) — now a mandatory
  step before tagging. Exactly the scenarios CI cannot reach.
- The partner installation guide now walks through the Windows SmartScreen
  warning ("More info → Run anyway"), antivirus quarantine recovery, and sets
  the ~30-second first-launch expectation.

### Changed

- The product spec's host-key expectation now describes the fail-closed
  behaviour that actually shipped in 3.8.0 (an unpinned or unverifiable host
  refuses delivery; it is never accepted with just a warning).

## [3.8.0] - 2026-07-23

The partner self-serve release. A new **school-year sync window** means a
district can be set up once and left alone — the nightly sync runs during the
year, pauses over the summer, and picks up again every fall on its own, with
nothing to renew. Alongside it, a thorough standards audit (11 lenses across the
whole codebase, every finding independently re-checked before it was acted on)
plus a refreshed product spec drove a batch of security, privacy and
trustworthiness fixes. Nothing here changes the CSVs a district produces — the
SD74 golden and the 7-district output contract pass untouched throughout.

### Added

- **A school-year sync window — set it up once, and the nightly sync runs during
  the year and pauses over the summer, every year, on its own.** In the setup
  wizard's schedule step (and later in Settings) you can turn on a seasonal pause
  and pick the start and end dates — pre-filled from the district's school
  calendar (about two weeks before the year starts to a week or so after it
  ends), so the roster is in place for day one and the sync stops churning once
  school lets out, giving the SIS time to update. It recurs automatically every
  year with nothing to renew: the nightly task simply checks each night whether
  it's inside the window. Over the summer the home screen reads a calm "Paused
  for the summer — resumes Aug 11" (green, nothing wrong), and the "we expected a
  sync that didn't arrive" reminders correctly stay quiet while it's paused. Left
  off by default, so an install without a window keeps syncing year-round exactly
  as before.

### Security

- **Host-key pinning is now fail-closed, closing two bypasses.** The SFTP
  client no longer loads the machine's ordinary `~/.ssh/known_hosts` before
  applying the bundled pins — paramiko consults that store *first*, so a single
  user-writable line naming a SpacesEDU host silently defeated the pin added in
  3.7.0. And a missing or corrupt `config/known_hosts` no longer degrades to
  warn-and-accept: it refuses the connection. Either failure previously turned
  pinning off for all three hosts at once, invisibly, in a 2 a.m. run nobody
  watches. A password is never offered to an unverified server — the refusal
  happens during key exchange, before authentication.
- **A possible man-in-the-middle now reads as one.** A host-identity failure
  used to fall through to the generic "check the host, username, password and
  remote path, then try again" — inviting an admin to retype credentials at a
  possibly-impostor server. It now has two terminal categories of its own
  (identity *changed* vs identity *unverifiable*, which are different faults
  with different fixes), neither of which invites a retry, and neither of which
  leaks a host path, key blob or fingerprint.
- **Windows system binaries are invoked by absolute System32 path.** Schedule
  registration passes the district account's password to a PowerShell child via
  the environment; resolving `powershell`/`schtasks`/`icacls` by bare name let
  `CreateProcess` probe the calling executable's directory and the working
  directory first, so a planted binary in a group-writable install folder could
  have received that password. The elevation path already pinned the absolute
  path for exactly this reason — the rest of the scheduler now uses the same
  shared helper.

### Privacy

- **Raw student values can no longer reach the diagnostic log.** A failing
  field transform logged the offending source cell verbatim, and the
  unparseable-withdraw-date path logged up to ten raw values from whichever
  column the district config points at — one config edit away from a date of
  birth or a name, in the file a district would attach to a support ticket.
  Failures are now described by shape (type, length, character classes) instead
  of content, through a single reusable seam, with a test that scans for any
  future site trying to log a raw value again. Exception *messages* are treated
  as tainted too — a date parser echoes its input verbatim.

### Reliability

- **A run that produces nothing no longer reports success.** The write and
  deliver step was gated on there being outputs, so a night that produced zero
  files skipped saving, archiving and uploading, then logged "completed
  successfully" and stored a success record with every count at zero — while
  Task Scheduler showed green. The mirror case on the way in (no usable input)
  was already fail-loud; the unattended path now matches it.
- **A missing student export no longer ships orphan enrolments.** If the
  student file was empty but the timetable was fine, the roster was never
  published, the enrolment filter deliberately no-opped, the previous
  `Students.csv` was archived out of the upload, and SpacesEDU received classes
  and enrolments referencing students it had never heard of — the exact case
  the zero-orphan invariant exists to prevent.
- **Settings survive a crash — and survive a failed read.** `config.json` was
  rewritten in place with no temp file and no fsync, so a crash mid-write — or a
  read racing the truncate window — lost the district, both folders, the setup
  flag and every delivery setting, after which the nightly task kept running but
  stopped delivering. Writes now stage and atomically swap. A settings file that
  exists but cannot be read is distinguishable from one that is genuinely
  absent, so a configured admin is never told they are a new user. And a save
  that carries no setting you chose — the window-geometry save on app exit — can
  no longer overwrite settings it failed to read: the file is left byte-intact
  and self-heals on the next load. A save that *does* carry a setting you chose
  still replaces the file, but now copies the bytes it is replacing aside as
  `config.corrupt-<timestamp>.json` first, so nothing is lost without a recovery
  path. (Narrowing that second case further is tracked as a known residual.)
- **The manual "Convert now" path enforces the same delivery gate as the nightly
  run.** The roster-integrity refusal was wired into the scheduled and
  command-line paths but not the desktop one — so the path an admin uses
  precisely *when the nightly run looked wrong* still shipped enrolments for
  students that were never delivered, and recorded the night as a success. It
  now refuses before writing anything, leaving the last good output untouched.
- **"I've reviewed this — convert anyway" now applies only to the run it
  reviewed.** The acknowledgement carried no run identity, and the district
  picker stayed live while the warning was on screen, so an admin could review
  one district's shrink warning and have the approval apply to a different one.
- **A conversion's files can only ever be delivered under the district that built
  them.** The Deliver action re-read the district picker at the moment you
  clicked it, so changing district after a run — which the screen actively
  invites when it notices a mismatch — could send one district's student roster
  to SpacesEDU labelled as another's. Because most districts produce identically
  named files, that delivery would simply *succeed* under the wrong name.
  Changing district now withdraws the action and names which district built the
  files. Delivery is also no longer offered at all when the chosen district has
  nothing in the output folder to send, instead of failing with a "try again"
  message that could never succeed.
- **Only the files a run vouched for are delivered.** The upload zipped whatever
  `.csv` files happened to sit in the output folder, so a spreadsheet export or
  a backup CSV an admin parked there was uploaded to SpacesEDU. Delivery is now
  driven by an explicit manifest of what the run actually produced. Nothing is
  deleted — foreign files simply stay on disk.

### Documentation

- Reconciled six places where the docs described behavior the code does not
  have: the claim that three districts pin fixed academic dates (none do — the
  pins were removed in June), the first-run wizard's step order (District leads,
  then Folders), and the README's statement that log entries power Run History
  (it reads a durable run store). The README's screen list was also missing
  Home, the product's primary surface.

### Testing

- Pinned the derived academic Start/End dates end-to-end. The SD74 golden runs
  against a *frozen* config that still pins literal dates — deliberately, so the
  golden stays time-independent — which meant the auto-derived path every live
  district actually takes was asserted nowhere. Covered at two altitudes, with
  expected values read from the config rather than hardcoded.

## [3.7.0] - 2026-07-20

The pre-partner completion release: every open backlog item landed ahead of
district distribution — SFTP server-identity pinning (keys bundled, zero
setup), data-integrity hardening across the whole pipeline, the full 0035
polish batch, and a behavior-preserving internal refactor program — plus the
0034 trust batch (Mapping schedule honesty, deliver-from-disk, Settings Save
trustworthiness, and the false-green kill).

### Security

- **The SFTP upload now verifies the server's identity, not just its name.**
  Delivery checks the server's SSH host key against pinned keys in
  `config/known_hosts` (a per-district override in the DistrictSync app-data
  folder wins without a new release). A pinned-key mismatch hard-fails delivery
  with a clear "server identity changed" error — the man-in-the-middle case —
  and is never retried; hosts without a pinned key connect exactly as before,
  with a log warning pointing at the pinning file. Replaces the previous
  trust-on-first-use policy. (pre-partner batch W1a)
- **Transient delivery failures now retry.** A network blip during upload
  retries up to 3 attempts with 2s/4s backoff instead of failing the nightly
  run outright. Wrong-password and host-key failures are never retried
  (account-lockout / MITM safety); the exit-code contract is unchanged, and
  Setup's "Test connection" still answers immediately. A failed connect also
  no longer leaks the SSH client socket. (W1a)

### Added

- **The output-CSV contract is now test-pinned for ALL 7 launch district
  configs** (was 3): per-district fixtures mirror each district's real GDE
  header shape (synthetic rows) and exercise every quirk end-to-end — SD40's
  headerless schedule and ATT exclusions, SD54's status-column-less
  withdraw-date detection, SD60's guardian row-filters, sanitized learn60
  emails, home-school rostering, and cross-enrollment collapse. (pre-partner W2a)
- **Config version gate.** A mapping config whose major version differs from
  the supported range is rejected with an actionable error (an out-of-range
  config must not drive a student-data conversion); newer minor drift warns;
  and whenever a user-dir mapping file shadows a bundled one (the sanctioned
  hotfix path), the loader names both paths in the log — a stale override can
  no longer take effect invisibly. (W2c)
- **Missed-run warning on Home.** When the schedule read-back confirms a LIVE
  nightly task but no run has been recorded in the last 26 hours (and the run
  store is itself old enough that a run was genuinely expected — a day-one
  install is never falsely warned), Home shows "We expected a nightly sync that
  didn't arrive" with a route to Run History. A red failure always outranks
  this amber warning. (plan 0034 slice 4)
- **Run History shows where each run came from.** A new Source column reads
  "Nightly", "Manual", or "Command line" ("—" for older records), plus a muted
  "Different district: …" note when a run belongs to a district other than the
  active one. (plan 0034 slice 4)

### Changed

- **Trust-copy honesty pass (0035 polish).** Home and Run History claim only
  what was verified: "delivered to SpacesEDU" appears only when the upload
  actually succeeded; a local-only run reads "completed — files were written
  to your output folder"; "Your roster is syncing" is asserted only on a
  confirmed-LIVE schedule read-back (else "Your roster is up to date"); a
  failed sync is dated from its own record instead of "Last night's sync…".
  Fix routing is reason-aware: a failed delivery's button reads "Open
  Settings" and lands where the fix lives. (W3a)
- **Convert never dead-ends (0035 polish).** A fresh install leads with a
  routed "Finish setup first" card; error cards end with a concrete next step
  and a support path (raw PowerShell text demoted to a trailing "Details"
  clause); an amber note flags a per-run district pick that differs from the
  saved district; the whole form locks while a job runs — no dead clicks, no
  double-starts. (W3b)
- **The window remembers its size and position** (restored safely clamped to
  the current screen); the Setup attention dot refreshes immediately after
  scheduling or removing the nightly sync; Help gained an About block (version
  + copy buttons + release notes + prefilled PII-free support email) and every
  error card offers "Open log folder". Plainer language throughout: "Schedule
  nightly sync" / "Remove nightly sync". (W3c)
- **Artifact refactors (behavior-preserving; W4d).** One
  `MappingConfig.active_entities()` accessor serves every enabled-entities
  selection site; the Classes→Enrollments handoff is an explicit frozen
  `ClassArtifacts` bundle with a fail-loud ordering assertion; enrollment
  source builders return frames instead of mutating a shared list (row order
  byte-identical); dead helpers deleted and zip naming re-homed beside its
  only consumer.
- **Internal refactor wave (behavior-preserving; district output byte-identical
  by snapshot proof).** Field mappings apply through a typed Strategy with
  unknown `transform:` names rejected at config load with an actionable error;
  `BaseTransformer` slimmed by composition into focused helper modules; the
  blended-class detector is a plain service with a single-pass teacher index;
  duplicated grade-split/date-format/ID-normalization idioms collapsed to
  single sources; a config missing standard rostering entities now warns at
  load. (W4b2 + W4c)
- **Settings Save is now trustworthy about the nightly schedule.** Saving
  Settings can no longer silently convert an unattended nightly task (one
  registered with a Windows password, so it runs while signed out) into a
  logged-on-only one: the app remembers how the task was registered and pauses
  on an explicit choice — "Keep running when signed out — re-enter the Windows
  password" or "Continue — the sync will only run while signed in" (Cancel
  leaves the task untouched; the password itself is still never stored). The
  Save also compares against what was *actually registered* — so after
  switching districts in Mapping, opening Settings and pressing Save
  re-registers the task with the new district even with no field edits,
  exactly what the Mapping notice promises. An edited daily run time is saved
  even when no schedule is registered (it previously silently reverted), and
  the folders card's Save is now labelled "Save folders & district".
  (plan 0034 slice 3)
- **Delivering to SpacesEDU now sends the files already on disk — never a
  rebuild.** Every "Deliver to SpacesEDU" action — the post-build deliver, the
  failed-delivery retry, and a new standalone "Deliver the files in your output
  folder" card on Convert — uploads the already-committed output CSVs straight
  from your output folder. Delivering never re-runs the conversion, so what you
  reviewed is exactly what ships, and a delivery can no longer silently
  re-acknowledge a large roster-drop warning (the old rebuild-with-auto-ack
  path is removed). The deliver confirmation shows labelled Server / Folder
  facts plus an honest freshness line ("Files last built …") derived from the
  files on disk; deliveries record in Run History as "Delivered saved files"
  (or "Delivery failed") without pretending to be builds, and Home's tiles
  keep showing the delivered build's real counts. (plan 0034 slice 2)
- **Mapping is now honest about the nightly schedule when you switch districts.**
  The post-Apply confirmation no longer claims "your folders and schedule are
  unchanged" — it says "Your folders are unchanged." and, when a registered
  nightly schedule exists (or can't be confirmed but is expected), shows a
  warning that the schedule still uses (or may still use) the old district,
  with an "Open Settings" button that routes to the Settings Save/re-register
  flow. Schedule truth comes from the real off-thread Windows read-back —
  never asserted from the saved setting alone. (plan 0034 slice 1)

### Fixed

- **The Class "Name" mapping config now actually drives class naming.** The
  consumers read the spaced YAML authoring keys every mapping file emits, so
  the primary-teacher flag is live and districts with a renamed section column
  (SD60/SD74: "Section") now include the section letter — SD74-style names
  change from "Clark Music 10 2026" to "Clark Carol Music 10 (B) 2026"
  (partner-visible, made deliberately before partners depend on the names;
  SD74 golden regenerated — Classes.csv Name column only). StudentCourses
  source columns are now fully config-driven (the last Configurable-Columns
  debt), byte-identical for every bundled config. (pre-partner W4b1)
- **One platform-dispatch point for scheduling.** `src/scheduler` now exposes
  a `Scheduler` protocol with honest per-platform capability flags and a
  `get_scheduler()` factory; every UI caller goes through it instead of
  scattered platform branches (Windows security invariants untouched; cron
  register fails loud on a password it can't honor). Setup's delivery section
  finished the plain-language sweep: "Delivery to SpacesEDU", "Save delivery
  settings", "Couldn't connect to SpacesEDU"; the wizard finish banner's tone
  and words now always agree; classified schedule-error copy uses the
  "schedule the nightly sync" vocabulary; Convert's district-mismatch note no
  longer asserts a nightly sync that may not exist. (W4a + wave-3 panel)
- **Linux scheduling can no longer wipe other cron jobs.** A failed
  `crontab -l` read (e.g. permission denied) now aborts Register/Unregister
  with a loud error instead of rewriting the whole crontab from a blind read;
  classification is exit-code-first. Unregistering a missing entry reads as
  the calm "No schedule was registered — nothing changed". (pre-partner W2b)
- **Settings Save honesty, completed.** A Save whose schedule re-register is
  refused by the register flow's own gate (e.g. an invalid run time) no longer
  claims "updating the nightly schedule…" — both Save sites say the schedule
  wasn't updated and name the fix (`ReconcileOutcome.BLOCKED`). SFTP port
  typos now get "That port isn't a number" instead of the host-allowlist
  message. And registering the schedule, going Back, and enabling delivery
  before Finish gets an honest amber finish line instead of claiming tonight's
  run will deliver with a task baked without `--sftp`. (W2b)
- **Dev hygiene.** The logging fallback now rotates (5 MB × 3) instead of
  growing unbounded; the >50%-missing quality warning and its exactly-50%
  boundary are test-pinned; the flaky schedule-probe render-smoke test is
  deterministic; a new static guard fails CI on un-awaited async window calls;
  the throwaway Flet prototype spike is deleted. (W2d)
- **A vanishing roster file now raises the same alarm as a big drop.** An
  entity the district config produces that suddenly transforms to zero rows
  (or disappears entirely) fires the ANOMALY warning — on the CLI it warns and
  rides the run record; in the app it stops before writing until an admin
  acknowledges. An unreadable previous CSV warns loudly instead of silently
  skipping the check, and the expected-entity set derives from
  `enabled_entities` so another config's CSV sharing the folder never fires a
  false alarm. (pre-partner batch W1b)
- **Manual conversions archive stale entity CSVs** into `archive_<ts>/`
  exactly like scheduled runs — a stale file can no longer ride an SFTP zip
  after a manual convert. Two conversions landing in the same second can no
  longer collide on the atomic writer's staging/backup folders (unique
  suffixes; collisions fail loud), and a run that was hard-killed mid-commit
  is detected on the next run: the leftover backup moves to
  `archive_<ts>_recovered/` with a warning (nothing deleted), and abandoned
  staging folders older than 7 days are swept. (W1b)
- **Silent data-quality failures in the transformers now surface loudly**
  (never failing the run): a student-email template naming a missing column
  records per-row data errors instead of invisibly blanking every email; a
  non-blank, non-numeric StudentCourses mark (letter grades, "Pass") records a
  data error instead of silently nulling earned credits (scoring unchanged);
  mixed-vintage input sets trigger a school-year disagreement warning naming
  every year found; and the active-roster filter logs an aggregate
  dropped-rows warning per entity (counts only — never student ids). (W1c)
- **Killed the false silence on early failures.** The early-exit failures inside
  the pipeline (input folder missing, district config missing or invalid) now
  write a failed run record to both the diagnostic log and Run History before
  exiting — Task Scheduler's exit code and Run History can no longer disagree
  about whether the nightly sync failed. Bounded categories only in the store;
  the exit-code contract is unchanged. (plan 0034 slice 4)

## [3.6.0] - 2026-07-15

The professional-grade desktop release: the "Branded Professional" design system
across the whole app, no more console-window flashes, and delivery you can trust.

### Added

- **A formal DistrictSync design system.** The app now follows one documented
  design language — navy navigation rail with the myBlueprint mark on the window
  title bar, calm white content, one clear primary action per screen, and
  status told through tinted verdict banners with plain words (never colour
  alone). Every colour pairing is contrast-checked for accessibility as part of
  the test suite. (#54)
- **Pick the daily run time from a clock.** The schedule's run-time field now
  opens a time picker; typing a time still works. (#53)
- **App version visible in the app.** The navigation rail shows the running
  version, so support conversations can start with facts. (#54)

### Changed

- **No more flashing console windows.** Clicking around the app no longer pops
  brief black command windows — every background Windows check (schedule
  read-back, registration, elevation) now runs fully hidden. (#53)
- **Setup order matches how you think.** The first-run wizard now leads with
  your District, then Folders, then Delivery, then Schedule; the Settings page
  puts Folders & District on top. (#53)
- **"Test connection" now tests what delivery actually needs.** Signing in is
  the test; an upload-only SpacesEDU account that refuses folder *listing* is
  reported as success-with-a-note instead of a false failure — so Test and a
  real delivery can no longer contradict each other. (#53)
- **Every screen opens with a slim page header** instead of a large decorative
  banner; the health verdict is the first and loudest thing on Home. (#54)

### Fixed

- **Convert's "Deliver to SpacesEDU" no longer appears without a stored
  credential.** If delivery is configured but no password is saved on the
  Windows account, a calm note routes you to Setup instead of offering an
  upload that would fail. (#53)
- **An empty output folder can never report "delivered".** Attempting a
  delivery with no CSVs now fails loudly instead of silently claiming success.
  (#53)

## [3.5.0] - 2026-07-15

The Flet UI trust & professionalism redesign (plan 0029) plus SD60 email
standardization (plan 0030).

### Added

- **Guided 5-step Setup wizard.** First-run setup is now a stepped wizard —
  Folders → District → Delivery → Schedule → a finish screen that states what it
  actually checked (e.g. "we tested the connection to `<host>` just now and it
  worked"). The Schedule and Delivery steps are optional and can be set up later.
  Once finished, Setup becomes a flat **Settings** page with a single Save.
- **Durable run-history database.** Run history now lives in a dedicated
  `history.db` in the app-data folder instead of being parsed back out of the
  diagnostic log. Manual (Convert), scheduled, and CLI runs are all recorded and
  tagged by how they were triggered; the log stays for diagnostics only.
- **Schedule read-back.** DistrictSync now reads the real Windows scheduled task
  back and reports it honestly — registered and next-run time when it can confirm
  it, "not scheduled" only when it's genuinely absent, and "couldn't confirm right
  now" rather than guessing. An **Unregister** action removes the schedule.
- **District-configurable generated student emails.** A district config can now
  build the student login email from a template that optionally strips punctuation
  from names (`sanitize`) and derives a date part — e.g. a 2-digit year — from a
  source date column (`derived_dates`). Opt-in per district; every other district's
  email output is byte-for-byte unchanged.

### Changed

- **Turning on the nightly schedule now uses one Windows permission prompt (UAC)**
  for that step only, instead of requiring the whole app to be launched as
  administrator. The app itself never runs elevated.
- **App data moved to the standard per-OS location.** Settings, logs, and run
  history now live in `%LOCALAPPDATA%\DistrictSync` (Windows) /
  `~/Library/Application Support/DistrictSync` (macOS) /
  `~/.local/share/DistrictSync` (Linux). Existing installs are migrated
  automatically on first run, with a `MOVED.txt` note left in the old
  `~/.districtsync` folder (nothing is deleted).
- **Honest, verified status throughout.** The SFTP test now names exactly what it
  checked and when (and no longer writes a typed password to the credential store
  before testing); Convert names the output folder, offers "Open folder", and
  refuses to run without an explicit district; the navigation order is now fixed;
  the window/taskbar/exe show the myBlueprint brand icon; Exit closes the app and
  Enter submits forms.
- **SD60 (Peace River North): student emails standardized.** Every active student
  now gets a generated `firstname+lastname+admission-year@learn60.ca` login
  (previously the file's raw address across 70+ domains — many not deliverable to
  SpacesEDU); students are rostered under their **Home School Number**; and
  `Active No Primary` enrolments are excluded. Note for the district: this
  standardizes ~59% of students onto a new login address (see the SpacesEDU
  onboarding notes).

### Fixed

- **Stale in-app state.** Switching district, completing setup, and other changes
  now reflect immediately across Home, Run History, Mapping, and Help without a
  restart; the schedule status shown in the app is read back from Windows rather
  than trusted from a saved flag.
- **Run history starts fresh with this update.** Earlier history existed only in
  the diagnostic log (which mixed real runs with internal test entries), so it is
  **not** carried over; Run History fills in again from your next conversion. Your
  previous `etl_tool.log` is left untouched.

### Security

- The per-operation schedule-elevation handshake passes the Windows password to
  the elevated step through an encrypted (DPAPI, current-user-scoped) channel that
  fails closed if the prompt is approved under a different account, and never logs
  it or writes it to disk in plain text. Stored run history carries only a bounded
  error category — detailed error text stays in the local diagnostic log.

## [3.4.0] - 2026-07-08

The Flet 1.0 desktop rebuild (plan 0013) — Streamlit removed — plus the SD60
district config.

### Added

- **SD60 (Peace River North) district config.** New `sd60myedbc` mapping —
  guardians-only family import and an opt-in cross-enrollment collapse that
  rosters dual-school students once under their home school. (#46)

### Changed

- **Flet is now the only UI; the public executable is the Flet-default build.**
  Launching `DistrictSync` with no arguments opens the native Flet desktop app
  (double-click on Windows); running it with `--sis`/`--input`/`--output` uses the
  CLI, byte-for-byte unchanged. The GitHub Release now ships one Flet-default exe
  per OS (Windows/Linux/macOS) plus `SHA256SUMS.txt` — a single binary that is
  both the UI and the CLI. (#45)

### Removed

- **The Streamlit web UI (`src/ui/`) and the `streamlit` dependency.** The Flet
  desktop UI (`src/ui_flet/`) fully replaces it; the browser-based Streamlit app,
  its Playwright smoke tests, and the separate Streamlit release executables are
  gone. The ETL/CLI core is unchanged. (#45)

### Fixed

- **The built executable now reports the real release from `--version`.** Each
  release build stamps the pushed git tag into a bundled `src/_version.py`, which
  `app_version()` reads first — a frozen PyInstaller build ships no package
  metadata, so the previous `importlib`-only lookup always reported `dev`. The UI
  and the CLI now share the one `app_version()` lookup (tag → package metadata →
  `dev`). Preserves the fix from PR #42 through the Flet packaging rework.

## [3.3.3] - 2026-06-25

### Changed

- **Graceful shutdown.** Idle watchdog, Exit controls, and a single-instance
  guard for the desktop app. (#43)

## [3.3.2] - 2026-06-25

### Fixed

- **Report the real `--version` in built executables.** (#42)

## [3.3.1] - 2026-06-25

Fixes the unattended Windows scheduling regression that blocked district rollout,
and makes its failures legible.

### Fixed

- **Unattended Windows scheduling ("Access is denied").** Registering the daily
  task to run *whether or not the user is logged on* failed — even when elevated —
  after v3.3.0 moved registration to `schtasks /Create /XML` (the credentials in
  the XML broke the run-as handoff). Registration now uses PowerShell
  `Register-ScheduledTask` with an explicit `Password`-logon principal, restoring
  unattended scheduling. The one-time schedule setup must be run **as
  administrator** (creating an unattended task requires elevation).

### Changed

- **Readable scheduler errors + elevation-aware diagnostics.** A failed schedule
  registration now shows a clean one-line message instead of a raw PowerShell
  CLIXML blob, and the wizard no longer tells an already-elevated user to "run as
  administrator" — it distinguishes a missing-elevation, a rejected credential
  (Windows account password vs Windows Hello PIN / Microsoft-Account password),
  and a too-old Windows.

### Security

- The scheduled-task run-as password is no longer placed on the process command
  line. It is passed to PowerShell only through a child-process environment
  variable, never logged and never written to disk.

## [3.3.0] - 2026-06-24

Adds the SpacesEDU **StudentAttendance** export, unifies the CLI and web-UI
conversion engines, and hardens output writes. The v3.2.0 **PreReg** default is
also restored — review the "Fixed" note before rolling out to a district.

### Added

- **SpacesEDU StudentAttendance export.** New `StudentAttendance.csv` output
  (first enabled for SD51) with a configurable Absence Date format (ISO
  `YYYY-MM-DD` by default).
- **Active-status resolution logging.** The students transformer now logs which
  signal — the enrolment status column vs the withdraw date — resolved each
  student's active status, making roster decisions easier to diagnose.
- Setup Wizard Step 1 now has a 📁 Browse button beside the input/output
  directory fields that opens the native folder picker (the text box still
  accepts manual entry/paste).

### Changed

- **Unified conversion engine.** The CLI (`python -m src.main`) and the Streamlit
  web UI now run conversion through one shared engine, locking byte-for-byte
  parity between their output CSVs.
- **Fail-loud field transforms + honest run status.** A failing field transform
  now blanks only the affected cell (or column) and records the error to a
  per-run `data_errors` summary surfaced in Run History and the Convert page,
  instead of silently dropping rows. A run with no usable required input now
  exits non-zero.
- **Stale entity CSVs are archived, not deleted.** Output-directory CSVs not
  produced by the current run are moved into `archive_<ts>/` (non-destructive,
  and excluded from SFTP upload) rather than removed.

### Fixed

- **PreReg students are included by default again.** Restores the default
  `active_values` to `["Active", "PreReg"]` — the Advanced CSV spec's expected
  `EnrollStatus` values. v3.2.0 had narrowed the default to `["Active"]`, which
  silently dropped pre-registered students from `Students.csv`, `Classes.csv`,
  and `Enrollments.csv` — a breaking change against the spec. The fix lives in
  code (`BaseTransformer.DEFAULT_ACTIVE_VALUES`); districts can still opt PreReg
  out — or add statuses such as `Active No Primary` — via
  `EnrollStatus.active_values`. The withdraw-date logic is unchanged (status wins
  when present; the date is only a fallback for rows with no status value).
- **Atomic `save_all` commit.** Output files are committed with a
  backup-and-restore step so a mid-commit failure rolls back and the output
  directory is never left torn.
- Windows scheduled-task registration now uses Task Scheduler XML instead of an
  inline `/TR` command, removing schtasks' 261-character limit (which blocked
  source-mode scheduling and very long install paths) and the brittle
  `cmd /c "cd /d …"` quoting.
- `StudentAttendance.csv` is written without the UTF-8 BOM.
- Setup Wizard folder picker keeps working when the window manager does not
  support `-topmost`.
- Streamlit no longer logs noisy Arrow tracebacks for display columns that mix
  numbers with a string sentinel (coerced to a uniform string).

## [3.2.0] - 2026-06-15

Config-driven active-student filtering. This release changes the **default**
roster contents, so review the "Changed" notes before rolling out to a district.

### Changed

- **Active-student roster is now config-driven.** A student is included only
  when their enrolment status is in `active_values` (default `["Active"]`).
  Districts can override per-config via `EnrollStatus.active_values`.
- **PreReg (and other non-active) students are now excluded by default**, matching
  the partner FAQ. Previously some non-active statuses could appear in `Students.csv`.
- **Enrolment status value now wins over the withdraw date.** The previous hard
  withdraw-date override was dropped — a student whose status is active is kept
  even if a stale past withdraw date is present.

### Fixed

- **Zero-orphan enrollments.** Homeroom + subject student enrollment rows and
  auto-generated homeroom classes are filtered to the active roster, so no row in
  `Enrollments.csv` or `Classes.csv` references a student missing from
  `Students.csv`. Teacher enrollments are not filtered.

### Internal

- Extracted `TransformContext.get_demo_student_col()` to de-duplicate the
  student-id-column resolution shared by the Classes and Enrollments transformers.

## [3.1.1] - 2026-06-05

- Unattended scheduled-task + SFTP hardening (run-as account/password, redacted
  logging, host allowlist). See the GitHub release for details.

## [3.1.0] - 2026-06-04

- See the GitHub release for details.

## [3.0.0] - 2026-04-16

- myBlueprint+ output tiers (`CourseInfo`, `StudentCourses`) and `enabled_entities`
  output targeting. See the GitHub release for details.

[3.3.0]: https://github.com/myblueprint-spaces/DistrictSync/releases/tag/v3.3.0
[3.2.0]: https://github.com/myblueprint-spaces/DistrictSync/releases/tag/v3.2.0
[3.1.1]: https://github.com/myblueprint-spaces/DistrictSync/releases/tag/v3.1.1
[3.1.0]: https://github.com/myblueprint-spaces/DistrictSync/releases/tag/v3.1.0
[3.0.0]: https://github.com/myblueprint-spaces/DistrictSync/releases/tag/v3.0.0
