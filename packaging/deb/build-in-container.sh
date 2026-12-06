#!/bin/sh
# Runs INSIDE the builder container (see build.sh). Produces /out/logi-tune-ubuntu_<version>-<rev>_amd64.deb
set -eu
APP=/usr/lib/logi-tune-ubuntu
VERSION=${VERSION:-$(sed -n 's/^version = "\(.*\)"/\1/p' /src/pyproject.toml | head -1)}
REV=${REV:-1}
PKG=/build/pkg
NAME=logi-tune-ubuntu
DEB="${NAME}_${VERSION}-${REV}_amd64.deb"

rm -rf /build && mkdir -p /build/src "$PKG" && cp -a /src/. /build/src/ && cd /build/src

echo "== frontend"
npm --prefix frontend ci --silent
npm --prefix frontend run build >/dev/null

echo "== bundled Python 3.12 + dependencies at their final path ($APP)"
export UV_PYTHON_INSTALL_DIR="$APP/python" UV_PYTHON_PREFERENCE=only-managed UV_PYTHON_DOWNLOADS=automatic
uv python install 3.12
UV_PROJECT_ENVIRONMENT="$APP/venv" uv sync --locked --no-dev --no-install-project --python 3.12 --compile-bytecode

echo "== assemble package tree"
mkdir -p "$PKG$APP/install" "$PKG$APP/desktop" "$PKG$APP/frontend"
cp -a "$APP/python" "$APP/venv" "$PKG$APP/"
cp -a backend "$PKG$APP/backend"
cp desktop/main.py desktop/tray.py "$PKG$APP/desktop/"
cp -a docs "$PKG$APP/docs"
# the GitHub Pages site is not part of the application
rm -f "$PKG$APP/docs/index.html" "$PKG$APP/docs/robots.txt" "$PKG$APP/docs/sitemap.xml" "$PKG$APP/docs/.nojekyll"
rm -rf "$PKG$APP/docs/screenshots"
cp -a frontend/dist "$PKG$APP/frontend/dist"
install -m755 install/logi-dock-pcm.sh "$PKG$APP/install/logi-dock-pcm.sh"
# trim parts of the bundled interpreter the service never uses
PYHOME=$(ls -d "$PKG$APP"/python/cpython-3.12.*-linux-x86_64-gnu | head -1)
[ -d "$PYHOME/lib" ] || { echo "bundled Python not found" >&2; exit 1; }
rm -rf "$PYHOME"/lib/python3.12/test "$PYHOME"/lib/python3.12/idlelib "$PYHOME"/lib/python3.12/tkinter \
    "$PYHOME"/lib/python3.12/turtledemo "$PYHOME"/lib/python3.12/turtle.py "$PYHOME"/lib/python3.12/ensurepip \
    "$PYHOME"/lib/tcl* "$PYHOME"/lib/tk* "$PYHOME"/lib/libtcl* "$PYHOME"/lib/libtk* "$PYHOME"/lib/itcl* "$PYHOME"/lib/thread* \
    "$PYHOME"/share "$PYHOME"/bin/idle* "$PYHOME"/bin/pydoc* 
rm -f "$PYHOME"/lib/python3.12/lib-dynload/_tkinter*
find "$PKG$APP" -name __pycache__ -path "*/backend/*" -prune -exec rm -rf {} + 2>/dev/null || true
find "$PKG$APP/backend" -name tests -prune -exec rm -rf {} + 2>/dev/null || true
"$APP/venv/bin/python" -m compileall -q -d "$APP/backend" "$PKG$APP/backend"
find "$PKG$APP" -type d -exec chmod 755 {} +
find "$PKG$APP/backend" "$PKG$APP/desktop" "$PKG$APP/docs" "$PKG$APP/frontend" -type f -exec chmod 644 {} +

install -d "$PKG/usr/lib/systemd/user" "$PKG/usr/share/applications" "$PKG/usr/lib/udev/rules.d" \
    "$PKG/usr/share/wireplumber/wireplumber.conf.d" "$PKG/usr/share/doc/$NAME"
