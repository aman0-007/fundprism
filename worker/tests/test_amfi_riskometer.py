from scripts.amfi_riskometer import loose_name


def test_loose_name_ignores_spacing_and_plan_words() -> None:
    assert loose_name("HSBC Large & Midcap Fund") == loose_name(
        "HSBC Large & Mid Cap Fund - Direct Plan - Growth"
    )


def test_loose_name_drops_former_name() -> None:
    assert loose_name("ICICI Prudential Value Fund") == loose_name(
        "ICICI Prudential Value Fund (erstwhile Value Discovery Fund) - Direct Plan - Growth"
    )


def test_loose_name_keeps_distinct_schemes_apart() -> None:
    assert loose_name("X Mid Cap Fund") != loose_name("X Large & Mid Cap Fund")
