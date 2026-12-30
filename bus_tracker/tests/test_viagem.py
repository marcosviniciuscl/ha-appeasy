"""Viagens simuladas com o ritmo real de GPS do iPhone (1 posição a cada 1-5 min)."""

import json
import os
import re
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import desvios
import diario
import embarque
import engine
import geo
import ha
import percurso
import previsoes
import saidas
import siumobile as api
import store
import tempos
import viagem
import voltas

TZ = ZoneInfo("America/Bahia")
GRAU_M = 111195.0
KM = 1000.0


def p(m, lado=0.0):
    """Ponto a `m` metros do início de uma rua reta norte-sul, no equador."""
    return (m / GRAU_M, lado / GRAU_M)


class Mundo:
    """Relógio, HA e API falsos; a rota tem 12 km, ponto em 4 km, destino em 10 km."""

    def __init__(self, mp, **trajeto):
        self.agora = None
        self.envios = []
        self.pedidos_gps = []     # pedidos silenciosos de posição, que a pessoa não vê
        self.bus = {}
        self.estados = {}
        self.api_fora = False
        self.previsoes = []
        self.ha_fora = False
        self.disco = None
        api._previsoes_cache.clear()
        tempos.limpar()
        saidas.limpar()
        diario.limpar()
        embarque.limpar()
        mp.setattr(embarque, "_gravar", lambda v: None)
        voltas.limpar()
        mp.setattr(voltas, "_gravar", lambda v: None)
        percurso._dados.clear()
        percurso.limpar_cache()
        rota = geo.Rota([p(m) for m in range(0, 12001, 200)])
        mundo = self

        class Relogio(datetime):
            @classmethod
            def now(cls, tz=None):
                return mundo.agora.astimezone(tz) if tz else mundo.agora.replace(tzinfo=None)

        mp.setattr(engine, "datetime", Relogio)
        mp.setattr(engine.time, "time", lambda: self.agora.timestamp())
        mp.setattr(engine.time, "sleep", lambda s: None)
        mp.setattr(ha, "estado", lambda e, ttl=0: None if self.ha_fora else self.estados.get(e))
        mp.setattr(ha, "painel_url", lambda: "/app/x")
        mp.setattr(ha, "remover_estado", lambda e: None)
        mp.setattr(ha, "chamar_servico", self._servico)
        linha = {"cod": 1, "sgl": "001", "nom": "TESTE"}
        paradas = [{"cod": m, "nome": f"P{m}", "lat": p(m)[0], "lon": p(m)[1]}
                   for m in range(1000, 11001, 1000)]
        mp.setattr(api, "buscar_linhas", lambda forcar=False: [linha])
        mp.setattr(api, "itinerarios_da_linha", lambda *a: [7])
        mp.setattr(api, "rota_do_itinerario", lambda c: rota)
        mp.setattr(api, "paradas_do_itinerario", lambda c: paradas)
        mp.setattr(api, "paradas_com_coordenadas", lambda c: paradas)
        mp.setattr(api, "veiculos_do_itinerario", self._veiculos)
        mp.setattr(api, "previsoes_da_parada", lambda c, a=False: self.previsoes)
        mp.setattr(store, "salvar_viagens", self._gravar)
        mp.setattr(store, "carregar_viagens", lambda: json.loads(self.disco or "null"))
        mp.setattr(saidas, "salvar", lambda force=False: None)
        mp.setattr(diario, "_salvar", lambda: None)
        mp.setattr(tempos, "salvar", lambda force=False: None)
        mp.setattr(percurso, "salvar", lambda force=False: None)
        mp.setattr(engine.rotas_ruas, "caminhada", lambda a, b: {
            "dist_m": geo.haversine(a, b), "pontos": [a, b], "fonte": "ruas"})
        cfg = store._padroes()
        cfg["ajustes"].update(fuso="America/Bahia", aprender_percurso=False)
        cfg["pessoas"] = [{"id": "m", "nome": "Marcos", "ativo": True, "notify": "mobile_app_x",
                           "entidade": "device_tracker.iphone", "atividade": ""}]
        cfg["trajetos"] = [{"id": "t1", "ativo": True, "pessoa": "m", "linhas": ["001"],
                            "tipo_horario": "ponto", "dias": [0, 1, 2, 3, 4],
                            "horarios": ["06:30"], "limite": "",
                            "destino": {"cod": "10000", "nome": "P10000",
                                        "lat": p(10000)[0], "lon": p(10000)[1]}, **trajeto}]
        self.cfg = cfg
        self.motor = engine.Motor(cfg, lambda c: None)
        self.pessoa(p(4000, 300))
        self.atividade("Stationary")

    def _gravar(self, texto):
        self.disco = texto
        return True

    def reiniciar(self):
        """Processo novo: só sobra o que foi gravado no disco."""
        self.motor.guardar_viagens()
        self.reiniciar_sem_gravar()

    def reiniciar_sem_gravar(self):
        self.motor = engine.Motor(self.cfg, lambda c: None)
        self.motor.retomar_viagens()

    def _servico(self, dom, srv, dados):
        if self.ha_fora:
            return 502
        if dados["message"] == "request_location_update":
            self.pedidos_gps.append(self.agora)
            return 200
        self.envios.append((self.agora, dados))
        return 200

    def _veiculos(self, cod):
        if self.api_fora:
            raise RuntimeError("fora do ar")
        return [{"numVeicGestor": k, "lat": p(m)[0], "long": p(m)[1], "flagAnimacao": "true"}
                for k, m in self.bus.items()]

    def pessoa(self, pos, acc=10):
        self.estados["device_tracker.iphone"] = {
            "state": "not_home", "last_updated": self.agora.isoformat() if self.agora else
            "2026-01-01T00:00:00+00:00",
            "attributes": {"latitude": pos[0], "longitude": pos[1], "gps_accuracy": acc}}

    def atividade(self, v):
        self.estados["sensor.iphone_activity"] = {"state": v}

    def rodar(self, ini, fim, passo):
        """Roda os dois laços do app (30 s e 15 s); `passo(seg, agora)` move o mundo."""
        self.agora = ini
        n = 0
        while self.agora <= fim:
            passo((self.agora - ini).total_seconds())
            if n % 2 == 0:
                self.motor.ciclo()
                self.motor.avaliar_trajetos()
            self.motor.tick_rastreios()
            self.agora += timedelta(seconds=15)
            n += 1
        assert [x["msg"] for x in self.motor.log if x["nivel"] == "error"] == []

    def avisos(self):
        """Envios que aparecem para a pessoa (sem as limpezas)."""
        return [(a, d) for a, d in self.envios if d["message"] != "clear_notification"]

    def titulos(self):
        return [d["title"] for _, d in self.avisos()]


def hora(h, m=0, dia=28):   # 28/12/2026 é segunda-feira
    return datetime(2026, 12, dia, h, m, tzinfo=TZ)


