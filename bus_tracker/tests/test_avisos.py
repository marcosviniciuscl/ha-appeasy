"""Avisos novos: hora de sair, último ônibus, comparação, contato, linha parada e resumo."""

import json
from datetime import datetime, timedelta

import pytest

from app.base import ha, siumobile as api
from app.memoria import voltas
from app.painel import webapp
from app.viagem import avisos, diario
from test_pontos import dias_uteis, olhar, viagem_as
from test_viagem import (TZ, Mundo, circulando, hora, ida_do_trabalho, livre, p, tocar,
                         tocaram, viagem_completa)


@pytest.fixture
def mundo(monkeypatch):
    monkeypatch.setattr(api, "paradas_proximas", lambda *a, **k: [])
    api.previsoes_falhas.clear()

    def novo(**t):
        m = Mundo(monkeypatch, **t)
        m.agora = hora(4)
        return m
    return novo


def com(m, texto):
    return [(a, d) for a, d in m.avisos() if texto in d["title"] + d["message"]]


# ------------------------------------------------------------ hora de sair
def perto(mundo, sai_s, **aj):
    """Trabalho a 4 min a pé do ponto; ônibus a 18 km/h, que leva 13 min até ele."""
    m = livre(mundo, zona_saida="zone.trabalho")
    m.cfg["ajustes"].update(aj)
    m.estados["zone.trabalho"]["attributes"].update(latitude=p(4000, 300)[0], longitude=p(4000, 300)[1])
    m.pessoa(p(4000, 300))
    return m, lambda s: m.bus.update(b1=(s - sai_s) * 5) if s >= sai_s else None


def test_avisa_antes_da_hora_de_sair_e_na_hora(mundo):
    m, passo = perto(mundo, 5600)
    m.rodar(hora(16), hora(17, 44), passo)
    (antes, d), = [(a, d) for a, d in tocaram(m) if "para pegar a 001" in d["message"]]
    (na_hora, _), = [(a, d) for a, d in tocaram(m) if d["message"].startswith("Saia agora")]
    assert any(f"(em {n} min)" in d["message"] for n in (4, 5)) and "4 min a pé" in d["message"]
    assert 3.5 <= (na_hora - antes).total_seconds() / 60 <= 5.5


def preso(mundo, monkeypatch, etas):
    """Ônibus com a previsão ditada por `etas` ({segundos: min}); devolve (seg, r["sair"], texto)."""
    m, _ = perto(mundo, 0)
    m.bus = {"b1": 100}
    ini, visto = hora(17, 31), []
    m.agora = ini
    def eta(*a, **k):
        s = (m.agora - ini).total_seconds()
        base = max(t for t in etas if t <= max(s, 0))
        return etas[base] - (max(s, 0) - base) / 60, "aprendido"
    monkeypatch.setattr(m.motor, "_eta", eta)

    def passo(s):
        r = m.motor.rastreios.get("t1")
        if r:
            visto.append((s, r.get("sair"), r.get("texto") or ""))
    m.rodar(ini, ini + timedelta(minutes=8), passo)
    return m, visto


def test_saia_agora_so_na_hora_e_nao_oscila(mundo, monkeypatch):
    """Como em 30/12: a previsão adia 1 min no caminho e depois adianta 2 min."""
    # 4 min a pé + 2 de folga: a saída é quando faltam ~6 min
    m, visto = preso(mundo, monkeypatch, {0: 11, 240: 8.3, 270: 6.0, 300: 7.0})
    pe = m.motor.rastreios["t1"]["ponto"]["tempo_min"]
    (quando, _), = [(a, d) for a, d in tocaram(m) if d["message"].startswith("Saia agora")]
    s = (quando - hora(17, 31)).total_seconds()
    assert 270 <= s <= 330, pe                       # antes da correção tocava perto de 180
    marcas = [x[1] for x in visto]
    i = marcas.index(True)
    assert not any(marcas[:i]) and all(marcas[i:])   # não volta a contar por 1 min de atraso
    assert all(t.startswith("Saia agora") == bool(f) for _, f, t in visto if t.startswith("Saia"))


def test_saia_agora_volta_a_contar_se_o_onibus_atrasa_muito(mundo, monkeypatch):
    m, visto = preso(mundo, monkeypatch, {0: 7, 150: 16})
    marcas = [bool(x[1]) for x in visto]
    assert True in marcas and not marcas[-1]
    assert not visto[-1][2].startswith("Saia agora")


