from typing import Any

PARAMS: dict[str, dict[str, Any]] = {
    'SOSD': {
        'title': 'Day of Start of Season',
        'description': 'Day of start-of-season',
    },
    'EOSD': {
        'title': 'Day of End of Season',
        'description': 'Day of end-of-season',
    },
    'MAXD': {
        'title': 'Day of Maximum of Season',
        'description': 'Day of maximum-of-season',
    },
    'SOSV': {
        'title': 'Vegetation Index Value at Start of Season',
        'description': 'Vegetation index value at SOSD',
    },
    'EOSV': {
        'title': 'Vegetation Index Value at End of Season',
        'description': 'Vegetation index value at EOSD',
    },
    'MINV': {
        'title': 'Minimum Vegetation Index Value',
        'description': (
            'Average vegetation index value of minima on left and right sides '
            'of each season'
        ),
    },
    'MAXV': {
        'title': 'Maximum Vegetation Index Value',
        'description': 'Vegetation index value at MAXD',
    },
    'AMPL': {
        'title': 'Season Amplitude',
        'description': 'Season amplitude (MAXV - MINV)',
    },
    'LENGTH': {
        'title': 'Length of Season',
        'description': 'Length of season (number of days between start and end)',
    },
    'LSLOPE': {
        'title': 'Slope of Green-up Period',
        'description': 'Slope of the greenup period',
    },
    'RSLOPE': {
        'title': 'Slope of Green-down Period',
        'description': 'Slope of the greendown period',
    },
    'SPROD': {
        'title': 'Seasonal Productivity',
        'description': (
            'Seasonal productivity. The growing season integral computed as the '
            'sum of all daily values between SOSD and EOSD minus their base '
            'level value'
        ),
    },
    'TPROD': {
        'title': 'Total Productivity',
        'description': (
            'Total productivity. The growing season integral computed as sum '
            'of all daily values between SOSD and EOSD.'
        ),
    },
}

QFLAG_DESCRIPTION = (
    'A bitwise encoded status map is provided which contains Quality Flag (QFLAG) data '
    'for the Vegetation Phenology and Productivity parameters.'
)

QFLAG_CLASSES: tuple[dict[str, Any], ...] = (
    {
        'value': 10,
        'name': 'high',
        'title': 'High',
        'description': (
            'More than 2 clear-sky land observations found during green up '
            '(20%-80% of the seasonal PPI amplitude), green down (80%-20% of '
            'the seasonal PPI amplitude), and green peak (left 80% - right '
            '80% of the seasonal PPI amplitude)'
        ),
    },
    {
        'value': 9,
        'name': 'medium_green_down_and_peak',
        'title': 'Medium',
        'description': (
            'More than 2 clear-sky land observations found during green down '
            'and green peak'
        ),
    },
    {
        'value': 8,
        'name': 'medium_green_up_and_down',
        'title': 'Medium',
        'description': (
            'More than 2 clear-sky land observations found during green up '
            'and green down'
        ),
    },
    {
        'value': 7,
        'name': 'medium_green_up_and_peak',
        'title': 'Medium',
        'description': (
            'More than 2 clear-sky land observations found during green up '
            'and green peak'
        ),
    },
    {
        'value': 6,
        'name': 'low_green_up',
        'title': 'Low',
        'description': 'More than 2 clear-sky land observations found during green up',
    },
    {
        'value': 5,
        'name': 'low_green_peak',
        'title': 'Low',
        'description': 'More than 2 clear-sky land observations found during green peak',
    },
    {
        'value': 4,
        'name': 'low_green_down',
        'title': 'Low',
        'description': 'More than 2 clear-sky land observations found during green down',
    },
    {
        'value': 3,
        'name': 'reserved',
        'title': 'Reserved',
        'description': 'Reserved',
    },
    {
        'value': 2,
        'name': 'filled',
        'title': 'Filled',
        'description': (
            'Cannot find more than 2 clear-sky land observations during green '
            'up, green down or green peak'
        ),
    },
    {
        'value': 1,
        'name': 'no_season_found',
        'title': 'No season found',
        'description': 'No season found (the time series was processed)',
    },
    {
        'value': 0,
        'name': 'no_data',
        'title': 'No data',
        'description': 'The time series was not processed.',
    },
)
