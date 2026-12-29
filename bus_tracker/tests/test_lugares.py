"""Busca de endereço, sem rede."""

import pytest

import lugares

CENTRO = (-12.25, -38.95)


class Resp:
    def __init__(self, dados):
        self.dados = dados

    def raise_for_status(self):
        pass

    def json(self):
        return self.dados


@pytest.fixture(autouse=True)
def limpo(monkeypatch):
    lugares._cache.clear()
    monkeypatch.setattr(lugares.time, "sleep", lambda s: None)


def test_le_o_endereco_e_guarda(monkeypatch):
    pedidos = []

    def get(url, **k):
        pedidos.append(k["params"])
        return Resp([{"lat": "-12.2", "lon": "-38.9", "name": "", "display_name": "x",
                      "address": {"road": "Rua Exemplo", "house_number": "10",
                                  "suburb": "Centro", "city": "Cidade"}},
                     {"lat": None, "lon": None, "name": "sem lugar"}])
    monkeypatch.setattr(lugares.requests, "get", get)
    lista, falhou = lugares.buscar("Rua Exemplo 10", CENTRO)
    assert not falhou and lista == [{"nome": "Rua Exemplo 10", "sub": "Centro, Cidade", "lat": -12.2,
                                     "lon": -38.9, "tipo": "endereco"}]
    assert lugares.buscar("rua  exemplo 10", CENTRO)[0] == lista and len(pedidos) == 1


def test_falha_nao_vira_lista_vazia_guardada(monkeypatch):
    def cai(*a, **k):
        raise OSError
    monkeypatch.setattr(lugares.requests, "get", cai)
    assert lugares.buscar("Rua Exemplo", CENTRO) == ([], True)
    monkeypatch.setattr(lugares.requests, "get", lambda *a, **k: Resp([]))
    assert lugares.buscar("Rua Exemplo", CENTRO) == ([], False)
