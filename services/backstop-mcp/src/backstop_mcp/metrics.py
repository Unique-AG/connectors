from mcp_observability import MetricNamespace

# One layout for every duration here. The two `catalog_*_duration_seconds` histograms — demand
# and walk, see `CATALOG_GET_DURATION` below — are read as a pair: subtract their `_count`s and
# the difference is the requests a TTL would have removed. Comparing them bucket-for-bucket only
# means something if the buckets are identical.
#
# A catalog walk is not one HTTP call: activity tags and system users are small, but the
# custom-field schema is large — thousands of definitions and a multi-second walk (`page[limit]`
# is ignored on that endpoint, so the cost is server-side work in one request). Hence sub-second
# resolution for the short catalogs and headroom past 30s for the schema walk, which is the one
# this exists to size. A cache-served `get` lands in the first bucket by construction, which is
# the point — that is the latency a TTL buys. A single Backstop request and the wait for a
# per-user slot span the same range.
DURATION_BUCKETS = (
    0.001,
    0.005,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    20.0,
    30.0,
    60.0,
)

_backstop = MetricNamespace("backstop")
_catalog = MetricNamespace("catalog")

BACKSTOP_REQUESTS = _backstop.counter(
    "requests_total",
    "Upstream Backstop API requests, by method/outcome.",
    ["method", "route", "status"],
)
BACKSTOP_REQUEST_DURATION = _backstop.histogram(
    "request_duration_seconds",
    "Wall-clock duration of a single upstream Backstop API request.",
    ["method", "route"],
    buckets=DURATION_BUCKETS,
)
BACKSTOP_RATE_LIMITED = _backstop.counter(
    "rate_limited_total",
    "Backstop 429 responses, by classified limit kind and whether we retried.",
    ["limit_kind", "retried"],
)
BACKSTOP_CONCURRENCY_WAIT = _backstop.histogram(
    "concurrency_wait_seconds",
    "Time spent waiting on the per-user concurrency gate before a request ran.",
    ["route"],
    buckets=DURATION_BUCKETS,
)
# Alert when Backstop starts ignoring a search filter it accepted, and the evidence to take to
# Backstop support when it does (which endpoint, which filter, how often).
BACKSTOP_FILTER_IGNORED = _backstop.counter(
    "filter_ignored_total",
    (
        "Search responses whose rows show Backstop ignored a filter it accepted. "
        "Labels: endpoint, filter."
    ),
    ["endpoint", "filter"],
)
CUSTOM_FIELD_SCHEMA_LOADS = MetricNamespace("custom_field").counter(
    "schema_loads_total",
    "Custom-field schema loads, by source (backstop refresh, stale reuse).",
    ["source"],
)
# The demand half of the pair. Every `CachedValue.get` records here exactly once, whatever
# answered it, so `_count` is the question "how many walks would there be with no cache at all?"
# — and `served` says what each caller actually got: its own walk (`backstop`), another caller's
# in-flight walk (`coalesced`), a TTL hit (`cache`), the previous value after a failed refresh
# (`stale`), or nothing (`error` / `cancelled`). The duration is caller-visible latency, lock and
# coalescing wait included, which is what a tool call actually pays.
CATALOG_GET_DURATION = _catalog.histogram(
    "get_duration_seconds",
    (
        "Wall-clock duration of one `CachedValue.get`, by catalog and what served it. "
        "`_count` is total demand — the walks there would be with no cache and no coalescing."
    ),
    ["catalog", "served"],
    buckets=DURATION_BUCKETS,
)
# The walk half. `catalog_get_duration_seconds_count - catalog_fetch_duration_seconds_count` is
# the requests already avoided; splitting the former by `served` says which mechanism avoided
# them.
CATALOG_FETCH_DURATION = _catalog.histogram(
    "fetch_duration_seconds",
    (
        "Wall-clock duration of one `CachedValue` fetch, by catalog and outcome. `_count` is "
        "how often Backstop was actually walked, however many callers were served from it."
    ),
    ["catalog", "outcome"],
    buckets=DURATION_BUCKETS,
)
