from datetime import datetime, timezone

import pytest

from weather_pipeline.ingestion.geocoding import (
    GeocodingError,
    build_params,
    location_key,
    parse_result,
    pick_match,
)

# Same shape as the city dicts tasks.sync_locations passes around.
SPRINGFIELD = {"location_id": None, "name": "Springfield", "admin1": "Illinois", "country_code": "US"}

# Shape of a real geocoding response, trimmed to the fields we use.
# Missouri comes first, as it does from the live API.
SPRINGFIELD_PAYLOAD = {
    "results": [
        {"name": "Springfield", "admin1": "Missouri", "country_code": "US",
         "latitude": 37.21533, "longitude": -93.29824, "elevation": 398.0,
         "timezone": "America/Chicago"},
        {"name": "Springfield", "admin1": "Illinois", "country_code": "US",
         "latitude": 39.80172, "longitude": -89.64371, "elevation": 182.0,
         "timezone": "America/Chicago"},
        {"name": "Springfield", "admin1": "Massachusetts", "country_code": "US",
         "latitude": 42.10148, "longitude": -72.58981, "elevation": 21.0,
         "timezone": "America/New_York"},
    ]
}


def test_build_params():
    assert build_params("Chicago") == {
        "name": "Chicago", "count": 10, "language": "en", "format": "json",
    }


def test_location_key():
    assert location_key(SPRINGFIELD) == "Springfield,Illinois,US"


def test_picks_illinois_not_first_result():
    result = pick_match(SPRINGFIELD_PAYLOAD, SPRINGFIELD)
    assert result["admin1"] == "Illinois"
    assert result["latitude"] == pytest.approx(39.80172)


def test_match_ignores_case_and_spaces():
    loc = {**SPRINGFIELD, "admin1": " illinois ", "country_code": "us"}
    assert pick_match(SPRINGFIELD_PAYLOAD, loc)["admin1"] == "Illinois"


def test_no_matching_state_raises_with_candidates():
    loc = {**SPRINGFIELD, "admin1": "Oregon"}
    with pytest.raises(GeocodingError, match="Springfield, Missouri, US"):
        pick_match(SPRINGFIELD_PAYLOAD, loc)


def test_wrong_country_does_not_match():
    loc = {**SPRINGFIELD, "country_code": "CA"}
    with pytest.raises(GeocodingError):
        pick_match(SPRINGFIELD_PAYLOAD, loc)


def test_no_results_raises():
    # The API omits `results` entirely when nothing is found.
    with pytest.raises(GeocodingError, match="none"):
        pick_match({"generationtime_ms": 0.5}, SPRINGFIELD)


def test_parse_result_keeps_config_names():
    at = datetime(2026, 11, 20, tzinfo=timezone.utc)
    g = parse_result(SPRINGFIELD_PAYLOAD["results"][1], SPRINGFIELD, at)
    assert (g.name, g.admin1, g.country_code) == ("Springfield", "Illinois", "US")
    assert g.latitude == pytest.approx(39.80172)
    assert g.longitude == pytest.approx(-89.64371)
    assert g.elevation_m == 182.0
    assert g.timezone == "America/Chicago"
    assert g.geocoded_at == at


def test_parse_result_missing_timezone_raises():
    result = dict(SPRINGFIELD_PAYLOAD["results"][1])
    del result["timezone"]
    with pytest.raises(GeocodingError, match="timezone"):
        parse_result(result, SPRINGFIELD, datetime.now(timezone.utc))
