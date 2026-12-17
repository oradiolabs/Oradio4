# The device mounted on /media/oradio: partition, filesystem, the USB device with model, serial,
# size and USB speed, the usage and the number of songs MPD knows. One KEY=value per line.

PART=$(findmnt -n -o SOURCE -M /media/oradio)
echo "PARTITION=$PART"
echo "FSTYPE=$(findmnt -n -o FSTYPE -M /media/oradio)"
PARENT=$(lsblk -ndo PKNAME "$PART" 2>/dev/null)
[ -n "$PARENT" ] || exit 0
echo "DEVICE=/dev/$PARENT"
echo "TRAN=$(lsblk -ndo TRAN "/dev/$PARENT")"
echo "MODEL=$(lsblk -ndo MODEL "/dev/$PARENT" | sed 's/ *$//')"
echo "SERIAL=$(lsblk -ndo SERIAL "/dev/$PARENT" | sed 's/ *$//')"
echo "SIZE=$(lsblk -bndo SIZE "/dev/$PARENT")"
echo "USAGE=$(df -P /media/oradio | awk 'NR==2{print $5}')"
echo "MPD_SONGS=$(mpc stats 2>/dev/null | awk '/Songs:/{print $2}')"
# The USB speed sits in the sysfs directory of the USB device, a few levels above the disk
SYS=$(readlink -f "/sys/class/block/$PARENT/device")
while [ -n "$SYS" ] && [ "$SYS" != "/" ]; do
    if [ -f "$SYS/idVendor" ] && [ -f "$SYS/speed" ]; then echo "SPEED=$(cat "$SYS/speed")"; break; fi
    SYS=$(dirname "$SYS")
done
true
