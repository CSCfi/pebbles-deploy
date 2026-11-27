#!/usr/bin/env bash
#
# Script that pulls given images on all schedulable k3s nodes labeled with role=user
# Failed pulls are listed at the end and make the exit status non-zero
#
# Requires working passwordless ssh to nodes
#

# bail out on any error, except a failed pull
set -e

images=$*
failed=()
nodes=$(oc get nodes -l role=user --field-selector spec.unschedulable=false -o name | sed -e 's|node/||g')

for image in $images; do
    for node in $nodes; do
        echo "pulling $image on $node"
        if ! ssh -q $node sudo /usr/local/bin/k3s crictl pull $image; then
            failed+=("$image on $node")
        fi
        echo
    done
done

if [ ${#failed[@]} -gt 0 ]; then
    echo "failed pulls:" >&2
    printf '  %s\n' "${failed[@]}" >&2
    exit 1
fi
