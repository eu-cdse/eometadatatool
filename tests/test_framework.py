"""Unit tests for stac framework helpers.

Covers pure utilities and edge-case branches not exercised by the
template integration tests in test_template_output.py.
"""
from contextlib import asynccontextmanager
from importlib import import_module
from types import SimpleNamespace

import pytest

from eometadatatool.flags import configure_flags, get_flags, is_hidden, is_visible
from eometadatatool.stac.framework.stac_asset import (
    has_meaningful_scale_or_offset,
    sanitize_nodata,
)
from eometadatatool.stac.framework.stac_bands import OLCI_Bands, generate_bands
from eometadatatool.stac.framework.stac_extension import StacExtension
from eometadatatool.stac.framework.stac_item import STACItem
from eometadatatool.stac.framework.utils import generate_product_uuid


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        ('nan', 'nan'),
        ('NaN', 'nan'),
        ('NAN', 'nan'),
        ('foo', 'foo'),
        ('', ''),
        (42, 42),
        (3.14, 3.14),
        (None, None),
    ],
)
def test_sanitize_nodata(value, expected):
    assert sanitize_nodata(value) == expected


@pytest.mark.parametrize(
    ('data', 'expected'),
    [
        ({}, False),
        ({'raster:scale': 1, 'raster:offset': 0}, False),
        ({'raster:scale': 2}, True),
        ({'raster:offset': 0.5}, True),
        ({'raster:scale': None, 'raster:offset': None}, False),
        ({'bands': [{'raster:scale': 1}, {'raster:scale': 1.5}]}, True),
        ({'outer': {'inner': {'raster:offset': -0.1}}}, True),
        ({'unrelated': 'value', 'nested': {'other': 999}}, False),
    ],
)
def test_has_meaningful_scale_or_offset(data, expected):
    assert has_meaningful_scale_or_offset(data) is expected


@pytest.mark.parametrize(
    ('mgrs', 'expected_epsg'),
    [
        ('31UDQ', 'EPSG:32631'),
        ('33MXP', 'EPSG:32733'),
        ('01CAA', 'EPSG:32701'),
        ('60XWN', 'EPSG:32660'),
        ('1NAA', 'EPSG:32601'),
    ],
)
def test_from_mgrs_valid(mgrs, expected_epsg):
    extensions: set[StacExtension] = set()
    result = STACItem.from_mgrs(mgrs, extensions)
    assert result == {
        'grid:code': f'MGRS-{mgrs}',
        'proj:code': expected_epsg,
    }


def test_from_mgrs_adds_extensions():
    extensions: set[StacExtension] = set()
    STACItem.from_mgrs('31UDQ', extensions)
    assert StacExtension.GRID in extensions
    assert StacExtension.PROJECTION in extensions


@pytest.mark.parametrize(
    'mgrs',
    [
        'invalid',
        '',
        'ABC',
        '999UDQ',
        '31BDQ',
    ],
)
def test_from_mgrs_invalid(mgrs):
    with pytest.raises(ValueError, match='Invalid MGRS format'):
        STACItem.from_mgrs(mgrs, set())


def test_generate_bands_all():
    result = generate_bands(OLCI_Bands, None)
    assert result == list(OLCI_Bands.values())


def test_generate_bands_subset():
    result = generate_bands(OLCI_Bands, ['Oa02', 'Oa01'])
    assert result == [OLCI_Bands['Oa02'], OLCI_Bands['Oa01']]


def test_generate_bands_empty():
    assert generate_bands(OLCI_Bands, []) == []


def test_generate_bands_unknown_raises():
    with pytest.raises(KeyError):
        generate_bands(OLCI_Bands, ['NotABand'])


@pytest.mark.parametrize(
    ('identifier', 'expected'),
    [
        (
            'Copernicus_DSM_COG_10_N00_00_E006_00_DEM',
            '3be180b6-07a6-51c1-8947-5e80afdc5cf2',
        ),
        ('S2_GRI_L1C_GCP_N00E006', '3585cc02-7cca-5fa0-bc22-8e5ec188e15d'),
    ],
)
def test_generate_product_uuid_is_stable(identifier, expected):
    # Pinned values: a failure means every published product_uuid would change.
    assert generate_product_uuid(identifier) == expected


def test_visible_flag_is_scoped():
    assert is_visible() is True
    with configure_flags(visible=False):
        assert is_visible() is False
        assert is_hidden() is True
        # Flags are passed to extraction workers through this dictionary.
        with configure_flags(**get_flags()._asdict()):
            assert is_visible() is False
    assert is_visible() is True
    with configure_flags(hidden=True):
        assert is_visible() is False
    with configure_flags(hidden=True, visible=True):
        assert is_visible() is True


