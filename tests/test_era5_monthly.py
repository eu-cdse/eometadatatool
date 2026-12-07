from datetime import UTC
from pathlib import Path

import icechunk
import numpy as np
import orjson
import pytest
from fixtures.era5_store import write_era5_store

from eometadatatool.flags import configure_flags
from eometadatatool.metadata_extract import extract_metadata
from eometadatatool.stac.framework.utils import generate_product_uuid

_MONTH = 'era5_lh_europe_2026_11_2m_temperature'
_HREF = f's3://eodata/ERA5/era5_land_monthly/2m_temperature/2026/11/{_MONTH}.icechunk'
_EXAMPLE = (
    Path(__file__).parents[1]
    / 'eometadatatool/stac/era5-zarr/example'
    / f'{_MONTH}.icechunk.json'
)


def _write_store(
    root: Path, *, year: int = 2026, month: int = 11, attrs: dict | None = None
) -> Path:
    """Write a store with the grid and chunks of the published months."""
    path = (
        root
        / f'eodata/ERA5/era5_land_monthly/2m_temperature/{year:04d}/{month:02d}'
        / f'era5_lh_europe_{year:04d}_{month:02d}_2m_temperature.icechunk'
    )
    write_era5_store(
        path,
        latitude=np.linspace(90.0, 24.0, 661),
        longitude=np.linspace(-31.0, 65.0, 961),
        year=year,
        month=month,
        attrs=attrs,
        chunks=(12, 331, 481),
    )
    return path


def _written_at(path: Path) -> str:
    repo = icechunk.Repository.open(icechunk.local_filesystem_storage(str(path)))
    tip = next(iter(repo.ancestry(branch='main')))
    return tip.written_at.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def _serve_from(monkeypatch, store: Path) -> list[dict]:
    """Serve every S3 store from a local one and record how it was opened."""
    calls = []

    def s3_storage(**kwargs):
        calls.append(kwargs)
        return icechunk.local_filesystem_storage(str(store))

    monkeypatch.setattr(icechunk, 's3_storage', s3_storage)
    return calls


async def _render(scene: Path, **flags) -> dict:
    with configure_flags(**flags):
        result = await extract_metadata(
            [scene], fail_log='raise', write_to_return=True, out_pattern='{name}'
        )
    (item,) = next(iter(result.values()))
    return orjson.loads(orjson.dumps(item))


@pytest.fixture
def store(tmp_path):
    return _write_store(tmp_path)


async def test_monthly_item_from_store(store):
    monthly = await _render(store, hidden=True, extended_private_data=True)

    href = store.as_posix()
    props = monthly['properties']
    assert monthly['id'] == _MONTH
    assert monthly['collection'] == 'era5_land_hourly_2m_temperature_monthly_zarr'
    assert props['datetime'] == props['start_datetime'] == '2026-11-01T00:00:00Z'
    assert props['created'] == '2026-11-01T00:00:00Z'
    assert props['end_datetime'] == '2026-11-30T23:59:59.999999Z'
    assert props['updated'] == _written_at(store)
    assert props['cube:dimensions']['valid_time']['extent'] == [
        '2026-11-01T00:00:00Z',
        '2026-11-30T23:00:00Z',
    ]
    assert props['cube:variables']['t2m']['unit'] == 'K'
    assert props['auth:schemes'] == {'s3': {'type': 's3'}}
    assert tuple(props['storage:schemes']) == ('creodias-s3',)
    assert (
        props['storage:schemes']['creodias-s3']['platform']
        == 'https://s3.waw3-2.cloudferro.com'
    )
    assert props['_private']['product_uuid'] == generate_product_uuid(_MONTH)
    assert props['_private']['product_name'] == f'{_MONTH}.icechunk'
    assert props['_private']['source_path'] == href
    assert props['_private']['visible'] is False
    # The outermost grid cells reach past the pole, the footprint does not
    assert monthly['bbox'] == [-31.05, 23.95, 65.05, 89.9999999]
    assert [(link['rel'], link['href']) for link in monthly['links']] == [
        ('store', href)
    ]
    assert set(monthly['assets']) == {'zarr'}
    asset = monthly['assets']['zarr']
    assert asset['href'] == href
    assert asset['type'] == 'application/vnd.zarr+icechunk'
    assert asset['title'] == '2 metre temperature'
    assert asset['roles'] == ['data', 'virtual']
    assert asset['proj:shape'] == [661, 961]
    assert asset['data_type'] == 'float32'
    assert asset['nodata'] == 'nan'


async def test_monthly_item_on_object_storage(store, monkeypatch):
    calls = _serve_from(monkeypatch, store)

    monthly = await _render(Path(_HREF))

    assert calls[0]['endpoint_url'] == 'https://s3.waw3-2.cloudferro.com'
    assert calls[0]['anonymous'] is True
    assert monthly['properties']['_private']['source_path'] == _HREF
    assert [(link['rel'], link['href']) for link in monthly['links']] == [
        ('store', _HREF)
    ]
    asset = monthly['assets']['zarr']
    assert asset['href'] == _HREF
    assert asset['auth:refs'] == ['s3']
    assert asset['storage:refs'] == ['creodias-s3']
    assert 'alternate' not in asset


async def test_extract_matches_example(store, monkeypatch):
    _serve_from(monkeypatch, store)

    actual = await _render(Path(_HREF))

    expected = orjson.loads(_EXAMPLE.read_bytes())
    for data in (actual, expected):
        # The test store has its own commit time and the tool its own version
        data['properties'].pop('updated')
        data['properties']['processing:software'].pop('eometadatatool')
    assert actual == expected


async def test_trailing_slash_gives_the_same_item(store):
    assert await _render(Path(f'{store}/')) == await _render(store)


async def test_store_without_attributes(tmp_path):
    """Stores from builders before CFDS-499 have no variable attributes."""
    monthly = await _render(_write_store(tmp_path, attrs={}))

    assert monthly['assets']['zarr']['title'] == '2m_temperature'
    variable = monthly['properties']['cube:variables']['t2m']
    assert variable['description'] == '2m_temperature'
    assert 'unit' not in variable


async def test_leap_february(tmp_path):
    monthly = await _render(_write_store(tmp_path, year=2028, month=2))

    props = monthly['properties']
    assert monthly['id'] == 'era5_lh_europe_2028_02_2m_temperature'
    assert props['datetime'] == '2028-02-01T00:00:00Z'
    assert props['end_datetime'] == '2028-02-29T23:59:59.999999Z'
    assert props['cube:dimensions']['valid_time']['extent'][1] == (
        '2028-02-29T23:00:00Z'
    )
