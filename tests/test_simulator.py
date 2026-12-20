from app.rules import evaluate
from app.simulator import Simulator


def test_simulator_three_vessels_and_alerts():
    sim = Simulator(service=None, interval=2.0)
    prev = {}
    statuses = {}
    for _ in range(12):
        for t in sim.step():
            assert t.source == "simulator" and 29.4 < t.latitude < 30.0 and -91.6 < t.longitude < -90.8
            r = evaluate(t.speed_knots, t.heading_deg, prev.get(t.vessel_id))
            prev[t.vessel_id] = t.heading_deg
            statuses.setdefault(t.vessel_id, set()).add(r.status)
    assert len(statuses) == 3
    assert statuses["SIM-CREWBOAT"] == {"ALERT"}
    assert statuses["SIM-BERWICK"] == {"OK"}
    assert "ALERT" in statuses["SIM-BARGE"] and "OK" in statuses["SIM-BARGE"]
