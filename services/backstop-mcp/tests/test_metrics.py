"""What `/metrics` serves for backstop-mcp's own metrics.

`catalog_get_duration_seconds` (demand) and `catalog_fetch_duration_seconds` (walks) are read
together: subtracting their `_count`s gives the requests caching and coalescing already remove,
and comparing their buckets gives the latency a TTL would buy. Both only mean something if the
two agree bucket-for-bucket, which is why one layout defines them. That is what this asserts —
the numbers themselves are a judgement call, their being *identical* is a contract.

The names and labels are what the chart's alert and the operator docs query, so they are pinned
too. `test_retry.py` pins the rate-limit counter's labels.
"""

from mcp_observability import REGISTRY, metrics_text

from backstop_mcp.metrics import (
    BACKSTOP_CONCURRENCY_WAIT,
    BACKSTOP_FILTER_IGNORED,
    BACKSTOP_REQUEST_DURATION,
    BACKSTOP_REQUESTS,
    CATALOG_FETCH_DURATION,
    CATALOG_GET_DURATION,
    CUSTOM_FIELD_SCHEMA_LOADS,
)

_CATALOG_HISTOGRAMS = ("catalog_get_duration_seconds", "catalog_fetch_duration_seconds")


def _bucket_bounds(name: str) -> tuple[float, ...]:
    """The finite bucket bounds `/metrics` serves for histogram `name`."""
    (metric,) = [metric for metric in REGISTRY.collect() if metric.name == name]
    return tuple(
        sorted(
            {
                float(sample.labels["le"])
                for sample in metric.samples
                if sample.name.endswith("_bucket") and sample.labels["le"] != "+Inf"
            }
        )
    )


def _bucket_count(le: str, labels: dict[str, str]) -> float:
    """The cumulative count of `backstop_request_duration_seconds` at bound `le` for `labels`."""
    value = REGISTRY.get_sample_value(
        "backstop_request_duration_seconds_bucket", {**labels, "le": le}
    )
    return value or 0.0


class TestCatalogBuckets:
    def test_both_catalog_histograms_have_the_same_buckets(self) -> None:
        CATALOG_GET_DURATION.labels(catalog="activity-tag", served="cache").observe(0.4)
        CATALOG_FETCH_DURATION.labels(catalog="activity-tag", outcome="ok").observe(0.4)

        bounds = {name: _bucket_bounds(name) for name in _CATALOG_HISTOGRAMS}

        assert len(set(bounds.values())) == 1

    def test_the_buckets_resolve_a_cache_hit_and_a_slow_walk_alike(self) -> None:
        """One list has to cover both halves of the pair, which span very different scales.

        A cache-served `get` is microseconds; the custom-field schema walk is many pages. With
        boundaries for only one of those, the other collapses into a single bucket and the
        comparison the pair exists for says nothing.
        """
        CATALOG_GET_DURATION.labels(catalog="activity-tag", served="cache").observe(0.4)

        bounds = _bucket_bounds("catalog_get_duration_seconds")

        assert min(bounds) <= 0.001
        assert max(bounds) >= 30.0

    def test_every_backstop_duration_has_the_catalog_buckets(self) -> None:
        CATALOG_GET_DURATION.labels(catalog="activity-tag", served="cache").observe(0.4)
        BACKSTOP_REQUEST_DURATION.labels(method="GET", route="/timed").observe(0.4)
        BACKSTOP_CONCURRENCY_WAIT.labels(route="/timed").observe(0.4)

        catalog = _bucket_bounds("catalog_get_duration_seconds")

        assert _bucket_bounds("backstop_request_duration_seconds") == catalog
        assert _bucket_bounds("backstop_concurrency_wait_seconds") == catalog

    def test_a_one_second_request_lands_in_the_one_second_bucket(self) -> None:
        """Not in the first bucket of all, as with OTel's millisecond-shaped defaults."""
        labels = {"method": "GET", "route": "/placed"}
        before = {le: _bucket_count(le, labels) for le in ("0.5", "1.0")}

        BACKSTOP_REQUEST_DURATION.labels(**labels).observe(1.0)

        assert _bucket_count("0.5", labels) == before["0.5"]
        assert _bucket_count("1.0", labels) == before["1.0"] + 1


class TestServedNamesAndLabels:
    def test_every_backstop_metric_is_served_under_its_name_and_labels(self) -> None:
        BACKSTOP_REQUESTS.labels(method="GET", route="/people", status=200).inc()
        BACKSTOP_REQUEST_DURATION.labels(method="GET", route="/people").observe(0.3)
        BACKSTOP_CONCURRENCY_WAIT.labels(route="/people").observe(0.01)
        BACKSTOP_FILTER_IGNORED.labels(endpoint="entity-activities", filter="tag").inc()
        CUSTOM_FIELD_SCHEMA_LOADS.labels(source="backstop").inc()

        served = metrics_text().decode()

        for series in (
            'backstop_requests_total{method="GET",route="/people",status="200"}',
            'backstop_request_duration_seconds_count{method="GET",route="/people"}',
            'backstop_concurrency_wait_seconds_count{route="/people"}',
            'backstop_filter_ignored_total{endpoint="entity-activities",filter="tag"}',
            'custom_field_schema_loads_total{source="backstop"}',
        ):
            assert series in served, series
