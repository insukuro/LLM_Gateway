import pytest

from scripts.measure import make_fragments, parse_memory, percentile


@pytest.mark.parametrize("kib", [1, 16, 64])
def test_fragments_have_exact_size(kib):
    fragments = make_fragments(kib * 1024)
    assert sum(len(f["text"].encode()) for f in fragments) == kib * 1024
    assert len(fragments) <= 25
    assert len({f["id"] for f in fragments}) == len(fragments)


def test_percentile_nearest_rank():
    values = [float(i) for i in range(100, 0, -1)]
    assert percentile(values, 0.50) == 50
    assert percentile(values, 0.95) == 95
    assert percentile([7.0], 0.95) == 7


def test_parse_memory():
    assert parse_memory("512MiB / 7.6GiB") == 512 * 1024**2
    assert parse_memory("1.5GiB / 7.6GiB") == int(1.5 * 1024**3)
