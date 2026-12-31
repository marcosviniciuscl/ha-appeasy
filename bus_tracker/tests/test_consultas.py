"""Menos consultas à cidade: o que espera, o que não pode esperar e o que fica em disco."""

import json
import os
from datetime import timedelta

import pytest

from app.base import consultas, guardado, rotas, siumobile as api
from app.memoria import cidade, saidas
from test_viagem import dias_uteis_antes, hora, mundo, p         # noqa: F401


@pytest.fixture
def dois(mundo, monkeypatch):                  # noqa: F811
    """Uma linha com ida (7), volta (8) e uma variação rara (9); `onde` diz em qual está o ônibus."""
    m = mundo()
    m.procurou, m.leu, m.onde = [], [], {}
    m.ativos = [7, 8, 9]

    def its(*_):
        m.procurou.append(m.agora)
        if m.api_fora:
            raise OSError("fora")
        return list(m.ativos)

    def veiculos(c):
        m.leu.append((c, m.agora))
        if m.api_fora:
            raise OSError("fora")
        return [{"numVeicGestor": v, "lat": p(s)[0], "long": p(s)[1], "flagAnimacao": "true"}
                for v, (i, s) in m.onde.items() if i == c]
    monkeypatch.setattr(api, "itinerarios_da_linha", its)
    monkeypatch.setattr(api, "veiculos_do_itinerario", veiculos)
    m.motor.cfg["trajetos"] = []
    m.motor.cfg["mapa"]["onibus"] = ["001"]
    m.agora = hora(12)
    return m


def ciclos(m, n, passo=30):
    for _ in range(n):
        m.motor.ciclo()
        m.agora += timedelta(seconds=passo)


def lidas(m, c):
    return sum(x == c for x, _ in m.leu)


def test_onibus_no_mapa_todo_ciclo_e_o_resto_a_cada_minuto(dois):
    dois.onde = {"b": (7, 1000)}
    ciclos(dois, 20)                                    # 10 min
    assert lidas(dois, 7) == 20 and lidas(dois, 8) == lidas(dois, 9) == 10
    assert len(dois.procurou) == 2


def test_linha_sem_nada_procura_a_cada_5_min(dois):
    dois.ativos = []
    ciclos(dois, 120)                                   # 1 h
    assert len(dois.procurou) == 12 and not dois.leu
    assert "1" in dois.motor.vazias


def test_perto_de_uma_saida_conhecida_procura_a_cada_minuto(dois):
    dois.ativos = []
    for d in dias_uteis_antes(2):
        saidas._dia("1|7", d)["s"].append(12 * 60 + 10)
        saidas._dia("1|7", d)["h"].append(12)
    dois.agora = hora(12, 5)
    ciclos(dois, 10)
    assert len(dois.procurou) == 5


def test_no_horario_do_trajeto_procura_a_cada_minuto(mundo, monkeypatch):      # noqa: F811
    m, vezes = mundo(), []
    monkeypatch.setattr(api, "itinerarios_da_linha", lambda *a: vezes.append(m.agora) or [])
    m.agora = hora(6, 20)
    ciclos(m, 10)
    assert len(vezes) == 5


def test_na_volta_do_terminal_o_onibus_nao_some(dois):
    dois.onde = {"b": (7, 11900)}
    ciclos(dois, 2)                                     # no 2º ciclo só o 7 é lido
    dois.onde = {"b": (8, 0)}
    dois.motor.ciclo()
    assert dois.motor.onibus["b"]["cod_it"] == 8 and dois.motor.onibus["b"]["ts"] == dois.agora.timestamp()


def test_sumiu_de_todos_procura_itinerario_novo_uma_vez(dois):
    dois.onde = {"b": (7, 11900)}
    ciclos(dois, 3)
    dois.onde = {}
    n = len(dois.procurou)
    ciclos(dois, 4)
    assert len(dois.procurou) == n + 1


def test_onibus_em_dois_itinerarios_nao_troca_a_cada_leitura(dois, monkeypatch):
    monkeypatch.setattr(api, "veiculos_do_itinerario", lambda c: [
        {"numVeicGestor": "b", "lat": p(1000)[0], "long": p(1000)[1]}] if c in (7, 8) else [])
    vistos = set()
    for _ in range(8):
        ciclos(dois, 1)
        vistos.add(dois.motor.onibus["b"]["cod_it"])
    assert vistos == {8}


def test_api_fora_nao_vira_linha_vazia_e_volta_sozinha(dois):
    dois.onde = {"b": (7, 1000)}
    ciclos(dois, 2)
    dois.api_fora = True
    ciclos(dois, 20)
    assert dois.motor.erro_ciclo and "1" not in dois.motor.vazias
    dois.api_fora = False
    ciclos(dois, 3)
    assert "b" in dois.motor.onibus and not dois.motor.erro_ciclo


