#!/bin/sh

OUTPUT="/tmp/gateway_resources.csv"

echo "uptime_s,pid,utime_ticks,stime_ticks,rss_kb,peak_rss_kb,virtual_kb,threads,voluntary_cs,involuntary_cs" > "$OUTPUT"

while true
do
    PID=$(pidof gateway | awk '{print $1}')

    if [ -n "$PID" ] && [ -r "/proc/$PID/status" ]; then

        UPTIME=$(awk '{print $1}' /proc/uptime)

        CPU=$(awk '{print $14","$15}' /proc/$PID/stat)

        MEMORY=$(awk '
            /^VmRSS:/ {rss=$2}
            /^VmHWM:/ {peak=$2}
            /^VmSize:/ {virt=$2}
            /^Threads:/ {threads=$2}
            /^voluntary_ctxt_switches:/ {v=$2}
            /^nonvoluntary_ctxt_switches:/ {nv=$2}
            END {
                print rss","peak","virt","threads","v","nv
            }
        ' /proc/$PID/status)

        echo "$UPTIME,$PID,$CPU,$MEMORY" >> "$OUTPUT"

    fi

    sleep 1
done
