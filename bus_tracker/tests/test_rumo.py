"""Seta de direção dos ônibus no mapa."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.base import geo
from app.motor.engine import _rumo_mapa

# rua de 3 km para o norte; a linha vai e volta por ela
IDA_E_VOLTA = geo.Rota([(0, 0), (0.027, 0), (0, 0)])
NORTE = geo.Rota([(0, 0), (0.027, 0)])


def bus(rota, lat, lon=0.0, **k):
    s, offset = rota.projetar((lat, lon))
    return {"lat": lat, "lon": lon, "s": s, "offset": offset, **k}


def test_segue_o_tracado_mesmo_sem_direcao_e_no_fim_da_linha():
    assert _rumo_mapa(bus(NORTE, 0.01), NORTE) == 0
    assert _rumo_mapa(bus(NORTE, 0.027), NORTE) == 0


@pytest.mark.parametrize("extra,esperado", [
    ({"direcao": 0}, 0), ({"direcao": 4}, 180), ({"rumo": 178.0}, 180)])
def test_rua_de_ida_e_volta_usa_a_direcao_para_desempatar(extra, esperado):
    assert _rumo_mapa(bus(IDA_E_VOLTA, 0.01, **extra), IDA_E_VOLTA) == esperado


def test_indice_da_cidade_nao_e_grau():
    assert _rumo_mapa({"direcao": 2, "s": None}, None) == 90
    assert _rumo_mapa(bus(NORTE, 0.01, 0.02, direcao=6), NORTE) == 270   # fora do traçado
    assert _rumo_mapa({"direcao": 200, "s": None}, None) == 200
    assert _rumo_mapa({"s": None}, None) is None