def test_tracado_com_erro_nao_derruba_a_leitura(dois, monkeypatch):
    def erro(c):
        raise OSError("fora")
    monkeypatch.setattr(api, "rota_do_itinerario", erro)
    dois.onde = {"b": (7, 1000)}
    ciclos(dois, 2)
    assert "b" in dois.motor.onibus


def test_reinicio_lembra_os_itinerarios(dois):
    ciclos(dois, 1)
    dois.motor.itinerarios.clear()
    guardado.limpar()
    dois.ativos = [7]
    dois.motor.ciclo()
    assert [c for c, _ in dois.motor.itinerarios["1"]["its"]] == [7, 8, 9]


# ------------------------------------------------------------------ disco
def test_guardado_vale_depois_do_reinicio_e_quando_a_cidade_falha(monkeypatch):
    agora, n = [1e9], []
    monkeypatch.setattr(guardado.time, "time", lambda: agora[0])

    def buscar(volta=(1, 2)):
        n.append(1)
        if volta == "erro":
            raise OSError("fora")
        return list(volta)
    pegar = lambda *a: guardado.lembrar("cidade", "x", 100, lambda: buscar(*a))       # noqa: E731
    with pytest.raises(OSError):
        pegar("erro")
    assert pegar() == [1, 2]
    guardado.limpar()
    assert pegar() == [1, 2] and len(n) == 2
    agora[0] += 200
    assert pegar("erro") == [1, 2] and pegar("erro") == [1, 2] and len(n) == 3      # espera para tentar
    agora[0] += guardado.TENTAR_S
    assert pegar(()) == [1, 2] and len(n) == 4                                    # vazio não apaga
    guardado.renovar()
    assert pegar((3,)) == [3]


def test_guardado_tem_limite(monkeypatch):
    monkeypatch.setitem(guardado.MAX_ARQS, "caminhada", 50)
    for i in range(202):
        guardado.por("caminhada", i, [i])
    assert len(os.listdir(os.path.join(guardado.DIR, "caminhada"))) <= 151


def test_caminhada_serve_para_quem_andou_poucos_metros_e_falha_nao_fica(monkeypatch):
    n, fora = [], [True]

    def osrm(a, b):
        n.append(a)
        if fora[0]:
            raise OSError("fora")
        return {"dist_m": 500.0, "pontos": [list(a), list(b)], "fonte": "ruas"}
    monkeypatch.setattr(rotas, "_osrm", osrm)
    agora = [1e9]
    monkeypatch.setattr(guardado.time, "time", lambda: agora[0])
    a, b = (-12.25000, -38.95000), (-12.25500, -38.95000)
    assert rotas.caminhada(a, b)["fonte"] == "reta"
    fora[0] = False
    agora[0] += guardado.TENTAR_S
    assert rotas.caminhada(a, b)["fonte"] == "ruas"
    assert rotas.caminhada((-12.25008, -38.95008), b)["fonte"] == "ruas" and len(n) == 2


def test_perto_usa_o_guardado_so_com_a_cidade_toda_vista(monkeypatch):
    pedidos = []
    monkeypatch.setattr(cidade, "paradas", lambda: [{"cod": 1, "nome": "A", "lat": -12.25, "lon": -38.95}])
    monkeypatch.setattr(api, "paradas_proximas", lambda *a: pedidos.append(a) or [])
    visto = {"vistas": 1, "total": 2}
    monkeypatch.setattr(cidade, "andamento", lambda: visto)
    assert len(cidade.perto(-12.25, -38.95, 1000)) == 1 and len(pedidos) == 1
    visto["vistas"] = 2
    assert len(cidade.perto(-12.25, -38.95, 1000)) == 1 and len(pedidos) == 1
    assert cidade.perto(-12.35, -38.95, 1000) == [] and len(pedidos) == 2


# --------------------------------------------------------------- contador
def test_contador_por_tipo_e_por_dia(monkeypatch):
    class R:
        text = 'retornoJSON({"previsoes": []})'
        raise_for_status = staticmethod(lambda: None)
    monkeypatch.setattr(api.requests, "get", lambda *a, **k: R)
    for _ in range(3):
        api.previsoes_da_parada(1)
    consultas.contar("caminhada")
    d, = consultas.tela()["dias"]
    assert d["total"] == 3 and d["tipos"] == {"previsao": 3, "caminhada": 1} and sum(d["horas"]) == 3
    consultas.salvar(force=True)
    antes = json.dumps(consultas._dias)
    consultas._dias.clear()
    consultas.carregar()
    assert json.dumps(consultas._dias) == antes
