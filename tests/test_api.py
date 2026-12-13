import shutil

import pytest

from smartmess import DEFAULT_CSV, create_app

PREDICT = dict(date="2026-10-30", meal="lunch", special=3, nonveg=1, dessert=0, exam=0, festival=0)
LOG = dict(date="2026-11-02", meal="lunch", prepared=300, served=280, exam=0, festival=0)


@pytest.fixture
def client(tmp_path):
    csv = tmp_path / "log.csv"
    shutil.copy(DEFAULT_CSV, csv)
    return create_app(csv, config={"OPEN_DEMO_LOG": True}).test_client()


@pytest.mark.parametrize("url", ["/", "/app.js", "/api/menu", "/api/metrics", "/api/stats"])
def test_pages_load(client, url):
    assert client.get(url).status_code == 200


def test_predict(client):
    result = client.post("/api/predict", json=PREDICT).get_json()
    assert 0 <= result["predicted"] <= result["suggested"] <= 350


@pytest.mark.parametrize("change", [{"date": "x"}, {"meal": "zzz"}, {"special": 9}, {"model": "x"}, {"model": ["x"]}])
def test_bad_prediction_input(client, change):
    assert client.post("/api/predict", json={**PREDICT, **change}).status_code == 400


def test_empty_body(client):
    assert client.post("/api/predict").status_code == 400


@pytest.mark.parametrize("change", [{"served": -50}, {"served": 999}, {"prepared": "a"}, {"leftover_kg": "nan"}])
def test_bad_log_input(client, change):
    assert client.post("/api/log", json={**LOG, **change}).status_code == 400


def test_log_then_duplicate(client):
    assert client.post("/api/log", json=LOG).status_code == 200
    assert client.post("/api/log", json=LOG).status_code == 409


def test_log_locked_by_default(tmp_path):
    shutil.copy(DEFAULT_CSV, tmp_path / "log.csv")
    assert create_app(tmp_path / "log.csv").test_client().post("/api/log", json=LOG).status_code == 401
