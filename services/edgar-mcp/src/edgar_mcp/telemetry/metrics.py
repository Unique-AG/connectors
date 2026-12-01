from mcp_observability import MetricNamespace

_SEC = MetricNamespace("edgar_mcp_sec")

SEC_REQUESTS = _SEC.counter(
    "requests_total",
    "Requests sent to the SEC, by kind of URL and HTTP status (0 for a transport error)",
    ["kind", "status"],
)
SEC_THROTTLED = _SEC.counter(
    "throttled_total",
    "Answers of 403 or 429 from the SEC, each of which pauses every request of the deployment",
    ["kind"],
)
SEC_PACER_WAIT = _SEC.histogram(
    "pacer_wait_seconds",
    "How long a request waited for its turn under the deployment's SEC budget",
    ["kind"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 15, 30, 60),
)
SEC_CACHE_LOOKUPS = _SEC.counter(
    "cache_lookups_total",
    "Lookups in the cache of SEC answers, by kind of URL and result (hit or miss)",
    ["kind", "result"],
)
SEC_SEARCH_FAILURES = _SEC.counter(
    "search_failures_total",
    "Full-text searches answered as unavailable: an SEC error or unreadable answer, no turn "
    "under this deployment's SEC budget, or the call's time ran out",
    [],
)

COMPANY_FACTS_LOADED = MetricNamespace("edgar_mcp_company_facts").gauge(
    "last_success_timestamp_seconds",
    "When the last load of the SEC's companyfacts.zip succeeded, as a Unix time; 0 before any",
    [],
)
