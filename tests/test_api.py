def post(client, **kw):
    body = {"vessel_id": "V1", "latitude": 29.7, "longitude": -91.2, "speed_knots": 10.0,
            "heading_deg": 90.0, "source": "test"}
    body.update(kw)
    return client.post("/api/telemetry", json=body)


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "ok" and j["data_source"] == "none"
    assert j["aisstream_key_configured"] is False


def test_dashboard_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "leaflet" in r.text.lower()
    assert "29.6993" in r.text and "-91.2068" in r.text


def test_ingest_and_rules_through_api(client):
    r1 = post(client, heading_deg=0.0)
    assert r1.status_code == 201 and r1.json()["status"] == "OK"  # first point: no heading compare
    r2 = post(client, heading_deg=45.0)
    assert r2.json()["status"] == "OK"  # exactly 45° is not an alert
    r3 = post(client, heading_deg=100.0)
    assert r3.json()["status"] == "ALERT" and "heading change" in r3.json()["reasons"][0]
    r4 = post(client, heading_deg=100.0, speed_knots=35.0)
    assert r4.json()["status"] == "OK"
    r5 = post(client, heading_deg=100.0, speed_knots=35.5)
    assert r5.json()["status"] == "ALERT"


def test_heading_rule_is_per_vessel(client):
    post(client, vessel_id="A", heading_deg=0.0)
    r = post(client, vessel_id="B", heading_deg=180.0)
    assert r.json()["status"] == "OK"


def test_validation(client):
    assert post(client, latitude=91).status_code == 422
    assert post(client, longitude=-181).status_code == 422
    assert post(client, speed_knots=-1).status_code == 422
    assert post(client, vessel_id="").status_code == 422


def test_vessels_and_history(client):
    post(client, vessel_id="A", latitude=29.70, name="Alpha")
    post(client, vessel_id="A", latitude=29.71)
    post(client, vessel_id="B", latitude=29.65)
    vs = client.get("/api/vessels").json()
    assert {v["vessel_id"] for v in vs} == {"A", "B"}
    a = next(v for v in vs if v["vessel_id"] == "A")
    assert a["latitude"] == 29.71 and a["name"] == "Alpha"
    hist = client.get("/api/telemetry?limit=2").json()
    assert len(hist) == 2 and hist[0]["id"] > hist[1]["id"]
    assert len(client.get("/api/telemetry?limit=100&vessel_id=A").json()) == 2
    assert client.get("/api/telemetry?limit=0").status_code == 422
    assert client.get("/api/telemetry?limit=1001").status_code == 422


def test_websocket_push(client):
    with client.websocket_connect("/ws") as ws:
        post(client, vessel_id="WS1", speed_knots=40)
        msg = ws.receive_json()
        assert msg["type"] == "telemetry"
        assert msg["data"]["vessel_id"] == "WS1" and msg["data"]["status"] == "ALERT"


def test_indexes_exist(client):
    db = client.app.state.db
    names = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"idx_telemetry_vessel_id", "idx_telemetry_vessel_ts", "idx_telemetry_ts"} <= names
