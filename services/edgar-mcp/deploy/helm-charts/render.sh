#!/bin/bash
# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00
# Local helper to quick-render the chart locally to see its output.
# The chart defaults leave out the settings the values schema demands, so this passes
# ci-values.yaml, the same file CI renders with.
helm template \
    edgar-mcp \
    edgar-mcp \
    --api-versions gateway.networking.k8s.io/v1,keda.sh/v1alpha1,monitoring.coreos.com/v1 \
    --namespace edgar-mcp \
    --values edgar-mcp/ci-values.yaml
