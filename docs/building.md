# Building and signing the app

Two owner-only issues live here: [#5](https://github.com/tusharpandey13/whoosh-connect/issues/5)
(macOS signing) and [#16](https://github.com/tusharpandey13/whoosh-connect/issues/16) (Windows
antivirus). Both are about trust: a rider who has never used a terminal has to be able to double-click
something and have the operating system not accuse them of installing malware.

## Why this is a workflow and not a shell script

PyInstaller cannot cross-compile. A `.exe` has to be built on Windows, and a notarized `.app` has to be
signed on macOS with a certificate in a keychain. Neither can be produced from a Mac checkout by hand
without the owner exporting a certificate, importing it, and running the build themselves.

So the deliverable is CI: `.github/workflows/release-macos.yml` and
`.github/workflows/build-windows.yml`. The owner supplies five repository secrets and a tag; the
runners do the rest.

## macOS (#5)

Secrets: `MACOS_CERT_P12`, `MACOS_CERT_PASSWORD`, `APPLE_ID`, `APPLE_PASSWORD` (app-specific, not the
account password), `APPLE_TEAM_ID`. Run `scripts/notarize_macos.sh <app>` by hand if you want to do it
locally; the script is the same code the workflow runs.

The parts that bite:

- **Hardened runtime kills the app on launch** without the JIT entitlements in
  `packaging/entitlements.plist`. The symptom is a crash report and no window, which reads as a code
  bug, not a signing bug.
- **`--deep` is deprecated.** Sign nested frameworks first, then the outer bundle;
  `notarize_macos.sh` does that and then asserts the entitlements survived with
  `codesign -d --entitlements -`.
- **Test the quarantined path.** A build straight out of `dist/` has no quarantine attribute and will
  open even when notarization is broken. Download it over the network, or
  `xattr -w com.apple.quarantine 0081 <app>`, before believing it works.
- **Notarization needs the cert in the keychain of the machine that uploads.** In CI that is a
  throwaway keychain, created and deleted in the job.

Apple Developer Program membership is required (~$99/year). That is the part no code can do.

## Windows (#16)

Secrets: `WINDOWS_CERT_P12`, `WINDOWS_CERT_PASSWORD` (an OV or EV code-signing certificate), and
optionally `VT_API_KEY`.

The decisions, with reasons:

- **`--onedir`, not `--onefile`.** Onefile re-extracts every dependency into `%TEMP%` on every launch.
  That write-then-execute pattern is one of the things heuristic scanners are built to catch, and it
  is the single most reported PyInstaller false positive. Onedir ships a folder with the exe at the top;
  the installer from #15 puts a shortcut next to it.
- **Fill in the version resource.** `packaging/version_info.txt` gives the exe a company, a
  description and a real internal name. An unsigned, unnamed, description-less exe is what malware
  looks like.
- **Trim the bundle.** Every excluded module is code that cannot be mistaken for something else, and
  a smaller binary gets scanned less suspiciously.
- **Scan the artifact, do not guess.** The workflow hashes the exe, asks VirusTotal about that hash, and
  fails the job if any engine flags it. First run reports "not submitted yet" - upload once by hand,
  then the check is automatic from then on.
- **Signature is the real fix.** Nothing above replaces a code-signing certificate. Without it,
  SmartScreen shows "Windows protected your PC" with a "More info" link a non-technical rider will not
  find, and some AV products will still quarantine regardless of onedir. This is the one thing in #16
  that costs money and the only part that fully solves it.

## What is still unverified

Both workflows are written against an app bundle that does not exist yet (#1). They fail early and say
so (`packaging/pyinstaller.spec is missing - land #1 first`) rather than half-succeeding. Neither has
been run on a runner. The first real run is the test.
