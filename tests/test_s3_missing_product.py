from pathlib import Path

import botocore.exceptions
import pytest
import stamina

from eometadatatool import s3_utils
from eometadatatool.errors import ProductNotFoundError
from eometadatatool.s3_utils import S3Path


class _Paginator:
    def __init__(self, keys: tuple[str, ...]):
        self._keys = keys

    async def paginate(self, Bucket: str, Prefix: str):  # noqa: N803
        yield {
            'Contents': [
                {'Key': k, 'Size': 1, 'ETag': '"0"'}
                for k in self._keys
                if k.startswith(Prefix)
            ]
        }


class _FakeS3:
    def __init__(self, *keys: str, head_error: str | None = None):
        self._keys = keys
        self._head_error = head_error

    async def head_object(self, Bucket: str, Key: str):  # noqa: N803
        code = self._head_error or ('200' if Key in self._keys else '404')
        if code != '200':
            raise botocore.exceptions.ClientError(
                {'Error': {'Code': code, 'Message': code}}, 'HeadObject'
            )
        return {'ContentLength': 123, 'ETag': '"abc"'}

    def get_paginator(self, name: str):
        return _Paginator(self._keys)


@pytest.fixture(autouse=True)
def _no_retry_waits():
    stamina.set_testing(True, attempts=1)
    yield
    stamina.set_testing(False)


@pytest.fixture(autouse=True)
def _no_subkeys_cache(monkeypatch):
    # Tests reuse S3 keys with different fake contents: a cached listing would leak between them
    monkeypatch.setattr(s3_utils, '_get_subkeys', s3_utils._get_subkeys.__wrapped__)


async def test_missing_product_raises_product_not_found(monkeypatch):
    monkeypatch.setattr(s3_utils, 'S3_CLIENT', _FakeS3())
    path = Path('s3://eodata/Sentinel-3/SLSTR/SL_2_WST___/2026/08/14/S3A_SL_2_WST_gone.SEN3')
    with pytest.raises(ProductNotFoundError) as exc_info:
        await S3Path.from_path(path)
    assert isinstance(exc_info.value, FileNotFoundError)
    assert 'S3A_SL_2_WST_gone.SEN3' in str(exc_info.value)


async def test_existing_file_is_returned(monkeypatch):
    key = 'Sentinel-5P/TROPOMI/L2__CO____/2026/12/09/S5P_present.nc'
    monkeypatch.setattr(s3_utils, 'S3_CLIENT', _FakeS3(key))
    s3_path = await S3Path.from_path(Path(f's3://eodata/{key}'))
    assert s3_path is not None
    assert s3_path.size == 123
    assert not s3_path.is_dir()


async def test_existing_directory_is_returned(monkeypatch):
    key = 'Sentinel-1/SAR/IW_SLC__1S/2026/12/09/S1C_present.SAFE'
    monkeypatch.setattr(s3_utils, 'S3_CLIENT', _FakeS3(f'{key}/manifest.safe'))
    s3_path = await S3Path.from_path(Path(f's3://eodata/{key}'))
    assert s3_path is not None
    assert s3_path.is_dir()


async def test_head_error_is_raised_bare_not_as_exception_group(monkeypatch):
    monkeypatch.setattr(s3_utils, 'S3_CLIENT', _FakeS3(head_error='403'))
    with pytest.raises(botocore.exceptions.ClientError, match='403'):
        await S3Path.from_path(Path('s3://eodata/CCM/VHR_MOSAIC_2024/forbidden_tile'))


class _FakeS3NoObject(_FakeS3):
    async def get_object(self, Bucket: str, Key: str):  # noqa: N803
        raise botocore.exceptions.ClientError(
            {'Error': {'Code': 'NoSuchKey', 'Message': 'NoSuchKey'}}, 'GetObject'
        )


async def test_metafile_download_error_is_raised_bare_not_as_exception_group(monkeypatch):
    from contextlib import AsyncExitStack
    from datetime import UTC, datetime

    from eometadatatool import extract

    monkeypatch.setattr(s3_utils, 'S3_CLIENT', _FakeS3NoObject())
    scene = S3Path(
        path=Path('s3:/eodata/partial/xfdumanifest.xml'),
        bucket='eodata',
        key='partial/xfdumanifest.xml',
        key_relative='',
        last_modified=datetime.fromtimestamp(0, UTC),
        etag='0',
        size=0,
        subkeys={},
    )
    async with AsyncExitStack() as stack:
        with pytest.raises(botocore.exceptions.ClientError, match='NoSuchKey'):
            await extract._add_metafile(
                {}, scene.path, scene, None, 'xfdumanifest.xml', {}, stack
            )


async def test_parallel_extract_propagates_single_metafile_failure(monkeypatch):
    from contextlib import AsyncExitStack

    from eometadatatool import extract

    name = (
        'S3B_SL_2_WST____20260804T163629_20260804T163809_20260804T193540'
        '_0100_123_097_3600_MAR_O_NR_004'
    )
    key = f'Sentinel-3/SLSTR/SL_2_WST___/2026/08/04/{name}.SEN3'
    monkeypatch.setattr(s3_utils, 'S3_CLIENT', _FakeS3NoObject(f'{key}/xfdumanifest.xml'))
    async with AsyncExitStack() as stack:
        with pytest.raises(botocore.exceptions.ClientError, match='NoSuchKey'):
            await extract.extract(Path(f's3://eodata/{key}'), stack=stack)


async def test_template_access_to_attribute_of_missing_metafile_names_the_metafile(monkeypatch):
    # Only the quicklook is left of a removed Sentinel-3 NRT product: the manifest
    # that mapping S3_SL.csv reads every attribute from is missing
    from contextlib import AsyncExitStack

    from eometadatatool import extract
    from eometadatatool.clas.template import detect_template_name
    from eometadatatool.errors import MissingMetafileError
    from eometadatatool.renderers import render_template

    name = (
        'S3B_SL_2_WST____20260804T163629_20260804T163809_20260804T193540'
        '_0100_123_097_3600_MAR_O_NR_004'
    )
    key = f'Sentinel-3/SLSTR/SL_2_WST___/2026/08/04/{name}.SEN3'
    monkeypatch.setattr(s3_utils, 'S3_CLIENT', _FakeS3(f'{key}/{name}-ql.jpg'))
    async with AsyncExitStack() as stack:
        scene, metadata = await extract.extract(Path(f's3://eodata/{key}'), stack=stack)
        template = detect_template_name(scene, product_type=metadata['ProductType']['Value'])
        with pytest.raises(MissingMetafileError) as exc_info:
            await render_template(scene, template, metadata)

    error = exc_info.value
    assert (error.attribute, error.metafile, error.mapping) == (
        'productType',
        'xfdumanifest.xml',
        'S3_SL.csv',
    )
    assert str(error) == (
        f"Metafile 'xfdumanifest.xml' expected by mapping 'S3_SL.csv' not found in "
        f"s3://eodata/{key}; attribute 'productType' is unavailable"
    )
