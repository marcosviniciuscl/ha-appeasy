"""Os sensores para quem pergunta de fora e o ritmo pelo contador de passos. Tudo inventado."""

from datetime import timedelta

import pytest

from app.base import ha
from app.viagem import caminhada, diario, entidades
from test_viagem import TRABALHO, hora, livre, mundo, p, viagem_completa  # noqa: F401

VEL = 1.1            # m/s de quem anda nos testes
CURVA = 1.3          # as ruas fazem a pessoa andar mais que a linha reta
SAI_S = 600          # sai 10 min depois de o teste começar
E = "sensor.bus_tracker_marcos"


@pytest.fixture
def cena(mundo, monkeypatch):  # noqa: F811
    """Trabalho a 900 m do ponto; GPS só ao sair e ao chegar, passos o tempo todo."""
    m = livre(mundo, zona_saida="zone.trabalho")
    m.pub = {}
    monkeypatch.setattr(ha, "definir_estado", lambda e, s, a: m.pub.update({e: (_num(s), a)}) or 200)
    monkeypatch.setattr(ha, "remover_estado", lambda e: m.pub.pop(e, None))
    return m


def _num(s):
    return int(s) if s.lstrip("-").isdigit() else s


def passos(m, metros):
    st = m.estados.get("sensor.iphone_distance")
    if not st or st["state"] != str(round(metros)):
        m.estados["sensor.iphone_distance"] = {
            "state": str(round(metros)), "last_updated": m.agora.isoformat(),
            "attributes": {"unit_of_measurement": "m"}}


def andar(m, dia, ate_s=99999, contador=True, passa_s=2400, manha=800):
    """Uma volta: sai às 17:40, anda até o ponto; o ônibus passa `passa_s` depois das 17:30."""
    total = 900 * CURVA
    v = 25 / 3.6
    vistos, mandou = [], set()
    m.agora = hora(17, 25, dia)
    m.pessoa(TRABALHO)

    def passo(s):
        m.bus = {"b1": max(0.0, 4000 - (passa_s - s) * v)} if s <= passa_s + 60 else {}
        andou = min(max(0.0, (s - SAI_S) * VEL), total)
        if contador:
            passos(m, manha + andou)
        for marca, em in (("saiu", 90 * CURVA), ("chegou", total)):
            if andou >= em and marca not in mandou:
                mandou.add(marca)
                m.pessoa(p(4000, 900 - andou / CURVA))

    fim = min(ate_s, SAI_S + total / VEL + 90)
    m.agora = ini = hora(17, 30, dia)
    n = 0
    while (m.agora - ini).total_seconds() <= fim:
        passo((m.agora - ini).total_seconds())
        if n % 2 == 0:
            m.motor.ciclo()
            m.motor.avaliar_trajetos()
            entidades.publicar(m.motor)
            vistos.append(((m.agora - ini).total_seconds(), dict(m.pub)))
        m.motor.tick_rastreios()
        m.agora += timedelta(seconds=15)
        n += 1
    assert [x["msg"] for x in m.motor.log if x["nivel"] == "error"] == []
    return vistos


def em(vistos, s):
    return min(vistos, key=lambda x: abs(x[0] - s))[1]


def fechar_dia(m):
    for c in list(m.motor.rastreios):
        m.motor.parar_rastreio(c, "fim do teste")


def aprender(m, dias=(28, 29, 30)):
    for d in dias:
        andar(m, d)
        fechar_dia(m)


def test_tres_caminhadas_ensinam_metros_e_ritmo(cena):
    aprender(cena)
    fs = caminhada._pessoas["m"]["feitas"]
    assert len(fs) == 3 and {f["de"] for f in fs} == {"zone.trabalho"}
    # conta desde a posição da saída, a 90 m do trabalho
    assert all(abs(f["m"] - 810 * CURVA) < 60 for f in fs)
    assert abs(caminhada.habitual("m", 9) - VEL) < .1


