"""Local Icechunk stores shaped like the monthly ERA5-Land virtual Zarr stores."""

from typing import TYPE_CHECKING

import icechunk
import numpy as np
import zarr

if TYPE_CHECKING:
    from pathlib import Path

T2M_ATTRS = {'long_name': '2 metre temperature', 'units': 'K'}


def write_era5_store(
    path: Path,
    *,
    latitude: np.ndarray,
    longitude: np.ndarray,
    year: int = 2026,
    month: int = 11,
    attrs: dict | None = None,
    chunks: tuple[int, int, int] | None = None,
) -> str:
    """Write the arrays of one month without data chunks and return the snapshot id."""
    start = np.datetime64(f'{year:04d}-{month:02d}', 'M')
    hours = np.arange(
        start.astype('datetime64[h]'),
        (start + 1).astype('datetime64[h]'),
        dtype='datetime64[h]',
    )
    repo = icechunk.Repository.create(icechunk.local_filesystem_storage(str(path)))
    session = repo.writable_session('main')
    group = zarr.open_group(session.store, mode='w', zarr_format=3)
    group.create_array('latitude', data=latitude, dimension_names=('latitude',))
    group.create_array('longitude', data=longitude, dimension_names=('longitude',))
    group.create_array(
        'valid_time',
        data=hours.astype('datetime64[s]').astype('int64'),
        dimension_names=('valid_time',),
        attributes={'units': 'seconds since 1970-01-01 00:00:00'},
    )
    shape = (len(hours), len(latitude), len(longitude))
    group.create_array(
        't2m',
        shape=shape,
        chunks=chunks or shape,
        dtype='float32',
        fill_value=np.nan,
        dimension_names=('valid_time', 'latitude', 'longitude'),
        attributes=T2M_ATTRS if attrs is None else attrs,
    )
    return session.commit(f'Write {year:04d}-{month:02d}')