def circulando(mundo, kmh=25):
    """Ônibus passando sem parar, um a cada 10 min."""
    def passo(s):
        v = kmh / 3.6
        mundo.bus = {f"b{k}": s * v - k * 600 * v for k in range(int(s // 600) + 1)
                     if 0 <= s * v - k * 600 * v <= 12000}
    return passo


@pytest.fixture
def mundo(monkeypatch):
    return lambda **t: Mundo(monkeypatch, **t)


# ---------------------------------------------------------------- horário
def test_madrugada_e_fora_do_dia_nao_avisam(mundo):
    m = mundo()
    m.rodar(hora(0), hora(5, 30), circulando(m))
    m.rodar(hora(8), hora(12), circulando(m))
    m.rodar(hora(5, 0, 27), hora(8, 0, 27), circulando(m))      # domingo
    assert m.envios == []


def test_sem_horario_nao_avisa(mundo):
    m = mundo(horarios=[])
    m.rodar(hora(6), hora(8), circulando(m))
    assert m.envios == []


def test_no_horario_avisa_com_moderacao(mundo):
    m = mundo()
    m.rodar(hora(5), hora(8), circulando(m))
    assert m.avisos()
    assert all(hora(6) <= a <= hora(7, 15) for a, _ in m.avisos())
    assert len(m.envios) < 60


def test_janela_na_virada_da_meia_noite():
    t = {"dias": [0], "horarios": ["00:10"], "tipo_horario": "ponto"}
    dt, _, ativa = viagem.ocorrencia_atual(t, hora(23, 50, 27), 30)
    assert ativa and dt == hora(0, 10)
    assert viagem.ocorrencia_atual(t, hora(23, 50, 28), 30) is None


def test_horario_mais_proximo_e_limite():
    t = {"horarios": ["06:00", "06:20"], "tipo_horario": "ponto"}
    assert viagem.ocorrencia_atual(t, hora(6, 19), 30)[0] == hora(6, 20)
    t["limite"] = "06:10"
    assert not viagem.ocorrencia_atual(t, hora(6, 11), 30)[2]
    t = {"horarios": ["23:30"], "tipo_horario": "ponto", "limite": "00:15"}
    assert viagem.ocorrencia_atual(t, hora(23, 20), 60)[2]


def test_chegar_as_so_usa_onibus_que_chega_perto_da_hora(mundo):
    m = mundo(tipo_horario="chegar", horarios=["08:00"])
    m.rodar(hora(4, 30), hora(8, 30), circulando(m))
    assert m.avisos()
    # viagem de ~15 min no ônibus: nada antes de 7h, nada depois das 8h
    assert min(a for a, _ in m.avisos()) >= hora(7)
    assert max(a for a, d in m.avisos() if d["message"].startswith("Saia agora")) <= hora(8)


# ------------------------------------------------------- embarque e destino
def viagem_completa(m, gps_s=150, desce_em=10000, falha_api=False, ativ="Unknown"):
    """Pessoa no ponto (4 km); ônibus a 25 km/h passa e ela vai junto."""
    v = 25 / 3.6
    ult = [-1e9]

    def passo(s):
        x = 1000 + s * v
        m.bus = {"b1": x} if x <= 12000 else {}
        m.bus["b2"] = max(0.0, x - 3000)
        m.api_fora = falha_api and 700 <= s <= 790
        m.atividade(ativ if 4000 < x < desce_em else "Walking")
        if s - ult[0] >= gps_s:
            ult[0] = s
            # depois de descer, sai andando
            m.pessoa(p(min(max(4000, x), desce_em), 15 + max(0, x - desce_em) / 5), acc=30)
    return passo


@pytest.mark.parametrize("gps_s", [60, 150, 300])
@pytest.mark.parametrize("ativ", ["Unknown", "Automotive"])
def test_viagem_detecta_embarque_e_chegada_uma_vez(mundo, gps_s, ativ):
    m = mundo()
    m.rodar(hora(6, 20), hora(7, 30), viagem_completa(m, gps_s, ativ=ativ))
    msgs = " ".join(x["msg"] for x in m.motor.log)
    assert "embarcou na linha 001 (veículo b1)" in msgs
    assert m.titulos().count("🏁 Chegando ao destino") == 1
    chegada = next(a for a, d in m.avisos() if "Chegando ao destino" in d["title"])
    # o ônibus chega ao destino 1296 s depois das 6h20
    real = hora(6, 20) + timedelta(seconds=1296)
    assert timedelta(seconds=-120) <= chegada - real <= timedelta(0)
    assert all(a <= chegada for a, _ in m.avisos())     # silêncio depois de chegar
    assert not m.motor.rastreios
    assert len(m.envios) < 50


def test_falha_da_api_no_meio_nao_perde_a_viagem(mundo):
    m = mundo()
    m.rodar(hora(6, 20), hora(7, 30), viagem_completa(m, 60, falha_api=True))
    assert m.titulos().count("🏁 Chegando ao destino") == 1


def test_descer_antes_encerra_sem_dizer_que_chegou(mundo):
    m = mundo()
    m.rodar(hora(6, 20), hora(7, 30), viagem_completa(m, 60, desce_em=8000))
    assert "saiu do ônibus" in " ".join(x["msg"] for x in m.motor.log)
    assert "🏁 Chegando ao destino" not in m.titulos()


def test_parado_no_ponto_nao_embarca(mundo):
    m = mundo()
    m.rodar(hora(6), hora(7, 15), circulando(m))
    assert not any("embarcou" in x["msg"] for x in m.motor.log)


# ---------------------------------------------------------- botões e limites
@pytest.mark.parametrize("acao", ["PARAR|t1", "RECUSAR|m|001|b1|t1"])
def test_botoes_valem_para_o_horario_inteiro(mundo, acao):
    m = mundo()
    m.rodar(hora(6), hora(6, 25), circulando(m))
    assert m.avisos()
    m.motor.tratar_evento({"event_type": "mobile_app_notification_action",
                           "data": {"action": acao}})
    n = len(m.envios)
    m.rodar(hora(6, 26), hora(7, 30), circulando(m))
    assert len(m.envios) == n
    m.rodar(hora(6, 0, 29), hora(6, 40, 29), circulando(m))     # no dia seguinte volta
    assert len(m.envios) > n


def test_limite_diario(mundo):
    m = mundo()
    m.cfg["ajustes"]["max_notificacoes_dia"] = 3
    m.rodar(hora(6), hora(7, 30), circulando(m))
    assert len(m.avisos()) == 3


# ------------------------------------------------- resumo, cartão e local de saída
TRABALHO = p(4000, 900)      # ~12 min a pé do ponto


def livre(mundo, **t):
    m = mundo(tipo_horario="liberado", horarios=["17:30"], **t)
    m.estados["zone.trabalho"] = {"attributes": {
        "latitude": TRABALHO[0], "longitude": TRABALHO[1], "radius": 50,
        "friendly_name": "Trabalho"}}
    m.agora = hora(16)
    m.pessoa(TRABALHO)
    return m


def cartoes(m):
    return [(a, d) for a, d in m.avisos() if d["data"]["tag"].startswith("onibus_viagem_")]


def tocaram(m):
    return [(a, d) for a, d in m.avisos() if not d["data"].get("silent")
            and d["data"].get("push", {}).get("sound") != "none"]


def test_resumo_na_hora_mesmo_sem_onibus(mundo):
    m = livre(mundo)
    m.rodar(hora(16), hora(17, 40), lambda s: None)
    (quando, d), = m.avisos()
    assert quando == hora(17, 30)
    assert "Nenhum ônibus vindo" in d["message"]


def test_horario_do_quadro_da_cidade_nao_aparece(mundo):
    """Muitos horários do quadro não existem: só vale saída que o app já viu."""
    m = livre(mundo)
    m.previsoes = [{"prev": "SAÍDA: 17:45", "codItinerario": 7}]
    m.rodar(hora(17), hora(17, 35), lambda s: None)
    (_, d), = m.avisos()
    assert "17:45" not in d["message"] and "Nenhum ônibus vindo" in d["message"]


def test_sem_onibus_toca_quando_aparece_um(mundo):
    m = livre(mundo)
    m.rodar(hora(17, 25), hora(17, 45),
            lambda s: m.bus.update(b1=(s - 900) * 5) if s >= 900 else None)
    toques = tocaram(m)
    assert "Nenhum ônibus vindo" in toques[0][1]["message"]
    # o ônibus aparece a 13 min do ponto e a caminhada leva 12: já é hora de sair
    assert toques[1][1]["message"].startswith("Saia agora. 001 passa")
    assert toques[1][0] - hora(17, 40) <= timedelta(minutes=1)
    assert len(toques) == 2


def test_nao_manda_sair_antes_de_ficar_livre(mundo):
    m = livre(mundo)
    m.rodar(hora(16), hora(17, 29), circulando(m))
    assert m.envios == []


def ida_do_trabalho(m, sai_s, v=25 / 3.6):
    """Fica no trabalho até `sai_s`, anda até o ponto e pega o primeiro ônibus."""
    e = {"bus": None, "gps": -1e9}
    circ = circulando(m)

    def passo(s):
        circ(s)
        lado = 900 - max(0, s - sai_s) * 1.25
        x = 4000
        if lado <= 0:
            e["bus"] = e["bus"] or next((k for k, y in m.bus.items() if 3890 <= y <= 4010), None)
            lado = 0
            if e["bus"]:
                x = m.bus.get(e["bus"], 12000)
        if s >= sai_s and s - e["gps"] >= 90 or e["gps"] < 0:
            e["gps"] = s
            # desce no destino e vai para casa
            m.pessoa(p(min(x, 10000), lado + max(0, x - 10000) / 5), acc=20)
    return passo


@pytest.mark.parametrize("sai_min", [-40, 5, 100])
def test_viagem_comeca_quando_sai_do_trabalho(mundo, sai_min):
    m = livre(mundo, zona_saida="zone.trabalho")
    ini = hora(16)
    m.rodar(ini, hora(21), ida_do_trabalho(m, (90 + sai_min) * 60))
    saiu = hora(17, 30) + timedelta(minutes=sai_min)
    msgs = [x["msg"] for x in m.motor.log]
    assert any("saiu de Trabalho" in x for x in msgs)
    assert any("embarcou na linha 001" in x for x in msgs)
    assert m.titulos().count("🏁 Chegando ao destino") == 1
    assert min(a for a, _ in m.avisos()) >= min(saiu, hora(17, 30))
    # nada fica repetindo enquanto ele ainda está no trabalho
    assert len([1 for a, _ in tocaram(m) if a < saiu]) <= 2
    assert len([1 for a, _ in m.avisos() if a < saiu]) <= 12
    assert len(m.envios) < 45
    # um cartão só, com o mesmo título, retirado no fim
    assert {(d["title"], d["data"]["tag"]) for _, d in cartoes(m)} == \
        {("Ônibus para P10000", "onibus_viagem_t1")}
    assert ("clear_notification", "onibus_viagem_t1") in \
        [(d["message"], d["data"]["tag"]) for _, d in m.envios]
    assert not m.motor.rastreios


def test_mapa_mostra_so_a_rota_do_onibus_da_viagem(mundo):
    m = livre(mundo, zona_saida="zone.trabalho")
    m.rodar(hora(16), hora(17, 43), ida_do_trabalho(m, 95 * 60))
    d = json.loads(json.dumps(m.motor.estado_publico()))
    assert "rotas" not in d and "percursos" not in d
    (viagem_,), bus_id = d["trajetos"], d["rastreios"][0]["bus_id"]
    b = next(b for b in d["onibus"] if b["id"] == bus_id)
    assert viagem_["rota"][0] == pytest.approx([b["lat"], b["lon"]], abs=1e-4)
    assert viagem_["rota"][-1] == pytest.approx(p(10000), abs=1e-4)


def test_mapa_nao_mostra_viagem_fora_do_horario(mundo):
    m = mundo()
    m.rodar(hora(22), hora(22, 20), circulando(m))
    (t,) = m.motor.estado_publico()["trajetos"]
    assert t["fora_do_horario"] and t["onibus"] and not t["bus_id"] and t["rota"] == []
    m = mundo(horarios=[])           # sem horário: aparece sempre
    m.rodar(hora(22), hora(22, 20), circulando(m))
    (t,) = m.motor.estado_publico()["trajetos"]
    assert t["bus_id"] and len(t["rota"]) > 1


def test_em_casa_perto_do_destino_nao_sugere_onibus(mundo):
    """28/12, 22h47: em casa, a 320 m do destino, o ponto sugerido era o próprio destino."""
    m = mundo()
    m.pessoa(p(10000, 320))
    m.rodar(hora(6), hora(6, 45), circulando(m))
    (t,) = m.motor.estado_publico()["trajetos"]
    assert t["agora"] and t["onibus"] and t["perto_destino"]
    assert not t["chegou"] and not t["bus_id"] and t["rota"] == [] and m.envios == []


def test_dia_em_que_nao_foi_trabalhar_nao_avisa(mundo):
    m = livre(mundo, zona_saida="zone.trabalho")
    m.pessoa(p(4000, 300))
    m.rodar(hora(16), hora(21), circulando(m))
    assert m.envios == []


# --------------------------------------------------- tempos e caminho aprendidos
def test_aprende_o_tempo_real_do_trecho(mundo):
    m = mundo()
    m.cfg["ajustes"]["aprender_percurso"] = True
    v = 10 / 3.6                    # trânsito a 10 km/h, abaixo do mínimo de 12
    m.rodar(hora(8), hora(9), lambda s: m.bus.update(b1=s * v))
    bus = {"id": "b9", "linha": "001", "cod_it": 7, "s": 1000, "vel_kmh": 50, "em_movimento": True}
    eta, fonte = m.motor._eta(bus, 5000, 4000)
    assert fonte == "aprendido" and eta == pytest.approx(24, abs=1)


def test_sem_aprendizado_usa_a_previsao_da_cidade(mundo):
    m = mundo()
    m.agora = hora(8)
    bus = {"id": "b9", "linha": "001", "cod_it": 7, "s": 1000, "vel_kmh": 50, "em_movimento": True}
    m.previsoes = [{"numVeicGestor": "b9", "prev": "9 Minutos"}]
    assert m.motor._eta(bus, 5000, 4000) == (9.0, "cidade")
    m.previsoes = []
    api._previsoes_cache.clear()
    assert m.motor._eta(bus, 5000, 4000)[1] == "velocidade"


def test_parado_no_terminal_nao_conta_como_viagem():
    tempos.limpar()
    for i in range(20):
        tempos.registrar("b", "1", 7, 20, i * 60, 8)
    for i in range(1, 30):
        tempos.registrar("b", "1", 7, 20 + i * 200, 1140 + i * 30, 8)
    assert tempos.segundos("1", 7, 500, 4500, 8) == pytest.approx(600, rel=.05)


@pytest.mark.parametrize("txt,esperado", [
    ("2 Minutos", ("min", 2)), ("1 Minuto", ("min", 1)), ("SAÍDA: 17:40", ("saida", (17, 40))),
    ("", None), (None, None), ("SAÍDA: 99:99", None)])
def test_le_previsao_da_cidade(txt, esperado):
    assert api.ler_previsao(txt) == esperado


def visitar(pontos, vezes=30):
    for (la, lo), (lb, lg) in zip(pontos, pontos[1:]):
        n = max(1, int(geo.haversine((la, lo), (lb, lg)) // 20))
        for i in range(n):
            for _ in range(vezes):
                percurso.registrar("1", 7, la + (lb - la) * i / n, lo + (lg - lo) * i / n)


def test_caminho_real_so_muda_onde_ha_desvio(monkeypatch):
    monkeypatch.setattr(percurso, "salvar", lambda force=False: None)
    percurso._dados.clear()
    percurso.limpar_cache()
    rota = geo.Rota([p(m) for m in range(0, 6001, 100)])
    # entre 2 e 3 km todos vão pela rua paralela, a 200 m
    visitar([p(0), p(2000), p(2000, 200), p(3000, 200), p(3000), p(6000)])
    visitar([p(4000), p(4000, 300)], vezes=5)       # rua transversal pouco usada
    info = percurso.percurso_real(rota, "1", 7)
    assert len(info["desvios"]) == 1
    a, b = info["desvios"][0]
    assert 1900 <= a <= 2200 and 2800 <= b <= 3100
    lados = [(la * GRAU_M, lo * GRAU_M) for la, lo in percurso.trecho(info, rota, 0, 6000)]
    assert all(abs(x) < 1 for s, x in lados if s < 1900 or s > 3100)
    assert all(170 < x < 230 for s, x in lados if 2200 < s < 2800)
    # a parada pulada no trecho não serve para embarcar; as outras sim
    assert not percurso.atende(info, 2500, p(2500))
    assert percurso.atende(info, 2500, p(2500, 200))
    assert percurso.atende(info, 1000, p(1000))


def test_sem_desvio_o_caminho_real_e_o_oficial(monkeypatch):
    monkeypatch.setattr(percurso, "salvar", lambda force=False: None)
    percurso._dados.clear()
    percurso.limpar_cache()
    rota = geo.Rota([p(m) for m in range(0, 6001, 100)])
    visitar([p(0, 15), p(6000, 15)])
    info = percurso.percurso_real(rota, "1", 7)
    assert info["desvios"] == []
    assert [q[1:] for q in info["pontos"]] == rota.pts


def test_cartao_conta_os_minutos(mundo):
    m = livre(mundo, zona_saida="zone.trabalho")
    m.rodar(hora(16), hora(20), ida_do_trabalho(m, 95 * 60))
    assert not any("live_update" in d["data"] for _, d in m.envios)
    no_ponto = [int(re.search(r"em (\d+) min", d["message"]).group(1)) for _, d in cartoes(m)
                if "no ponto. 001" in d["message"]]
    a_bordo = [int(re.search(r"em (\d+) min", d["message"]).group(1)) for _, d in cartoes(m)
               if "A bordo" in d["message"]]
    assert no_ponto and len(a_bordo) >= 4
    assert a_bordo == sorted(a_bordo, reverse=True) and a_bordo[-1] <= 3


# -------------------------------------------------- reinício no meio da viagem
def com_paradas(m, passo, eventos):
    """Roda `passo` e dispara cada {segundo: função} uma vez."""
    feitos = set()

    def f(s):
        passo(s)
        for quando, faz in eventos.items():
            if s >= quando and quando not in feitos:
                feitos.add(quando)
                faz()
    return f


def resumo_viagem(m):
    """O que a pessoa ouviu, sem os horários."""
    return [d["title"] + "|" + d["message"].split(" ")[0] for _, d in tocaram(m)]


# minutos depois das 17:30. Saída às 17:35; no ponto ~17:47; ônibus ~17:50; destino ~18:04
@pytest.mark.parametrize("minuto", [1, 4, 11, 18, 21, 27, 33])
def test_reiniciar_no_meio_nao_muda_a_viagem(mundo, minuto):
    normal = livre(mundo, zona_saida="zone.trabalho")
    normal.rodar(hora(16), hora(20), ida_do_trabalho(normal, 95 * 60))
    m = livre(mundo, zona_saida="zone.trabalho")
    antes = {}

    def reinicia():
        antes.update(json.loads(json.dumps(m.motor.rastreios))["t1"])
        m.reiniciar()
        assert m.motor.rastreios["t1"]["bus_id"] == antes["bus_id"]
        assert m.motor.rastreios["t1"]["a_bordo"] == antes["a_bordo"]
    m.rodar(hora(16), hora(20), com_paradas(
        m, ida_do_trabalho(m, 95 * 60), {(90 + minuto) * 60 - 1: reinicia}))
    assert antes and resumo_viagem(m) == resumo_viagem(normal)
    assert abs(len(m.envios) - len(normal.envios)) <= 2
    assert not m.motor.rastreios


def test_reiniciar_nao_reabre_viagem_encerrada(mundo):
    m = mundo()
    m.rodar(hora(6), hora(6, 25), circulando(m))
    m.motor.parar_pelo_usuario("t1")
    n = len(m.envios)
    m.reiniciar()
    m.rodar(hora(6, 26), hora(7, 30), circulando(m))
    assert len(m.envios) == n


# HA fora do ar por 4 min: esperando, andando, embarcando e na chegada
@pytest.mark.parametrize("minuto", [-1, 8, 19, 31])
def test_ha_fora_do_ar_no_meio_da_viagem(mundo, minuto):
    m = livre(mundo, zona_saida="zone.trabalho")
    ini = (90 + minuto) * 60
    m.rodar(hora(16), hora(20), com_paradas(m, ida_do_trabalho(m, 95 * 60), {
        ini: lambda: setattr(m, "ha_fora", True),
        ini + 240: lambda: setattr(m, "ha_fora", False)}))
    assert m.titulos().count("🏁 Chegando ao destino") == 1
    assert any("embarcou" in x["msg"] for x in m.motor.log)
    assert ("clear_notification", "onibus_viagem_t1") in \
        [(d["message"], d["data"]["tag"]) for _, d in m.envios]
    assert not m.motor.rastreios


def test_viagem_velha_so_tira_o_cartao(mundo):
    m = livre(mundo)
    m.rodar(hora(17, 25), hora(17, 40), circulando(m))
    assert m.motor.rastreios
    m.motor.guardar_viagens()
    m.agora = hora(23)
    n = len(m.envios)
    m.reiniciar_sem_gravar()
    assert not m.motor.rastreios
    assert {d["message"] for _, d in m.envios[n:]} == {"clear_notification"}


def test_arquivo_de_viagens_estragado_nao_impede_de_ligar(mundo):
    m = mundo()
    m.agora = hora(6)
    m.disco = '{"ts": 1, "dados": {"rastreios": 3}}'
    m.reiniciar_sem_gravar()
    assert m.motor.rastreios == {}


def test_andar_para_outro_ponto_muda_o_ponto_e_mantem_o_onibus(mundo):
    """Viagem real de 28/12: saiu andando na direção do ônibus, não do ponto sugerido."""
    m = livre(mundo, zona_saida="zone.trabalho")
    v = 25 / 3.6
    ini = hora(17, 30)
    e = {"gps": -1e9}

    def passo(s):
        bus = max(0, s - 60) * v
        m.bus = {"b1": bus} if bus <= 12000 else {}
        # vai em diagonal até o ponto P6000 e espera lá
        f = min(1, max(0, s - 120) / 720)
        x, lado = 4000 + 2000 * f, 900 * (1 - f)
        if bus >= 6000:
            x = min(bus, 10000)
        if s - e["gps"] >= 60:
            e["gps"] = s
            m.pessoa(p(x, lado), acc=20)
    m.rodar(ini, hora(18, 20), passo)
    msgs = [x["msg"] for x in m.motor.log]
    assert any("Ponto mudou para P6000" in x for x in msgs)
    assert not any("Não dá mais tempo" in x for x in msgs)
    assert any("embarcou na linha 001 (veículo b1)" in x for x in msgs)
    assert m.titulos().count("🏁 Chegando ao destino") == 1


def test_embarque_com_uma_so_posicao_depois_do_ponto(mundo):
    """Viagem real de 28/12: 6 min sem GPS no ponto e uma posição já no ônibus."""
    m = mundo()
    v = 25 / 3.6
    m.agora = hora(6, 20)
    m.pessoa(p(4000, 10))
    ts = []

    def passo(s):
        x = 1000 + s * v                      # passa no ponto (4 km) aos 432 s
        m.bus = {"b1": x, "b2": max(0.0, x - 3000)}
        if s >= 560 and not ts:
            ts.append(m.agora)
            m.pessoa(p(x, 10), acc=20)
    m.rodar(hora(6, 20), hora(6, 30), passo)
    r = m.motor.rastreios["t1"]
    assert r["a_bordo"] and r["bus_id"] == "b1"
    assert r["bordo_ts"] - ts[0].timestamp() <= 30


def test_ficar_no_ponto_quando_o_onibus_passa_nao_e_embarque(mundo):
    m = mundo()
    m.agora = hora(6)
    m.pessoa(p(4000, 10))
    n = [0]
    circ = circulando(m)

    def passo(s):
        circ(s)
        if s // 60 > n[0]:
            n[0] = s // 60
            m.pessoa(p(4000 + n[0] % 3 * 30, 10))
    m.rodar(hora(6), hora(7, 15), passo)
    assert not any("embarcou" in x["msg"] for x in m.motor.log)


@pytest.mark.parametrize("gps_s", [60, 150, 300])
def test_onibus_congelado_no_mapa_nao_encerra_a_viagem(mundo, gps_s):
    """Viagem real de 28/12: a cidade repetiu a posição do ônibus por 15 min."""
    m = mundo()
    base = viagem_completa(m, gps_s)

    def passo(s):
        base(s)
        if "b1" in m.bus:
            m.bus["b1"] = min(m.bus["b1"], 4900)
    vistos = []

    def olhar(s):
        passo(s)
        for i in m.motor.estado_publico()["trajetos"] if s else []:
            vistos.append((i["a_bordo"], i["encerrada"], i["bus_id"]))
    m.rodar(hora(6, 20), hora(7, 10), olhar)
    assert any(a for a, _, _ in vistos) and any(e for _, e, _ in vistos)
    assert all(b is None for a, e, b in vistos if a or e)
    msgs = " ".join(x["msg"] for x in m.motor.log)
    assert "sem sinal novo" in msgs or "pelo traçado" in msgs
    assert "saiu do ônibus" not in msgs
    assert m.titulos().count("🔔 Prepare-se para descer") <= 1
    assert m.titulos().count("🏁 Chegando ao destino") == 1
    real = hora(6, 20) + timedelta(seconds=1296)
    aviso = next(a for a, d in m.avisos()
                 if "Prepare-se" in d["title"] or "Chegando ao destino" in d["title"])
    assert timedelta(minutes=-4) <= aviso - real <= timedelta(0)


def test_descer_de_onibus_parado_e_sair_andando_encerra(mundo):
    """Ônibus quebrado em 6 km; a pessoa vai embora a pé, para fora da rota."""
    m = mundo()
    base = viagem_completa(m, 60)

    def passo(s):
        base(s)
        m.bus["b1"] = min(1000 + s * 25 / 3.6, 6000)
        if s >= 720:
            m.pessoa(p(6000, 15 + (s - 720) * 1.3), acc=20)
    m.rodar(hora(6, 20), hora(7, 10), passo)
    msgs = " ".join(x["msg"] for x in m.motor.log)
    assert "saiu do ônibus" in msgs and "sem sinal novo" not in msgs
    assert "🏁 Chegando ao destino" not in m.titulos()


def dias_uteis_antes(n):
    d, saida = hora(12), []
    while len(saida) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            saida.append(d)
    return saida


def ver_saida(dia, h, mi, vid="b1"):
    t0 = dia.replace(hour=h, minute=mi)
    for k in range(20):
        saidas.registrar(vid, "001", 7, max(0, (k - 4) * 150), t0 + timedelta(seconds=30 * (k - 4)))


def test_aprende_a_saida_real_e_ignora_a_que_nao_existe(mundo):
    """A cidade anuncia 17:45, mas o ônibus sai de verdade às 17:52."""
    m = livre(mundo)
    m.previsoes = [{"prev": "SAÍDA: 17:45", "codItinerario": 7}]
    for i, dia in enumerate(dias_uteis_antes(4)):
        for h in (17, 18):
            saidas.olhou("001", 7, dia.replace(hour=h))
        ver_saida(dia, 17, 50 + i)
    hoje = hora(12).date()
    assert saidas.habituais("001", 7, hoje) == [pytest.approx(17 * 60 + 51, abs=2)]
    m.rodar(hora(17), hora(17, 35), lambda s: None)
    (_, d), = m.avisos()
    assert "costuma sair do terminal ~17:5" in d["message"] and "17:45" not in d["message"]


def test_saida_rara_ou_pouco_observada_nao_vale(mundo):
    mundo().agora = hora(12)
    hoje = hora(12).date()
    dias = dias_uteis_antes(5)
    for d in dias[:2]:
        saidas.olhou("001", 7, d.replace(hour=9))
        ver_saida(d, 9, 0)
    assert saidas.habituais("001", 7, hoje) == []
    for d in dias[2:]:
        saidas.olhou("001", 7, d.replace(hour=9))
    assert saidas.habituais("001", 7, hoje) == []


def test_ciclo_grava_a_saida(mundo):
    m = mundo()
    m.cfg["ajustes"]["aprender_percurso"] = True
    m.rodar(hora(8), hora(8, 30), lambda s: m.bus.update(b1=max(0, s - 600) * 5))
    (chave, dias), = saidas._dados.items()
    (d,), = [list(dias.values())]
    assert chave == "1|7" and d["h"] == [8]
    assert len(d["s"]) == 1 and abs(d["s"][0] - (8 * 60 + 10)) <= 2


def test_ciclo_grava_a_viagem_do_onibus(mundo):
    m = mundo()
    m.cfg["ajustes"]["aprender_percurso"] = True

    def passo(s):
        x = s * 25 / 3.6
        m.bus = {"b1": x} if x <= 12000 else {}
    m.rodar(hora(9), hora(10, 10), passo)
    (v,) = voltas.listar("1|7")
    assert len(v["t"]) == 120 and all(x is not None and x >= 0 for x in v["t"][:118])
    assert m.envios == []


# ------------------------------------------------ ônibus sem sinal na espera
def congela(m, em, ate_s, v=25 / 3.6):
    """b1 anda a 25 km/h, mas a cidade repete a posição `em` até `ate_s`."""
    def passo(s):
        x = 1000 + s * v
        m.pessoa(p(4000, 20))
        m.bus = {"b1": min(x, em) if s < ate_s else x} if x <= 12000 or s < ate_s else {}
    return passo


def test_onibus_congelado_na_espera_nao_promete_a_mesma_hora(mundo):
    """Viagem de 28/12: posição repetida por 40 min. Antes o cartão ficava em 7 min."""
    m = mundo()
    m.rodar(hora(6, 20), hora(6, 55), congela(m, 2000, 1e9))
    textos = [(a, d["message"]) for a, d in cartoes(m)]
    aviso = next(a for a, t in textos if "sem sinal novo desde 06:22" in t)
    assert aviso <= hora(6, 27)
    # a hora prometida não anda para a frente enquanto não chega posição nova
    horas = {re.search(r"~(\d\d:\d\d)", t).group(1) for _, t in textos if "sem sinal novo" in t}
    assert len(horas) == 1 and any("devia ter passado" in t for _, t in textos)
    assert "já pode ter passado. Aviso quando aparecer outro" in textos[-1][1]
    assert textos[-1][0] <= hora(6, 38)
    assert len(textos) <= 9


def test_onibus_que_descongela_volta_ao_normal(mundo):
    m = mundo()
    m.rodar(hora(6, 20), hora(6, 40), congela(m, 2000, 380))
    textos = [d["message"] for _, d in cartoes(m)]
    i = next(i for i, t in enumerate(textos) if "sem sinal" in t)
    assert any("001 passa ~" in t or "chegando ao ponto" in t for t in textos[i + 1:])
    assert not any("km/h" in t for t in textos)
    assert max(b["vel_kmh"] for b in m.motor.onibus.values()) < 40    # o pulo não é velocidade


def test_congelado_da_lugar_ao_proximo_onibus(mundo):
    m = mundo()
    base = congela(m, 2000, 1e9)

    def passo(s):
        base(s)
        m.bus["b2"] = max(0, (s - 600) * 25 / 3.6)
    m.rodar(hora(6, 20), hora(6, 50), passo)
    assert any(x["msg"].startswith("Acompanhando linha 001 (veículo b2)") for x in m.motor.log)


def test_parado_no_terminal_nao_e_falta_de_sinal(mundo):
    m = mundo()
    m.rodar(hora(6, 20), hora(6, 50), lambda s: m.bus.update(b1=0))
    assert not any(b["sem_sinal"] for b in m.motor.estado_publico()["onibus"])
    assert not any("sem sinal" in d["message"] for _, d in m.envios)


def test_consulta_parcial_nao_derruba_um_sentido(mundo, monkeypatch):
    m = mundo()
    n = [0]

    def its(*_):
        n[0] += 1
        return [7] if n[0] == 1 else [8]
    monkeypatch.setattr(api, "itinerarios_da_linha", its)
    monkeypatch.setattr(api, "veiculos_do_itinerario",
                        lambda c: m._veiculos(c) if c == 7 else [])
    m.rodar(hora(6), hora(8), lambda s: m.bus.update(b1=500 + s))
    assert "b1" in m.motor.onibus and n[0] > 1
    m.bus.clear()
    m.rodar(hora(8), hora(9, 15), lambda s: None)        # sem ônibus e sem previsão: sai
    assert [c for c, _ in m.motor.itinerarios["1"]["its"]] == [8]


# ------------------------------------------------------------------- diário
def test_diario_compara_previsto_e_real(mundo):
    m = mundo()
    m.rodar(hora(6, 20), hora(7, 30), viagem_completa(m, 60))
    (v,), json_ok = diario.listar(), json.dumps(diario.listar())
    assert json_ok and v["resultado"] == "chegou ao destino" and v["destino"] == "P10000"
    b = next(x for x in v["onibus"] if x["id"] == "b1")
    real = (hora(6, 20) + timedelta(seconds=432)).timestamp()     # 3 km a 25 km/h
    assert b["passou"][0] <= real <= b["passou"][1] and b["passou"][1] - b["passou"][0] <= 60
    assert abs(b["previsoes"][-1][1] - real) < 180
    assert v["embarque"][1] == "b1" and v["embarque"][0] >= real
    assert any("Desça em P10000" in txt for _, _, txt in v["avisos"])
    assert v["fim"] > v["embarque"][0]


def test_diario_nao_da_hora_falsa_com_onibus_congelado(mundo):
    m = mundo()
    m.rodar(hora(6, 20), hora(6, 50), congela(m, 3000, 720))
    m.motor.parar_pelo_usuario("t1")
    v = diario.listar()[0]
    b = next(x for x in v["onibus"] if x["id"] == "b1")
    assert b["passou"][1] - b["passou"][0] > 300
    assert v["sem_sinal"] and all(f for _, f in v["sem_sinal"])


@pytest.mark.parametrize("minuto", [4, 8, 14])
def test_diario_sobrevive_a_reinicio(mundo, minuto):
    m = mundo()
    m.rodar(hora(6, 20), hora(7, 30),
            com_paradas(m, viagem_completa(m, 60), {minuto * 60: m.reiniciar}))
    (v,) = diario.listar()
    assert v["embarque"] and v["onibus"][0]["previsoes"]


def test_diagnostico_nao_empurra_o_resto_do_registro(mundo):
    m = mundo()
    m.cfg["ajustes"]["diagnostico"] = True
    m.rodar(hora(6, 20), hora(7, 30), viagem_completa(m, 60))
    assert any("embarcou" in x["msg"] for x in m.motor.log)
    assert m.motor.log_diag and not any("[diag" in x["msg"] for x in m.motor.log)


# ------------------------------------------------------ celular e notificação
def test_toque_abre_o_painel(monkeypatch):
    class R:
        status_code = 200

        def json(self):
            return {"data": {"slug": "abc_bus_tracker", "ingress_url": "/api/hassio_ingress/T/",
                             "ingress_entry": "/api/hassio_ingress/T"}}
    monkeypatch.setattr(ha.requests, "get", lambda *a, **k: R())
    monkeypatch.setattr(ha, "_painel_cache", "")
    assert ha.painel_url() == "/app/abc_bus_tracker"


def test_celular_que_nao_existe(mundo, monkeypatch):
    m = mundo()
    monkeypatch.setattr(ha, "estados", lambda: [])
    monkeypatch.setattr(ha, "servicos", lambda: [
        {"domain": "notify", "services": {"mobile_app_x": {}, "familia": {}}}])
    m.agora = hora(12)
    assert m.motor.celular_existe("notify.mobile_app_x") and m.motor.celular_existe("familia")
    assert m.motor.celular_existe("Fulana") is False
    monkeypatch.setattr(ha, "servicos", lambda: [])
    m.agora = hora(13)
    assert m.motor.celular_existe("Fulana") is None       # HA fora do ar não acusa ninguém


def test_config_antiga_perde_o_que_saiu(monkeypatch, tmp_path):
    arq = tmp_path / "c.json"
    arq.write_text(json.dumps({"regras": [{"id": "1"}], "historico": [], "ajustes": {
        "cartao_ao_vivo": True, "trajetos_sem_linha": "cidade", "margem_embarque_min": 5},
        "mapa": {"onibus": ["085"], "pontos": True}}))
    monkeypatch.setattr(store, "ARQ_CONFIG", str(arq))
    cfg = store.carregar()
    assert "regras" not in cfg and "cartao_ao_vivo" not in cfg["ajustes"]
    assert cfg["ajustes"]["margem_embarque_min"] == 5 and cfg["mapa"]["onibus"] == ["085"]


# ------------------------------------------------- aviso de descer e perguntas
def tocar(m, acao):
    m.motor.tratar_evento({"event_type": "mobile_app_notification_action",
                           "data": {"action": acao}})


def quando(m, titulo):
    return [a for a, d in m.avisos() if titulo in d["title"]]


@pytest.mark.parametrize("antes", [0, 3, 6])
def test_antecedencia_do_aviso_de_descer(mundo, antes):
    m = mundo()
    m.cfg["ajustes"]["aviso_descer_min"] = antes
    m.rodar(hora(6, 20), hora(7, 10), viagem_completa(m, 150))
    real = hora(6, 20) + timedelta(seconds=1296)
    prep = quando(m, "Prepare-se")
    assert len(quando(m, "Chegando ao destino")) == 1
    if not antes:
        assert not prep
    else:
        assert len(prep) == 1
        assert abs((real - prep[0]).total_seconds() / 60 - antes) <= 1.5


def test_previsao_a_bordo_conta_as_paradas(mundo):
    """Ônibus a 30 km/h que para metade do tempo: a média é 15."""
    m = mundo()
    x, ult = [3000.0], [None]

    def passo(s):
        if s % 120 < 60:
            x[0] += 15 * 30 / 3.6
        m.bus = {"b1": x[0]}
        if x[0] >= 4000 and s % 60 == 0:
            m.pessoa(p(min(x[0], 10000), 10))
        elif x[0] < 4000:
            m.pessoa(p(4000, 10 + s % 2))
        if x[0] >= 10000 and not ult[0]:
            ult[0] = m.agora
    m.rodar(hora(6, 20), hora(7, 10), passo)
    (prep,) = quando(m, "Prepare-se")
    assert 2 <= (ult[0] - prep).total_seconds() / 60 <= 5


def test_celular_a_frente_do_onibus_adianta_a_posicao():
    rota = geo.Rota([p(x) for x in range(0, 12001, 200)])

    def f(x, ts, lado=0):
        return viagem.posicao_mais_nova(5000, 1000, p(5000), viagem.Fix(ts, *p(x, lado), 10, 0),
                                        rota)
    assert f(5600, 1060) == pytest.approx(5600, abs=5)
    assert f(5600, 990) is None             # mais velho que o ônibus
    assert f(4500, 1060) is None            # atrás
    assert f(5600, 1060, lado=400) is None  # fora da linha
    assert f(9900, 1060) is None            # salto impossível


def so_ate_passar(m):
    """Pessoa parada no ponto, sem GPS novo; o ônibus passa aos 432 s."""
    def passo(s):
        m.bus = {"b1": 1000 + s * 25 / 3.6, "b2": max(0.0, s * 25 / 3.6 - 3000)}
    m.agora = hora(6, 20)
    m.pessoa(p(4000, 10))
    return passo


def test_pergunta_se_pegou_e_toca_uma_vez(mundo):
    m = mundo()
    m.rodar(hora(6, 20), hora(6, 32), so_ate_passar(m))
    perg = [d for _, d in m.avisos() if "Você pegou?" in d["message"]]
    assert [a["title"] for a in perg[0]["data"]["actions"]] == ["Peguei", "Não peguei"]
    assert [d["data"]["push"].get("sound") != "none" for d in perg] == [False, True]


def test_peguei_confirma_na_hora(mundo):
    m = mundo()
    passo = so_ate_passar(m)
    m.rodar(hora(6, 20), hora(6, 28), passo)
    assert not m.motor.rastreios["t1"]["a_bordo"]
    tocar(m, "PEGUEI|t1")
    r = m.motor.rastreios["t1"]
    assert r["a_bordo"] and r["bus_id"] == "b1"
    tocar(m, "NAOPEGUEI|t1")                # resposta atrasada não desfaz
    assert m.motor.rastreios["t1"]["a_bordo"]
    ini = hora(6, 28)
    m.rodar(ini, hora(6, 50), lambda s: passo(s + 480))
    assert len(quando(m, "Chegando ao destino")) == 1


def test_nao_peguei_procura_o_proximo(mundo):
    m = mundo()
    passo = so_ate_passar(m)
    m.rodar(hora(6, 20), hora(6, 28), passo)
    tocar(m, "NAOPEGUEI|t1")
    m.rodar(hora(6, 28), hora(6, 32), lambda s: passo(s + 480))
    assert m.motor.rastreios["t1"]["bus_id"] == "b2"


def test_painel_conta_as_paradas_ate_descer(mundo):
    """A lista de paradas a bordo diminui, e a última chega junto com a hora de descer."""
    m = mundo()
    base, vistos = viagem_completa(m, 60), []

    def passo(s):
        base(s)
        r = m.motor.rastreios.get("t1")
        if r and r.get("a_bordo") and s % 60 == 0:
            pub = next(x for x in m.motor.estado_publico()["rastreios"] if x["chave"] == "t1")
            if pub.get("chega_ts"):
                vistos.append((pub["faltam"], pub["proximas"], (pub["chega_ts"] - m.agora.timestamp()) / 60))
    m.rodar(hora(6, 20), hora(6, 45), passo)
    faltam = [f for f, _, _ in vistos]
    assert faltam and faltam[0] >= 1 and faltam == sorted(faltam, reverse=True)
    for f, prox, chega in vistos:
        assert len(prox) == min(f, 4)
        etas = [p["eta_min"] for p in prox]
        assert etas == sorted(etas)
        if prox and f <= 4:
            assert abs(etas[-1] - max(chega, 0)) <= 1


@pytest.mark.parametrize("trava", [None, 4900])
def test_mapa_a_bordo_tem_uma_posicao_so(mundo, trava):
    """Pessoa e ônibus num marcador só: não volta para trás e segue pelo celular sem sinal."""
    m = mundo()
    base, vistos = viagem_completa(m, 60), []
    rota = api.rota_do_itinerario(7)

    def passo(s):
        base(s)
        if trava and "b1" in m.bus:
            m.bus["b1"] = min(m.bus["b1"], trava)
        r = m.motor.rastreios.get("t1")
        if s and r and r.get("bordo_pos"):
            pub = m.motor.estado_publico()
            t = next(x for x in pub["trajetos"] if x["id"] == "t1")
            pos = r["bordo_pos"]
            vistos.append((pos["so_celular"], rota.projetar((pos["lat"], pos["lon"]))[0], 1000 + s * 25 / 3.6))
            json.dumps(pub)
            if t["rota"] and t["feito"]:
                assert t["feito"][-1] == t["rota"][0]        # os dois trechos se encontram no marcador
                assert geo.haversine(t["rota"][0], (pos["lat"], pos["lon"])) < 60
    m.rodar(hora(6, 20), hora(6, 45), passo)
    assert len(vistos) > 10
    s = [x for _, x, _ in vistos]
    assert all(b >= a - 60 for a, b in zip(s, s[1:]))
    assert any(c for c, _, _ in vistos) == bool(trava)
    # mesmo com o ônibus travado no mapa, o marcador chega perto do destino
    assert max(s) > 9000


@pytest.mark.parametrize("onde", ["celular", "app"])
def test_ja_desci_sem_querer_volta_a_viagem(mundo, onde):
    m = mundo()
    base = viagem_completa(m, 60)
    m.rodar(hora(6, 20), hora(6, 35), base)
    r = m.motor.rastreios["t1"]
    subiu, inicio = r["bordo_ts"], r["diario"]["inicio"]
    n = len(m.avisos())
    if onde == "celular":
        tocar(m, "DESCI|t1")
        novo, = m.avisos()[n:]
        assert novo[1]["data"]["actions"][0]["action"] == "VOLTAR|t1"
        assert novo[1]["data"]["tag"] == "onibus_viagem_t1"
        tocar(m, "DESCI|t1")                      # segundo toque não estraga a volta
    else:
        m.motor.tratar_acao("DESCI|t1")
        assert len(m.avisos()) == n
    pub = m.motor.estado_publico()
    assert not pub["rastreios"] and pub["encerrou"][0]["linha"] == r["linha"]
    # sobrevive a um reinício do app
    m.motor.guardar_viagens()
    m.motor.desfazer, m.motor.encerradas = {}, {}
    m.motor.retomar_viagens()
    assert m.motor.voltar_viagem("t1")
    r = m.motor.rastreios["t1"]
    assert r["a_bordo"] and r["bordo_ts"] == subiu and not diario.listar()
    assert not m.motor._viagem_encerrada(m.motor._trajeto("t1"))
    assert not m.motor.voltar_viagem("t1")
    n = len(tocaram(m))
    m.rodar(hora(6, 35), hora(6, 45), lambda s: base(s + 900))
    assert any("descer" in d["title"] for _, d in tocaram(m)[n:])
    v, = diario.listar()
    assert v["inicio"] == inicio and v["resultado"] == "chegou ao destino" and not v.get("desceu")


def test_ja_desci_nao_volta_depois_de_dez_minutos(mundo):
    m = mundo()
    base = viagem_completa(m, 60)
    m.rodar(hora(6, 20), hora(6, 35), base)
    tocar(m, "DESCI|t1")
    m.rodar(hora(6, 35), hora(6, 47), lambda s: base(s + 900))
    assert not m.motor.desfazer and not m.motor.rastreios
    assert not m.motor.voltar_viagem("t1")
    assert m.motor.estado_publico()["encerrou"] == []


def test_ja_desci_encerra_ou_anota_no_diario(mundo):
    m = mundo()
    base = viagem_completa(m, 60)
    m.rodar(hora(6, 20), hora(6, 35), base)
    assert m.motor.rastreios["t1"]["a_bordo"]
    tocar(m, "DESCI|t1")
    assert not m.motor.rastreios and diario.listar()[0]["desceu"]
    m = mundo()
    m.rodar(hora(6, 20), hora(6, 42), viagem_completa(m, 60))
    assert not m.motor.rastreios and not diario.listar()[0].get("desceu")
    tocar(m, "DESCI|t1")
    assert diario.listar()[0]["desceu"]


def test_resposta_pelo_mapa_vale_como_a_da_notificacao(mundo):
    import json
    import threading
    import urllib.request
    import webapp
    m = mundo()
    m.rodar(hora(6, 20), hora(6, 28), so_ate_passar(m))
    httpd = webapp.criar(m.motor, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{httpd.server_address[1]}/api/responder/t1",
            json.dumps({"acao": "PEGUEI"}).encode(), {"Content-Type": "application/json"}))
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert m.motor.rastreios["t1"]["a_bordo"]


def test_ciclo_mede_a_previsao_e_o_modelo_aprovado_muda_a_chegada(monkeypatch):
    """O modelo só mexe na chegada depois de aprovado; antes, a conta fica igual."""
    import modelos
    import previsoes
    previsoes.limpar()
    modelos.limpar()
    monkeypatch.setattr(previsoes, "_gravar", lambda a: None)
    monkeypatch.setattr(ha, "estados", lambda *a: [{"entity_id": "weather.casa", "state": "rainy"}])
    m = Mundo(monkeypatch)
    m.cfg["ajustes"]["aprender_percurso"] = True
    m.cfg["mapa"]["onibus"] = ["001"]
    m.agora = datetime(2026, 12, 29, 12, 0, tzinfo=TZ)
    for i in range(12):
        m.bus = {"b1": 1000 + 200 * i}
        m.motor.ciclo()
        m.agora += timedelta(seconds=30)
    assert previsoes.resumo()["comparacoes"] >= 1
    assert previsoes.resumo()["viagens_chuva"] == 1         # a chuva entrou na comparação
    bus = m.motor.onibus["b1"]
    antes = m.motor._eta(bus, 9000)[0]
    monkeypatch.setattr(modelos, "_modelo", {"x": 1})
    monkeypatch.setattr(modelos, "prever", lambda k, x: {"arvore": 1.5, "rede": 1.0})
    assert m.motor._eta(bus, 9000)[0] == pytest.approx(antes)
    modelos._estado["uso"] = {"1": "arvore"}
    assert m.motor._eta(bus, 9000)[0] == pytest.approx(1.5 * antes, rel=.02)
    modelos.limpar()


@pytest.mark.parametrize("confirmado", [True, False])
def test_a_bordo_num_desvio_a_hora_de_descer_nao_pula(mundo, monkeypatch, tmp_path, confirmado):
    """O ônibus sai da rota em 7 km, anda 1 km a mais e volta no mesmo lugar."""
    m, v = mundo(), 25 / 3.6
    m.cfg["ajustes"]["aprender_percurso"] = True
    monkeypatch.setattr(desvios, "ARQ", str(tmp_path / "desvios.json"))
    monkeypatch.setattr(previsoes, "_gravar", lambda a: None)
    desvios.limpar()
    volta = [p(7000), p(7000, 480), p(7040, 480), p(7040)]
    g = desvios._novo(volta, 12000, 7000, 7040, ruas=True, uso=confirmado, seg=1000 / v)
    g["foi"] = 12
    desvios._grupos["1|7"] = [g]
    tempos._dados["1|7"] = {"ts": 0, "t": {f"{i}|{f}": [5000, 5000 / v] for i in range(49) for f in range(12)},
                            "x": [[7000, 7040, 1000 / v]] if confirmado else []}
    caminho = geo.Rota([p(0), *volta, p(12000)])
    ini, horas, seta = hora(6, 5), [], {}

    def passo(s):
        d = s * v - 600 * v + 3000              # passa no ponto (4 km) pouco depois das 6:17
        m.bus = {"b1": d} if 0 <= d < 12900 else {}
        m.pos = caminho.ponto_em(max(0, d))
        if s % 60 == 0:
            m.pessoa(m.pos if d > 4000 else p(4000, 20))
        r = m.motor.rastreios.get("m") or next(iter(m.motor.rastreios.values()), None)
        if r and r.get("a_bordo") and r.get("chega_ts") and 5000 < d < 10400:
            horas.append(r["chega_ts"] - ini.timestamp())
        b = m.motor.onibus.get("b1")
        if b and b.get("desvio"):
            seta[round(d)] = b["rumo_mapa"]
    monkeypatch.setattr(api, "veiculos_do_itinerario", lambda c: [
        {"numVeicGestor": k, "lat": m.pos[0], "long": m.pos[1], "flagAnimacao": "true"} for k in m.bus])
    m.rodar(ini, hora(6, 45), passo)
    assert len(horas) > 20 and seta
    pior = max(horas) - min(horas)
    assert pior < 75 if confirmado else pior > 75


# ------------------------------------------- caminho até o ponto, mesmo sem ônibus
def trajeto_no_mapa(m, i=0):
    return json.loads(json.dumps(m.motor.estado_publico()))["trajetos"][i]


def test_sem_onibus_o_caminho_vale_so_no_horario_do_trajeto(mundo):
    m = livre(mundo, zona_saida="zone.trabalho")        # livre às 17:30; vale até 20:30
    ida = ida_do_trabalho(m, 95 * 60)
    m.rodar(hora(16), hora(17, 40), lambda s: (ida(s), m.bus.clear()))
    t = trajeto_no_mapa(m)
    assert t["agora"] and t["alvo_min"] <= 0 and not t["onibus"]
    assert not t["perto_destino"] and not t["longe"] and len(t["caminho"]) > 1
    m.rodar(hora(20, 25), hora(20, 28), lambda s: None)
    assert trajeto_no_mapa(m)["agora"]
    m.rodar(hora(20, 31), hora(20, 33), lambda s: None)
    t = trajeto_no_mapa(m)
    assert not t["agora"] and t["fora_do_horario"] and not m.motor.rastreios


@pytest.mark.parametrize("onde", [p(10000, 320), p(9700, 100)])
def test_em_casa_com_outro_ponto_mais_perto_que_o_destino(mundo, onde):
    """O ponto fica ao lado do destino: não há ônibus a pegar, nem caminho a mostrar."""
    m = livre(mundo)
    m.pessoa(onde)
    m.rodar(hora(17, 30), hora(17, 45), circulando(m))
    t = trajeto_no_mapa(m)
    assert t["agora"] and t["perto_destino"] and not t["bus_id"] and m.envios == []


# ------------------------------------------------------ variações da mesma linha
def test_onibus_numa_variacao_alem_da_oitava_conta(mundo, monkeypatch):
    """O ônibus vinha numa variação que passa no destino e segue adiante, a 12ª da lista."""
    m = livre(mundo)
    monkeypatch.setattr(engine.api, "itinerarios_da_linha", lambda *a: list(range(1, 21)))
    monkeypatch.setattr(engine.api, "veiculos_do_itinerario", lambda c: m._veiculos(c) if c == 12 else [])
    m.rodar(hora(17, 30), hora(17, 35), lambda s: m.bus.update(b1=s * 5))
    t = trajeto_no_mapa(m)
    assert [b["id"] for b in t["onibus"]] == ["b1"] and t["bus_id"] == "b1"


def test_variacao_com_o_ponto_da_calcada_contraria():
    """Rumo norte: a direita é o leste. A variação 2 repete o ponto do outro sentido, a oeste."""
    rota = geo.Rota([p(x) for x in range(0, 12001, 200)])
    certo = {"cod": 1, "nome": "leste", "lat": p(4000)[0], "lon": p(0, 15)[1]}
    errado = {"cod": 2, "nome": "oeste", "lat": p(4010)[0], "lon": p(0, -15)[1]}
    volta = geo.Rota([p(x) for x in range(12000, -1, -200)])
    r = engine._lado_certo([(certo, 10, 4000, 9000, rota), (errado, 20, 4010, 9000, rota)])
    assert [x[0]["nome"] for x in r] == ["leste", "leste"] and r[1][2] == pytest.approx(4000, abs=1)
    r = engine._lado_certo([(certo, 10, 4000, 9000, rota), (errado, 20, 7990, 9000, volta)])
    assert [x[0]["nome"] for x in r] == ["leste", "oeste"]      # sentidos diferentes: nada muda
