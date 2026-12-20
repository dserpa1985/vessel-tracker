import pytest

from app.ais import AISNormalizationError, normalize_provider_position


def test_basic_mapping():
    t = normalize_provider_position(mmsi=367123450, latitude=29.69, longitude=-91.2, sog=9.5, cog=181.2,
                                    true_heading=179, name="MISS LILLY")
    assert t.vessel_id == "AIS-367123450"
    assert t.speed_knots == 9.5 and t.heading_deg == 179 and t.source == "ais" and t.name == "MISS LILLY"


def test_heading_511_falls_back_to_cog():
    t = normalize_provider_position(mmsi=367123450, latitude=29.69, longitude=-91.2, sog=3, cog=270.5,
                                    true_heading=511)
    assert t.heading_deg == 270.5


def test_unavailable_sentinels():
    t = normalize_provider_position(mmsi=367123450, latitude=29.69, longitude=-91.2, sog=102.3, cog=360,
                                    true_heading=511)
    assert t.speed_knots is None and t.heading_deg is None


@pytest.mark.parametrize("lat,lon", [(91, -91.2), (29.7, 181), (None, -91.2), (0, 0), ("x", 1)])
def test_bad_positions_rejected(lat, lon):
    with pytest.raises(AISNormalizationError):
        normalize_provider_position(mmsi=367123450, latitude=lat, longitude=lon)


@pytest.mark.parametrize("mmsi", [None, 0, -5, "abc", 1_000_000_000])
def test_bad_mmsi_rejected(mmsi):
    with pytest.raises(AISNormalizationError):
        normalize_provider_position(mmsi=mmsi, latitude=29.7, longitude=-91.2)
