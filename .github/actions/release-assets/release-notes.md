## Downloads

| Platform | File | Notes |
|----------|------|-------|
| Windows (machine-wide installer, for IT) | `DistrictSync.msi` | Code-signed by **myBlueprint Corp.** For district servers: installs DistrictSync for every account on the computer in `C:\Program Files\myBlueprint.DistrictSync\` (administrator rights needed), so a service account or a managed service account can run the nightly sync; an administrator then sets the computer up once. Silent install: `msiexec /i DistrictSync.msi /qn`. **Automatic updates are not switched on yet:** to update, run the newer release's `DistrictSync.msi`. Read the [IT deployment guide](https://github.com/myblueprint-spaces/DistrictSync/blob/main/docs/partner/it-deployment.md) first. |
| Group Policy templates (for the MSI) | `DistrictSync-GroupPolicy.zip` | `DistrictSync.admx` and `en-US/DistrictSync.adml`: copy them into `C:\Windows\PolicyDefinitions` or your domain's Central Store to set the machine-wide install's update choice for the whole district. Update checks are not live yet, so today the policy changes nothing a computer does; it applies once a later release switches the update service on. See the IT deployment guide. |
| Windows (installer) | `DistrictSync-Setup.exe` | Code-signed by **myBlueprint Corp.** Installs DistrictSync for the current Windows user (no administrator rights needed) with a Start menu entry; uninstall from Windows **Settings › Apps**. **Automatic updates are not switched on yet:** to update, download the newer release's `DistrictSync-Setup.exe` and run it (it upgrades in place and keeps your settings). |
| Windows (single file) | `DistrictSync-windows.exe` | Code-signed by **myBlueprint Corp.** Double-click to open the app, or run with `--sis`/`--input`/`--output` args for CLI use |
| Linux   | `DistrictSync-linux`       | `chmod +x` before first run |
| macOS   | `DistrictSync-macos.dmg`   | Double-click, then drag **DistrictSync** into **Applications** |
| macOS (headless/CLI) | `DistrictSync-macos` | Command-line only — `chmod +x` before first run |

**First launch on macOS.** Because the macOS build is unsigned (see below), macOS will say it cannot check the app for malicious software. Open **System Settings › Privacy & Security**, scroll to the message about DistrictSync, and click **Open Anyway**. On macOS 15 and later that is the only route — the old Control-click → Open shortcut no longer works for unsigned apps.

**Signing.** The Windows installers and executable are code-signed by **myBlueprint Corp.** via Azure Trusted Signing, so Windows names the publisher instead of warning about an unknown one. SmartScreen builds download reputation separately, so a brand-new version can still show a warning for a while. The **macOS and Linux** builds are **not** signed — signing those needs an Apple Developer ID and notarization, which we do not have yet.

Verify any download against `SHA256SUMS.txt` (e.g. `sha256sum -c SHA256SUMS.txt`).

See the [SpacesEDU Help Centre article](https://help.spacesedu.com/en-ca/article/mx56qo) for setup basics.
