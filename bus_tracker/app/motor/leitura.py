"""Lê a cidade: a posição de cada ônibus, os itinerários das linhas e as paradas.

Uma parte de `Motor` (ver `engine.py`): `self` é o motor inteiro.
"""

import threading
import time
from datetime import datetime

from app.base import clima, geo, guardado, ha, siumobile as api
from app.base.siumobile import norm_sigla
from app.memoria import acesso, calcadas, desvios, percurso, saidas, tempos, variacoes, voltas
from app.motor.comum import (
    DESCOBRIR_PERTO_S, DESCOBRIR_S, ITINERARIO_S, PREVISAO_TELA_S, SAIDA_ANTES_MIN, SAIDA_DEPOIS_MIN,
    SEM_ONIBUS_S, SEM_SINAL_S, SUMIDO_S, _num, _rumo_mapa, _tz, log)
from app.viagem import rotina, viagem


class Leitura:
    # ---------------------------------------------------------------- ciclo
    def ciclo(self):
        """Um ciclo de leitura da API: atualiza a posição de todos os ônibus."""
        if self.pausado or not self._lendo.acquire(blocking=False):
            return            # a troca de cidade também lê; duas leituras juntas se atrapalham
        try:
            self._ler_cidade()
        finally:
            self._lendo.release()

    def _ler_cidade(self):
        siglas = self.linhas_observadas()
        if not siglas:
            self.ultimo_ciclo = time.time()
            return
        try:
            catalogo = {norm_sigla(l.get("sgl")): l for l in api.buscar_linhas()}
        except Exception as e:
            self.erro_ciclo = f"API de linhas fora do ar: {e}"
            self.vazias.clear()
            self.registrar(self.erro_ciclo, "warning")
            return

        vistos, lidos, falhou, olhadas = {}, [], set(), set()
        novos = 0
        with self.lock:
            # só quem estava na última leitura: o sumiço de um ônibus é tratado uma vez
            onde = {vid: b["cod_it"] for vid, b in self.onibus.items() if b["ts"] >= self._leitura_ts}
            com_bus = {b["cod_it"] for b in self.onibus.values()}
        for sigla in siglas:
            linha = catalogo.get(sigla)
            if not linha:
                falhou.add(sigla)
                continue
            sigla_exib = str(linha.get("sgl") or sigla)
            try:
                itinerarios = self._itinerarios(sigla, linha)
            except Exception as e:
                self.registrar(f"linha {sigla_exib}: falha ao buscar itinerários ({e})", "warning")
                falhou.add(sigla)
                continue
            if not itinerarios:
                olhadas.add(sigla)
                continue
            # sem ônibus, a consulta espera; a folga é para o ciclo não cair um pouco antes
            agora = time.time()
            vez = [c for c in itinerarios if c in com_bus
                   or not 0 <= agora - self._lidos.get(c, 0) < SEM_ONIBUS_S - 5]
            lido = {c for c in vez if self._ler_itinerario(sigla_exib, c, vistos, lidos)}
            sumiu = {v for v, c in onde.items() if c in lido} - set(vistos)
            if sumiu:       # no fim da linha ele reaparece em outro sentido: olha todos já
                resto = [c for c in itinerarios if c not in vez]
                vez += resto
                lido |= {c for c in resto if self._ler_itinerario(sigla_exib, c, vistos, lidos)}
                if sumiu - set(vistos) and sigla in self.itinerarios:
                    self.itinerarios[sigla]["ts"] = 0       # pode ser um itinerário novo
            if len(lido) < len(vez):
                falhou.add(sigla)
            elif lido:
                olhadas.add(sigla)

        agora = time.time()
        self._leitura_ts = agora
        local = datetime.fromtimestamp(agora, _tz(self.cfg["ajustes"]["fuso"]))
        com_onibus = {norm_sigla(v[0]) for v in vistos.values()}
        for sigla in siglas:
            if sigla in com_onibus or sigla in falhou:
                self.vazias.pop(sigla, None)      # leitura com falha não prova nada
            elif sigla in olhadas:
                self.vazias.setdefault(sigla, agora)
        aprender = self.cfg["ajustes"].get("aprender_percurso", True)
        if vistos and aprender:       # tudo vazio pode ser falha da cidade
            for sigla, cod_it in lidos:
                saidas.olhou(sigla, cod_it, local)
        if aprender:
            clima.atualizar(agora, self.cfg["ajustes"].get("clima"))
        fora = self._por_fora(vistos, agora, aprender)     # pode ir à internet: sem a trava
        with self.lock:
            for vid, (sigla, cod_it, rota, lat, lon, bruto) in vistos.items():
                antigo = self.onibus.get(vid)
                novo = {
                    "id": vid,
                    "linha": sigla,
                    "cod_it": cod_it,
                    "lat": lat,
                    "lon": lon,
                    "ts": agora,
                    "pos_ts": agora,          # quando chegou nesta posição
                    "pos_ref": (lat, lon),
                    "em_movimento": str(bruto.get("flagAnimacao", "")).lower() == "true",
                    "historico": [],
                    "vel_kmh": 0.0,
                    "s": None,
                    "offset": None,
                    "rumo": None,
                    "cor": bruto.get("cor"),
                    "direcao": _num(bruto.get("direcao")),
                    "descricao": bruto.get("descricao"),
                    "primeira_vez": antigo is None,
                }
                if antigo:
                    novo["historico"] = antigo.get("historico", [])[-6:]
                    novo["vel_kmh"] = antigo.get("vel_kmh", 0.0)
                    novo["s"] = antigo.get("s")
                    if novo.get("cor") is None:
                        novo["cor"] = antigo.get("cor")
                    if novo.get("direcao") is None:
                        novo["direcao"] = antigo.get("direcao")
                    if not novo.get("descricao"):
                        novo["descricao"] = antigo.get("descricao")
                    if rota and antigo.get("cod_it") != cod_it:
                        novo["s"] = None  # trocou de itinerário: reprojeta
                    novo["historico"].append((agora, lat, lon))
                    if geo.haversine(antigo["pos_ref"], (lat, lon)) <= 20:
                        novo["pos_ts"], novo["pos_ref"] = antigo["pos_ts"], antigo["pos_ref"]
                    dt = agora - antigo["ts"]
                    d = geo.haversine((lat, lon), (antigo["lat"], antigo["lon"]))
                    # depois de ficar congelado o ônibus pula: esse salto não é velocidade
                    pulou = agora - antigo["pos_ts"] >= SEM_SINAL_S
                    if 5 < dt < 240 and d > 15 and not pulou:
                        v_kmh = (d / dt) * 3.6
                        novo["vel_kmh"] = round(0.6 * antigo.get("vel_kmh", v_kmh) + 0.4 * v_kmh, 1)
                        novo["rumo"] = geo.bearing((antigo["lat"], antigo["lon"]), (lat, lon))
                    elif antigo.get("rumo") is not None:
                        novo["rumo"] = antigo["rumo"]
                if rota:
                    s, offset = rota.projetar((lat, lon))
                    novo["s"] = s
                    novo["offset"] = offset
                    novo["comprimento_rota"] = rota.comprimento
                    novo["entrou"], novo["acesso"] = fora[vid]
                    if novo["acesso"]:
                        novo["s"] = novo["acesso"]["s"]     # onde vai entrar no traçado
                else:
                    novo["comprimento_rota"] = antigo.get("comprimento_rota") if antigo else None
                self.onibus[vid] = novo
                trilha = self.trilhas.setdefault(vid, [])
                trilha.append((agora, lat, lon))
                while agora - trilha[0][0] > viagem.HISTORICO_S:
                    trilha.pop(0)
                if rota and aprender:
                    self._registrar_percurso(vid, sigla, cod_it, lat, lon)
                    voltas.registrar(vid, sigla, cod_it, rota, (lat, lon), agora)
                    novo["desvio"] = desvios.agora_em(voltas.fora_agora(vid))
                    if not novo["acesso"]:
                        novo["s"], novo["voltou"] = desvios.situar(
                            voltas.chave(sigla, cod_it), novo, antigo if antigo and antigo.get("cod_it") == cod_it
                            else None, agora)
                    if novo["desvio"] and novo["desvio"]["resto"] is not None:
                        tempos.esquecer(vid)      # este tempo é do desvio, não do trecho vizinho
                        self._medir_previsao(vid, {**novo, "s": novo["desvio"]["a"]}, rota, agora, local,
                                             anotar=False)
                    elif novo["offset"] <= percurso.DESVIO_MAX_M and not novo["acesso"]:
                        tempos.registrar(vid, sigla, cod_it, novo["s"], agora, self._hora(agora))
                        saidas.registrar(vid, sigla, cod_it, novo["s"], local)
                        self._medir_previsao(vid, novo, rota, agora, local)
                novo["rumo_mapa"] = _rumo_mapa(novo, rota)
                if novo["primeira_vez"]:
                    novos += 1

            # uma falha pontual da API não pode derrubar o rastreio: só remove o
            # ônibus depois de alguns minutos sem aparecer
            sumidos = [vid for vid, b in self.onibus.items()
                       if vid not in vistos and agora - b["ts"] > SUMIDO_S]
            for vid in sumidos:
                del self.onibus[vid]
                self._perc_ult.pop(vid, None)
                tempos.esquecer(vid)
                acesso.esquecer(vid)
            voltas.varrer(agora)

            for vid in [v for v, p in self.trilhas.items()
                        if agora - p[-1][0] > viagem.HISTORICO_S]:
                del self.trilhas[vid]

        for vid in sumidos:
            ha.remover_estado(f"device_tracker.bustracker_{vid}")
        self.ultimo_ciclo = time.time()
        if falhou or olhadas:           # num ciclo sem consulta, vale o que já se sabia
            erro = "a cidade não respondeu" if not vistos and not olhadas else ""
            if erro and not self.erro_ciclo:
                self.registrar(erro, "warning")
            self.erro_ciclo = erro
            if not erro:
                self.ultimo_ok = self.ultimo_ciclo
        if novos or sumidos:
            self.registrar(f"{len(vistos)} ônibus no mapa ({novos} novo(s), {len(sumidos)} saiu/saíram)")

    def _por_fora(self, vistos, agora, aprender):
        """{veículo: (já entrou no traçado?, como chega até ele ou None)}. Ver `acesso`."""
        saida = {}
        with self.lock:
            antigos = {vid: dict(b) for vid, b in self.onibus.items() if vid in vistos}
        for vid, (sigla, cod_it, rota, lat, lon, _) in vistos.items():
            antigo = antigos.get(vid) or {}
            mesmo = antigo.get("cod_it") == cod_it
            if not rota or (mesmo and antigo.get("entrou")):
                saida[vid] = bool(rota), None
                continue
            if not mesmo:
                acesso.esquecer(vid)
            pos, rumo = (lat, lon), antigo.get("rumo")
            if antigo and geo.haversine((antigo["lat"], antigo["lon"]), pos) > 15:
                rumo = geo.bearing((antigo["lat"], antigo["lon"]), pos)
            s, longe = rota.projetar(pos)
            if longe <= acesso.NA_ROTA_M and acesso.no_sentido(rota, s, rumo):
                if aprender:
                    acesso.entrou(vid, s, agora)
                saida[vid] = True, None
                continue
            como = None
            if longe > acesso.FORA_M or (mesmo and antigo.get("acesso")):
                if aprender:
                    acesso.registrar(vid, sigla, cod_it, pos, agora)
                como = acesso.prever(vid, sigla, cod_it, rota, pos, rumo, agora)
                if como["s"] < tempos.TERMINAL_M:
                    como = None         # vai para o terminal: a hora é a da saída de lá
            saida[vid] = False, como
        return saida

    def _ler_itinerario(self, sigla_exib, cod_it, vistos, lidos):
        """Põe em `vistos` os ônibus de um itinerário. False se a cidade não respondeu."""
        self._lidos[cod_it] = time.time()
        rota = None
        try:
            rota = api.rota_do_itinerario(cod_it)
        except Exception as e:
            log.debug(f"rota {cod_it}: {e}")
        try:
            veiculos = api.veiculos_do_itinerario(cod_it)
        except Exception as e:
            self.registrar(f"itinerário {cod_it}: veículos falharam ({e})", "warning")
            return False
        if rota:
            lidos.append((sigla_exib, cod_it))
            variacoes.anotar(voltas.chave(sigla_exib, cod_it), rota)
        for v in veiculos:
            vid = v.get("numVeicGestor")
            if not vid:
                continue
            try:
                lat = float(v["lat"])
                lon = float(v["long"])
            except (KeyError, TypeError, ValueError):
                continue
            # o mesmo ônibus em dois itinerários: fica sempre com o mesmo, qualquer que seja a ordem
            ja = vistos.get(str(vid))
            if not ja or ja[0] != sigla_exib or cod_it > ja[1]:
                vistos[str(vid)] = (sigla_exib, cod_it, rota, lat, lon, v)
        time.sleep(0.2)
        return True

    def aprender_desvios(self):
        """Junta as saídas da rota das viagens novas; no máximo um pedido de caminho por itinerário."""
        if not self.cfg["ajustes"].get("aprender_percurso", True):
            return
        siglas = {norm_sigla(s) for s in self.linhas_observadas()}
        rotas_ = {}
        for k in sorted(voltas.chaves()):
            sigla, cod_it = k.split("|")
            if norm_sigla(sigla) not in siglas:
                continue
            try:
                rota = api.rota_do_itinerario(int(cod_it))
                if rota:
                    rotas_[k] = rota
                    variacoes.anotar(k, rota)     # todas antes da conta, para as iguais entrarem juntas
            except Exception as e:
                log.debug(f"desvios {k}: {e}")
        recados = []
        for k, rota in rotas_.items():
            try:
                recados += [(k, texto) for texto in desvios.atualizar(k, rota, self.fuso())]
            except Exception as e:
                log.debug(f"desvios {k}: {e}")
        for k, texto in recados + desvios.provar(rotas_, self.fuso()):
            self.registrar(f"{self.sigla_exib(k.split('|')[0])}: {texto}")

    def _registrar_percurso(self, vid, sigla, cod_it, lat, lon):
        """Grava a trilha real do ônibus (com folga de tempo/distância)."""
        agora = time.time()
        ant = self._perc_ult.get(vid)
        if ant:
            if (agora - ant[0]) < 15:
                return
            if geo.haversine((lat, lon), (ant[1], ant[2])) < 12:
                return
        self._perc_ult[vid] = (agora, lat, lon)
        try:
            percurso.registrar(sigla, cod_it, lat, lon)
        except Exception as e:
            log.debug(f"percurso real ({sigla}): {e}")

    def linhas_observadas(self):
        """As marcadas e, na hora da rotina, as que o app aprendeu que a pessoa usa."""
        return sorted(set(self.linhas_marcadas()) | rotina.linhas_agora(self.cfg, time.time(), self.fuso()))

    def linhas_marcadas(self):
        siglas = set()
        for sigla in self.cfg.get("mapa", {}).get("onibus", []):
            siglas.add(norm_sigla(sigla))
        for sigla in self.linhas_extras:
            siglas.add(norm_sigla(sigla))
        for t in self.cfg.get("trajetos", []) + self._avulsas():
            if not t.get("ativo", True):
                continue
            for sigla in self._siglas_trajeto(t):
                siglas.add(norm_sigla(sigla))
        siglas.discard("")
        return sorted(siglas)

    def _siglas_trajeto(self, t):
        """Siglas declaradas no trajeto (novo campo `linhas` ou antigo `linha`)."""
        linhas = [str(s).strip() for s in (t.get("linhas") or []) if str(s).strip()]
        if not linhas and t.get("linha"):
            linhas = [str(t["linha"]).strip()]
        return linhas

    def linhas_do_trajeto(self, t):
        """Linhas que o trajeto considera.

        Com `linhas` preenchido, usa as escolhidas. Sem linha, usa as que o app já
        acompanha e que passam perto do destino.
        """
        linhas = self._siglas_trajeto(t)
        if linhas:
            return linhas
        return self._filtrar_por_destino(self.linhas_observadas(), t.get("destino") or {})

    def _filtrar_por_destino(self, linhas, destino, tol_m=800):
        """Mantém só as linhas que passam perto do destino (as monitoradas)."""
        try:
            lat, lon = float(destino.get("lat")), float(destino.get("lon"))
        except (TypeError, ValueError):
            return linhas
        ponto = (lat, lon)
        filtradas = []
        for sigla in linhas:
            melhor = None
            for rota in self._rotas_da_linha(sigla):
                _, off = rota.projetar(ponto)
                if melhor is None or off < melhor:
                    melhor = off
            if melhor is not None and melhor <= tol_m:
                filtradas.append(sigla)
        # se nenhuma passou (ou ainda sem traçado), não bloqueia o trajeto
        return filtradas or linhas

    def _itinerarios(self, sigla, linha):
        """codItinerários ativos da linha.

        A descoberta usa previsões de poucas paradas e pode voltar sem um dos
        sentidos. O que já foi visto continua valendo por 1 h ou enquanto houver
        ônibus nele. Fica em disco, para um reinício não esquecer um sentido.
        """
        agora = time.time()
        guarda = f"{api.cidade_atual()['base']}|{sigla}"
        dados = self.itinerarios.get(sigla)
        if not dados:
            salvos, _ = guardado.pegar("itinerarios", guarda)
            dados = {"ts": 0, "its": [tuple(x) for x in salvos or []]}
        with self.lock:
            com_onibus = {b.get("cod_it") for b in self.onibus.values()}
        passou = agora - dados["ts"]
        if 0 <= passou < DESCOBRIR_S - 5 and (
                passou < DESCOBRIR_PERTO_S - 5 or com_onibus & {c for c, _ in dados["its"]}
                or not self._perto_de_passar(sigla, agora)):
            return [c for c, _ in dados["its"]]
        vistos = dict(dados["its"])
        try:
            achados = api.itinerarios_da_linha(linha["cod"], sigla)
        except Exception:
            # a cidade não respondeu: segue com o que sabe e tenta de novo em 1 min
            self.itinerarios[sigla] = {"ts": agora - DESCOBRIR_S + DESCOBRIR_PERTO_S, "its": dados["its"]}
            if not dados["its"]:
                raise
            return [c for c, _ in dados["its"]]
        vistos.update({c: agora for c in achados})
        vivos = [(c, ts) for c, ts in sorted(vistos.items())
                 if agora - ts < ITINERARIO_S or c in com_onibus]
        self.itinerarios[sigla] = {"ts": agora, "its": vivos}
        if vivos:
            guardado.por("itinerarios", guarda, vivos)
        return [c for c, _ in vivos]

    def _perto_de_passar(self, sigla, agora):
        """A linha costuma sair agora, ou está no horário de um trajeto?"""
        for t in self.cfg.get("trajetos", []):
            pessoa = self._pessoa(t.get("pessoa"))
            if t.get("ativo", True) and pessoa and self.situacao(t, pessoa)["ativa"] \
                    and sigla in map(norm_sigla, self.linhas_do_trajeto(t)):
                return True
        local = datetime.fromtimestamp(agora, self.fuso())
        minuto = local.hour * 60 + local.minute
        for k in saidas.chaves():
            s, cod_it = k.split("|")
            if s == sigla and any(-SAIDA_ANTES_MIN <= minuto - v["min"] <= SAIDA_DEPOIS_MIN for v in
                                  saidas.vistas(sigla, int(cod_it), saidas.tipo_do_dia(local.date()), minhas=True)):
                return True
        return False

    def reiniciar(self):
        """Limpa o estado ao trocar de cidade/linhas e dispara uma nova leitura."""
        with self.lock:
            antigos = list(self.onibus)
            self.onibus.clear()
            self.avisos.clear()
            self.itinerarios.clear()
            self._lidos.clear()
            self._cand_cache.clear()
            calcadas.limpar()
            self.trilhas.clear()
            self.vazias.clear()
            self.ultimo_ciclo = 0.0
            self.erro_ciclo = ""
            self._perc_ult.clear()
        voltas.fechar_todas()
        percurso.limpar_cache()
        for vid in antigos:
            try:
                ha.remover_estado(f"device_tracker.bustracker_{vid}")
            except Exception:
                pass
        threading.Thread(target=self.ciclo, daemon=True, name="ciclo-reinicio").start()

    def detalhes_onibus(self, bus_id):
        """Detalhes de um veículo: traçado, paradas do itinerário e ETA até elas."""
        with self.lock:
            b = dict(self.onibus.get(str(bus_id)) or {})
        return self.detalhes(b) if b else {"ok": False, "erro": "veículo fora do mapa"}

    def detalhes(self, b, perguntar=True):
        """`detalhes_onibus` de um ônibus já lido; sem `perguntar`, não pede a previsão das paradas."""
        cod_it = b.get("cod_it")
        rota = None
        try:
            rota = api.rota_do_itinerario(cod_it) if cod_it else None
        except Exception as e:
            log.debug(f"rota {cod_it}: {e}")

        real = percurso.percurso_real(rota, b.get("linha"), cod_it)
        s_bus = b.get("s")
        paradas = []
        try:
            for p in calcadas.paradas(self, b.get("linha"), cod_it, rota):
                d = s_p = None
                if rota and s_bus is not None:
                    s_p = p["s"] if "s" in p else rota.projetar((p["lat"], p["lon"]))[0]
                    d = s_p - s_bus
                paradas.append({
                    "cod": p.get("cod"), "nome": p["nome"], "lat": p["lat"], "lon": p["lon"],
                    "cor": p.get("cor"),
                    "dist_m": round(max(self._falta_m(b, s_p), 0)) if d is not None else None,
                    "eta_min": round(self._minutos_do_onibus(b, s_bus, s_p), 1) if d is not None else None,
                    "passou": bool(d is not None and d < -40),
                    "s": s_p, "_cod": p.get("cod_cidade", p.get("cod")),
                })
            # a API devolve as paradas por código, não na ordem da viagem
            if all(p["s"] is not None for p in paradas):
                paradas.sort(key=lambda p: p["s"])
        except Exception as e:
            log.debug(f"paradas do itinerário {cod_it}: {e}")

        # Previsão "oficial" (como o app: "6 Minutos" / "SAÍDA: HH:MM") por parada
        previsao = acessivel = sentido = None
        for p in [x for x in paradas if not x["passou"]][:4] if perguntar else []:
            cod = p["_cod"]
            if not cod:
                continue
            try:
                for pv in api.previsoes_recentes(cod, ttl=PREVISAO_TELA_S):
                    if str(pv.get("numVeicGestor")) == str(b.get("id")):
                        p["prev"] = pv.get("prev")
                        p["acessivel"] = api.acessivel(pv)
                        if not sentido:
                            sentido = pv.get("apelidoLinha")
                        if previsao is None:
                            previsao = pv.get("prev")
                            acessivel = api.acessivel(pv)
                        break
            except Exception as e:
                log.debug(f"previsão da parada {p.get('cod')}: {e}")

        for p in paradas:
            p.pop("_cod", None)

        caminhos = desvios.do_mapa(voltas.chave(b.get("linha"), cod_it), self.fuso(), rota) if rota else []
        usa, pula = desvios.partir(caminhos, rota.comprimento) if rota else ([], [])
        return {
            "ok": True,
            "onibus": {
                "id": b.get("id"), "linha": b.get("linha"), "cod_it": cod_it,
                "lat": b.get("lat"), "lon": b.get("lon"),
                "em_movimento": b.get("em_movimento"), "vel_kmh": b.get("vel_kmh"),
                "rumo": b.get("rumo_mapa") if "rumo_mapa" in b or b.get("lat") is None else _rumo_mapa(b, rota),
                "cor": b.get("cor") or (paradas[0].get("cor") if paradas else None),
                "destino": paradas[-1]["nome"] if paradas else None,
                "sentido": sentido, "previsao": previsao, "acessivel": acessivel,
            },
            # a rota do itinerário, os pedaços que os ônibus fazem e os que quase ninguém faz
            "rota": percurso.trecho(None, rota, 0, rota.comprimento) if rota else [],
            "linhas": [percurso.trecho(real, rota, a, b) for a, b in usa],
            "apagadas": [percurso.trecho(real, rota, a, b) for a, b in pula],
            "desvios": len(real["desvios"]) if real else 0,
            "caminhos": caminhos,
            "paradas": paradas,
        }

    # ---------------------------------------------------------------- paradas
    def _rotas_da_linha(self, sigla):
        rotas = []
        for cod_it, _ in self.itinerarios.get(norm_sigla(sigla), {}).get("its", []):
            try:
                r = api.rota_do_itinerario(cod_it)
            except Exception:
                continue
            if r:
                rotas.append(r)
        return rotas

    def paradas_da_linha_perto(self, pos, sigla, alcance_m=600, passo_m=200):
        """Paradas COM coordenada da linha, perto da pessoa.

        A API só devolve paradas próximas de um ponto (raio curto), então
        varremos o traçado da linha na vizinhança da pessoa e ficamos com as
        paradas que realmente estão sobre esse traçado.
        """
        rotas = self._rotas_da_linha(sigla)
        if not rotas:
            return []
        rotas.sort(key=lambda r: r.projetar(pos)[1])
        vistas, achadas = set(), []
        for rota in rotas[:2]:
            s_p, off_p = rota.projetar(pos)
            if off_p > 20000:
                continue
            s = max(0.0, s_p - alcance_m)
            fim = min(rota.comprimento, s_p + alcance_m)
            while s <= fim:
                ponto = rota.ponto_em(s)
                try:
                    candidatas = api.paradas_proximas(ponto[0], ponto[1])
                except Exception:
                    candidatas = []
                for c in candidatas:
                    if c["cod"] in vistas:
                        continue
                    vistas.add(c["cod"])
                    try:
                        _, off = rota.projetar((c["lat"], c["lon"]))
                    except Exception:
                        continue
                    if off > 100:  # não é parada desta linha
                        continue
                    achadas.append({
                        "nome": c["nome"], "lat": c["lat"], "lon": c["lon"], "cod": c["cod"],
                        "dist_pessoa": geo.haversine(pos, (c["lat"], c["lon"])),
                    })
                s += passo_m
        achadas.sort(key=lambda x: x["dist_pessoa"])
        return [x for x in achadas if not api.ponto_de_controle(x["nome"])] or achadas
