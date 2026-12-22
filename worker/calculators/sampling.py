from datetime import date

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


def complete_months(frame: pd.DataFrame | pd.Series, today: date) -> pd.DataFrame | pd.Series:
    """
    Drops month-end rows of the running calendar month (and anything later): a month that has
    not finished has no month-end value yet, only the latest NAV so far.
    """
    if len(frame) == 0:
        return frame
    first_of_month = pd.Timestamp(today.replace(day=1))
    return frame[frame.index < first_of_month]
