# The read test of the stick DEV: BLOCKS blocks of BLOCK_MB MB spread evenly over the stick, each
# read with dd (O_DIRECT, 4 MiB at a time, COUNT per block) within PER_BLOCK seconds. Prints
# BLOCK=, dd's progress, RC= per block and KLAAR at the end; FOUT= when it cannot start.
export LC_ALL=C
SIZE=$(sudo -n blockdev --getsize64 "$DEV") || { echo "FOUT=blockdev"; exit 0; }
TOTAL=$((SIZE / 4194304))
[ "$TOTAL" -ge $((COUNT * BLOCKS)) ] || { echo "FOUT=stick kleiner dan $((BLOCK_MB * BLOCKS)) MB"; exit 0; }
STEPS=$((BLOCKS > 1 ? BLOCKS - 1 : 1))
for I in $(seq 0 $((BLOCKS - 1))); do
    OFFSET=$(( (TOTAL - COUNT) * I / STEPS ))
    echo "BLOCK=$I"
    sudo -n timeout "$PER_BLOCK" dd if="$DEV" of=/dev/null bs=4M count="$COUNT" skip=$OFFSET iflag=direct,fullblock status=progress 2>&1
    echo "RC=$?"
done
echo "KLAAR"
