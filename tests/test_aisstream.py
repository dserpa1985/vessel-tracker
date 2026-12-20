import asyncio
import json
import random
from datetime import timezone

import pytest

from app.aisstream import (AISStreamClient, backoff_delay, build_subscription, decode_frame, map_message,
                           parse_time_utc)
from app.config import DEFAULT_AIS_BBOX, Settings, parse_bbox
from app.db import Database
from app.service import TelemetryService
from app.ws import ConnectionManager

POSITION = {
    "Message": {"PositionReport": {
        "Cog": 92.3, "CommunicationState": 59916, "Latitude": 29.6951, "Longitude": -91.2102,
        "MessageID": 1, "NavigationalStatus": 0, "PositionAccuracy": True, "Raim": False,
        "RateOfTurn": 0, "RepeatIndicator": 0, "Sog": 7.4, "Spare": 0, "SpecialManoeuvreIndicator": 0,
        "Timestamp": 31, "TrueHeading": 511, "UserID": 367654320, "Valid": True}},
    "MessageType": "PositionReport",
    "MetaData": {"MMSI": 367654320, "MMSI_String": 367654320, "ShipName": "MISS ATCHAFALAYA    ",
                 "latitude": 29.6951, "longitude": -91.2102,
                 "time_utc": "2026-11-13 12:34:56.123456789 +0000 UTC"},
}

CLASS_B = {
    "Message": {"StandardClassBPositionReport": {
        "AssignedMode": False, "ClassBBand": True, "ClassBDisplay": False, "ClassBDsc": True,
        "ClassBMsg22": True, "ClassBUnit": True, "Cog": 15.0, "CommunicationState": 393222,
        "CommunicationStateIsItdma": True, "Latitude": 29.7012, "Longitude": -91.1987, "MessageID": 18,
        "PositionAccuracy": False, "Raim": True, "RepeatIndicator": 0, "Sog": 41.2, "Spare1": 0,
        "Spare2": 0, "Timestamp": 12, "TrueHeading": 20, "UserID": 338112233, "Valid": True}},
    "MessageType": "StandardClassBPositionReport",
    "MetaData": {"MMSI": 338112233, "ShipName": "REEL TIME", "latitude": 29.7012, "longitude": -91.1987,
                 "time_utc": "2026-11-13 12:35:01.5 +0000 UTC"},
}

STATIC = {
    "Message": {"ShipStaticData": {
        "AisVersion": 1, "CallSign": "WDA1234", "Destination": "MORGAN CITY", "Dimension": {"A": 20, "B": 10, "C": 5, "D": 5},
        "Dte": False, "Eta": {"Day": 13, "Hour": 18, "Minute": 0, "Month": 11}, "FixType": 1,
        "ImoNumber": 0, "MaximumStaticDraught": 3.2, "MessageID": 5, "Name": "MISS ATCHAFALAYA@@@@",
        "RepeatIndicator": 0, "Spare": False, "Type": 52, "UserID": 367654320, "Valid": True}},
    "MessageType": "ShipStaticData",
    "MetaData": {"MMSI": 367654320, "ShipName": "", "latitude": 29.6951, "longitude": -91.2102,
                 "time_utc": "2026-11-13 12:30:00 +0000 UTC"},
}


def frame(obj):
    return json.dumps(obj).encode("utf-8")  # aisstream sends binary UTF-8 JSON frames


def test_subscription_message_shape():
    sub = build_subscription("dummy-key", DEFAULT_AIS_BBOX)
    assert sub == {"APIKey": "dummy-key", "BoundingBoxes": [[[29.80, -91.35], [29.60, -91.05]]],
                   "FilterMessageTypes": ["PositionReport", "StandardClassBPositionReport", "ShipStaticData"]}


def test_decode_binary_frame():
    assert decode_frame(frame(POSITION))["MessageType"] == "PositionReport"


def test_map_position_report_heading_511_uses_cog():
    kind, t = map_message(decode_frame(frame(POSITION)))
    assert kind == "position"
    assert t.vessel_id == "AIS-367654320"
    assert t.name == "MISS ATCHAFALAYA"
    assert t.latitude == 29.6951 and t.longitude == -91.2102
    assert t.speed_knots == 7.4 and t.heading_deg == 92.3
    assert t.source == "ais"
    assert t.timestamp.tzinfo == timezone.utc and t.timestamp.second == 56


