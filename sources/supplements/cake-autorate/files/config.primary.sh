#!/bin/bash
# Example only. Choose interfaces and rates for the selected SQM queue.
# This is a trusted administrator shell configuration; it is preserved on upgrade.
dl_if=ifb4wan
ul_if=wan
pinger_binary=fping
# Example defaults: adaptive starting point, not a fixed throughput ceiling.
# Set explicit min/max to suit your link and validate the router's SQM interface.
base_dl_shaper_rate_kbps=25000
base_ul_shaper_rate_kbps=25000
# Retain bounded, RAM-backed evidence for health checks and Router Monitor.
enable_sleep_function=0
output_summary_stats=1
output_cake_changes=1
log_to_file=1
log_file_max_time_mins=10
log_file_max_size_KB=256
debug=0
