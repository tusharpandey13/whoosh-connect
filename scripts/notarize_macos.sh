#!/usr/bin/env bash
# Sign, notarize and staple the bundled macOS app (issue #5).
#
#   scripts/notarize_macos.sh path/to/whoosh-connect.app
#
# What the owner has to provide once, in the environment:
#   APPLE_TEAM_ID    10-character team id (Apple Developer account page)
#   APPLE_ID         the Apple ID email that owns the Developer Program membership
#   APPLE_PASSWORD   an app-specific password, NOT the account password
#                    (appleid.apple.com -> Sign-In and Security -> App-Specific Passwords)
#   SIGN_ID          the signing identity, e.g.
#                    "Developer ID Application: Tushar Pandey (ABCDE12345)"
#
# Optional: SIGN_KEYCHAIN, when the identity lives in a non-default keychain.
#
# This script never prints the password and never stores it. In CI the password
# comes from a repository secret; locally, export it in the shell you run this in.
set -euo pipefail

APP="${1:-}"
[ -n "$APP" ] || { echo "usage: $0 path/to/whoosh-connect.app" >&2; exit 2; }
[ -d "$APP" ] || { echo "not a directory: $APP" >&2; exit 2; }

: "${APPLE_TEAM_ID:?set APPLE_TEAM_ID}"
: "${APPLE_ID:?set APPLE_ID}"
: "${APPLE_PASSWORD:?set APPLE_PASSWORD (an app-specific password)}"
: "${SIGN_ID:?set SIGN_ID to your Developer ID Application identity}"

ENT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/packaging/entitlements.plist"
[ -f "$ENT" ] || { echo "missing $ENT" >&2; exit 2; }

KC_ARG=()
[ -n "${SIGN_KEYCHAIN:-}" ] && KC_ARG=(--keychain "$SIGN_KEYCHAIN")

step() { printf '\n== %s\n' "$1"; }

step "1/5 signing (inside out)"
# --deep is deprecated for signing but PyInstaller nests dylibs and frameworks;
# sign the bundles first, then the outer app, which is the order that survives.
find "$APP/Contents" -type d \( -name '*.framework' -o -name '*.app' \) -print0 2>/dev/null |
  while IFS= read -r -d '' bundle; do
    codesign --force --timestamp --options runtime \
      --entitlements "$ENT" --sign "$SIGN_ID" "${KC_ARG[@]}" "$bundle"
  done
codesign --force --timestamp --options runtime \
  --entitlements "$ENT" --sign "$SIGN_ID" "${KC_ARG[@]}" "$APP"

step "2/5 verifying the signature"
codesign --verify --strict --verbose=2 "$APP"

step "3/5 checking the entitlements survived"
ACTUAL="$(codesign -d --entitlements - --xml "$APP" 2>/dev/null | plutil -convert xml1 -o - - 2>/dev/null || true)"
for key in com.apple.security.device.bluetooth com.apple.security.network.server \
           com.apple.security.cs.allow-jit; do
  case "$ACTUAL" in
    *"$key"*) echo "  ok    $key" ;;
    *) echo "  MISSING $key - the app will fail at runtime, not at sign time" >&2; exit 1 ;;
  esac
done

step "4/5 notarizing (this waits, usually 1-10 minutes)"
ZIP="$(mktemp -d)/$(basename "$APP" .app).zip"
ditto -c -k --keepParent "$APP" "$ZIP"
xcrun notarytool submit "$ZIP" \
  --apple-id "$APPLE_ID" \
  --team-id "$APPLE_TEAM_ID" \
  --password "$APPLE_PASSWORD" \
  --wait

step "5/5 stapling and checking Gatekeeper"
xcrun stapler staple "$APP"
spctl -a -vvv -t exec "$APP"

printf '\nnotarized and stapled: %s\n' "$APP"
printf 'Now test it the way a stranger will: download it over the network\n'
printf '(a local copy keeps its quarantine-free state) and open it by double-click.\n'
