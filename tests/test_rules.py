import pytest

from app.rules import evaluate, heading_delta


@pytest.mark.parametrize("a,b,expected", [
    (0, 0, 0), (10, 350, 20), (350, 10, 20), (0, 180, 180), (90, 270, 180),
    (359, 1, 2), (45, 0, 45), (0, 315, 45), (720, 0, 0), (100, 200, 100),
])
def test_heading_delta_circular(a, b, expected):
    assert heading_delta(a, b) == pytest.approx(expected)


def test_speed_threshold_boundary():
    assert evaluate(35.0, None, None).status == "OK"
    assert evaluate(35.01, None, None).status == "ALERT"
    assert evaluate(None, None, None).status == "OK"


def test_heading_threshold_boundary():
    assert evaluate(10, 45.0, 0.0).status == "OK"
    assert evaluate(10, 45.1, 0.0).status == "ALERT"
    assert evaluate(10, 340.0, 25.0).status == "OK"     # 45° across north
    assert evaluate(10, 339.0, 25.0).status == "ALERT"  # 46° across north


def test_first_point_no_heading_compare():
    r = evaluate(10, 270.0, None)
    assert r.status == "OK" and r.reasons == []


def test_both_rules_reported():
    r = evaluate(40, 180, 0)
    assert r.status == "ALERT" and len(r.reasons) == 2