for unit in logi-tune-ubuntu.service; do
    # the repository layout uses @APP_DIR@/.venv, the package ships the environment as $APP/venv
    sed "s#@APP_DIR@/\.venv#$APP/venv#g; s#@APP_DIR@#$APP#g" "install/$unit.in" > "$PKG/usr/lib/systemd/user/$unit"
done
install -m644 install/logi-dock-pcm.timer "$PKG/usr/lib/systemd/user/logi-dock-pcm.timer"
# the repository's unit points at ~/.local/bin; the package ships the script under $APP
sed "s#%h/.local/bin/logi-dock-pcm.sh#$APP/install/logi-dock-pcm.sh#" install/logi-dock-pcm.service \
    > "$PKG/usr/lib/systemd/user/logi-dock-pcm.service"
sed "s#@APP_DIR@#$APP#g" install/logi-tune-ubuntu.desktop.in > "$PKG/usr/share/applications/logi-tune-ubuntu.desktop"
install -m644 install/70-logi-tune-ubuntu.rules "$PKG/usr/lib/udev/rules.d/70-logi-tune-ubuntu.rules"
install -m644 install/wireplumber/logi-dock.conf "$PKG/usr/share/wireplumber/wireplumber.conf.d/logi-dock.conf"
chmod 644 "$PKG"/usr/lib/systemd/user/* "$PKG/usr/share/applications/logi-tune-ubuntu.desktop"

echo "== sanity: unit ExecStart target exists"
EXEC=$(sed -n 's/^ExecStart=\([^ ]*\) .*/\1/p' "$PKG/usr/lib/systemd/user/logi-tune-ubuntu.service")
[ -x "$PKG$EXEC" ] || [ -L "$PKG$EXEC" ] || { echo "ExecStart target $EXEC missing from the package" >&2; exit 1; }

echo "== docs"
install -m644 README.md "$PKG/usr/share/doc/$NAME/README.md"
install -m644 README.uk.md "$PKG/usr/share/doc/$NAME/README.uk.md"
install -m644 CHANGELOG.md "$PKG/usr/share/doc/$NAME/CHANGELOG.md"
DATE=$(date -R)
printf '%s (%s-%s) unstable; urgency=medium\n\n  * Release %s. See CHANGELOG.md for details.\n\n -- Logitech Panel maintainers <noreply@users.noreply.github.com>  %s\n' \
    "$NAME" "$VERSION" "$REV" "$VERSION" "$DATE" | gzip -9n > "$PKG/usr/share/doc/$NAME/changelog.Debian.gz"
cat > "$PKG/usr/share/doc/$NAME/copyright" <<'COPY'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: logi-tune-ubuntu
Source: https://github.com/makshc2/logi-tune-ubuntu

Files: *
Copyright: the logi-tune-ubuntu authors
License: GPL-3
 This program is free software: you can redistribute it and/or modify it under
 the terms of the GNU General Public License version 3 as published by the
 Free Software Foundation.
 .
 On Debian and Ubuntu systems the full text of the GNU General Public License
 version 3 is in /usr/share/common-licenses/GPL-3.

Comment: The package bundles a private Python runtime (python-build-standalone)
 and Python libraries (FastAPI, Starlette, Pydantic, Uvicorn and their
 dependencies) under /usr/lib/logi-tune-ubuntu/python and .../venv. They keep
 their own licenses (MIT, BSD, Apache-2.0, PSF); see the *.dist-info/ directories.
 Unofficial project, not affiliated with Logitech.
