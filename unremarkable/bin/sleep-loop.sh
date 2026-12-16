#!/bin/sh
# tabloid sleep loop: runs on the tablet so it sleeps between refreshes.
#
# The tablet stays awake for AWAKE seconds after every EVERY-second boundary
# of local time (e.g. :00 and :30), so the computer can push a new image.
# The rest of the time it is in deep sleep ("mem"), drawing almost nothing.
# E-ink keeps showing the last image while it sleeps.
#
# Started by tabloid as a transient systemd unit (systemd-run), so it never
# survives a reboot: restarting the tablet always brings back the normal UI.
# Nothing here writes outside /home/root/tabloid, apart from the kernel's own
# runtime switches (/sys/class/rtc/rtc0/wakealarm, /sys/power/state).
# On the reMarkable 2 the suspend itself is requested from systemd instead
# (see deep_sleep() below), which is how xochitl does it.
#
# Files the computer may leave in DIR:
#   offset  the computer's UTC offset in seconds, so windows follow local time
#   busy    a push is in progress: don't sleep (ignored once 5 minutes old)
#   hold    stay awake until removed or 10 minutes old (maintenance; the clock daemon re-touches it)
#
# Pressing the power button wakes it early; it then stays awake for MANUAL
# seconds so the computer can reach it (e.g. `tabloid push` or `tablet restore`).

DIR=/home/root/tabloid
EVERY=${1:-1800}
AWAKE=${2:-180}
MANUAL=${3:-300}
RTC=/sys/class/rtc/rtc0/wakealarm

fresh() { [ -e "$1" ] && [ $(( $(date +%s) - $(stat -c %Y "$1") )) -lt 300 ]; }
held() { [ -e "$DIR/hold" ] && [ $(( $(date +%s) - $(stat -c %Y "$DIR/hold") )) -lt 600 ]; }

# Both forms return after waking. The reMarkable 2's Wi-Fi chip must be unbound
# before suspend and bound again after, or it stays dead until a reboot. Its
# firmware has a hook for that (/usr/lib/systemd/system-sleep/sleep-wifi.sh)
# which only runs when systemd does the suspend, so ask systemd there.
if grep -q "reMarkable 2" /sys/devices/soc0/machine 2>/dev/null; then
  deep_sleep() { systemctl start suspend.target; }
else
  deep_sleep() { echo mem > /sys/power/state; }
fi

while true; do
  now=$(date +%s)
  off=$(cat "$DIR/offset" 2>/dev/null || echo 0)
  into=$(( (now + off) % EVERY ))
  if held || fresh "$DIR/busy"; then
    sleep 10; continue
  fi
  if [ "$into" -lt "$AWAKE" ]; then  # inside the awake window: wait it out
    sleep $(( AWAKE - into )); continue
  fi
  wake=$(( EVERY - into ))
  echo 0 > "$RTC"
  echo "+$wake" > "$RTC"
  held || fresh "$DIR/busy" && continue  # a hold re-touched by the daemon, or a push
  target=$(( $(date +%s) + wake ))
  # Tell the user the truth before the screen freezes: draw "asleep"
  # ("sleeping" overflows the footer slot and is rejected at draw time)
  # into the footer (the clock daemon draws "awake" again on its next tick
  # after the wake). Best effort — a failed draw must not block the suspend.
  "$DIR/tabloid-clock" -dir "$DIR" -status asleep >/dev/null 2>&1 || true
  deep_sleep || sleep 30      # returns after waking (alarm or power button)
  if [ $(( target - $(date +%s) )) -gt 30 ]; then
    sleep "$MANUAL"             # woken early by the power button: stay reachable for a while
  else
    sleep 15                    # give Wi-Fi a moment before deciding again
  fi
done
