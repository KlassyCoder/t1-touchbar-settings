#!/bin/bash
# Build the t1-touchbar-settings .deb (t1bridge-ubuntu local-deb model:
# apt install ./file.deb, no PPA, stack debs stay separate).
#
# Usage: packaging/build-deb.sh [version]
# Version defaults to the meson project version.
set -eu
cd "$(dirname "$0")/.."
REPO=$PWD

VER=${1:-$(grep -oP "version: '\K[0-9][^']*" meson.build | head -1)}
[ -n "$VER" ] || { echo "no version found" >&2; exit 1; }

ROOT=$REPO/build/deb-root
DIST=$REPO/dist
rm -rf "$ROOT" "$DIST"
mkdir -p "$ROOT" "$DIST"

# --- build + install into the root with a /usr prefix ---
if [ ! -f builddir-deb/build.ninja ]; then
    meson setup builddir-deb --prefix=/usr
fi
meson compile -C builddir-deb
DESTDIR="$ROOT" meson install -C builddir-deb

# --- Debian layout fixes ---
# python: site-packages -> dist-packages/t1touchbar (what Debian python3
# puts on sys.path, with the package directory intact)
PYVER=$(ls "$ROOT/usr/lib" | grep -oP '^python3\.\d+' | head -1)
if [ -n "$PYVER" ] && [ -d "$ROOT/usr/lib/$PYVER/site-packages/t1touchbar" ]; then
    mkdir -p "$ROOT/usr/lib/python3/dist-packages"
    rm -rf "$ROOT/usr/lib/python3/dist-packages/t1touchbar"
    mv "$ROOT/usr/lib/$PYVER/site-packages/t1touchbar" \
       "$ROOT/usr/lib/python3/dist-packages/t1touchbar"
    rm -rf "$ROOT/usr/lib/$PYVER"
fi
# helper: multiarch -> plain /usr/lib (repair.py resolves both, plain is simpler)
if [ -d "$ROOT/usr/lib/x86_64-linux-gnu/t1-touchbar-settings" ]; then
    mv "$ROOT/usr/lib/x86_64-linux-gnu/t1-touchbar-settings" \
       "$ROOT/usr/lib/"
    rm -rf "$ROOT/usr/lib/x86_64-linux-gnu"
fi

# --- DEBIAN ---
mkdir -p "$ROOT/DEBIAN"
cat > "$ROOT/DEBIAN/control" <<EOF
Package: t1-touchbar-settings
Version: $VER
Architecture: amd64
Maintainer: Corey Klass <klassycoder@coreyklass.com>
Depends: python3, python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, libglib2.0-bin, fprintd
Section: utils
Priority: optional
Installed-Size: $(du -sk "$ROOT" | cut -f1)
Description: Touch ID and Touch Bar settings for Apple T1 iBridge Macs
 GTK4 settings app for the T1Bridge stack on MacBookPro13,x/14,x/15,x:
 fingerprint list/enroll/delete via fprintd, polkit-gated repair actions
 (mirror sync, catacomb restore, keybag repair, wipe-and-re-enroll),
 Touch Bar service health and recovery actions, and a battery charge limit.
Homepage: https://github.com/KlassyCoder/t1-touchbar-settings
EOF

cat > "$ROOT/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ -d /usr/share/glib-2.0/schemas ]; then
    glib-compile-schemas /usr/share/glib-2.0/schemas || true
fi
[ ! -d /run/systemd/system ] || systemctl daemon-reload || true
# polkit rules in /etc/polkit-1/rules.d are picked up without a reload.
exit 0
EOF
chmod 755 "$ROOT/DEBIAN/postinst"

cat > "$ROOT/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = remove ] || [ "$1" = upgrade ] || [ "$1" = failed-upgrade ]; then
    if [ -d /usr/share/glib-2.0/schemas ]; then
        glib-compile-schemas /usr/share/glib-2.0/schemas || true
    fi
fi
exit 0
EOF
chmod 755 "$ROOT/DEBIAN/postrm"

# conffile: local edits to the polkit rule survive upgrades
echo "/etc/polkit-1/rules.d/49-t1-touchbar-settings.rules" \
    > "$ROOT/DEBIAN/conffiles"

DEB="$DIST/t1-touchbar-settings_${VER}_amd64.deb"
dpkg-deb --build --root-owner-group "$ROOT" "$DEB"
echo "built: $DEB"
dpkg-deb --info "$DEB" | head -12