def test_no_meio_da_caminhada_sem_gps_acerta_o_tempo(cena):
    aprender(cena)
    v = em(andar(cena, 31), SAI_S + 600)
    falta = (900 * CURVA - 600 * VEL) / VEL / 60          # verdade: ~7,7 min
    estado, a = v[E + "_caminhada"]
    assert a["calculo"] == "passos" and a["andando"] and a["gps_ha_min"] >= 6
    assert abs(estado - falta) <= 1
    assert abs(a["ritmo_kmh"] - VEL * 3.6) < .4
    assert v[E][0] == "dá tempo"
    assert v[E][1]["resumo"].startswith("Dá tempo. A 001 passa às 18:")


def test_antes_de_aprender_responde_com_a_faixa(cena):
    v = em(andar(cena, 28), SAI_S + 600)
    estado, a = v[E + "_caminhada"]
    assert a["calculo"] == "faixa" and a["faltam_m_minimo"] < a["faltam_m"]
    verdade = 900 * CURVA - 600 * VEL
    assert a["faltam_m_minimo"] <= verdade <= a["faltam_m"] + 20
    assert "Faltam entre" in v[E][1]["resumo"]


def test_onibus_cedo_demais_nao_da_tempo(cena):
    aprender(cena)
    v = em(andar(cena, 31, passa_s=SAI_S + 780), SAI_S + 600)
    assert v[E][0] == "não dá tempo"
    assert v[E][1]["folga_min"] < 0 and "Você chegaria uns" in v[E][1]["resumo"]


def dois_onibus(cena, monkeypatch, *onibus):
    """Publica com estes ônibus: (linha, minutos até passar, resultado)."""
    andar(cena, 28, ate_s=SAI_S + 300)
    ts = cena.motor.infos["t1"]["ts"]
    pt = {"nome": "P", "lat": p(4000)[0], "lon": p(4000)[1]}
    pe = {"m": (500, 500), "min": (8, 8), "vel": 1.0, "andando": True, "fonte": "passos"}
    monkeypatch.setattr(entidades, "_onibus", lambda *_: [
        {"linha": n, "passa": ts + 60 * q, "pe": pe, "res": res, "folga": (q - 8, q - 8), "ponto": pt,
         "sem_sinal": None, "atraso": 0} for n, q, res in onibus])
    entidades.publicar(cena.motor)
    return cena.pub


def test_fala_do_primeiro_que_da_para_pegar(cena, monkeypatch):
    """Volta de 30/12: a resposta era "não dá tempo" por causa de um ônibus perdido, com outro vindo."""
    pub = dois_onibus(cena, monkeypatch, ("085", 5, "não dá tempo"), ("059", 9, "apertado"),
                      ("060", 30, "dá tempo"))
    assert pub[E][0] == "apertado"
    r = pub[E][1]["resumo"]
    assert r.startswith("Você não alcança a 085 das 17:") and "Está apertado. A 059 passa às" in r
    assert "Depois vem a 060" in r and "Não dá tempo" not in r
    a = pub[E + "_proximo_onibus"][1]
    assert a["linha"] == "059" and [x["linha"] for x in a["perdidos"]] == ["085"]
    assert [x["linha"] for x in a["depois"]] == ["060"]


def test_sem_nenhum_alcancavel_fala_do_primeiro(cena, monkeypatch):
    pub = dois_onibus(cena, monkeypatch, ("085", 3, "não dá tempo"), ("059", 5, "não dá tempo"))
    assert pub[E][0] == "não dá tempo" and pub[E][1]["resumo"].startswith("Não dá tempo. A 085 passa às")
    assert pub[E + "_proximo_onibus"][1]["perdidos"] == []


def test_sem_contador_nao_inventa(cena):
    v = em(andar(cena, 28, contador=False), SAI_S + 600)
    a = v[E + "_caminhada"][1]
    assert a["calculo"] == "sem contador" and not a["andando"]
    assert a["faltam_m_minimo"] < a["faltam_m"]
    assert caminhada._pessoas.get("m", {}).get("feitas", []) == []


