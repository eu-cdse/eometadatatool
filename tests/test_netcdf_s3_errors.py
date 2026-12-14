import io

import pytest

from eometadatatool import metafile_loader

# A truncated HDF5 object, like the 48-byte S5P NRTI file seen in production
_TRUNCATED_HDF5 = metafile_loader._HDF5_MAGIC + b'\0' * 40


class _FakeFS:
    def open(self, key, **_):
        return io.BytesIO(_TRUNCATED_HDF5)


def test_hdf5_read_error_keeps_the_cause_in_the_message(monkeypatch):
    # The worker pickles errors across a queue, which drops __cause__, so the
    # message itself has to say what went wrong.
    monkeypatch.setattr(metafile_loader, 'get_s3_fs', lambda: _FakeFS())
    with pytest.raises(RuntimeError) as exc_info:
        metafile_loader._extract_from_netcdf_s3('s3:/eodata/S5P_truncated.nc')
    cause = exc_info.value.__cause__
    assert cause is not None
    assert type(cause).__name__ in str(exc_info.value)
