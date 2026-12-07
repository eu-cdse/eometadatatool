import math
from pathlib import Path

import icechunk
import numpy as np
import pytest
from fixtures.era5_store import write_era5_store

from eometadatatool.metafile_loader import extract_from_icechunk


def _write_store(path: Path, *, attrs: dict | None = None) -> str:
    return write_era5_store(
        path,
        latitude=np.linspace(24.0, 90.0, 3),
        longitude=np.linspace(-31.0, 65.0, 4),
        attrs=attrs,
    )


@pytest.fixture
def store(tmp_path):
    path = tmp_path / 'era5_lh_europe_2026_11_2m_temperature.icechunk'
    return path, _write_store(path)


def _record_s3_storage(monkeypatch, *storages):
    calls = []
    results = iter(storages)

    def s3_storage(**kwargs):
        calls.append(kwargs)
        return next(results)

    monkeypatch.setattr(icechunk, 's3_storage', s3_storage)
    return calls


def test_reads_local_store(store):
    path, snapshot_id = store

    result = extract_from_icechunk(path)

    assert result['dimensions']['latitude']['values'] == (24.0, 90.0)
    assert result['dimensions']['latitude']['size'] == 3
    assert result['dimensions']['longitude']['values'] == (-31.0, 65.0)
    t2m = result['variables']['t2m']
    assert t2m['dimensions'] == ['valid_time', 'latitude', 'longitude']
    assert t2m['dtype'] == np.float32
    assert t2m['long_name'] == '2 metre temperature'
    assert t2m['units'] == 'K'
    assert math.isnan(t2m['nodata'])
    assert result['snapshot']['id'] == snapshot_id
    assert result['snapshot']['written_at'].tzinfo is not None


def test_missing_attributes_are_omitted(tmp_path):
    path = tmp_path / 'old.icechunk'
    _write_store(path, attrs={})

    t2m = extract_from_icechunk(path)['variables']['t2m']

    assert 'long_name' not in t2m
    assert 'units' not in t2m


def test_s3_tries_public_endpoint_anonymously_first(store, monkeypatch):
    path, snapshot_id = store
    calls = _record_s3_storage(
        monkeypatch, icechunk.local_filesystem_storage(str(path))
    )

    result = extract_from_icechunk(
        Path('s3://era5_land_monthly/2m_temperature/2026/11/x.icechunk'),
        public_endpoint='https://public.test',
    )

    assert result['snapshot']['id'] == snapshot_id
    assert calls == [
        {
            'bucket': 'era5_land_monthly',
            'prefix': '2m_temperature/2026/11/x.icechunk',
            'endpoint_url': 'https://public.test',
            'anonymous': True,
            # Without a region the AWS SDK asks the EC2 metadata service for one
            'region': 'default',
            'force_path_style': True,
        }
    ]


def test_s3_falls_back_to_default_credentials(store, tmp_path, monkeypatch):
    path, snapshot_id = store
    monkeypatch.setenv('AWS_S3_ENDPOINT', 'https://default.test')
    monkeypatch.delenv('AWS_ENDPOINT_URL_S3', raising=False)
    monkeypatch.delenv('AWS_REGION', raising=False)
    monkeypatch.delenv('AWS_DEFAULT_REGION', raising=False)
    calls = _record_s3_storage(
        monkeypatch,
        icechunk.local_filesystem_storage(str(tmp_path / 'missing')),
        icechunk.local_filesystem_storage(str(path)),
    )

    result = extract_from_icechunk(
        Path('s3://eodata/ERA5/era5_land_monthly/x.icechunk/'),
        public_endpoint='https://public.test',
    )

    assert result['snapshot']['id'] == snapshot_id
    assert len(calls) == 2
    assert calls[0]['anonymous'] is True
    assert calls[1] == {
        'bucket': 'eodata',
        'prefix': 'ERA5/era5_land_monthly/x.icechunk',
        'endpoint_url': 'https://default.test',
        'from_env': True,
        'region': 'default',
        'force_path_style': True,
    }


def test_s3_without_public_endpoint_uses_defaults(store, monkeypatch):
    path, _ = store
    calls = _record_s3_storage(
        monkeypatch, icechunk.local_filesystem_storage(str(path))
    )

    extract_from_icechunk(Path('s3://eodata/ERA5/era5_land_monthly/x.icechunk'))

    assert len(calls) == 1
    assert calls[0]['from_env'] is True
    assert 'anonymous' not in calls[0]


def test_s3_default_credentials_keep_the_configured_region(store, monkeypatch):
    path, _ = store
    monkeypatch.setenv('AWS_REGION', 'waw3-2')
    calls = _record_s3_storage(
        monkeypatch, icechunk.local_filesystem_storage(str(path))
    )

    extract_from_icechunk(Path('s3://eodata/ERA5/era5_land_monthly/x.icechunk'))

    assert calls[0]['region'] == 'waw3-2'


def test_s3_failure_names_the_store(tmp_path, monkeypatch):
    _record_s3_storage(
        monkeypatch,
        icechunk.local_filesystem_storage(str(tmp_path / 'missing-public')),
        icechunk.local_filesystem_storage(str(tmp_path / 'missing-default')),
    )

    with pytest.raises(RuntimeError, match='Failed to open Icechunk store'):
        extract_from_icechunk(
            Path('s3://eodata/ERA5/x.icechunk'), public_endpoint='https://public.test'
        )


def test_s3_failure_reports_every_attempt(monkeypatch):
    """A denied anonymous read must not hide behind the fallback's error."""
    errors = iter([
        icechunk.StorageError('AccessDenied for anonymous reads'),
        icechunk.StorageError('NoSuchBucket on the default endpoint'),
    ])

    def open_repository(storage):
        raise next(errors)

    monkeypatch.setattr(icechunk, 's3_storage', lambda **kwargs: kwargs)
    monkeypatch.setattr(icechunk.Repository, 'open', open_repository)

    with pytest.raises(RuntimeError) as exc_info:
        extract_from_icechunk(
            Path('s3://era5_land_monthly/x.icechunk'),
            public_endpoint='https://public.test',
        )

    message = str(exc_info.value)
    assert "'s3://era5_land_monthly/x.icechunk'" in message
    assert 'https://public.test' in message
    assert 'AccessDenied for anonymous reads' in message
    assert 'NoSuchBucket on the default endpoint' in message
