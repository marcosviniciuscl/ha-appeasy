"""Viagens simuladas com o ritmo real de GPS do iPhone (1 posição a cada 1-5 min)."""

import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import engine
import geo
import ha
import siumobile as api
import store
import viagem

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
        self.bus = {}
        self.estados = {}
        self.api_fora = False
        rota = geo.Rota([p(m) for m in range(0, 12001, 200)])
        mundo = self

        class Relogio(datetime):
            @classmethod
            def now(cls, tz=None):
                return mundo.agora.astimezone(tz) if tz else mundo.agora.replace(tzinfo=None)

        mp.setattr(engine, "datetime", Relogio)
        mp.setattr(engine.time, "time", lambda: self.agora.timestamp())
        mp.setattr(engine.time, "sleep", lambda s: None)
        mp.setattr(ha, "estado", lambda e, ttl=0: self.estados.get(e))
        mp.setattr(ha, "ingress_url", lambda: "")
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

    def _servico(self, dom, srv, dados):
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
    assert max(a for a, d in m.avisos() if d["title"].startswith("Sai agora")) <= hora(8)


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
