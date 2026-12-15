#!/bin/bash
# mcp-scaffold-commit: 864b9d82174c, timestamp: 2026-12-11T06:55:16+00:00
# Local helper to quick-render the chart locally to see its output.
helm template \
    referrals-mcp \
    referrals-mcp \
    --values referrals-mcp/ci-values.yaml \
    --api-versions gateway.networking.k8s.io/v1,keda.sh/v1alpha1,monitoring.coreos.com/v1 \
    --namespace referrals-mcp
