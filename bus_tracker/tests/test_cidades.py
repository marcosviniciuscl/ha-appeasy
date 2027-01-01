"""Cidades embutidas, com trechos reais das respostas da API."""

import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.base import siumobile as api

LINHAS_THE = (
    'retornoJSONListaLinhas({"sucesso":true,"linhas":["'
    "{'cod':'54','sgl':'0004','nom':'I.A.P.C/CRISTO REI','codcid':'','praca':'THE'},"
    "{'cod':'2054','sgl':'0100A','nom':'REDONDA/TRIBUNAL DE JUSTICA','codcid':'','praca':'THE'}"
    '"]})')
PARADAS_THE = (
    'retornoJSON({"sucesso":true,"paradas":[{"cod":121,"siu":"","x":-42.802222,'
    '"y":-5.087950,"desc":"AV. MIGUEL ROSA (SUL) 1 ","cor":4}]})')


@pytest.fixture
def teresina(monkeypatch):
    pedidos = []

    class Resposta:
        def __init__(self, texto):
            self.text = texto

        def raise_for_status(self):
            pass

    def get(url, headers=None, timeout=None):
        pedidos.append(url)
        return Resposta(LINHAS_THE if "buscarLinhas" in url else PARADAS_THE)

    monkeypatch.setattr(api.requests, "get", get)
    api.configurar(cidade="teresina")
    yield pedidos
    api.configurar(cidade=api.CIDADE_PADRAO)


@pytest.mark.parametrize("chave", list(api.CIDADES))
def test_cidade_completa(chave):
    info = api.CIDADES[chave]
    assert set(info) - {"controle"} == {"nome", "base", "praca", "pacote", "fuso", "centro"}
    assert info["base"].endswith("/rest/ws")
    ZoneInfo(info["fuso"])


def test_teresina_linhas_e_paradas(teresina):
    assert api.linha_por_sigla("100A") == {
        "cod": 2054, "sgl": "0100A", "nom": "REDONDA/TRIBUNAL DE JUSTICA",
        "codcid": "", "praca": "THE"}
    assert api.paradas_proximas(-5.0892, -42.8019)[0] == {
        "cod": 121, "nome": "AV. MIGUEL ROSA (SUL) 1", "lat": -5.08795, "lon": -42.802222}
    assert all(u.startswith("http://siumobile.setut.com.br:6060/siumobile-ws-v01/rest/ws/")
               for u in teresina)


def test_trocar_de_cidade_limpa_os_caches():
    # os códigos se repetem entre cidades
    api._guardar("iti", 1, 1000, lambda: ["feira"])
    api.configurar(cidade="teresina")
    assert api._guardar("iti", 1, 1000, lambda: ["teresina"]) == ["teresina"]
    api.configurar(cidade=api.CIDADE_PADRAO)