def test_no_ponto_e_no_onibus(cena):
    v = em(andar(cena, 28), SAI_S + 900 * CURVA / VEL + 60)
    assert v[E][0] == "no ponto" and v[E][1]["resumo"].startswith("Você está no ponto.")
    assert v[E + "_caminhada"][0] == 0


def test_a_bordo_diz_onde_descer(mundo, monkeypatch):  # noqa: F811
    m, pub = mundo(), {}
    monkeypatch.setattr(ha, "definir_estado", lambda e, s, a: pub.update({e: (s, a)}) or 200)
    m.rodar(hora(6, 20), hora(6, 36), viagem_completa(m, 60))
    entidades.publicar(m.motor)
    assert pub[E][0] == "no ônibus" and pub[E + "_viagem"][0] == "a bordo"
    assert "Você está na 001. Desça em P10000 às 06:" in pub[E][1]["resumo"]


def test_fora_do_horario_so_publica_quando_muda(cena, monkeypatch):
    n = []
    monkeypatch.setattr(ha, "definir_estado", lambda e, s, a: n.append((e, s)) or 200)
    cena.agora = hora(3)
    for _ in range(10):
        entidades.publicar(cena.motor)
        cena.agora += timedelta(seconds=30)
    assert len(n) == 4 and n[0] == (E, "fora do horário")
    cena.agora += timedelta(seconds=entidades.REPETIR_S)      # o HA pode ter reiniciado
    entidades.publicar(cena.motor)
    assert len(n) == 8


def test_ha_fora_do_ar_nao_derruba_e_tenta_de_novo(cena, monkeypatch):
    def cai(*_):
        raise OSError("fora")
    monkeypatch.setattr(ha, "definir_estado", cai)
    cena.agora = hora(3)
    entidades.publicar(cena.motor)
    assert entidades._publicados == {}


def test_nenhuma_posicao_nos_sensores_e_no_arquivo(cena):
    aprender(cena)
    vistos = andar(cena, 31)
    txt = repr([v for _, v in vistos]) + open(caminhada.ARQ, encoding="utf-8").read()
    for chave in ("lat", "lon"):
        assert f"'{chave}'" not in txt and f'"{chave}"' not in txt
    assert str(TRABALHO[1])[:8] not in txt


def test_nao_consulta_a_cidade(cena, monkeypatch):
    andar(cena, 28, ate_s=900)
    from app.base import siumobile as api

    def nao(*_, **__):
        raise AssertionError("consultou a cidade")
    for f in ("veiculos_do_itinerario", "previsoes_da_parada", "rota_do_itinerario",
              "paradas_do_itinerario", "itinerarios_da_linha", "buscar_linhas"):
        monkeypatch.setattr(api, f, nao)
    entidades.publicar(cena.motor)
    assert [x["msg"] for x in cena.motor.log if x["nivel"] == "error"] == []


def test_diario_guarda_as_duas_contas(cena):
    aprender(cena)
    andar(cena, 31)
    fechar_dia(cena)
    a = diario.listar()[0]["a_pe"]
    assert a and all(len(x) == 6 for x in a) and any(x[5] == "passos" for x in a)


def test_reinicio_no_meio_da_caminhada(cena):
    aprender(cena)
    andar(cena, 31, ate_s=SAI_S + 500)
    caminhada.salvar(force=True)
    antes = caminhada._pessoas["m"]
    caminhada.limpar()
    caminhada.carregar()
    assert caminhada._pessoas["m"] == antes and antes["saida"]
    cena.reiniciar()
    assert cena.motor._saidas_pe["m"]


def test_quem_desligou_o_aprendizado_nao_tem_caminhada_gravada(cena):
    cena.cfg["pessoas"][0]["aprender"] = False
    aprender(cena, (28,))
    assert caminhada._pessoas["m"]["feitas"] == []


