"""Escolhe, para cada trajeto, o ponto de embarque e o ônibus que dá tempo de pegar.

Uma parte de `Motor` (ver `engine.py`): `self` é o motor inteiro.
"""

import time

from app.base import geo, ha, rotas as rotas_ruas, siumobile as api
from app.base.siumobile import norm_sigla
from app.memoria import calcadas, desvios, percurso, voltas
from app.motor.comum import (
    DESTINO_TOL_M, FOLGA_BOA_MIN, NO_PONTO_M, SEM_SINAL_FOLGA_MIN, TROCAR_PONTO_MIN, VEL_MEDIA_KMH, _fmt_dist,
    _fmt_idade, log)
from app.viagem import avisos, viagem


class Escolha:
    # ------------------------------------------------------------- trajetos
    def _tempo_pe_min(self, dist_m):
        """Tempo aproximado a pé (min) para uma distância em metros."""
        vel = float(self.cfg["ajustes"].get("velocidade_caminhada_kmh", 4.5)) or 4.5
        return (dist_m / 1000.0) / vel * 60.0

    def posicao_casa(self):
        """Posição da casa: entidade do HA (ex.: zone.home) ou lat/lon salvos."""
        casa = self.cfg.get("casa") or {}
        ent = (casa.get("entidade") or "").strip()
        if ent:
            st = ha.estado(ent)
            if st:
                a = st.get("attributes", {})
                if a.get("latitude") is not None and a.get("longitude") is not None:
                    try:
                        return (float(a["latitude"]), float(a["longitude"]))
                    except (TypeError, ValueError):
                        pass
        lat, lon = casa.get("lat"), casa.get("lon")
        if lat is not None and lon is not None:
            return (float(lat), float(lon))
        return None

    def _parada_mais_proxima(self, ref, linha):
        """(dist_m, parada) da parada oficial da linha mais próxima de `ref`."""
        cod = (linha or {}).get("cod")
        if cod is None:
            return None
        try:
            paradas = api.paradas_com_coordenadas(cod)
        except Exception as e:
            log.debug(f"paradas com coordenadas {cod}: {e}")
            return None
        melhor = None
        for p in paradas:
            d = geo.haversine(ref, (p["lat"], p["lon"]))
            if melhor is None or d < melhor[0]:
                melhor = (d, p)
        return melhor

    def _precisao(self, pessoa):
        """Margem de erro do GPS da pessoa em metros, ou None."""
        a = (ha.estado(pessoa.get("entidade")) or {}).get("attributes") or {}
        return viagem.numero(a.get("gps_accuracy"))

    def _a_pe(self, ref, parada, tracados=(), precisao=None):
        """Caminhada até a parada, com `min`. Toda escolha de ponto usa esta conta."""
        parada = (float(parada[0]), float(parada[1]))
        info = rotas_ruas.ate_parada(ref, parada, tracados, precisao)
        return {**info, "min": self._tempo_pe_min(info["dist_m"]) + info["extra_min"]}

    def _montar_ponto(self, ref, parada, tracados=(), precisao=None):
        """Ponto de embarque: a parada e a caminhada até ela."""
        pe = self._a_pe(ref, (parada["lat"], parada["lon"]), tracados, precisao)
        return {"nome": parada["nome"], "lat": float(parada["lat"]), "lon": float(parada["lon"]),
                "dist_m": round(pe["dist_m"]), "tempo_min": round(pe["min"], 1),
                "cod": parada.get("cod"), "caminho": pe["pontos"], "fonte": pe["fonte"]}

    def _ponto_trajeto(self, pessoa, sigla, ref_pos=None, atual=None, precisao=None):
        """Ponto de embarque (parada mais próxima) a partir de uma referência.

        Devolve ponto, distância/tempo a pé (por ruas) e o traçado da caminhada. O ponto
        `atual`, de um ônibus já acompanhado, só muda se o novo for bem mais perto.
        """
        ref = ref_pos or self.posicao(pessoa.get("entidade"))
        if not ref:
            return None
        # 1º) parada oficial que fica SOBRE o traçado que o ônibus percorre
        #     (mesma lógica do ETA/alvo), para o ponto bater com a rota desenhada
        parada = None
        try:
            perto = self.paradas_da_linha_perto(ref, sigla)
            if perto:
                parada = perto[0]
        except Exception as e:
            log.debug(f"paradas sobre o traçado {sigla}: {e}")
        # 2º) reserva: parada mais próxima da lista da linha (pode não estar na rota)
        if not parada:
            mp = self._parada_mais_proxima(ref, api.linha_por_sigla(sigla))
            if mp:
                parada = mp[1]
        tracados = self._rotas_da_linha(sigla)
        if not parada:
            # sem parada oficial: usa o ponto do traçado mais próximo
            melhor = None
            for rota in tracados:
                s, off = rota.projetar(ref)
                if melhor is None or off < melhor[1]:
                    melhor = (s, off, rota)
            if not melhor or melhor[1] > 3000:
                return None
            lat, lon = melhor[2].ponto_em(melhor[0])
            parada = {"nome": "onde o ônibus passa", "lat": lat, "lon": lon}
        novo = self._montar_ponto(ref, parada, tracados, precisao)
        if atual and (atual["lat"], atual["lon"]) != (novo["lat"], novo["lon"]):
            velho = self._montar_ponto(ref, atual, tracados, precisao)
            if velho["tempo_min"] - novo["tempo_min"] < TROCAR_PONTO_MIN:
                return velho
        return novo

    def _candidatos_linha(self, sigla, destino, ref):
        """Paradas OFICIAIS da linha, no sentido do destino (antes dele).

        Só usa paradas de verdade (onde o ônibus para). Devolve
        (validas, ordenadas) — `ordenadas` por distância em linha reta; cada item
        tem 'parada', 'dist', 'its' (s por itinerário), 'oficial' e 'sobe', falso no
        ponto de controle que só vale se a pessoa o escolher (`calcadas.para_embarcar`).

        As paradas e o traçado (que **não mudam com frequência**) ficam em cache
        por destino; só a distância até a pessoa é recalculada a cada chamada.
        """
        chave = (norm_sigla(sigla), round(float(destino[0]), 4), round(float(destino[1]), 4))
        its_atuais = tuple(c for c, _ in self.itinerarios.get(chave[0], {}).get("its", []))
        agora = time.time()
        base = self._cand_cache.get(chave)
        if not base or (agora - base["ts"]) > 1800 or base["cod_its"] != its_atuais:
            lidos, paradas = [], []
            for cod_it in its_atuais:
                try:
                    rota, lista = api.rota_do_itinerario(cod_it), api.paradas_do_itinerario(cod_it)
                except Exception:
                    continue
                if rota and lista:
                    calcadas.anotar(sigla, cod_it, rota, lista)     # todos antes da conta
                    lidos.append((cod_it, rota))
            for cod_it, rota in lidos:
                s_dest, off_dest = rota.projetar(destino)
                if off_dest > DESTINO_TOL_M:
                    continue  # esta direção não passa no destino
                real = percurso.percurso_real(rota, sigla, cod_it)
                # fora a que vem depois do destino (sentido errado) e a de onde os ônibus desviam
                servem = [p for p in calcadas.lista(sigla, cod_it) or () if p["s"] <= s_dest + 50
                          and percurso.atende(real, p["s"], (p["lat"], p["lon"]))]
                sobe = {id(p) for p in calcadas.para_embarcar(servem)}
                paradas += [(p, cod_it, p["s"], s_dest, rota, id(p) in sobe) for p in servem]
            base = {"ts": agora, "cod_its": its_atuais, "paradas": paradas}
            self._cand_cache[chave] = base
            if len(self._cand_cache) > 80:   # limpeza simples
                for k in sorted(self._cand_cache, key=lambda k: self._cand_cache[k]["ts"])[:20]:
                    self._cand_cache.pop(k, None)

        # monta os candidatos com a distância para a posição ATUAL da pessoa
        validas = {}
        for p, cod_it, s_p, s_dest, rota, sobe in base["paradas"]:
            k = p.get("cod") or (round(p["lat"], 5), round(p["lon"], 5))
            e = validas.get(k)
            if not e:
                e = {"parada": p, "dist": geo.haversine(ref, (p["lat"], p["lon"])),
                     "its": {}, "extras": {}, "oficial": True, "sobe": False}
                validas[k] = e
            e["sobe"] = e["sobe"] or sobe
            e["its"][cod_it] = (s_p, s_dest, rota)
            if "cod_cidade" in p:       # a cidade responde pela parada do cadastro, se for ao lado
                e["extras"][cod_it] = p["cod_cidade"] if abs(p["cidade_m"]) <= calcadas.LADO_MAX_M else None
        return validas, sorted(validas.values(), key=lambda e: e["dist"])

    def _melhor_parada(self, opcoes, atual=None):
        """A parada onde pegar um ônibus, de `opcoes` = [(folga, min a pé, parada)].

        Folga é quanto a pessoa espera lá: a hora do ônibus menos a caminhada. Entre as que
        dão tempo de sobra, ganha a mais perto. `atual`, já dita à pessoa, só muda se a
        outra for claramente melhor.
        """
        util = lambda o: min(o[0], FOLGA_BOA_MIN)            # noqa: E731
        margem = float(self.cfg["ajustes"].get("margem_embarque_min", 2))
        topo = max(map(util, opcoes))
        # 1 min de folga a mais não vale andar até outra, mas não deixa de dar tempo por isso
        piso = max([topo - 1] + [x for x in (0, margem) if topo >= x])
        melhor = min((o for o in opcoes if util(o) >= piso), key=lambda o: o[1])
        velha = next((o for o in opcoes if o[2] is atual), None)
        if velha and util(melhor) - util(velha) < TROCAR_PONTO_MIN and (
                velha[0] < 0 or velha[1] - melhor[1] < TROCAR_PONTO_MIN):
            return velha
        return melhor

    def _embarque_destino(self, sigla, destino, ref, t=None, ponto_fixo=None, atual=None,
                          precisao=None):
        """Onde pegar cada ônibus que vai ao destino: (parada sem ônibus, [ônibus]).

        Só considera **paradas oficiais** de itinerários que **passam no destino** e que
        estejam **antes** dele. Cada ônibus vem com a sua `parada`, a de melhor folga entre
        a chegada dele e a da pessoa (`_melhor_parada`). `ponto_fixo` é o ponto escolhido à
        mão. `atual` é (id do ônibus, ponto) do cartão no celular.
        """
        with self.lock:
            buses = [dict(b) for b in self.onibus.values()
                     if norm_sigla(b["linha"]) == norm_sigla(sigla)]

        validas, ordenadas = self._candidatos_linha(sigla, destino, ref)
        if not validas:
            return None, []

        def perto_de(ponto, tol_m):
            """A parada válida mais perto de um ponto já escolhido."""
            d, i = min((geo.haversine((ponto["lat"], ponto["lon"]),
                                      (e["parada"]["lat"], e["parada"]["lon"])), i)
                       for i, e in enumerate(ordenadas))
            return ordenadas[i] if d <= tol_m else None

        fixa = perto_de(ponto_fixo, 80) if ponto_fixo and ponto_fixo.get("lat") is not None \
            else None
        # escolhido à mão vale qualquer um; sozinho, o App não manda a um ponto de controle
        ordenadas = [c for c in ordenadas if c["sobe"]] or ordenadas
        do_cartao = perto_de(atual[1], 5) if atual else None
        # o roteador só é consultado para as até 6 mais próximas em linha reta
        perto = [fixa] if fixa else \
            [c for c in ordenadas if c["dist"] - ordenadas[0]["dist"] <= 500][:6]
        if do_cartao and not fixa and do_cartao not in perto:
            perto.append(do_cartao)
        for c in perto:
            c["pe"] = self._a_pe(ref, (c["parada"]["lat"], c["parada"]["lon"]),
                                 [r for _, _, r in c["its"].values()], precisao)["min"]
        perto.sort(key=lambda c: c["pe"])
        if t is not None:
            amostra = ", ".join(f"{c['parada']['nome'][:26]} {c['pe']:.1f} min a pé"
                                for c in perto[:4])
            self._diag(t, f"linha {self.sigla_exib(sigla)}: paradas: {amostra}")

        def vai_passar(b, c):
            return b.get("cod_it") in c["its"] and b.get("s") is not None and \
                desvios.metros(voltas.chave(sigla, b["cod_it"]), b["s"], c["its"][b["cod_it"]][0]) >= -30  # tolerância do GPS

        # a previsão da cidade é uma consulta por parada: só uma parada por linha pergunta
        consultada, servem, passaram = None, [], []
        for b in buses:
            marcada = do_cartao if atual and b["id"] == atual[0] else None
            suas = [c for c in perto if vai_passar(b, c)]
            if marcada and marcada not in suas and b.get("cod_it") in marcada["its"] \
                    and b.get("s") is not None:
                suas = [marcada]    # acabou de passar: o tick anota e só então larga o ônibus
            if not suas:
                continue
            base = marcada if marcada in suas else suas[0]
            # vindo por fora ou num ponto emprestado, a cidade não tem previsão para dar
            cod = base["extras"].get(b["cod_it"], base["parada"].get("cod"))
            if not b.get("acesso") and cod is not None:
                consultada = consultada or cod
            cod = cod if cod == consultada else None
            s_base = base["its"][b["cod_it"]][0]
            eta, b["fonte"] = self._eta(b, s_base, cod)
            vel = VEL_MEDIA_KMH if b["fonte"] == "saida" else None

            def na(c, b=b, base=base, s_base=s_base, eta=eta, vel=vel):
                """Minutos até o ônibus passar na parada `c`."""
                s = c["its"][b["cod_it"]][0]
                if c is base:
                    return eta
                if b["fonte"] in ("cidade", "saida"):    # a da consultada, mais o trecho entre elas
                    return eta + (1 if s > s_base else -1) * self._minutos(
                        b, min(s, s_base), max(s, s_base), vel)
                return self._eta(b, s)[0]
            opcoes = [(e - c["pe"], c["pe"], c, e) for c in suas for e in [na(c)]
                      if e >= -SEM_SINAL_FOLGA_MIN]      # sem sinal e já devia ter passado
            if not opcoes:
                continue
            folga, _, c, eta = self._melhor_parada(opcoes, marcada)
            s_p, s_dest, rota = c["its"][b["cod_it"]]
            b["parada"], b["dist_ponto"] = c["parada"], max(0.0, self._falta_m(b, s_p))
            b["tracados"] = [r for _, _, r in c["its"].values()]
            b["eta_min"], b["atraso_min"] = round(max(0.0, eta), 1), max(0.0, -eta)
            b["trecho"] = self._ate_o_ponto(b, rota, s_p)
            b["tempo_viagem_min"] = round(self._minutos(b, s_p, max(s_p, s_dest)), 1)
            resto = geo.haversine(rota.ponto_em(s_dest), destino)
            b["pe_final_min"] = round(self._tempo_pe_min(
                resto * float(self.cfg["ajustes"].get("fator_rota", 1.3))), 1) \
                if resto > NO_PONTO_M else 0
            # já passou da parada mais perto e não dá tempo na seguinte: só interessa se
            # não houver outro
            ja_foi = folga < 0 and not marcada and any(
                b["cod_it"] in x["its"] and not vai_passar(b, x) and x["pe"] < c["pe"]
                for x in perto)
            (passaram if ja_foi else servem).append(b)
        saida = sorted(servem or passaram, key=lambda b: b["dist_ponto"])
        parada = {**perto[0]["parada"], "tracados": [r for _, _, r in perto[0]["its"].values()]}
        return parada, saida

    def candidatos_embarque(self, t):
        """Pontos de embarque possíveis do trajeto, para o usuário escolher.

        Junta, para cada linha, as paradas oficiais (no sentido do destino) e o
        ponto do traçado onde o ônibus passa, com a **distância a pé** de cada um.
        """
        pessoa = next((p for p in self.cfg.get("pessoas", []) if p["id"] == t.get("pessoa")), None)
        if not pessoa:
            return []
        linhas = self.linhas_do_trajeto(t)
        if not linhas:
            return []
        pos = self.posicao(pessoa.get("entidade")) or self.posicao_casa()
        if not pos:
            return []
        destino = self._destino_trajeto(t.get("destino") or {}, linhas)
        if not destino or destino.get("lat") is None or destino.get("lon") is None:
            return []
        destino_pos = (destino["lat"], destino["lon"])
        precisao = self._precisao(pessoa)
        saida, vistos = [], set()
        for sigla in linhas:
            try:
                _, ordenadas = self._candidatos_linha(sigla, destino_pos, pos)
            except Exception:
                continue
            for c in ordenadas[:8]:
                chave = (round(c["parada"]["lat"], 5), round(c["parada"]["lon"], 5))
                if chave in vistos:
                    continue
                vistos.add(chave)
                try:
                    dist_pe = self._a_pe(pos, (c["parada"]["lat"], c["parada"]["lon"]),
                                         [r for _, _, r in c["its"].values()], precisao)["dist_m"]
                except Exception:
                    dist_pe = c["dist"]
                saida.append({
                    "linha": self.sigla_exib(sigla),
                    "nome": c["parada"]["nome"],
                    "lat": c["parada"]["lat"], "lon": c["parada"]["lon"],
                    "cod": c["parada"].get("cod"),
                    "oficial": bool(c.get("oficial", True)),
                    "dist_m": round(dist_pe),
                })
        saida.sort(key=lambda x: x["dist_m"])
        return saida

    def _risco(self, t_pessoa, t_bus, margem):
        if t_bus is None:
            return "sem-previsao"
        if t_bus + 0.001 < t_pessoa:
            return "perdeu"
        if t_bus - t_pessoa < margem:
            return "correr"
        return "ok"

    def _destino_trajeto(self, d, linhas=None):
        """Resolve o ponto de destino (por cod/nome nas linhas, ou coords salvas)."""
        if not d:
            return None
        tem_coord = d.get("lat") is not None and d.get("lon") is not None
        if not (d.get("cod") or d.get("nome") or tem_coord):
            return None
        achou = None
        if d.get("cod") or d.get("nome"):
            for sigla in (linhas or []):
                try:
                    linha = api.linha_por_sigla(sigla)
                except Exception:
                    linha = None
                if not linha:
                    continue
                try:
                    paradas = api.paradas_com_coordenadas(linha["cod"])
                except Exception as e:
                    log.debug(f"destino {sigla}: {e}")
                    continue
                for p in paradas:
                    if (d.get("cod") and str(p.get("cod")) == str(d.get("cod"))) or \
                       (d.get("nome") and p.get("nome") == d.get("nome")):
                        achou = p
                        break
                if achou:
                    break
        if not achou:
            achou = {"nome": d.get("nome") or "", "lat": d.get("lat"), "lon": d.get("lon"),
                     "cod": d.get("cod")}
        return {"nome": achou.get("nome") or "", "lat": achou.get("lat"),
                "lon": achou.get("lon"), "cod": achou.get("cod")}

    def calcular_trajeto(self, t):
        """Calcula ponto de embarque, caminhada, ônibus e risco de perder.

        Considera uma ou mais linhas; se o trajeto não tiver linha, usa as linhas
        já monitoradas que passam pelo destino.
        """
        pessoa = next((p for p in self.cfg.get("pessoas", []) if p["id"] == t.get("pessoa")), None)
        if not pessoa or not pessoa.get("ativo", True):
            return None
        linhas = self.linhas_do_trajeto(t)
        if not linhas:
            if self._trajeto_log.get(str(t.get("id"))) != "sem-linhas":
                self._trajeto_log[str(t.get("id"))] = "sem-linhas"
                self.registrar(f"Trajeto {t.get('id')}: nenhuma linha para acompanhar. Escolha a "
                               "linha no trajeto ou marque em Linhas", "warning")
            return None
        pos_pessoa, idade_gps = self.posicao_com_idade(pessoa.get("entidade"))
        if not pos_pessoa:
            # HA reiniciando: usa a última posição conhecida, se for recente
            ult = (self.fixes.get(pessoa["id"]) or [None])[-1]
            if ult and time.time() - ult.ts < viagem.HISTORICO_S:
                pos_pessoa, idade_gps = (ult.lat, ult.lon), time.time() - ult.ts
        ref = pos_pessoa or self.posicao_casa()
        if pos_pessoa:
            atraso = f" · HA atualizou há {_fmt_idade(idade_gps)}" if idade_gps is not None else ""
            self._diag(t, f"posição da pessoa ({pessoa.get('entidade') or '—'}): "
                          f"{pos_pessoa[0]:.5f},{pos_pessoa[1]:.5f}{atraso}")
            if idade_gps is not None and idade_gps > 1800:
                self._diag(t, f"⚠ localização parada há {_fmt_idade(idade_gps)} — "
                              "confira o GPS/HA dessa pessoa")
                chave_gps = pessoa["id"]
                if time.time() - self._aviso_gps.get(chave_gps, 0) > 3600:
                    self._aviso_gps[chave_gps] = time.time()
                    self.registrar(f"⚠ {pessoa['nome']}: o HA não atualiza a localização "
                                   f"há {_fmt_idade(idade_gps)} — confira o GPS", "warning")
        elif ref:
            self._diag(t, f"sem GPS da pessoa — usando a casa: {ref[0]:.5f},{ref[1]:.5f}")
        else:
            self._diag(t, "sem posição (pessoa nem casa) — não dá para calcular")
        margem = float(self.cfg["ajustes"].get("margem_embarque_min", 2))
        limite = float(self.cfg["ajustes"].get("dist_max_embarque_m", 2000) or 0)
        tipo = str(t.get("tipo_horario") or "ponto").lower()
        if tipo not in ("ponto", "liberado", "chegar"):
            tipo = "ponto"
        janela = float(self.cfg["ajustes"].get("janela_saida_min", 30))
        prox = self.situacao(t, pessoa)
        alvo_min = prox["alvo_min"]   # minutos até o horário (None = sem horário hoje)
        if tipo == "chegar" and prox["ativa"] and alvo_min < 0:
            tipo = "liberado"         # já não chega a tempo, mas segue esperando no ponto
        destino = self._destino_trajeto(t.get("destino") or {}, linhas)
        destino_pos = None
        if destino and destino.get("lat") is not None and destino.get("lon") is not None:
            destino_pos = (destino["lat"], destino["lon"])
        if destino_pos:
            self._diag(t, f"destino {destino.get('nome')} ({destino_pos[0]:.5f},{destino_pos[1]:.5f}); "
                          f"linhas={', '.join(self.sigla_exib(s) for s in linhas)}")
        elif t.get("destino"):
            self._diag(t, f"destino '{t.get('destino')}' sem coordenadas — não dá para checar a direção")

        # já chegou perto do destino: finaliza a viagem (sem destaque de rota/ônibus)
        raio_chegada = float(self.cfg["ajustes"].get("raio_chegada_destino_m", 200) or 0)
        d_dest = self._dist_destino(pessoa, destino)
        chegou = bool(d_dest is not None and raio_chegada > 0 and d_dest <= raio_chegada)
        if chegou:
            self._diag(t, f"já está a {_fmt_dist(d_dest)} do destino "
                          f"(limite {_fmt_dist(raio_chegada)}) — viagem finalizada")

        # o ônibus do cartão no celular: o mapa mostra ele, no mesmo ponto
        r = self.rastreios.get(str(t.get("id"))) or {}
        do_cartao = (r["bus_id"], r["ponto"]) if r.get("bus_id") and r.get("ponto") \
            and not r.get("a_bordo") else None
        precisao = self._precisao(pessoa) if pos_pessoa else None
        coletados = []
        pontos_linha = []   # pontos válidos mesmo quando não há ônibus indo ao destino
        origem = ref
        for sigla in linhas:
            if destino_pos:
                try:
                    parada, candidatos = self._embarque_destino(
                        sigla, destino_pos, ref, t=t, ponto_fixo=t.get("ponto"),
                        atual=do_cartao, precisao=precisao)
                except Exception as e:
                    log.debug(f"trajeto {t.get('id')} linha {sigla} (destino): {e}")
                    parada, candidatos = None, []
                if not parada:
                    self._diag(t, f"linha {self.sigla_exib(sigla)}: nenhum ponto no sentido do destino")
                    continue
                ponto = self._montar_ponto(ref, parada, parada["tracados"], precisao)
                for b in candidatos:
                    b["ponto"] = self._montar_ponto(ref, b["parada"], b["tracados"], precisao)
            else:
                meu = do_cartao[1] if do_cartao and r["linha"] == self.sigla_exib(sigla) else None
                try:
                    ponto = self._ponto_trajeto(pessoa, sigla, ref_pos=ref, atual=meu,
                                                precisao=precisao)
                except Exception as e:
                    log.debug(f"trajeto {t.get('id')} linha {sigla}: {e}")
                    ponto = None
                if not ponto:
                    self._diag(t, f"linha {self.sigla_exib(sigla)}: nenhuma parada no traçado")
                    continue
                candidatos = [{**b, "ponto": ponto} for b in self.candidatos(sigla, ponto)]
            if not origem:
                origem = (ponto["lat"], ponto["lon"])
            pontos_linha.append((self.sigla_exib(sigla), ponto))
            self._diag(t, f"linha {self.sigla_exib(sigla)}: ponto '{ponto['nome']}' "
                          f"({ponto['dist_m']} m a pé) · {len(candidatos)} ônibus")
            for b in candidatos:
                eta, ponto = b.get("eta_min"), b["ponto"]
                risco = self._risco(ponto["tempo_min"], eta, margem)
                no_onibus = b.get("tempo_viagem_min")
                coletados.append({
                    "linha": self.sigla_exib(sigla),
                    "ponto": ponto,
                    "bus": {
                        "id": b["id"], "linha": self.sigla_exib(sigla),
                        "eta_min": eta, "fonte": b.get("fonte"),
                        # ainda sem viagens medidas até o traçado
                        "aprox": bool(b.get("acesso") and not b["acesso"]["medido"]),
                        "sem_sinal": self._sem_sinal(b), "atraso_min": b["atraso_min"],
                        "ponto": {k: ponto[k] for k in ("nome", "cod", "lat", "lon",
                                                        "dist_m", "tempo_min")},
                        "dist_m": round(b.get("dist_ponto") or 0),
                        "risco": risco, "trecho": b.get("trecho") or [],
                        "tempo_viagem_min": no_onibus,
                        "sair_min": round(eta - ponto["tempo_min"] - margem, 1) if eta is not None else None,
                        "chega_min": round(eta + (no_onibus or 0) + (b.get("pe_final_min") or 0), 1)
                        if eta is not None else None,
                        "tempo_total_min": eta if (eta is not None and risco != "perdeu") else None,
                    },
                })
        def montar(ponto, linha_principal, onibus, agora_bool, bus_id, bus_ids, longe):
            # ir a pé ao destino é mais curto do que ir até o ponto: não há o que pegar
            perto = d_dest is not None and (
                d_dest <= (ponto.get("dist_m") or 0)
                or geo.haversine((ponto["lat"], ponto["lon"]), destino_pos) <= DESTINO_TOL_M)
            if chegou or perto:
                # não destaca ônibus nem rota
                bus_id, bus_ids = None, []
            return {
                "id": t.get("id"), "pessoa": pessoa["nome"], "pessoa_id": pessoa["id"],
                "linhas": [self.sigla_exib(s) for s in linhas],
                "linha": linha_principal,
                "horarios": list(t.get("horarios") or []), "ativo": bool(t.get("ativo", True)),
                "tipo_horario": tipo, "alvo_min": alvo_min,
                "pos": {"lat": origem[0], "lon": origem[1]} if origem
                       else {"lat": ponto["lat"], "lon": ponto["lon"]},
                "destino": destino,
                "agora": agora_bool, "longe": longe, "dist_max_m": limite,
                "chegou": chegou, "perto_destino": perto,
                "dist_destino_m": round(d_dest) if d_dest is not None else None,
                "bus_id": bus_id, "bus_ids": bus_ids,
                "ponto": {k: ponto[k] for k in ("nome", "cod", "lat", "lon", "dist_m", "tempo_min")},
                "caminho": ponto["caminho"], "fonte": ponto["fonte"],
                "onibus": onibus,
            }

        def _far(c):
            return limite > 0 and (c["ponto"].get("dist_m") or 0) > limite

        def _eta(c):
            e = c["bus"].get("eta_min")
            return e if e is not None else 1e9

        def _reach(c):
            return c["bus"].get("risco") != "perdeu"

        def escolher():
            """Escolhe o ônibus que faz sentido para o tipo de horário.

            Sempre prefere um ônibus que **dá tempo** (você chega no ponto antes
            dele). Se o ponto não tiver nenhum que dê tempo, não destaca.
            Devolve (coletado, motivo) — ou (None, motivo).
            """
            if tipo == "ponto":
                # horário = quando o ônibus passa no ponto
                if alvo_min is None:
                    # sem horário hoje: destaca o próximo que dá tempo
                    uteis = [c for c in coletados if c["bus"]["eta_min"] is not None and _reach(c)]
                    if uteis:
                        return min(uteis, key=_eta), "próximo que dá tempo (sem horário hoje)"
                    return None, "sem horário para hoje e nenhum ônibus dá tempo"
                cands = [c for c in coletados if c["bus"]["eta_min"] is not None
                         and abs(c["bus"]["eta_min"] - alvo_min) <= janela]
                if not cands:
                    return None, "nenhum ônibus perto do horário"
                uteis = [c for c in cands if _reach(c)]
                pool = uteis or cands
                return min(pool, key=lambda c: abs(c["bus"]["eta_min"] - alvo_min)), \
                       ("passa perto do horário" if uteis else "pode perder o horário")
            if tipo == "liberado":
                # horário = quando a pessoa fica livre; pega o PRÓXIMO que dá tempo,
                # contando a caminhada a partir desse horário
                livre = max(alvo_min or 0, 0)
                cands = [c for c in coletados if c["bus"]["eta_min"] is not None and _reach(c)
                         and (not livre
                              or c["bus"]["eta_min"] >= livre + c["ponto"]["tempo_min"])]
                if not cands:
                    return None, "nenhum ônibus depois de liberar que dê tempo"
                perto = [c for c in cands if not _far(c)] or cands
                melhor = avisos.melhor_chegada(perto, _eta, lambda c: c["bus"]["chega_min"])
                return melhor, "chega antes ao destino, depois de liberar"
            # tipo == "chegar": horário = quando quer chegar no destino
            cands = [c for c in coletados if c["bus"].get("chega_min") is not None
                     and alvo_min is not None and c["bus"]["chega_min"] <= alvo_min and _reach(c)]
            if not cands:
                return None, "nenhum ônibus chega no destino a tempo"
            # o mais tardio que ainda chega a tempo (= sair o mais tarde possível)
            return max(cands, key=lambda c: (not _far(c), c["bus"]["chega_min"])), \
                   "último que ainda chega a tempo"

        agora_bool = prox["ativa"]
        if alvo_min is None:
            self._diag(t, "fora do horário: nenhum horário para hoje "
                          "(confira os dias da semana do trajeto)")
        elif not agora_bool:
            self._diag(t, f"fora da janela: horário das {prox['dt']:%H:%M}, local de saída: "
                          f"{prox['local'] or 'não usado'}")

        if not coletados:
            # mantém o ponto de encontro fixo mesmo sem ônibus indo agora
            if pontos_linha:
                sig_nome, ponto = min(pontos_linha, key=lambda x: x[1].get("dist_m") or 0)
                longe = limite > 0 and (ponto.get("dist_m") or 0) > limite
                info = montar(ponto, sig_nome, [], agora_bool, None, [], longe)
                self._log_trajeto(t, info)
                return info
            self._log_trajeto(t, None)
            return None

        escolhido, motivo = escolher()
        self._diag(t, f"tipo={tipo} alvo={alvo_min if alvo_min is None else round(alvo_min)}min "
                      f"→ {motivo}")
        # ordem dos ônibus: o escolhido primeiro; depois os que dão tempo, e só
        # então os que "perdeu". O primeiro define o ponto mostrado (mesma linha),
        # para o ponto/rota e o ônibus destacado não ficarem de linhas diferentes.
        # O ônibus do cartão vem antes de todos: o mapa e o aviso falam do mesmo.
        do_mapa = next((c for c in coletados if do_cartao and c["bus"]["id"] == do_cartao[0]),
                       escolhido)
        ordem = ([do_mapa] if do_mapa else []) + sorted(
            coletados, key=lambda c: (c["bus"].get("risco") == "perdeu",
                                      c["bus"]["eta_min"] is None, _eta(c)))
        principal = ordem[0]
        ponto = principal["ponto"]
        longe = limite > 0 and (ponto.get("dist_m") or 0) > limite
        onibus, vistos = [], set()
        for c in ordem:
            bid = c["bus"]["id"]
            if bid in vistos:
                continue
            vistos.add(bid)
            onibus.append(c["bus"])
            if len(onibus) >= 8:
                break

        bus_id, bus_ids = None, []
        if do_mapa and not longe:
            bus_id = do_mapa["bus"]["id"]
            bus_ids = [bus_id]
        elif not longe and principal["bus"].get("risco") == "perdeu":
            # nenhum ônibus dá tempo: destaca mesmo assim (em vermelho) o mais
            # próximo, para você ver que ele vai passar e que não dá mais
            bus_id = principal["bus"]["id"]
            bus_ids = [bus_id]
        info = montar(ponto, principal["linha"],
                      onibus, agora_bool, bus_id, bus_ids, longe)
        info["motivo"] = motivo
        # só este ônibus pode gerar aviso: serve para o horário e dá tempo
        info["avisar_id"] = (escolhido["bus"]["id"] if escolhido and not longe and not chegou
                             and not info["perto_destino"]
                             and escolhido["bus"].get("risco") in ("ok", "correr") else None)
        if bus_id and do_mapa:
            info["comparacao"] = avisos.comparar(info, do_mapa["bus"], self._hhmm)
        self._log_trajeto(t, info)
        return info