def test_antes_de_ficar_livre_so_o_aviso_com_antecedencia(mundo):
    m, passo = perto(mundo, 4950)
    m.rodar(hora(16), hora(17, 29), passo)
    (quando, d) = m.avisos()[0]
    assert quando >= hora(17, 25) and d["message"].startswith("Saia às 17:30")
    assert len(tocaram(m)) == 1 and not com(m, "Saia agora")
    m, passo = perto(mundo, 4950, avisar_saida_min=0)
    m.rodar(hora(16), hora(17, 29), passo)
    assert m.envios == []


def test_aviso_em_cima_da_hora_nao_toca_duas_vezes(mundo):
    m, passo = perto(mundo, 5600, avisar_saida_min=1)
    m.rodar(hora(16), hora(17, 44), passo)
    assert len([1 for _, d in tocaram(m) if "Saia" in d["message"][:5]]) == 1


# ------------------------------------------------------------- 059 ou 085?
def onibus(linha, passa, chega, risco="ok"):
    return {"id": linha, "linha": linha, "eta_min": passa, "chega_min": chega, "risco": risco,
            "ponto": {"tempo_min": 5}}


@pytest.mark.parametrize("b1, b2, melhor", [
    ((8, 40), (15, 30), 1),       # passa depois e chega bem antes
    ((8, 40), (15, 38), 0),       # ganho pequeno: não larga o primeiro
    ((8, 30), (15, 40), 0)])
def test_escolhe_quem_chega_antes(b1, b2, melhor):
    ops = [b1, b2]
    assert avisos.melhor_chegada(ops, lambda x: x[0], lambda x: x[1]) == ops[melhor]


def test_frase_da_comparacao(mundo):
    m = mundo()
    m.agora = hora(18)
    a, b = onibus("059", 15, 30), onibus("085", 8, 40)
    info = {"destino": {"nome": "Casa"}, "alvo_min": -5, "tipo_horario": "liberado", "onibus": [a, b]}
    f = m.motor._hhmm
    assert avisos.comparar(info, a, f) == "Chega ~18:30. A 085 passa antes, mas chega depois (~18:40)."
    b.update(eta_min=20)
    assert avisos.comparar(info, a, f) == "Chega ~18:30, antes da 085 (~18:40)."
    b.update(risco="perdeu")
    assert avisos.comparar(info, a, f) == "Chega ~18:30."
    assert avisos.comparar({**info, "destino": None}, a, f) == ""


def test_duas_linhas_na_viagem_inteira(mundo, monkeypatch):
    """A 002 passa depois, mas vai muito mais rápido até o destino."""
    m = livre(mundo, linhas=["001", "002"], zona_saida="zone.trabalho")
    linhas = [{"cod": 1, "sgl": "001", "nom": "A"}, {"cod": 2, "sgl": "002", "nom": "B"}]
    monkeypatch.setattr(api, "buscar_linhas", lambda forcar=False: linhas)
    monkeypatch.setattr(api, "itinerarios_da_linha", lambda c, s: [6 + c])
    pos = {7: ("lento", 0), 8: ("rapido", 0)}
    monkeypatch.setattr(api, "veiculos_do_itinerario", lambda c: [
        {"numVeicGestor": pos[c][0], "lat": p(m.bus[c])[0], "long": 0.0, "flagAnimacao": "true"}]
        if c in m.bus else [])
    tempo = {"1": 300.0, "2": 90.0}          # segundos por km
    monkeypatch.setattr("app.memoria.tempos.segundos", lambda li, it, a, b, h: (b - a) / 1000 * tempo[str(li).lstrip("0")])
    m.bus = {7: 100, 8: 100}                 # 001: passa 19,5 min; 002: 5,9 min... 002 atrasada
    monkeypatch.setattr(m.motor, "_eta", lambda b, s, c=None: ((14.0 if b["linha"] == "001" else 20.0), "aprendido"))
    m.rodar(hora(16), hora(17, 31), lambda s: None)
    r = m.motor.rastreios["t1"]
    assert r["linha"] == "002"
    assert "A 001 passa antes, mas chega depois" in r["texto"]


