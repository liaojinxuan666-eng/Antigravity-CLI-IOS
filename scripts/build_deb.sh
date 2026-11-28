#!/usr/bin/env bash
set -euo pipefail

BIN_PATH="$1"
VERSION="$2"
FLAVOR="$3"     # rootless or rootful
OUT_DIR="$4"

if [[ "$FLAVOR" == "rootless" ]]; then
    ARCH="iphoneos-arm64"
    PREFIX="/var/jb"
    SH_PATH="/var/jb/bin/sh"
    CERT_PATH="/var/jb/etc/ssl/certs/cacert.pem"
    PKG_SUFFIX="rootless"
elif [[ "$FLAVOR" == "rootful" ]]; then
    ARCH="iphoneos-arm"
    PREFIX=""
    SH_PATH="/bin/sh"
    CERT_PATH="/etc/ssl/certs/cacert.pem"
    PKG_SUFFIX="rootful"
else
    echo "Unknown flavor: $FLAVOR (expected rootless or rootful)" >&2
    exit 1
fi

STAGE="$(mktemp -d)"; chmod 0755 "$STAGE"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/DEBIAN" \
         "$STAGE${PREFIX}/usr/local/libexec" \
         "$STAGE${PREFIX}/usr/local/bin"

cp "$BIN_PATH" "$STAGE${PREFIX}/usr/local/libexec/agy.bin"
chmod 0755 "$STAGE${PREFIX}/usr/local/libexec/agy.bin"

cat << WRAPPER > "$STAGE${PREFIX}/usr/local/bin/agy"
#!${SH_PATH}
export SSH_CONNECTION="\${SSH_CONNECTION:-127.0.0.1 12345 127.0.0.1 22}"
[ -f "${CERT_PATH}" ] && export SSL_CERT_FILE="${CERT_PATH}"
export GOMEMLIMIT="\${GOMEMLIMIT:-384MiB}"
export TERM="\${TERM:-xterm-256color}"
exec "${PREFIX}/usr/local/libexec/agy.bin" "\$@"
WRAPPER
chmod 0755 "$STAGE${PREFIX}/usr/local/bin/agy"

INSTALLED_SIZE="$(du -sk "$STAGE${PREFIX}" | awk '{print $1}')"

cat << CONTROL > "$STAGE/DEBIAN/control"
Package: com.community.antigravity-cli
Name: Antigravity CLI (agy)
Version: ${VERSION}
Architecture: ${ARCH}
Maintainer: Antigravity iOS Community
Section: Development
Priority: optional
Installed-Size: ${INSTALLED_SIZE}
Description: Google Antigravity CLI (agy) ported to jailbroken iOS (${FLAVOR}, A12+ compatible).
 Statically retargeted from macOS arm64 to iOS with ARMv8.0-A instruction compatibility
 (LDAPUR/STLUR, SB, UDOT/SDOT). Run 'agy' in Terminal to sign in via browser OAuth or GEMINI_API_KEY.
CONTROL

cat << POSTINST > "$STAGE/DEBIAN/postinst"
#!${SH_PATH}
chmod 0755 "${PREFIX}/usr/local/libexec/agy.bin" "${PREFIX}/usr/local/bin/agy"
echo "Antigravity CLI ${VERSION} installed. Run 'agy' in your terminal."
exit 0
POSTINST
chmod 0755 "$STAGE/DEBIAN/postinst"

mkdir -p "$OUT_DIR"
DEB_FILE="${OUT_DIR}/antigravity-cli_${VERSION}_${ARCH}_${PKG_SUFFIX}.deb"
dpkg-deb --root-owner-group -Zxz -b "$STAGE" "$DEB_FILE"
echo "[OK] Built $DEB_FILE"
