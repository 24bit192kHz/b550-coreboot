#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Keep coreboot over clean restarts. Run as root on the board.
#   keep_coreboot.sh on       from coreboot, a clean restart or power off is followed by coreboot again
#   keep_coreboot.sh stock    stock BIOS next time, and until coreboot is started again
#   keep_coreboot.sh off      remove it
#   keep_coreboot.sh status
# The last step of a clean shutdown arms coreboot for ONE start. A hang, the reset button or a held power button
# never gets there, so all of them lead to the stock BIOS, and it stays until you start coreboot again.
# Nothing is written to the flash chip. The CMOS battery never has to come out.
set -euo pipefail
lib=/usr/local/lib/b550-coreboot; hook=/usr/lib/systemd/system-shutdown/b550-coreboot; flag=/run/b550-stock-next; menu=/run/b550-menu-next
[ "$(id -u)" = 0 ] || { echo "run this as root"; exit 1; }
[ "$(cat /sys/class/dmi/id/board_name)" = "B550 AORUS ELITE V2" ] || { echo "this is not the B550 AORUS ELITE V2"; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
case "${1:-}" in
on)
  install -D -m 644 "$here/b550_boot.py" $lib/b550_boot.py
  cat > $hook <<EOF
#!/bin/sh
# made by keep_coreboot.sh. systemd runs this after everything is stopped and unmounted.
case "\$1" in reboot|poweroff) ;; *) exit 0 ;; esac
[ "\$(cat /sys/class/dmi/id/bios_vendor)" = coreboot ] || exit 0
[ -e $flag ] && exit 0
[ -e $menu ] && uefi=uefi    # boot-menu: only the UEFI can show a picture
exec /usr/bin/python3 -I $lib/b550_boot.py once \$uefi
EOF
  chmod 755 $hook; rm -f $flag; echo "on: clean restarts keep coreboot" ;;
stock) touch $flag; python3 -I "$here/b550_boot.py" off; echo "the next start is the stock BIOS" ;;
off) rm -f $hook $flag $lib/b550_boot.py; [ ! -d $lib ] || rmdir $lib; echo "off" ;;
status) if [ -e $hook ]; then echo "on"; else echo "off"; fi; if [ -e $flag ]; then echo "but the next start is the stock BIOS"; fi ;;
*) sed -n '3,10s/^# \{0,1\}//p' "$0"; exit 1 ;;
esac