# --------------------------------------------------------- último ônibus
def noite(m, *horas):
    """4 dias úteis em que o ônibus passou no ponto (4 km, 12 min depois) nessas horas."""
    olhar(dias_uteis(4))
    for d in dias_uteis(4):
        viagem_as(d, 6, 0)
        for h, mi in horas:
            viagem_as(d, h, mi)


def test_ultimo_onibus_avisa_uma_vez_quando_so_resta_um(mundo):
    m = livre(mundo, zona_saida="zone.trabalho")
    noite(m, (19, 0), (20, 40), (21, 50))
    m.rodar(hora(16), hora(23, 30), lambda s: None)
    (quando, d), = com(m, "Último ônibus")
    assert hora(20, 35) <= quando <= hora(20, 55)       # depois que o das 20:52 deixa de dar tempo
    assert "~22:0" in d["message"] and "4 de 4 dias úteis" in d["message"]


@pytest.mark.parametrize("caso", ["poucos dias", "nao foi", "em casa", "desligado", "encerrou"])
def test_ultimo_onibus_cala(mundo, caso):
    m = livre(mundo, zona_saida="zone.trabalho")
    noite(m, (19, 0), (21, 50))
    if caso == "poucos dias":
        voltas._viagens[:] = [v for v in voltas._viagens
                              if v["i"] > dias_uteis(2)[-1].replace(hour=0).timestamp()]
    if caso == "nao foi":
        m.pessoa(p(4000, 300))
    if caso == "desligado":
        m.cfg["ajustes"]["aviso_ultimo_onibus"] = False

    def passo(s):
        if caso == "em casa" and s == 7200:
            m.pessoa(p(10000, 300))
        if caso == "encerrou" and s == 7200:
            m.motor.parar_pelo_usuario("t1")
    m.rodar(hora(16), hora(23, 30), passo)
    assert not com(m, "Último ônibus")


def test_ultimo_onibus_nao_repete_depois_de_reiniciar(mundo):
    m = livre(mundo, zona_saida="zone.trabalho")
    noite(m, (21, 50))
    m.rodar(hora(16), hora(20, 30), lambda s: None)
    assert len(com(m, "Último ônibus")) == 1
    m.reiniciar()
    m.rodar(hora(20, 30), hora(21, 30), lambda s: None)
    assert len(com(m, "Último ônibus")) == 1


# ---------------------------------------------------------- linha parada
def test_linha_sem_onibus_avisa_uma_vez_no_horario(mundo):
    m = mundo()
    olhar(dias_uteis(4))
    for d in dias_uteis(4):
        viagem_as(d, 6, 0)
    m.previsoes = [{"prev": "9 Minutos", "sgLin": "300"}]
    m.rodar(hora(5), hora(8), lambda s: None)
    (quando, d), = com(m, "sem ônibus na rua")
    assert hora(6) <= quando <= hora(6, 5) and "4 de 4 dias úteis" in d["message"]


@pytest.mark.parametrize("caso", ["cidade muda", "tem onibus", "previsto", "pouco historico",
                                  "nao costuma", "falha"])
def test_linha_parada_cala_na_duvida(mundo, caso):
    m = mundo()
    dias = dias_uteis(4)
    olhar(dias if caso != "pouco historico" else dias[:2])
    for d in dias:
        viagem_as(d, 6 if caso != "nao costuma" else 12, 0)
    m.previsoes = [] if caso == "cidade muda" else [
        {"prev": "9 Minutos", "sgLin": "001" if caso == "previsto" else "300"}]
    m.api_fora = caso == "falha"
    if caso == "falha":
        m.motor.itinerarios["1"] = {"prox": hora(9).timestamp(), "its": [(7, 0)]}
    m.rodar(hora(5), hora(8), circulando(m) if caso == "tem onibus" else lambda s: None)
    assert not com(m, "sem ônibus na rua")


# --------------------------------------------------------------- contato
VICTORIA = {"notify": "mobile_app_vic", "nome": "Victoria", "modo": "perguntar"}


def para_contato(m, monkeypatch):
    lista = []
    antigo = ha.chamar_servico

    def servico(dom, srv, dados):
        if srv == "mobile_app_vic":
            lista.append((m.agora, dados))
            return 200
        return antigo(dom, srv, dados)
    monkeypatch.setattr(ha, "chamar_servico", servico)
    return lista


