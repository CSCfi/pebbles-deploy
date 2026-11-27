#!/usr/bin/env bash
#
# Script that lists the tagged images present on k3s nodes, one per line and largest first, for
# feeding to k3s_pull_images_on_nodes.bash. Nodes are selected by label, role=user by default.
# Images known only by digest are not listed.
#
# Usage: k3s_list_images_on_nodes.bash [label-selector]
#
# Reads node status, where kubelet reports only the 50 largest images per node and at most
# 5 names per image
#

set -euo pipefail

selector=${1:-role=user}

# cordoned nodes are included on purpose: during a fleet update they hold the cache worth copying
oc get nodes -l "$selector" -o json \
    | jq -r --arg selector "$selector" '
        if .items == [] then "no nodes match selector \($selector)\n" | halt_error end
        | [.items[].status.images[]?
            | (.sizeBytes // 0) as $size
            | .names[]? | select(contains("@") | not)
            | {name: ., $size}]
        | group_by(.name) | map(max_by(.size)) | sort_by(-.size) | .[].name'
