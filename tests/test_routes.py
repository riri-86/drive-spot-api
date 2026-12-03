"""POST /routes のテスト(Google は呼ばず、fetch_route_steps を作り物に入れ替える)"""

import polyline

from app.models import RouteVia
from app.routers import routes as routes_router
from app.services.routes_api import RoutesApiError
from tests.conftest import TestingSessionLocal

STEP_NORTH = [(34.0, 135.0), (34.01, 135.0)]
STEP_EAST = [(34.01, 135.0), (34.01, 135.01)]

ROUTE_DATA = {
    "name": "テスト用ルート",
    "origin_lat": 34.0,
    "origin_lng": 135.0,
    "destination_lat": 34.01,
    "destination_lng": 135.01,
    "vias": [{"lat": 34.01, "lng": 135.0}],
}


def test_create_route(client, monkeypatch):
    def fake_fetch_route_steps(origin, destination, vias):
        return [STEP_NORTH, STEP_EAST]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    response = client.post("/routes", json=ROUTE_DATA)

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "テスト用ルート"
    assert body["vias"] == [{"position": 1, "lat": 34.01, "lng": 135.0}]
    assert body["curve_deg_per_km"] == 0


def test_create_route_returns_502_when_google_fails(client, monkeypatch):
    def fake_fetch_route_steps(origin, destination, vias):
        raise RoutesApiError("ルートが見つかりませんでした")

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    response = client.post("/routes", json=ROUTE_DATA)

    assert response.status_code == 502
    assert response.json()["detail"] == "ルートが見つかりませんでした"


def test_create_route_returns_422_when_start_equals_end(client,monkeypatch):
    def fake_fetch_route_steps(origin, destination, vias):
        return [[(34.0, 135.0), (34.01, 135.0), (34.0, 135.0)]]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    response = client.post("/routes", json=ROUTE_DATA)

    assert response.status_code == 422
    assert "迂回率" in response.json()["detail"]


def test_create_route_rejects_destination_lat_out_of_range(client, monkeypatch):
    calls = []

    def fake_fetch_route_steps(origin, destination, vias):
        calls.append(1)
        return [STEP_NORTH, STEP_EAST]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    response = client.post("/routes", json={**ROUTE_DATA, "destination_lat": 91})

    assert response.status_code == 422
    assert calls == []


def test_create_route_pass_vias_in_order(client, monkeypatch):
    sent = {}

    def fake_fetch_route_steps(origin, destination, vias):
        sent["vias"] = vias
        return [STEP_NORTH, STEP_EAST]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    data = {**ROUTE_DATA, "vias": [{"lat": 34.01, "lng": 135.0}, {"lat": 34.02, "lng": 135.0}]}
    response = client.post("/routes", json=data)

    assert sent["vias"] == [(34.01, 135.0), (34.02, 135.0)]
    assert [via["position"] for via in response.json()["vias"]] == [1, 2]


def test_list_routes_in_id_order(client, monkeypatch):
    def fake_fetch_route_steps(origin, destination, vias):
        return [STEP_NORTH, STEP_EAST]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    client.post("/routes", json={**ROUTE_DATA, "name": "1つ目"})
    client.post("/routes", json={**ROUTE_DATA, "name": "2つ目", "vias": []})

    response = client.get("/routes")

    assert response.status_code == 200
    assert [route["name"] for route in response.json()] == ["1つ目", "2つ目"]


def test_get_route_not_found(client):
    response = client.get("/routes/99")

    assert response.status_code == 404
    assert response.json()["detail"] == "Route not found"


def test_delete_route_also_deletes_vias(client, monkeypatch):
    def fake_fetch_route_steps(origin, destination, vias):
        return [STEP_NORTH, STEP_EAST]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    client.post("/routes", json=ROUTE_DATA)

    response = client.delete("/routes/1")

    assert response.status_code == 204
    assert client.get("/routes/1").status_code == 404

    db = TestingSessionLocal()
    assert db.query(RouteVia).count() == 0
    db.close()


def test_delete_route_not_found(client):
    response = client.delete("/routes/99")

    assert response.status_code == 404


def test_update_route_name_only_does_not_call_google(client, monkeypatch):
    calls = []

    def fake_fetch_route_steps(origin, destination, vias):
        calls.append(vias)
        return [STEP_NORTH, STEP_EAST]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    client.post("/routes", json=ROUTE_DATA)
    response = client.put("/routes/1", json={**ROUTE_DATA, "name": "新しい名前"})

    assert response.status_code == 200
    assert response.json()["name"] == "新しい名前"
    assert len(calls) == 1


def test_update_route_rescores_and_replaces_vias(client, monkeypatch):
    calls = []

    def fake_fetch_route_steps(origin, destination, vias):
        calls.append(vias)
        if len(calls) == 1:
            return [STEP_NORTH, STEP_EAST]
        return [STEP_NORTH]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    created = client.post("/routes", json=ROUTE_DATA).json()

    new_vias = [{"lat": 34.005, "lng": 135.0}, {"lat": 34.01, "lng": 135.005}]
    response = client.put("/routes/1", json={**ROUTE_DATA, "vias": new_vias})

    assert response.status_code == 200
    body = response.json()
    assert len(calls) == 2
    assert body["length_km"] < created["length_km"]
    assert [via["position"] for via in body["vias"]] == [1, 2]

    db = TestingSessionLocal()
    assert db.query(RouteVia).count() == 2
    db.close()


def test_update_route_not_found(client):
    response = client.put("/routes/99", json=ROUTE_DATA)

    assert response.status_code == 404


def test_list_routes_sorted_by_length_desc(client, monkeypatch):
    calls = []

    def fake_fetch_route_steps(origin, destination, vias):
        calls.append(vias)
        if len(calls) == 1:
            return [STEP_NORTH]
        return [STEP_NORTH, STEP_EAST]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    client.post("/routes", json={**ROUTE_DATA, "name": "短いルート"})
    client.post("/routes", json={**ROUTE_DATA, "name": "長いルート"})

    response = client.get("/routes?sort=length_km&order=desc")

    assert response.status_code == 200
    assert [route["name"] for route in response.json()] == ["長いルート", "短いルート"]


def test_list_routes_rejects_unknown_sort(client):
    response = client.get("/routes?sort=name")

    assert response.status_code == 422


def test_get_route_returns_shape_but_list_does_not(client, monkeypatch):
    def fake_fetch_route_steps(origin, destination, vias):
        return [STEP_NORTH, STEP_EAST]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    client.post("/routes", json=ROUTE_DATA)

    detail = client.get("/routes/1").json()
    assert polyline.decode(detail["encoded_polyline"]) == STEP_NORTH + STEP_EAST

    listed = client.get("/routes").json()
    assert "encoded_polyline" not in listed[0]

def test_create_route_sends_origin_and_destination_to_google(client, monkeypatch):
    calls = []

    def fake_fetch_route_steps(origin, destination, vias):
        calls.append((origin, destination))
        return [STEP_NORTH]

    monkeypatch.setattr(routes_router, "fetch_route_steps", fake_fetch_route_steps)

    client.post("/routes", json=(ROUTE_DATA))

    assert calls == [(
        (ROUTE_DATA["origin_lat"], ROUTE_DATA["origin_lng"]),
        (ROUTE_DATA["destination_lat"],ROUTE_DATA["destination_lng"]),
    )]
