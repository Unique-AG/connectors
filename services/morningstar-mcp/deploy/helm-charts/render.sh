#!/bin/bash
# mcp-scaffold-commit: f85551d102fc, timestamp: 2026-12-02T09:36:28+00:00
# Local helper to quick-render the chart locally to see its output. The CI values supply what
# the chart requires; pass more, such as -f my-overlay.yaml, as arguments.
cd "$(dirname "$0")" || exit 1
helm template \
    morningstar-mcp \
    morningstar-mcp \
    -f morningstar-mcp/ci-values.yaml \
    --api-versions gateway.networking.k8s.io/v1,keda.sh/v1alpha1,monitoring.coreos.com/v1 \
    --namespace morningstar-mcp \
    "$@"
