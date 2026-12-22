import pandas as pd


def weekly_last(series: pd.Series) -> pd.Series:
    """
    Last observation of each week (weeks end on Friday), keyed by its *actual* date.

    ``resample("W-FRI").last()`` would label each point with the week-ending Friday, which
    puts a future date on the current, incomplete week and a non-trading date on holiday
    weeks.
    """
    clean = series.dropna()
    if clean.empty:
        return clean
    dates = clean.index.to_series()
    week_last = dates.groupby(clean.index.to_period("W-FRI")).transform("max")
    return clean[dates.eq(week_last).to_numpy()]
