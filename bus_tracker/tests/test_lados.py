"""Os dois lados do ponto: o outro lado da rua no mesmo card, com o destino e um ícone."""

import pytest

import cidade
import pontos
import siumobile as api
from test_viagem import Mundo, hora, p


def parada(cod, nome, m, lado=0.0):
    return {"cod": cod, "nome": nome, "lat": p(m, lado)[0], "lon": p(m, lado)[1]}


ALVO = parada(1, "COND. VERDE AGUA (CHEGADA)", 4000)


def test_mesmo_nome_do_outro_lado_e_em_sentido_oposto_vira_par():
    outro = parada(2, "CONDOMINIO VERDE ÁGUA (SAIDA)", 4000, 90)
    assert pontos.outros_lados(ALVO, [outro], {"1": [0.0], "2": [180.0]}) == [outro]


def test_mesmo_nome_no_mesmo_sentido_nao_e_o_outro_lado():
    seguinte = parada(2, "COND. VERDE AGUA", 4120)
    assert pontos.outros_lados(ALVO, [seguinte], {"1": [0.0], "2": [5.0]}) == []


def test_longe_demais_ou_outro_nome_fica_de_fora():
    longe = parada(2, "COND. VERDE AGUA (SAIDA)", 4000, 200)
    outro = parada(3, "POSTO SHELL", 4000, 30)
    assert pontos.outros_lados(ALVO, [longe, outro], {"1": [0.0], "2": [180.0], "3": [180.0]}) == []


def test_sem_rumo_so_vale_saida_e_chegada_no_nome():
    saida = parada(2, "COND. VERDE AGUA (SAIDA)", 4000, 60)
    sem_lado = {**saida, "cod": 3, "nome": "COND. VERDE AGUA"}
    assert pontos.outros_lados(ALVO, [saida], {}) == [saida]
    assert pontos.outros_lados(ALVO, [sem_lado], {}) == []


def test_endereco_precisa_da_mesma_rua_e_ficar_bem_perto():
    a = parada(1, "R. Papa Joao XXIII, 945 - Chacara Sao Cosme", 4000)
    b = parada(2, "R. Papa Joao XXIII, 976-980 - Chacara Sao Cosme", 4000, 8)
    c = parada(3, "R. Papa Joao XXIII, 1200", 4000, 60)
    rumos = {"1": [0.0], "2": [180.0], "3": [180.0]}
    assert pontos.outros_lados(a, [b, c], rumos) == [b]


def test_no_mesmo_sentido_fica_o_mais_perto_e_cruzamento_tem_ate_tres():
    perto = parada(2, "COND. VERDE AGUA (SAIDA)", 4000, 40)
    marginal = parada(3, "COND. VERDE AGUA (SAIDA)", 4000, 120)
    cruza = parada(4, "COND. VERDE AGUA", 4050, -50)
    rumos = {"1": [0.0], "2": [180.0], "3": [178.0], "4": [180.0]}
    assert pontos.outros_lados(ALVO, [marginal, perto], rumos) == [perto]
    rumos["4"] = [90.0]                 # rua que cruza: não é oposto ao alvo
    assert pontos.outros_lados(ALVO, [perto, cruza], rumos) == [perto]


@pytest.mark.parametrize("destino, icone", [
    ("Jaíba / Aeroporto", "aviao"), ("TERMINAL CENTRAL", "terminal"), ("Centro", "centro"),
    ("Centro de Abastecimento", "compras"), ("HOSPITAL CLERISTON ANDRADE", "saude"),
    ("UEFS", "estudo"), ("Ocupação Nova", "bairro"), ("Jaíba", "bairro")])
def test_icone_pela_palavra_do_destino(destino, icone):
    assert pontos.icone(destino) == icone


@pytest.fixture
def m(monkeypatch):
    monkeypatch.setattr(api, "linhas_da_parada", lambda c: [])
    api.previsoes_falhas.clear()
    pontos._lados.clear()
    m = Mundo(monkeypatch)
    m.agora = hora(12)
    m.motor.cfg["trajetos"] = []
    m.motor.cfg["mapa"]["onibus"] = ["001"]
    return m


def test_card_do_ponto_traz_os_dois_sentidos_com_uma_consulta_so(m, monkeypatch):
    pedidos = []
    outro = parada(9001, "P4000", 4000, 40)
    monkeypatch.setattr(api, "paradas_proximas", lambda *a, **k: pedidos.append(a) or [outro])
    monkeypatch.setattr(cidade, "andamento", lambda: {"total": 0, "vistas": 0})
    # a rua de teste é norte-sul: o outro lado tem um itinerário indo para o sul
    monkeypatch.setattr(pontos, "_rumos", lambda linhas, c: [180.0] if str(c) == "9001" else [0.0])
    m.bus = {"b1": 2000}
    m.motor.ciclo()
    r = pontos.ponto(m.motor, ["4000"], *p(4000), "P4000")
    assert [x["cods"] for x in r["lados"]] == [["4000"], ["9001"]]
    assert r["lados"][0]["aberto"] and not r["lados"][1]["aberto"]
    assert r["lados"][0]["proximo"]["linha"] and r["lados"][0]["icone"]
    pontos.ponto(m.motor, ["4000"], *p(4000), "P4000")
    assert len(pedidos) == 1            # o par fica guardado