COPY
chmod 644 "$PKG/usr/share/doc/$NAME"/*

echo "== DEBIAN control + maintainer scripts"
mkdir -p "$PKG/DEBIAN"
SIZE=$(du -sk "$PKG" | cut -f1)
cat > "$PKG/DEBIAN/control" <<CTRL
Package: $NAME
Version: $VERSION-$REV
Section: utils
Priority: optional
Architecture: amd64
Installed-Size: $SIZE
Maintainer: Logitech Panel maintainers <noreply@users.noreply.github.com>
Homepage: https://github.com/makshc2/logi-tune-ubuntu
Depends: libc6, python3, python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1, gir1.2-secret-1, systemd, pipewire-bin, wireplumber, alsa-utils, libgtk-3-bin, xdg-utils, libglib2.0-bin, gstreamer1.0-tools, gstreamer1.0-pipewire, gstreamer1.0-plugins-base, gstreamer1.0-plugins-good
Recommends: gir1.2-ayatanaappindicator3-0.1
Description: Unofficial control panel for Logitech devices (Logi Dock, C920, MX Master 3S, MX Keys S)
 A local panel for Logitech hardware on Ubuntu/GNOME that talks to the devices
 directly (HID++, vendor HID, V4L2, PipeWire); no Logitech software or cloud is
 needed. A user systemd service serves the panel on 127.0.0.1:8765 and a GTK
 window shows it. Not affiliated with, endorsed by or sponsored by Logitech.
 .
 The package also installs a udev rule granting the active session access to
 the supported devices and /dev/uinput, and a workaround for the quiet Logi Dock
 speaker (PCM timer and a WirePlumber 0.5 rule; the rule has no effect on
 WirePlumber 0.4, e.g. Ubuntu 24.04).
CTRL
cat > "$PKG/DEBIAN/postinst" <<'POST'
#!/bin/sh
set -e
if [ "$1" = configure ]; then
    if command -v systemctl >/dev/null 2>&1; then
        # enable for every user from their next login
        systemctl --global enable logi-tune-ubuntu.service logi-dock-pcm.timer >/dev/null 2>&1 || true
        # and (re)start now for users that are logged in
        if command -v loginctl >/dev/null 2>&1; then
            for uid in $(loginctl list-users --no-legend 2>/dev/null | awk '{print $1}'); do
                [ "$uid" -ge 1000 ] 2>/dev/null || continue
                for action in daemon-reload "restart logi-tune-ubuntu.service" "start logi-dock-pcm.timer"; do
                    # shellcheck disable=SC2086
                    systemctl --user --machine="${uid}@.host" $action >/dev/null 2>&1 || true
                done
            done
        fi
    fi
    if command -v udevadm >/dev/null 2>&1; then
        udevadm control --reload-rules >/dev/null 2>&1 || true
        udevadm trigger --subsystem-match=hidraw --subsystem-match=video4linux --subsystem-match=misc --action=change >/dev/null 2>&1 || true
    fi
fi
exit 0
POST
cat > "$PKG/DEBIAN/prerm" <<'PRERM'
#!/bin/sh
set -e
case "$1" in
    remove|deconfigure)
        if command -v systemctl >/dev/null 2>&1; then
            if command -v loginctl >/dev/null 2>&1; then
                for uid in $(loginctl list-users --no-legend 2>/dev/null | awk '{print $1}'); do
                    [ "$uid" -ge 1000 ] 2>/dev/null || continue
                    systemctl --user --machine="${uid}@.host" stop logi-tune-ubuntu.service logi-dock-pcm.timer >/dev/null 2>&1 || true
                done
            fi
            systemctl --global disable logi-tune-ubuntu.service logi-dock-pcm.timer >/dev/null 2>&1 || true
        fi
        ;;
esac
exit 0
PRERM
cat > "$PKG/DEBIAN/postrm" <<'POSTRM'
#!/bin/sh
set -e
case "$1" in
    remove|purge)
        if command -v udevadm >/dev/null 2>&1; then udevadm control --reload-rules >/dev/null 2>&1 || true; fi
        # user settings (~/.local/state/logi-tune-ubuntu, ~/.config/logi-tune-ubuntu) are never touched
        ;;
esac
exit 0
POSTRM
chmod 755 "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/prerm" "$PKG/DEBIAN/postrm"

echo "== build"
mkdir -p /out
dpkg-deb --root-owner-group -Zxz --build "$PKG" "/out/$DEB" >/dev/null
echo "== lintian (informational)"
lintian --no-tag-display-limit -I "/out/$DEB" 2>&1 | grep -vE "^N:" | head -40 || true
[ -z "${HOST_UID:-}" ] || chown "$HOST_UID:${HOST_GID:-$HOST_UID}" "/out/$DEB"
dpkg-deb -I "/out/$DEB" | sed -n 1,6p
ls -lh "/out/$DEB"