# ------------------------------------------------------------------ contas
def contar(vals, pid="x"):
    for t, v in vals:
        caminhada.contar(pid, t, v)


def test_contador_volta_a_zero_a_meia_noite():
    contar([(0, 5000), (60, 5060), (120, 30), (180, 90)])
    assert caminhada._pessoas["x"]["total"] == 150


def test_contador_corrigido_para_baixo_nao_e_virada_do_dia():
    contar([(0, 2030), (1, 2028), (10, 2035)])
    assert caminhada._pessoas["x"]["total"] == 5


def test_contador_atrasado_vira_faixa():
    contar([(t, 1000 + 1.2 * t) for t in range(0, 301, 30)])
    pe = caminhada.a_pe("x", {"cod": "1", "dist_m": 1500}, 0, 300 + 240, 1.2)
    assert pe["andando"] and pe["m"][1] == 1500
    assert abs(pe["m"][0] - (1500 - 360 - 1.2 * 240)) < 40


def test_ritmo_ignora_o_tempo_parado_antes_e_um_semaforo_pesa_pouco():
    contar([(t, 1000) for t in range(0, 181, 60)] + [(180 + t, 1000 + 1.2 * t) for t in range(15, 121, 15)])
    v, andando = caminhada.ritmo("x", 300, 1.2)
    assert andando and abs(v - 1.2) < .05
    caminhada.limpar()
    # 4 min andando, 40 s no semáforo
    contar([(t, 1.2 * t) for t in range(0, 241, 15)])
    assert 1.05 < caminhada.ritmo("x", 280, 1.2)[0] <= 1.25


def test_parado_vale_o_ritmo_de_costume():
    contar([(t, 1000 + t / 20) for t in range(0, 301, 30)])
    assert caminhada.ritmo("x", 300, 1.0) == (1.0, False)


def test_passar_por_outro_ponto_nao_encerra_a_caminhada():
    """Volta de 30/12: um ponto a uns 100 m do dele fechou a caminhada, e a até o dele não foi gravada."""
    contar([(t, 1.1 * t) for t in range(0, 1201, 30)])
    caminhada.saiu("x", "zone.trabalho", 0)
    assert caminhada.chegou("x", "meio", 1000, 900)["m"] == 1100
    assert caminhada.chegou("x", "meio", 1030, 900) is None         # ainda perto do mesmo ponto
    assert caminhada.chegou("x", "dele", 1200, 1000)["m"] == 1320
    assert [c["cod"] for c in caminhada._pessoas["x"]["feitas"]] == ["meio", "dele"]
    caminhada.saiu("x", "zone.trabalho", 1201)                      # nova saída, nova conta
    assert "passou" not in caminhada._pessoas["x"]["saida"]


def test_de_carro_nao_vira_caminhada():
    contar([(0, 0), (600, 120)])
    caminhada.saiu("x", "casa", 0)
    assert caminhada.chegou("x", "1", 600, 3000) is None
    assert caminhada._pessoas["x"]["feitas"] == []


@pytest.mark.parametrize("falta,esperado", [(12, "dá tempo"), (11, "apertado"), (6, "apertado"), (4, "não dá tempo")])
def test_decisao_usa_as_duas_pontas(falta, esperado):
    assert caminhada.da_tempo(falta, {"min": (5, 10)}, 2)[0] == esperado


def test_nomes_iguais_ganham_o_id():
    ps = [{"id": "a1", "nome": "João"}, {"id": "b2", "nome": "joao"}, {"id": "c3", "nome": "Ana Lú"}]
    assert entidades.nomes(ps) == {"a1": "joao_a1", "b2": "joao_b2", "c3": "ana_lu"}


def test_pessoa_que_saiu_da_lista_some(cena):
    cena.agora = hora(3)
    entidades.publicar(cena.motor)
    assert E in cena.pub
    cena.cfg["pessoas"].clear()
    entidades.publicar(cena.motor)
    assert cena.pub == {} and caminhada._pessoas == {}