def test_map_class_b_uses_true_heading():
    kind, t = map_message(CLASS_B)
    assert kind == "position" and t.vessel_id == "AIS-338112233"
    assert t.heading_deg == 20 and t.speed_knots == 41.2 and t.name == "REEL TIME"


def test_map_static_data_name():
    kind, (vid, name) = map_message(STATIC)
    assert kind == "static" and vid == "AIS-367654320" and name == "MISS ATCHAFALAYA"


def test_ignored_and_invalid_messages():
    bad = json.loads(json.dumps(POSITION))
    bad["Message"]["PositionReport"]["Latitude"] = 91
    assert map_message(bad) is None
    invalid = json.loads(json.dumps(POSITION))
    invalid["Message"]["PositionReport"]["Valid"] = False
    assert map_message(invalid) is None
    assert map_message({"MessageType": "UnknownMessage", "MetaData": {}, "Message": {}}) is None
    assert map_message({"error": "Api Key Is Not Valid"}) == ("error", "Api Key Is Not Valid")


def test_parse_time_utc():
    assert parse_time_utc("2026-11-13 12:34:56.123456789 +0000 UTC").microsecond == 123456
    assert parse_time_utc("2026-11-13 12:30:00 +0000 UTC").hour == 12
    assert parse_time_utc("garbage") is None
    assert parse_time_utc(None) is None


def test_backoff_bounded_with_jitter():
    rng = random.Random(1)
    for attempt in range(15):
        d = backoff_delay(attempt, base=1, cap=60, rng=rng)
        assert 0 <= d <= min(60, 2 ** attempt)


def test_bbox_parsing():
    assert parse_bbox(None) == [[[29.80, -91.35], [29.60, -91.05]]]
    assert parse_bbox("29.80,-91.35,29.60,-91.05") == [[[29.80, -91.35], [29.60, -91.05]]]
    assert len(parse_bbox("1,2,3,4; 5,6,7,8")) == 2
    assert parse_bbox("[[29.8,-91.35],[29.6,-91.05]]") == [[[29.8, -91.35], [29.6, -91.05]]]
    assert parse_bbox("[[[29.8,-91.35],[29.6,-91.05]]]") == [[[29.8, -91.35], [29.6, -91.05]]]
    with pytest.raises(ValueError):
        parse_bbox("1,2,3")
    with pytest.raises(ValueError):
        parse_bbox("95,0,0,0")


def test_effective_source_and_key_not_in_repr(monkeypatch):
    monkeypatch.setenv("DATA_SOURCE", "aisstream")
    monkeypatch.delenv("AISSTREAM_API_KEY", raising=False)
    assert Settings.from_env().effective_source() == "none"
    monkeypatch.setenv("AISSTREAM_API_KEY", "secret-123")
    s = Settings.from_env()
    assert s.effective_source() == "aisstream" and "secret-123" not in repr(s)
    monkeypatch.delenv("DATA_SOURCE")
    assert Settings.from_env().effective_source() == "simulator"


def test_client_ingests_through_service(tmp_path):
    db = Database(str(tmp_path / "ais.sqlite3"))
    service = TelemetryService(db, ConnectionManager(), 35.0, 45.0)
    client = AISStreamClient(service, "dummy-key", DEFAULT_AIS_BBOX)

    async def go():
        await client.handle_frame(frame(STATIC))
        await client.handle_frame(frame(POSITION))
        await client.handle_frame(frame(CLASS_B))
        await client.handle_frame(b"\xff\xfe not json")
        await client.handle_frame(frame({"error": "Api Key Is Not Valid dummy-key"}))
    asyncio.run(go())

    vs = {v["vessel_id"]: v for v in db.latest_positions()}
    assert set(vs) == {"AIS-367654320", "AIS-338112233"}
    assert vs["AIS-367654320"]["name"] == "MISS ATCHAFALAYA" and vs["AIS-367654320"]["source"] == "ais"
    assert vs["AIS-338112233"]["status"] == "ALERT"  # 41.2 kn > 35
    assert client.positions_ingested == 2
    assert "dummy-key" not in (client.last_error or "")  # key redacted
    db.close()