def test_trajeto_que_desce_aqui_sugere_o_outro_lado(m, monkeypatch):
    monkeypatch.setattr(api, "paradas_proximas", lambda *a, **k: [parada(9001, "P4000 (SAIDA)", 4000, 40)])
    monkeypatch.setattr(cidade, "andamento", lambda: {"total": 0, "vistas": 0})
    monkeypatch.setattr(pontos, "_rumos", lambda linhas, c: [])
    m.motor.cfg["trajetos"] = [{"id": "t", "ativo": True, "pessoa": "", "destino": {"cod": "4000"}, "ponto": {}}]
    m.motor.ciclo()
    r = pontos.ponto(m.motor, ["4000"], *p(4000), "P4000 (CHEGADA)")
    assert [x["sugerido"] for x in r["lados"]] == [False, True]
    assert r["lados"][1]["destino"] == "Saída"          # sem linha conhecida ali, vale o cadastro


def test_cidade_fora_do_ar_nao_quebra_o_ponto_nem_guarda_a_falta(m, monkeypatch):
    def cai(*a, **k):
        raise RuntimeError("fora")
    monkeypatch.setattr(api, "paradas_proximas", cai)
    monkeypatch.setattr(cidade, "andamento", lambda: {"total": 0, "vistas": 0})
    m.motor.ciclo()
    assert pontos.ponto(m.motor, ["4000"], *p(4000), "P4000")["lados"] == []
    assert pontos._lados == {}


def test_saida_e_chegada_sao_par_mesmo_sem_rumo_oposto():
    """Fim de linha: o ônibus faz a volta e os rumos não são opostos, mas a cidade diz que são os dois sentidos."""
    saida = parada(2, "COND. VERDE AGUA (SAIDA)", 4000, 30)
    assert pontos.outros_lados(ALVO, [saida], {"1": [0.0], "2": [90.0]}) == [saida]


def test_verde_agua_chega_separado_e_o_card_traz_os_dois_sentidos(m, monkeypatch):
    chegada, saida = parada(4000, "COND. VERDE AGUA (CHEGADA)", 4000), parada(9001, "COND. VERDE AGUA (SAIDA)", 4000, 30)
    monkeypatch.setattr(api, "paradas_proximas", lambda *a, **k: [chegada, saida])
    monkeypatch.setattr(cidade, "andamento", lambda: {"total": 0, "vistas": 0})
    m.motor.ciclo()
    lista = pontos.proximos(m.motor)["pontos"]
    assert {"4000", "9001"} <= {c for x in lista for c in x["cods"]}
    assert all(len(x["cods"]) == 1 for x in lista)
    r = pontos.ponto(m.motor, ["4000"], *p(4000), "COND. VERDE AGUA (CHEGADA)")
    assert [x["cods"] for x in r["lados"]] == [["4000"], ["9001"]]
    assert r["lados"][0]["nome"] == "COND. VERDE AGUA"


@pytest.mark.parametrize("nome, curto", [
    ("Estr. do Aeroporto - Aeroporto", "Aeroporto"), ("TERMINAL CENTRAL - VIA SANTO ANTONIO", "TERMINAL CENTRAL"),
    ("R. Papa Joao XXIII, 945 - Chacara Sao Cosme", "Chacara Sao Cosme"), ("R. X, 120", "R. X"),
    ("TERMINAL CENTRAL (SAIDA)", "TERMINAL CENTRAL")])
def test_rotulo_curto_do_lugar(nome, curto):
    assert pontos._curto(nome) == curto


def _it(cod_it, fim_nome, cod=4000):
    return {"sigla": "059", "cod_it": cod_it, "rota": type("R", (), {"comprimento": 9000})(),
            "paradas": [{"cod": cod, "nome": "COND. VERDE AGUA (CHEGADA)", "s": 100},
                        {"cod": 1, "nome": fim_nome, "s": 9000}], "destino": "TAPERA II / TERMINAL CENTRAL"}


def test_botao_usa_a_ultima_parada_e_nunca_o_nome_da_linha():
    passam = [(_it(1, "Estr. do Aeroporto - Aeroporto"), 100, 4000, False), (_it(2, "unnamed road"), 100, 4000, False)]
    assert pontos._rotulo(passam) == "Aeroporto"
    assert pontos.icone(pontos._rotulo(passam)) == "aviao"


def test_botao_aberto_mostra_o_onibus_que_encabeca_a_lista():
    o = lambda linha, eta: {"linha": linha, "eta_min": eta, "termina": False, "no_terminal": False}  # noqa: E731
    lista = [o("059", 49.4), o("085", 49.1)]          # destaque primeiro, como na tela
    assert pontos._proximo(lista, True)["linha"] == "059"
    assert pontos._proximo(lista)["linha"] == "085"