def test_contato_sempre_recebe_uma_vez_com_a_hora(mundo, monkeypatch):
    m = mundo(avisar={**VICTORIA, "modo": "sempre"})
    lista = para_contato(m, monkeypatch)
    m.rodar(hora(6, 20), hora(7, 10), viagem_completa(m, 60))
    (quando, d), = lista
    assert d["title"] == "Marcos embarcou"
    h = d["message"].split("das ")[1][:5]
    real = hora(6, 20) + timedelta(seconds=1296)
    prev = hora(int(h[:2]), int(h[3:]))
    assert abs((prev - real).total_seconds()) <= 6 * 60 and quando < real


def test_contato_so_quando_a_pessoa_pede(mundo, monkeypatch):
    m = mundo(avisar=VICTORIA)
    lista = para_contato(m, monkeypatch)
    m.rodar(hora(6, 20), hora(6, 34), viagem_completa(m, 60))
    assert lista == [] and com(m, "Quer avisar Victoria?")
    tocar(m, "AVISAR|t1")
    tocar(m, "AVISAR|t1")
    assert len(lista) == 1
    assert m.motor.estado_publico()["rastreios"][0]["contato"] == "enviado"


def test_sem_contato_nada_muda(mundo, monkeypatch):
    m = mundo()
    lista = para_contato(m, monkeypatch)
    m.rodar(hora(6, 20), hora(7, 10), viagem_completa(m, 60))
    assert lista == [] and not com(m, "Quer avisar")


def test_trajeto_guarda_o_contato():
    f = webapp.Handler._contato
    assert f(VICTORIA) == VICTORIA and f(None) == {} and f({"notify": "Victoria"}) == {}


def test_celular_mostra_o_dono(mundo, monkeypatch):
    m = mundo()
    m.agora = hora(12)
    monkeypatch.setattr(ha, "estados", lambda: [{"entity_id": "person.v", "attributes": {
        "friendly_name": "Victoria", "device_trackers": ["device_tracker.moto_e32_2"]}}])
    monkeypatch.setattr(ha, "servicos", lambda: [
        {"domain": "notify", "services": {"mobile_app_moto_e32": {}, "mobile_app_x": {}}}])
    assert [n["dono"] for n in m.motor.pessoas_ha()[2]] == ["Victoria", ""]


# ---------------------------------------------------------------- resumo
def test_resumo_mede_a_viagem_simulada(mundo):
    m = mundo()
    m.rodar(hora(6, 20), hora(7, 10), viagem_completa(m, 60))
    (s,) = avisos.resumir(json.loads(json.dumps(diario.listar())), hora(8).timestamp())
    assert s["viagens"] == 1 and s["espera"]["min"] <= 8
    assert 11 <= s["rapida"]["min"] <= 16 and s["rapida"]["linha"] == "001"      # 6 km a 25 km/h
    assert s["erro"]["min"] <= 3 and s["erro_chegada"]["min"] <= 7
    assert avisos.resumir(diario.listar(), hora(8).timestamp() + 8 * 86400) == []


def test_resumo_sai_no_sabado_sem_som_e_uma_vez(mundo):
    m = mundo()
    m.rodar(hora(6, 20), hora(7, 10), viagem_completa(m, 60))
    m.envios.clear()
    ini = datetime(2027, 1, 2, 8, 0, tzinfo=TZ)
    m.rodar(ini, ini + timedelta(hours=4), lambda s: None)
    (quando, d), = m.avisos()
    assert quando.hour == 9 and "1 viagem." in d["message"] and tocaram(m) == []


def test_semana_sem_viagem_nao_manda_resumo(mundo):
    m = mundo()
    ini = datetime(2027, 1, 2, 8, 0, tzinfo=TZ)
    m.rodar(ini, ini + timedelta(hours=4), lambda s: None)
    assert m.envios == []


def test_dia_inteiro_com_historico_nao_vira_enxurrada(mundo):
    """Do trabalho para casa, com tudo ligado: nada de madrugada e poucos toques."""
    m = livre(mundo, zona_saida="zone.trabalho")
    noite(m, *[(h, 0) for h in range(7, 23)])
    m.rodar(hora(12), hora(23, 59), ida_do_trabalho(m, (330 + 5) * 60))
    m.rodar(hora(0, 0, 29), hora(6, 0, 29), lambda s: m.pessoa(p(10000, 300)))
    assert all(hora(17, 20) <= a <= hora(19) for a, _ in m.avisos())
    assert len(tocaram(m)) <= 8 and len(m.envios) < 50
