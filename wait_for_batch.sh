#!/bin/bash
cd /home/ubuntu/trading-bot
while true; do
    out=$(venv/bin/python check_shadow_batch.py)
    echo "$(date): $out"
    if echo "$out" | grep -q "READY_FOR_REPORT"; then
        echo "Batch complete. Exiting."
        exit 0
    fi
    sleep 300 # Sleep for 5 minutes
done
