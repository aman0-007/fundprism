from datetime import date

from validators.nav_validator import NavRecord, validate_nav_batch


def test_nav_circuit_breaker_quarantines_bad_rows() -> None:
    today = date(2026, 12, 18)
    incoming = [
        NavRecord(scheme_code=1001, nav_date=today, nav=102.0),  # +2% -> valid
        NavRecord(scheme_code=1002, nav_date=today, nav=125.0),  # +25% -> anomaly
        NavRecord(scheme_code=1003, nav_date=today, nav=0.0),  # 0.0 -> anomaly
        NavRecord(scheme_code=1004, nav_date=today, nav=50.0),  # New fund -> valid
    ]
    latest_known = {1001: 100.0, 1002: 100.0, 1003: 50.0}

    valid, anomalies = validate_nav_batch(incoming, latest_known, threshold_pct=15.0)

    assert [r.scheme_code for r in valid] == [1001, 1004]
    assert [a.scheme_code for a in anomalies] == [1002, 1003]
    assert anomalies[0].pct_change == 25.0
