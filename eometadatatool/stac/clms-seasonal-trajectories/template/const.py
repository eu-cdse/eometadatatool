from typing import Any

PPI_DESCRIPTION = (
    'The plant phenology index (PPI) is a physically based vegetation index and has a '
    'linear relationship with green leaf area index, strong correlation with gross '
    'primary productivity, and is shown capable of disentangling remotely sensed plant '
    'phenology from snow seasonality. The Seasonal Trajectories PPI is derived from a '
    'function fitting of the time-series of the raw PPI values, thereby acting as a '
    'time-series smoothing technique.'
)

QFLAG_DESCRIPTION = (
    'A bitwise encoded status map is provided which contains Quality Flag (QFLAG) data '
    'for the Seasonal Trajectories.'
)

QFLAG_CLASSES: tuple[dict[str, Any], ...] = (
    {
        'value': 5,
        'name': 'high',
        'title': 'High',
        'description': 'More than 8 clear-sky land observations found in a 91-day window',
    },
    {
        'value': 4,
        'name': 'medium',
        'title': 'Medium',
        'description': '3 to 8 clear-sky land observations found in a 91-day window',
    },
    {
        'value': 3,
        'name': 'low',
        'title': 'Low',
        'description': '1 to 2 clear-sky land observations found in a 91-day window',
    },
    {
        'value': 2,
        'name': 'filled_interpolation',
        'title': 'Filled (interpolation)',
        'description': (
            'Clear-sky land observation(s) found on both left and right sides but '
            'outside a 91-day window'
        ),
    },
    {
        'value': 1,
        'name': 'filled_extrapolation',
        'title': 'Filled (extrapolation)',
        'description': (
            'Clear-sky land observation found on one side (left or right) but '
            'outside a 91-day window'
        ),
    },
    {
        'value': 0,
        'name': 'no_data',
        'title': 'No data',
        'description': 'The time series was not processed',
    },
)
