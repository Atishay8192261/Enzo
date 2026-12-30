#!/bin/bash
# Pictures of both pages of System Settings with Enzo in them, from GitHub's Mac.
for p in Accessibility ScreenCapture; do
  open "x-apple.systempreferences:com.apple.preference.security?Privacy_$p"; sleep 7
  screencapture -x -t png /tmp/$p.png; sips -s format jpeg -s formatOptions 70 -Z 1400 /tmp/$p.png --out /tmp/$p.jpg >/dev/null
  base64 -i /tmp/$p.jpg | fold -w 4000 | sed "s/^/PIC$p /"
done
