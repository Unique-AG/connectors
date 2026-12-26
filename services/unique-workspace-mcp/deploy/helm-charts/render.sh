#!/bin/bash
# mcp-scaffold-commit: 01cc17ed9456, timestamp: 2026-12-26T16:15:05+00:00
# Local helper to quick-render the chart locally to see its output.
helm template \
    unique-workspace-mcp \
    unique-workspace-mcp \
    --api-versions gateway.networking.k8s.io/v1,keda.sh/v1alpha1,monitoring.coreos.com/v1 \
    --namespace unique-workspace-mcp
