import pickle

import pytest

from eometadatatool.errors import MissingMetafileError
from eometadatatool.mapped_metadata import MappedMetadata


def _attrs() -> MappedMetadata:
    return MappedMetadata(
        {'platform': 'S3B'},
        missing={'productType': 'xfdumanifest.xml'},
        mapping='S3_SL.csv',
        scene='s3://eodata/x.SEN3',
    )


def test_attribute_of_missing_metafile_raises_missing_metafile_error():
    with pytest.raises(MissingMetafileError, match="'xfdumanifest.xml' expected by mapping 'S3_SL.csv'"):
        _attrs()['productType']


def test_templates_treating_the_attribute_as_optional_keep_working():
    attrs = _attrs()
    assert attrs.get('productType') is None
    assert 'productType' not in attrs
    try:
        attrs['productType']
    except KeyError:
        pass


def test_attribute_without_missing_metafile_raises_plain_key_error():
    with pytest.raises(KeyError) as exc_info:
        _attrs()['cloudCover']
    assert type(exc_info.value) is KeyError


def test_derived_values_keep_the_missing_metafiles():
    derived = _attrs().derive({'platform': 'S3B'})
    with pytest.raises(MissingMetafileError):
        derived['productType']


def test_error_survives_pickling_between_worker_processes():
    error = MissingMetafileError('productType', 'xfdumanifest.xml', 'S3_SL.csv', 's3://eodata/x.SEN3')
    restored = pickle.loads(pickle.dumps(error))
    assert type(restored) is MissingMetafileError
    assert str(restored) == str(error)
