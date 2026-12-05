#!/bin/sh
cur=$(amixer -c Dock sget PCM 2>/dev/null | sed -n 's/.*Playback \([0-9][0-9]*\).*/\1/p' | head -1)
if [ -n "$cur" ] && [ "$cur" != "99" ]; then
  amixer -c Dock sset PCM 100% unmute >/dev/null
fi
