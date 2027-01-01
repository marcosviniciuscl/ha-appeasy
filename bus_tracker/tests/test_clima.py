"""Previsão do tempo: leitura do Home Assistant, chuva no caminho e pista molhada."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from app.base import clima, ha

H = datetime(2026, 12, 30, 14, tzinfo=timezone.utc)
AS = lambda h, m=0: (H + timedelta(hours=h - 14, minutes=m)).timestamp()      # noqa: E731


@pytest.fixture
def casa(monkeypatch):
    """HA com uma entidade de clima; `casa["mm"]` é a chuva a partir das 14h."""
    c = {"mm": [0, 2, 4], "estado": "cloudy", "recursos": 3, "unidade": "mm", "pedidos": 0, "extra": []}

    def estados():
        return [{"entity_id": "sun.sun", "state": "x"}, *c["extra"],
                {"entity_id": "weather.casa", "state": c["estado"], "attributes": {
                    "supported_features": c["recursos"], "precipitation_unit": c["unidade"], "temperature": 25,
                    "cloud_coverage": 98.4, "wind_speed": 11.5, "friendly_name": "Casa"}}]

    def previsao(_):
        c["pedidos"] += 1
        if c["mm"] is None:
            raise OSError("fora do ar")
        return [{"datetime": (H + timedelta(hours=i)).isoformat(), "precipitation": mm, "cloud_coverage": 90 + i,
                 "temperature": 25, "wind_speed": 10} for i, mm in enumerate(c["mm"])]
    monkeypatch.setattr(ha, "estados", estados)
    monkeypatch.setattr(ha, "previsao_por_hora", previsao)
    return c


def test_a_chuva_e_a_da_viagem_e_nao_a_de_agora(casa):
    clima.atualizar(AS(14, 50))
    assert clima.no_caminho(AS(14, 50), 1200) == pytest.approx(1)       # 10 min a 0 mm e 10 a 2 mm: o exemplo do roteiro
    assert clima.no_caminho(AS(14, 10), 600) == 0
    assert clima.instante(AS(14, 50)) == [0, 90, 25, 10]


def test_a_pista_continua_molhada_e_sobrevive_ao_reinicio(casa):
    clima.atualizar(AS(15))
    casa["mm"] = [0, 0, 0, 0]
    clima.atualizar(AS(16, 30))                 # a previsão nova não apaga a chuva que já passou
    assert clima.molhada(AS(16, 30)) == pytest.approx(.5 * 2 + .5 * (.5 * 2))
    antes = clima.molhada(AS(17))
    clima.limpar()
    clima.carregar()
    assert clima.molhada(AS(17)) == antes == pytest.approx(.5 * 2)


def test_le_a_cada_meia_hora_e_falha_nao_apaga(casa):
    clima.atualizar(AS(14))
    clima.atualizar(AS(14, 20))
    assert casa["pedidos"] == 1
    casa["mm"] = None
    clima.atualizar(AS(14, 40))
    assert clima.no_caminho(AS(15), 3600) == 2 and clima.tela(AS(15))["ts"] == round(AS(14))
    casa["mm"] = [0, 5]
    clima.atualizar(AS(14, 46))                 # depois da falha, tenta em 5 min
    assert clima.no_caminho(AS(15), 3600) == 5
    assert clima.no_caminho(AS(23), 600) == 0 and clima.instante(AS(23)) is None      # velha demais


def test_entidade_sem_previsao_por_hora_usa_o_estado(casa):
    casa.update(recursos=1, estado="rainy")
    clima.atualizar(AS(14, 50))
    assert casa["pedidos"] == 0 and clima.no_caminho(AS(14, 50), 1200) == pytest.approx(.3)
    assert clima.tela(AS(14, 50))["por_hora"] is False


def test_unidade_e_entidade_escolhida(casa):
    casa.update(unidade="in", mm=[1])
    casa["extra"] = [{"entity_id": "weather.outra", "state": "pouring", "attributes": {}}]
    clima.atualizar(AS(14), "weather.casa")
    assert clima.no_caminho(AS(14), 600) == pytest.approx(25.4)
    clima.atualizar(AS(14, 1), "weather.outra")         # trocou nos ajustes: lê na hora
    assert clima.no_caminho(AS(14, 1), 600) == 4 and clima.tela(AS(14, 1))["entidade"] == "weather.outra"


def test_sem_entidade_nao_inventa(monkeypatch):
    monkeypatch.setattr(ha, "estados", lambda: [])
    clima.atualizar(AS(14))
    assert clima.instante(AS(14)) is None and clima.no_caminho(AS(14), 600) == 0 == clima.molhada(AS(14))
    json.dumps(clima.tela(AS(14)))
