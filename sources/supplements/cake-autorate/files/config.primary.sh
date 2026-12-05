#!/bin/bash
# Example only. Choose interfaces and rates for the selected SQM queue.
# This is a trusted administrator shell configuration; it is preserved on upgrade.
dl_if=ifb4wan
ul_if=wan
pinger_binary=fping
# Keep upstream defaults until the operator chooses a suitable profile.
debug=0
log_to_file=0
