"""Tests for get_collection_name().

Uses the real example item JSONs under eometadatatool/stac/{mission}/example*/
as ground truth: each one already carries the real "collection" id, and its
filename stem is the real scene filename the collection id was derived from.
"""

import json
import socket
from pathlib import Path

import pytest
from constants import _STAC_DIR

from eometadatatool.clas.collection_name import _timeliness_code, get_collection_name

_EXAMPLES = sorted(_STAC_DIR.glob('**/example*/*.json'))

_CLMS_DIR = _STAC_DIR / 'clms'


@pytest.fixture(autouse=True)
def no_requests(monkeypatch):
    def unexpected_request(*args, **kwargs):
        raise AssertionError('Collection lookup must not make requests')

    monkeypatch.setattr('eometadatatool.dlc.get_odata_id', unexpected_request)
    monkeypatch.setattr(socket, 'getaddrinfo', unexpected_request)
    monkeypatch.setattr(socket.socket, 'connect', unexpected_request)


def _scene_for(example_path: Path) -> Path:
    # The source path, as some collections are only distinguished by their folder (e.g. the orthophoto states)
    item = json.loads(example_path.read_bytes())
    href = next(
        (
            link['href']
            for link in item.get('links', [])
            if link.get('rel') == 'enclosure'
        ),
        None,
    )
    href = href or item.get('properties', {}).get('_private', {}).get('source_path')
    return Path(href.rstrip('/')) if href else Path(example_path.stem)


def _expected_collection(example_path: Path) -> str | None:
    return json.loads(example_path.read_bytes()).get('collection')


@pytest.mark.parametrize('prefix', ['/', 's3://'])
@pytest.mark.parametrize(
    'example_path',
    _EXAMPLES,
    ids=[p.stem for p in _EXAMPLES],
)
async def test_get_collection_name_matches_example(example_path: Path, prefix: str):
    source = _scene_for(example_path).as_posix().removeprefix('s3:/').lstrip('/')
    scene = prefix + source
    expected = _expected_collection(example_path)

    result = await get_collection_name(scene)

    assert result == expected


@pytest.mark.parametrize(
    'scene',
    [
        'c_gls_BA300-NRT_202307010000_GLOBE_S3_V3.1.1_cog',
        'ST_20170101T000000_S2_T20PPA-010m_V101_PPI',
        'VPP_2017_S2_E09N27-03035-010m_V101_SEASON1_AMPL',
        'era5_lh_europe_1950_01_01_snowfall.nc',
        'LE70590641999213EDC00',
        '/eodata/Landsat-7/ETM/unknown/1999/09/18/LE70910761999261ASA02',
        'unknown_product',
    ],
)
async def test_collection_without_required_metadata(scene):
    assert await get_collection_name(scene) is None


@pytest.mark.parametrize(
    ('scene', 'expected'),
    [
        (
            's3://eodata/ERA5/era5_land_monthly/2m_temperature/2026/11/era5_lh_europe_2026_11_2m_temperature.icechunk',
            'era5_land_hourly_2m_temperature_monthly_zarr',
        ),
        (
            's3://era5_land_monthly/2m_temperature/2026/11/era5_lh_europe_2026_11_2m_temperature.icechunk/',
            'era5_land_hourly_2m_temperature_monthly_zarr',
        ),
        (
            '/eodata/ERA5/era5_land_monthly/2m_temperature/2026/11/era5_lh_europe_2026_11_2m_temperature.icechunk',
            'era5_land_hourly_2m_temperature_monthly_zarr',
        ),
        (
            's3://eodata/ERA5/era5_land_hourly/2m_temperature/2026/11/01/era5_lh_europe_2026_11_01_2m_temperature.nc',
            'era5_land_hourly_2m_temperature',
        ),
    ],
)
async def test_era5_collection(scene, expected):
    assert await get_collection_name(scene) == expected


async def test_collection_from_unknown_clms_dataset_without_odata():
    example = next(p for p in _EXAMPLES if _CLMS_DIR in p.parents)
    parts = list(_scene_for(example).parts)
    parts[-5] = 'unknown_dataset'
    assert await get_collection_name(Path(*parts)) is None


@pytest.mark.parametrize(
    'scene',
    [
        Path('S1__AUX_SCS_V20140406T133000_G20240612T132402.SAFE'),
        Path(
            'S2C_OPER_GIP_VIEDIR_MPC__20251010T000004_V20150622T000000_20251022T000000_B00.TGZ'
        ),
        Path(
            'S2A_OPER_AUX_ECMWFD_PDMC_20150620T000000_V20150621T000000_G20150621T000000'
        ),
        Path(
            'S3A_SR___ROE_AX_20250112T172502_20250112T190642_20250112T192517___________________POD_O_NR____.SEN3.zip'
        ),
    ],
)
async def test_get_collection_name_returns_none_for_unmapped(scene: Path):
    assert await get_collection_name(scene) is None


async def test_get_collection_name_returns_none_for_gdalinfo():
    assert (
        await get_collection_name(Path('gdalinfo_only_input.tif'), gdalinfo=True)
        is None
    )


async def test_get_collection_name_returns_none_for_unknown_clms():
    scene = Path('c_gls_UNKNOWN-PRODUCT_202101100000_GLOBE_OLCI_V1.1.1_nc')
    assert await get_collection_name(scene) is None


@pytest.mark.parametrize(
    ('name', 'expected'),
    [
        (
            'S3A_OL_1_EFR____20160406T012156_20160406T012355_20241003T093342_0119_002_345_1440_MAR_R_NT_004',
            'NT',
        ),
        (
            'S3B_OL_1_EFR____20230311T214926_20230311T214926_20230312T085631_0000_077_100_4320_PS2_O_NT_003.SEN3.zip',
            'NT',
        ),
        (
            'S3B_OL_1_EFR____20230311T214926_20230311T214926_20230312T085631_0000_077_100_4320_PS2_O_NT_003.SEN3',
            'NT',
        ),
        ('one_underscore', None),
        ('nounderscoresatall', None),
    ],
)
def test_timeliness_code(name: str, expected: str | None):
    assert _timeliness_code(Path(name)) == expected
