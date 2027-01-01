"""Previsão: em quantos minutos cada ônibus chega ao ponto e quando sai o próximo.

Uma parte de `Motor` (ver `engine.py`): `self` é o motor inteiro.
"""

import time
from datetime import datetime, timedelta

from app.base import geo, siumobile as api
from app.base.siumobile import norm_sigla
from app.memoria import desvios, percurso, saidas, tempos, voltas
from app.motor.comum import SEM_SINAL_FOLGA_MIN, SEM_SINAL_S, VEL_MEDIA_KMH, _tz, log
from app.rede import modelos, previsoes


class Previsao:
    # ------------------------------------------------------------- previsão
    def fuso(self):
        return _tz(self.cfg["ajustes"]["fuso"])

    def _medir_previsao(self, vid, bus, rota, agora, local, anotar=True):
        """Anota o que a conta atual (e os modelos em teste) preveem, para comparar depois."""
        def base(s0, s1):
            seg = tempos.segundos(bus["linha"], bus["cod_it"], s0, s1, local.hour)
            return (60 * self._minutos(bus, s0, s1), False) if seg is None else (seg, True)
        try:
            previsoes.registrar(vid, voltas.chave(bus["linha"], bus["cod_it"]), bus["s"],
                                rota.comprimento, agora, local, base, bus["vel_kmh"], anotar)
        except Exception as e:
            log.debug(f"previsão x real ({vid}): {e}")

    def treinar_modelos(self):
        """Uma vez por dia treina; de tempos em tempos confere se um modelo já é melhor."""
        agora = time.time()
        modelos.talvez_treinar(previsoes.resumo(), agora, self._hora(agora),
                               datetime.fromtimestamp(agora, self.fuso()).date().isoformat())
        modelos.placar(previsoes.notas, agora, self.fuso(), ttl=3600)
        self.registrar_modelos()

    def registrar_modelos(self):
        for texto, nivel in modelos.recados():
            self.registrar(texto, nivel)

    def conferir_numpy(self):
        modelos.conferir_numpy()
        self.registrar_modelos()

    def _hora(self, ts):
        """Hora do dia (0-23) no fuso configurado."""
        return datetime.fromtimestamp(ts, _tz(self.cfg["ajustes"]["fuso"])).hour

    def _hhmm(self, ts):
        return datetime.fromtimestamp(ts, _tz(self.cfg["ajustes"]["fuso"])).strftime("%H:%M")

    def _minutos(self, bus, s0, s1, vel_kmh=None):
        """Minutos que o ônibus leva de s0 a s1: tempo aprendido ou velocidade."""
        m = max(0.0, s1 - s0)
        seg = tempos.segundos(bus.get("linha"), bus.get("cod_it"), s0, s0 + m,
                              self._hora(time.time()))
        extra = desvios.sem_tempo(voltas.chave(bus.get("linha"), bus.get("cod_it") or 0), s0, s0 + m)
        if seg is not None:
            return (seg + extra) / 60
        # a velocidade do momento sozinha engana (semáforo, avenida livre):
        # puxa para a média de um ônibus urbano
        vel = vel_kmh or max(((bus.get("vel_kmh") or VEL_MEDIA_KMH) + VEL_MEDIA_KMH) / 2,
                             float(self.cfg["ajustes"].get("velocidade_min_kmh", 12)))
        return m / 1000 / vel * 60 + extra / 60

    def _minutos_do_onibus(self, bus, s, s_alvo, vel_kmh=None):
        """`_minutos` a partir do ônibus: num desvio confirmado, conta o que falta dele.

        Ainda por fora do traçado, conta o tempo até entrar nele.
        """
        a = bus.get("acesso")
        if a and s <= a["s"]:
            return a["seg"] / 60 + self._minutos(bus, a["s"], s_alvo, vel_kmh)
        d = bus.get("desvio")
        if d and d["resto"] is not None and s_alvo >= d["b"]:
            return d["resto"] / 60 + self._minutos(bus, d["b"], s_alvo, vel_kmh)
        return self._minutos(bus, s, s_alvo, vel_kmh)

    @staticmethod
    def _falta_m(bus, s_alvo):
        """Metros do ônibus até `s_alvo`, com o que ele ainda anda por fora do traçado."""
        return desvios.metros(voltas.chave(bus.get("linha"), bus.get("cod_it") or 0), bus["s"], s_alvo) + ((bus.get("acesso") or {}).get("dist") or 0)

    @staticmethod
    def _sem_sinal(bus):
        """Desde quando a cidade repete a posição do ônibus (ts), ou None.

        Parado no terminal é normal, então lá não conta.
        """
        desde = bus.get("pos_ts")
        if desde is None or (bus.get("s") or 0) < tempos.TERMINAL_M:
            return None
        return desde if time.time() - desde >= SEM_SINAL_S else None

    def _eta(self, bus, s_alvo, cod_parada=None):
        """(minutos até a parada, fonte), descontando o tempo sem posição nova.

        A posição repetida não quer dizer que o ônibus parou: sem o desconto a
        previsão ficaria em "7 min" para sempre. Pode dar negativo, que é "já devia
        ter passado". O primeiro minuto não conta: é parada normal.
        """
        eta, fonte = self._eta_da_posicao(bus, s_alvo, cod_parada)
        if fonte == "saida" or bus["s"] < tempos.TERMINAL_M or not bus.get("pos_ts"):
            return eta, fonte
        if fonte == "cidade":
            if not self._sem_sinal(bus):
                return eta, fonte         # a conta da cidade já anda sozinha
            eta, fonte = self._minutos_do_onibus(bus, bus["s"], s_alvo), "velocidade"
        return eta - max(0.0, (time.time() - bus["pos_ts"]) / 60 - 1), fonte

    def _eta_da_posicao(self, bus, s_alvo, cod_parada):
        """(minutos até a parada, fonte) a partir da última posição conhecida.

        Ordem: horário de saída, se ele ainda está no terminal; tempo aprendido
        no trecho; previsão da cidade para a parada; velocidade atual.
        """
        s = bus["s"]
        a = bus.get("acesso")
        if a:
            return self._minutos_do_onibus(bus, s, s_alvo), "aprendido" if a["medido"] else "velocidade"
        d = bus.get("desvio")
        if d and d["resto"] is not None and s_alvo >= d["b"]:
            return self._minutos_do_onibus(bus, s, s_alvo), "aprendido"
        no_terminal = s < tempos.TERMINAL_M and not bus.get("em_movimento")
        aprendido = tempos.segundos(bus.get("linha"), bus.get("cod_it"), s, max(s, s_alvo),
                                    self._hora(time.time()))
        if cod_parada and (no_terminal or aprendido is None):
            for pv in api.previsoes_recentes(cod_parada):
                if str(pv.get("numVeicGestor")) != str(bus.get("id")):
                    continue
                p = api.ler_previsao(pv.get("prev"))
                if p and p[0] == "saida":
                    ts = self._proximo_hhmm(*p[1])
                    return (max(0.0, (ts - time.time()) / 60)
                            + self._minutos(bus, s, s_alvo, VEL_MEDIA_KMH), "saida")
                if p and aprendido is None:
                    return float(p[1]), "cidade"
        # o modelo só muda isto depois de aprovado em `modelos.avaliar`
        if aprendido is not None:
            aprendido += desvios.sem_tempo(voltas.chave(bus.get("linha"), bus.get("cod_it") or 0), s, s_alvo)
            return previsoes.corrigir(bus.get("id"), s, s_alvo, aprendido, True) / 60, "aprendido"
        return previsoes.corrigir(bus.get("id"), s, s_alvo, 60 * self._minutos(bus, s, s_alvo),
                                  False) / 60, "velocidade"

    def _proximo_hhmm(self, h, m):
        """ts do HH:MM mais perto de agora (a virada do dia não atrapalha)."""
        agora = datetime.fromtimestamp(time.time(), _tz(self.cfg["ajustes"]["fuso"]))
        dt = agora.replace(hour=h, minute=m, second=0, microsecond=0)
        dt = min((dt + timedelta(days=d) for d in (-1, 0, 1)),
                 key=lambda x: abs((x - agora).total_seconds()))
        return dt.timestamp()

    def proxima_saida(self, t, ponto, livre_ts):
        """Próxima saída do terminal que passa no ponto a tempo, sem ônibus na rua.

        Só vale o que o app já viu acontecer: muitos horários do quadro da cidade não
        existem na prática. Devolve {'linha','saida_ts','passa_ts','sair_ts'} ou None.
        O tempo do terminal ao ponto é o aprendido ou, sem ele, uma média de ônibus
        urbano.
        """
        its, _ = self._itinerarios_destino(t)
        margem = float(self.cfg["ajustes"].get("margem_embarque_min", 2))
        melhor = None
        agora = datetime.fromtimestamp(time.time(), _tz(self.cfg["ajustes"]["fuso"]))
        opcoes = [(cod_it, self._proximo_hhmm(*divmod(m, 60)))
                  for cod_it, (_, _, linha) in its.items()
                  for m in saidas.habituais(linha, cod_it, agora.date())]
        for cod_it, saida in opcoes:
            rota, _, linha = its[cod_it]
            s_p = desvios.onde_para(voltas.chave(linha, cod_it), rota, (ponto["lat"], ponto["lon"]))
            passa = saida + 60 * self._minutos({"linha": linha, "cod_it": int(cod_it)}, 0, s_p,
                                               VEL_MEDIA_KMH)
            sair = passa - 60 * (ponto["tempo_min"] + margem)
            if saida < time.time() - 60 or sair < livre_ts - 60 * margem:
                continue
            if not melhor or passa < melhor["passa_ts"]:
                melhor = {"linha": linha, "saida_ts": saida, "passa_ts": passa, "sair_ts": sair}
        return melhor

    def _trecho(self, sigla, cod_it, rota, s_ini, s_fim):
        """Caminho que o ônibus faz de verdade entre dois pontos da rota."""
        try:
            real = percurso.percurso_real(rota, sigla, cod_it)
            pts = desvios.pelo_caminho(voltas.chave(sigla, cod_it), rota, max(0.0, s_ini), min(rota.comprimento, s_fim),
                                       lambda a, b: percurso.trecho(real, rota, a, b))
        except Exception as e:
            log.debug(f"trecho {sigla}/{cod_it}: {e}")
            return []
        passo = max(1, len(pts) // 1500)
        return pts[::passo] + (pts[-1:] if passo > 1 else [])

    def _ate_o_ponto(self, bus, rota, s_alvo):
        """`_trecho` do ônibus até `s_alvo`, começando pelas ruas se ele ainda vem por fora."""
        a = bus.get("acesso") or {}
        return [list(q) for q in a.get("caminho") or []] + self._trecho(
            bus["linha"], bus["cod_it"], rota, bus["s"], s_alvo)

    def _dist_destino(self, pessoa, destino):
        """Distância da pessoa ao ponto de destino (m) ou None se não der."""
        if not pessoa or not destino:
            return None
        lat, lon = destino.get("lat"), destino.get("lon")
        if lat is None or lon is None:
            return None
        pos = self.posicao(pessoa.get("entidade"))
        if not pos:
            return None
        try:
            return geo.haversine(pos, (float(lat), float(lon)))
        except (TypeError, ValueError):
            return None

    # -------------------------------------------------------------- avaliação
    def candidatos(self, sigla, ponto):
        """Ônibus da linha que ainda vão chegar no ponto (trajeto sem destino)."""
        saida = []
        with self.lock:
            lista = [dict(b) for b in self.onibus.values() if norm_sigla(b["linha"]) == norm_sigla(sigla)]
        for b in lista:
            rota = None
            try:
                rota = api.rota_do_itinerario(b["cod_it"])
            except Exception:
                continue
            if not rota or b.get("s") is None:
                continue
            s_alvo, off = rota.projetar((ponto["lat"], ponto["lon"]))
            if off > 2000 or s_alvo <= b["s"] - 60:
                continue  # não passa ali ou o ponto já ficou para trás
            eta, b["fonte"] = self._eta(b, s_alvo)
            if eta < -SEM_SINAL_FOLGA_MIN:
                continue  # sem sinal e já devia ter passado
            b["dist_ponto"] = self._falta_m(b, s_alvo)
            b["eta_min"], b["atraso_min"] = round(max(0.0, eta), 1), max(0.0, -eta)
            b["trecho"] = self._ate_o_ponto(b, rota, s_alvo)
            saida.append(b)
        saida.sort(key=lambda x: x["dist_ponto"])
        return saida