@pytest.mark.asyncio
async def test_private_without_odata():
    item = STACItem(
        path='s3://eodata/collection/product.nc',
        odata=None,
        collection='example',
        identifier='product',
        assets={},
        enclosure=False,
        extra={
            'datetime': '2025-01-01T00:00:00Z',
            '_private': {'product_size': 42, 'product_uuid': None, 'visible': True},
        },
    )
    private = (await item.generate())['properties']['_private']
    assert private == {
        'product_name': 'product.nc',
        'product_uuid': generate_product_uuid('product.nc'),
        'product_size': 42,
        'visible': True,
        'source_path': 's3://eodata/collection/product.nc',
        'brands': {
            'd1824fef-8cf8-2125-3788-e75e9075bfe3': {
                'status': 'ONLINE',
                'eviction_date': '2262-04-11T23:47:16.854775Z',
                'assets': [],
                'locations': [],
            }
        },
        'odata_attributes': {},
    }

    with configure_flags(no_private=True):
        assert '_private' not in (await item.generate())['properties']


@pytest.mark.parametrize(
    ('flags', 'expected_visible'),
    [({}, True), ({'visible': False}, False), ({'hidden': True}, False), ({'no_private': True}, None)],
)
@pytest.mark.asyncio
async def test_template_private_visibility(flags, expected_visible):
    template = import_module('eometadatatool.stac.sentinel-2-gri-l1c.template.stac_s2_gri_l1c')
    attr = {
        'beginningDateTime': '2025-01-01T00:00:00Z',
        'endingDateTime': '2025-01-01T00:00:00Z',
        'processingDate': '2025-01-01T00:00:00Z',
        'platformSerialIdentifier': 'S2A', 'orbitDirection': 'ASCENDING',
        'relativeOrbitNumber': 1, 'grid:code': 'MGRS-31UDQ',
        'identifier': 'product', 'private:product_size': 42,
        'filepath': 's3://eodata/product.SAFE', 's3_scene': SimpleNamespace(subkeys={}),
        'upperLeftX': 500000, 'upperLeftY': 5000000, 'colsNum': 1, 'rowsNum': 1,
        'xDim': 10, 'yDim': -10, 'csCode': 32631,
    }
    with configure_flags(**flags):
        props = (await template.render(attr))['properties']
    if expected_visible is None:
        assert '_private' not in props
    else:
        assert props['_private']['visible'] is expected_visible
        assert props['_private']['product_name'] == 'product.SAFE'
        assert props['_private']['odata_attributes'] == {}


@pytest.mark.asyncio
async def test_existing_odata_brands_remain_unchanged():
    brands = {'existing-brand': {'status': 'OFFLINE', 'locations': [{'id': 'location'}]}}
    odata = SimpleNamespace(
        created_isodate='2025-01-01T00:00:00Z',
        updated_isodate='2025-01-01T00:00:00Z',
        published_isodate='2025-01-01T00:00:00Z',
        origin=None,
    )
    item = STACItem(
        path='s3://eodata/product.SAFE', odata=odata, collection='example',
        identifier='product', assets={}, product_asset_name=None,
        extra={'datetime': '2025-01-01T00:00:00Z', '_private': {'brands': brands}},
    )
    with configure_flags(extended_private_data=True):
        private = (await item.generate())['properties']['_private']
    assert private == {'brands': brands}


@pytest.mark.parametrize(
    ('args', 'hidden', 'no_private'),
    [(['--hidden'], True, False), (['--visible', 'false'], True, False),
     (['--no_private'], False, True), (['--no-private'], False, True)],
)
@pytest.mark.asyncio
async def test_cli_flags_remain_compatible(monkeypatch, args, hidden, no_private):
    from eometadatatool import metadata_extract

    @asynccontextmanager
    async def fake_s3():
        yield

    async def fake_extract(**kwargs):
        assert get_flags().hidden is hidden
        assert get_flags().no_private is no_private

    fake_extract.__doc__ = metadata_extract.extract_metadata.__doc__
    monkeypatch.setattr('sys.argv', ['metadata_extract', *args])
    monkeypatch.setattr(metadata_extract, 'setup_s3_client', fake_s3)
    monkeypatch.setattr(metadata_extract, 'extract_metadata', fake_extract)
    await metadata_extract.run()
