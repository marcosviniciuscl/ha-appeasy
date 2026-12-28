"""Motor: observa os ônibus, decide os avisos e conduz o rastreio ao vivo."""

import logging
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import geo
import ha
import percurso
import rotas as rotas_ruas
import siumobile as api
import viagem
from siumobile import norm_sigla

log = logging.getLogger("bus_tracker.motor")

DIAS = ["seg", "ter", "qua", "qui", "sex", "sab", "dom"]
RASTREIO_MAX_MIN = 45       # esperando o ônibus
BORDO_MAX_MIN = 150         # dentro do ônibus
SUMIDO_S = 180              # ônibus fora da API por menos que isso continua valendo
RASTREIOS_POR_HORARIO = 4   # ônibus acompanhados no mesmo horário do trajeto
ESPERA_EMBARQUE_S = 360     # ônibus passou com a pessoa no ponto: espera confirmar
SAIR_ANTES_MIN = 10         # começa a acompanhar quando faltar isso para sair
DESTINO_TOL_M = 500         # a linha atende o destino se passar a menos que isso
CHEGADA_M = 200
PASSOU_M = 60


def _tz(nome):
    try:
        return ZoneInfo(nome)
    except Exception:
        return ZoneInfo("UTC")


def _fmt_dist(m):
    if m is None:
        return "?"
    return f"{m/1000:.1f} km" if m >= 1000 else f"{int(round(m))} m"


def _idade_estado(st):
    """Segundos desde a última atualização do estado no HA (None se não der)."""
    ts = (st or {}).get("last_updated") or (st or {}).get("last_changed")
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())
    except Exception:
        return None


def _fmt_idade(s):
    if s is None:
        return "?"
    if s < 90:
        return f"{int(s)} s"
    if s < 5400:
        return f"{int(round(s / 60))} min"
    return f"{s / 3600:.1f} h"


_COR_RISCO = {"ok": "#22c55e", "correr": "#f5a524", "perdeu": "#e5484d",
              "sem-previsao": "#FFB300"}


def _cor_risco(risco):
    return _COR_RISCO.get(risco or "", "#FFB300")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class Motor:
    def __init__(self, cfg, salvar_cb, linhas_extras=None):
        self.cfg = cfg
        self.salvar = salvar_cb
        self.linhas_extras = linhas_extras or []
        self.lock = threading.RLock()
        self.onibus = {}          # id -> dados do veículo
        self.rastreios = {}       # pessoa_id -> estado do rastreio
        self.avisos = {}          # (regra_id, pessoa_id, bus_id) -> ts
        self.alvos = {}           # (pessoa_id, sigla) -> {'parada','ts','pos'}
        self.log = deque(maxlen=300)
        self.itinerarios = {}     # sigla -> {'its': [(cod_it, ts)], 'pessoas': {...}}
        self.ultimo_ciclo = 0.0
        self.erro_ciclo = ""
        self.pausado = False
        self._cache_destino = {}  # (lat,lon) -> (ts, [siglas]) linhas que atendem o destino
        self._trajeto_log = {}    # trajeto_id -> assinatura do último log (evita repetir)
        self._aviso_gps = {}      # pessoa_id -> ts do último aviso de GPS parado
        self._cand_cache = {}     # (sigla, lat4, lon4) -> paradas/itinerários do destino
        self.fixes = {}           # pessoa_id -> [viagem.Fix] posições recebidas
        self.trilhas = {}         # veículo -> [(ts, lat, lon)] últimos 30 min
        self.encerradas = {}      # trajeto_id -> {horário: ts} viagens já resolvidas
        self._inicios = {}        # (trajeto_id, horário) -> rastreios iniciados
        self._espera = {}         # trajeto_id -> ts até quando espera o embarque
        self._envios = {}         # pessoa_id -> [dia UTC, notificações enviadas]
        self._perc_ult = {}       # veículo -> (ts, lat, lon) do último ponto gravado

    # ------------------------------------------------------------------ log
    def registrar(self, msg, nivel="info"):
        with self.lock:
            self.log.appendleft({
                "ts": time.time(),
                "hora": datetime.now(_tz(self.cfg["ajustes"]["fuso"])).strftime("%H:%M:%S"),
                "nivel": nivel,
                "msg": msg,
            })
        getattr(log, nivel if nivel in ("info", "warning", "error") else "info")(msg)

    def _diag(self, t, msg):
        """Log detalhado de um trajeto (só quando o modo diagnóstico está ligado)."""
        if self.cfg["ajustes"].get("diagnostico"):
            self.registrar(f"[diag trajeto {t.get('id')}] {msg}")

    def _log_trajeto(self, t, info):
        """Registra no atividade o que o trajeto escolheu (só quando muda)."""
        tid = str(t.get("id"))
        if not info:
            sig = "sem-candidatos"
            if self._trajeto_log.get(tid) != sig:
                self._trajeto_log[tid] = sig
                self.registrar(f"Trajeto {tid}: nenhum ônibus indo ao destino foi encontrado",
                               "warning")
            return
        b = (info.get("onibus") or [None])
        b = b[0] if b else None
        tipo = info.get("tipo_horario") or "ponto"
        sig = (f"{info['ponto']['nome']}|{b.get('id') if b else '-'}|"
               f"{b.get('eta_min') if b else '-'}|{info['agora']}|{info.get('longe')}|{tipo}")
        if self._trajeto_log.get(tid) == sig:
            return
        self._trajeto_log[tid] = sig
        dest = (info.get("destino") or {}).get("nome") or "—"
        janela = "" if info.get("agora") else " (fora do horário)"
        longe = (" · LONGE: ponto a %d m (limite %d m)" %
                 (info["ponto"]["dist_m"], info.get("dist_max_m") or 0)) if info.get("longe") else ""
        if b:
            bus_txt = (f"ônibus {b.get('id')} (linha {b.get('linha')}, "
                       f"ETA {b.get('eta_min')} min, {b.get('risco')})")
        else:
            bus_txt = "nenhum ônibus que atenda agora"
        self.registrar(
            f"Trajeto {tid} · {info['pessoa']} [{tipo}]: destino {dest} → ponto "
            f"{info['ponto']['nome']} ({info['ponto']['dist_m']} m a pé) · {bus_txt}"
            f"{janela}{longe}",
            "warning" if info.get("longe") else "info")

    # ---------------------------------------------------------------- ciclo
    def ciclo(self):
        """Um ciclo de leitura da API: atualiza a posição de todos os ônibus."""
        if self.pausado:
            return
        siglas = self.linhas_observadas()
        if not siglas:
            self.ultimo_ciclo = time.time()
            return
        try:
            catalogo = {norm_sigla(l.get("sgl")): l for l in api.buscar_linhas()}
        except Exception as e:
            self.erro_ciclo = f"API de linhas fora do ar: {e}"
            self.registrar(self.erro_ciclo, "warning")
            return

        vistos = {}
        novos = 0
        for sigla in siglas:
            linha = catalogo.get(sigla)
            if not linha:
                continue
            sigla_exib = str(linha.get("sgl") or sigla)
            try:
                itinerarios = self._itinerarios(sigla, linha)
            except Exception as e:
                self.registrar(f"linha {sigla_exib}: falha ao buscar itinerários ({e})", "warning")
                continue
            if not itinerarios:
                continue
            for cod_it in itinerarios:
                rota = None
                try:
                    rota = api.rota_do_itinerario(cod_it)
                except Exception as e:
                    log.debug(f"rota {cod_it}: {e}")
                try:
                    veiculos = api.veiculos_do_itinerario(cod_it)
                except Exception as e:
                    self.registrar(f"itinerário {cod_it}: veículos falharam ({e})", "warning")
                    continue
                for v in veiculos:
                    vid = v.get("numVeicGestor")
                    if not vid:
                        continue
                    try:
                        lat = float(v["lat"])
                        lon = float(v["long"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    vistos[str(vid)] = (sigla_exib, cod_it, rota, lat, lon, v)
                time.sleep(0.2)

        agora = time.time()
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
                    dt = agora - antigo["ts"]
                    d = geo.haversine((lat, lon), (antigo["lat"], antigo["lon"]))
                    if 5 < dt < 240 and d > 15:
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
                else:
                    novo["comprimento_rota"] = antigo.get("comprimento_rota") if antigo else None
                self.onibus[vid] = novo
                trilha = self.trilhas.setdefault(vid, [])
                trilha.append((agora, lat, lon))
                while agora - trilha[0][0] > viagem.HISTORICO_S:
                    trilha.pop(0)
                if rota and self.cfg["ajustes"].get("aprender_percurso", True):
                    self._registrar_percurso(vid, sigla, cod_it, lat, lon)
                if novo["primeira_vez"]:
                    novos += 1

            # uma falha pontual da API não pode derrubar o rastreio: só remove o
            # ônibus depois de alguns minutos sem aparecer
            sumidos = [vid for vid, b in self.onibus.items()
                       if vid not in vistos and agora - b["ts"] > SUMIDO_S]
            for vid in sumidos:
                del self.onibus[vid]
                self._perc_ult.pop(vid, None)

            for vid in [v for v, p in self.trilhas.items()
                        if agora - p[-1][0] > viagem.HISTORICO_S]:
                del self.trilhas[vid]

        for vid in sumidos:
            ha.remover_estado(f"device_tracker.bustracker_{vid}")
        self.ultimo_ciclo = time.time()
        self.erro_ciclo = ""
        if novos or sumidos:
            self.registrar(f"{len(vistos)} ônibus no mapa ({novos} novo(s), {len(sumidos)} saiu/saíram)")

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
        siglas = set()
        for sigla in self.cfg.get("mapa", {}).get("onibus", []):
            siglas.add(norm_sigla(sigla))
        for sigla in self.linhas_extras:
            siglas.add(norm_sigla(sigla))
        vazios = [t for t in self.cfg.get("trajetos", [])
                  if t.get("ativo", True) and not self._siglas_trajeto(t)]
        for t in self.cfg.get("trajetos", []):
            if not t.get("ativo", True):
                continue
            for sigla in self._siglas_trajeto(t):
                siglas.add(norm_sigla(sigla))
        siglas.discard("")
        # sem linha no trajeto: em "cidade" sempre descobre; em "monitoradas"
        # descobre apenas quando não há nenhuma linha monitorada no app
        modo_cidade = str(self.cfg["ajustes"].get("trajetos_sem_linha", "monitoradas")) == "cidade"
        if modo_cidade or not siglas:
            for t in vazios:
                for sigla in self._linhas_do_destino(t.get("destino") or {}):
                    siglas.add(norm_sigla(sigla))
        siglas.discard("")
        return sorted(siglas)

    def _siglas_trajeto(self, t):
        """Siglas declaradas no trajeto (novo campo `linhas` ou antigo `linha`)."""
        linhas = [str(s).strip() for s in (t.get("linhas") or []) if str(s).strip()]
        if not linhas and t.get("linha"):
            linhas = [str(t["linha"]).strip()]
        return linhas

    def _linhas_do_destino(self, destino, ttl=1800):
        """Linhas que atendem o destino, descobertas pelas paradas próximas.

        Usa as previsões ativas das paradas num raio de 1 km do destino, então é
        uma aproximação do que está circulando por lá (cache de 30 min).
        """
        try:
            lat, lon = float(destino.get("lat")), float(destino.get("lon"))
        except (TypeError, ValueError):
            return []
        chave = (round(lat, 4), round(lon, 4))
        cache = self._cache_destino.get(chave)
        if cache and (time.time() - cache[0]) < ttl:
            return cache[1]
        siglas = set()
        try:
            paradas = api.paradas_proximas(lat, lon)
        except Exception as e:
            log.debug(f"paradas próximas do destino: {e}")
            paradas = []
        for p in paradas[:6]:
            try:
                for pv in api.previsoes_da_parada(p["cod"]):
                    s = pv.get("sgLin")
                    if s:
                        siglas.add(norm_sigla(s))
            except Exception:
                continue
        resultado = sorted(siglas)
        self._cache_destino[chave] = (time.time(), resultado)
        return resultado

    def linhas_do_trajeto(self, t):
        """Linhas que o trajeto considera.

        Com `linhas` preenchido, usa as escolhidas. Sem linha, respeita o ajuste
        `trajetos_sem_linha`: "monitoradas" (padrão) usa as linhas já monitoradas
        no app; "cidade" descobre linhas que atendem o destino.
        """
        linhas = self._siglas_trajeto(t)
        if linhas:
            return linhas
        destino = t.get("destino") or {}
        modo = str(self.cfg["ajustes"].get("trajetos_sem_linha", "monitoradas"))
        if modo == "cidade":
            return self._linhas_do_destino(destino)
        observadas = self.linhas_observadas()
        # sem nenhuma linha monitorada, ainda tenta descobrir pelo destino
        if not observadas:
            return self._linhas_do_destino(destino)
        return self._filtrar_por_destino(observadas, destino)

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
        """codItinerários ativos da linha, com cache de 10 min."""
        agora = time.time()
        dados = self.itinerarios.get(sigla)
        if dados and (agora - dados["ts"]) < 600 and dados["its"]:
            return [c for c, _ in dados["its"]]
        its = api.itinerarios_da_linha(linha["cod"], sigla)
        if its:
            self.itinerarios[sigla] = {"ts": agora, "its": [(c, agora) for c in its]}
        elif dados:
            # mantém por mais um tempo: previsões podem falhar sem que a linha pare
            if (agora - dados["ts"]) < 1800:
                return [c for c, _ in dados["its"]]
        return its

    def reiniciar(self):
        """Limpa o estado ao trocar de cidade/linhas e dispara uma nova leitura."""
        with self.lock:
            antigos = list(self.onibus)
            self.onibus.clear()
            self.avisos.clear()
            self.alvos.clear()
            self.itinerarios.clear()
            self.trilhas.clear()
            self.ultimo_ciclo = 0.0
            self.erro_ciclo = ""
            self._perc_ult.clear()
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
        if not b:
            return {"ok": False, "erro": "veículo fora do mapa"}
        cod_it = b.get("cod_it")
        rota = None
        try:
            rota = api.rota_do_itinerario(cod_it) if cod_it else None
        except Exception as e:
            log.debug(f"rota {cod_it}: {e}")

        pontos = []
        if rota:
            passo = max(1, len(rota.pts) // 700)
            pontos = [[round(p[0], 5), round(p[1], 5)] for p in rota.pts[::passo]]

        vel = max(b.get("vel_kmh") or 0.0,
                  float(self.cfg["ajustes"].get("velocidade_min_kmh", 12)))
        s_bus = b.get("s")
        paradas = []
        try:
            for p in api.paradas_do_itinerario(cod_it):
                d = None
                if rota and s_bus is not None:
                    s_p, _ = rota.projetar((p["lat"], p["lon"]))
                    d = s_p - s_bus
                paradas.append({
                    "cod": p.get("cod"), "nome": p["nome"], "lat": p["lat"], "lon": p["lon"],
                    "cor": p.get("cor"),
                    "dist_m": round(max(d, 0)) if d is not None else None,
                    "eta_min": round((max(d, 0) / 1000) / vel * 60, 1) if d is not None else None,
                    "passou": bool(d is not None and d < -40),
                })
        except Exception as e:
            log.debug(f"paradas do itinerário {cod_it}: {e}")

        # Previsão "oficial" (como o app: "6 Minutos" / "SAÍDA: HH:MM") por parada
        previsao = acessivel = sentido = None
        for p in [x for x in paradas if not x["passou"]][:4]:
            if not p.get("cod"):
                continue
            try:
                for pv in api.previsoes_da_parada(p["cod"]):
                    if str(pv.get("numVeicGestor")) == str(bus_id):
                        p["prev"] = pv.get("prev")
                        p["acessivel"] = pv.get("tpAcess") == 1
                        if not sentido:
                            sentido = pv.get("apelidoLinha")
                        if previsao is None:
                            previsao = pv.get("prev")
                            acessivel = pv.get("tpAcess") == 1
                        break
            except Exception as e:
                log.debug(f"previsão da parada {p.get('cod')}: {e}")

        return {
            "ok": True,
            "onibus": {
                "id": b.get("id"), "linha": b.get("linha"), "cod_it": cod_it,
                "lat": b.get("lat"), "lon": b.get("lon"),
                "em_movimento": b.get("em_movimento"), "vel_kmh": b.get("vel_kmh"),
                "rumo": b.get("direcao") if b.get("direcao") is not None else b.get("rumo"),
                "cor": b.get("cor") or (paradas[0].get("cor") if paradas else None),
                "destino": paradas[-1]["nome"] if paradas else None,
                "sentido": sentido, "previsao": previsao, "acessivel": acessivel,
            },
            "rota": pontos,
            "paradas": paradas,
        }

    # ------------------------------------------------------------ publicar HA
    def publicar_ha(self):
        """Espelha cada ônibus como device_tracker (compatível com o que já existia)."""
        with self.lock:
            lista = list(self.onibus.values())
        for b in lista:
            nome = self.nome_linha(b["linha"]) or b["linha"]
            payload = {
                "state": "Em movimento" if b["em_movimento"] else "Parado",
                "attributes": {
                    "latitude": b["lat"],
                    "longitude": b["lon"],
                    "friendly_name": f"{b['linha']} · {nome.title()}",
                    "linha": b["linha"],
                    "veiculo": b["id"],
                    "em_movimento": b["em_movimento"],
                    "velocidade_kmh": b.get("vel_kmh"),
                    "gps_accuracy": 15,
                    "source_type": "gps",
                    "icon": "mdi:bus",
                },
            }
            try:
                ha.definir_estado(f"device_tracker.bustracker_{b['id']}", payload["state"], payload["attributes"])
            except Exception as e:
                log.debug(f"não publiquei {b['id']}: {e}")

    def nome_linha(self, sigla):
        try:
            l = api.linha_por_sigla(sigla)
            return (l or {}).get("nom", "")
        except Exception:
            return ""

    def sigla_exib(self, sigla):
        """Sigla como o usuário conhece (085 em vez de 85)."""
        try:
            l = api.linha_por_sigla(sigla)
            return str((l or {}).get("sgl") or sigla)
        except Exception:
            return sigla

    # --------------------------------------------------------------- pessoas
    def pessoas_ha(self, ttl=60):
        """Pessoas e rastreadores disponíveis no HA + serviços de notificação."""
        agora = time.time()
        cache = getattr(self, "_cache_pessoas", None)
        if cache and (agora - cache[0]) < ttl:
            return cache[1]
        pessoas, rastreadores, notificacoes = [], [], []
        try:
            for s in ha.estados():
                eid = s.get("entity_id", "")
                if eid.startswith("person."):
                    pessoas.append({
                        "entity_id": eid,
                        "nome": s.get("attributes", {}).get("friendly_name") or eid,
                        "tem_gps": s.get("attributes", {}).get("latitude") is not None,
                    })
                elif eid.startswith("device_tracker.") and not eid.startswith("device_tracker.bustracker_"):
                    eid_txt = eid.replace("device_tracker.", "")
                    if "bustracker" in eid_txt or "bus_tracker" in eid_txt:
                        continue
                    rastreadores.append({
                        "entity_id": eid,
                        "nome": s.get("attributes", {}).get("friendly_name") or eid_txt,
                        "tem_gps": s.get("attributes", {}).get("latitude") is not None,
                    })
        except Exception as e:
            self.registrar(f"não consegui listar pessoas no HA: {e}", "warning")
        try:
            for dom in ha.servicos():
                if dom.get("domain") != "notify":
                    continue
                for srv in dom.get("services", {}):
                    if srv.startswith("mobile_app_"):
                        apelido = srv.replace("mobile_app_", "").replace("_", " ").title()
                        notificacoes.append({"servico": srv, "nome": apelido})
        except Exception as e:
            log.debug(f"serviços: {e}")
        self._cache_pessoas = (agora, (pessoas, rastreadores, notificacoes))
        return pessoas, rastreadores, notificacoes

    def posicao_com_idade(self, entidade):
        """Posição (lat, lon) e há quantos segundos o HA atualizou o estado.

        Devolve (pos, idade_s). `pos` é None se não houver GPS; a idade ajuda a
        ver se o Home Assistant está realmente atualizando a localização.
        """
        st = ha.estado(entidade)
        if not st:
            return None, None
        a = st.get("attributes", {}) or {}
        lat, lon = a.get("latitude"), a.get("longitude")
        try:
            if lat is None or lon is None:
                return None, _idade_estado(st)
            return (float(lat), float(lon)), _idade_estado(st)
        except (TypeError, ValueError):
            return None, _idade_estado(st)

    def posicao(self, entidade):
        return self.posicao_com_idade(entidade)[0]

    # ------------------------------------------------------------------ alvo
    def _rotas_da_linha(self, sigla, limite=6):
        rotas = []
        for cod_it, _ in self.itinerarios.get(norm_sigla(sigla), {}).get("its", [])[:limite]:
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
        return achadas

    def alvo(self, pessoa, sigla, forcar=False):
        """Onde o ônibus encontra a pessoa: ponto do traçado mais próximo dela.

        Guarda também a parada oficial mais perto (quando existe a menos de
        500 m) para mostrar no aviso e no mapa. Cache de 10 min / 250 m.
        """
        chave = (pessoa["id"], norm_sigla(sigla))
        agora = time.time()
        pos = self.posicao(pessoa.get("entidade"))
        if not pos:
            return None
        guardado = self.alvos.get(chave)
        if guardado and not forcar:
            recente = (agora - guardado["ts"]) < 600
            perto = geo.haversine(pos, guardado["pos"]) < 250
            if recente and perto:
                return guardado

        alvo = {"ts": agora, "pos": pos, "parada": None, "passa_a_m": None}
        rotas = self._rotas_da_linha(sigla)
        melhor = None
        for rota in rotas:
            s, off = rota.projetar(pos)
            if melhor is None or off < melhor[1]:
                melhor = (s, off)
        if melhor:
            alvo["passa_a_m"] = melhor[1]
        try:
            for c in self.paradas_da_linha_perto(pos, sigla):
                if c["dist_pessoa"] <= 500:
                    alvo["parada"] = c
                break
        except Exception as e:
            self.registrar(f"parada de {pessoa['nome']} na linha {sigla}: {e}", "warning")
        self.alvos[chave] = alvo
        if alvo["parada"]:
            self.registrar(
                f"{pessoa['nome']} · linha {sigla}: ônibus passa a {_fmt_dist(alvo['passa_a_m'])} "
                f"· ponto {alvo['parada']['nome']} ({_fmt_dist(alvo['parada']['dist_pessoa'])})"
            )
        else:
            self.registrar(
                f"{pessoa['nome']} · linha {sigla}: ônibus passa a {_fmt_dist(alvo['passa_a_m'])} "
                "(sem parada oficial por perto)"
            )
        return alvo

    def s_do_alvo(self, alvo, rota):
        """Posição, no traçado informado, do ponto onde o ônibus encontra a pessoa."""
        if not alvo or not rota or not alvo.get("pos"):
            return None
        s, off = rota.projetar(alvo["pos"])
        if off > 2000:  # esta direção não passa perto da pessoa
            return None
        return s

    def _trecho(self, rota, s_ini, s_fim, passo_m=40):
        """Traçado do ônibus de onde ele está (s_ini) até o ponto (s_fim)."""
        if rota is None or s_ini is None or s_fim is None:
            return []
        try:
            ini = max(0.0, float(s_ini))
            fim = min(float(rota.comprimento), float(s_fim))
            if fim <= ini:
                return []
            n = max(2, min(300, int((fim - ini) // passo_m) + 1))
            passo = (fim - ini) / n
            return [[round(p[0], 5), round(p[1], 5)]
                    for p in (rota.ponto_em(ini + i * passo) for i in range(n + 1))]
        except Exception:
            return []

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
    def candidatos(self, sigla, alvo, limiar_m, destino=None):
        """Ônibus da linha que ainda vão chegar no ponto, com ETA.

        Com `destino` (lat,lon), só entram os ônibus cujo itinerário passa no
        ponto E segue até o destino (ou seja, vão na direção certa).
        """
        saida = []
        with self.lock:
            lista = [dict(b) for b in self.onibus.values() if norm_sigla(b["linha"]) == norm_sigla(sigla)]
        vel_min = float(self.cfg["ajustes"].get("velocidade_min_kmh", 12))
        for b in lista:
            rota = None
            try:
                rota = api.rota_do_itinerario(b["cod_it"])
            except Exception:
                continue
            if not rota or b.get("s") is None:
                continue
            s_alvo = self.s_do_alvo(alvo, rota)
            if s_alvo is None or s_alvo <= b["s"] - 60:
                continue  # ponto já ficou para trás
            if destino is not None:
                s_dest, off_dest = rota.projetar(destino)
                if s_dest is None or off_dest > DESTINO_TOL_M:
                    continue  # esta direção não passa no destino
                if s_dest < s_alvo - 50:
                    continue  # destino fica atrás do ponto: direção errada
            d = s_alvo - b["s"]
            if d > limiar_m:
                continue
            vel = max(b.get("vel_kmh") or 0.0, vel_min)
            b["dist_ponto"] = d
            b["eta_min"] = round((d / 1000) / vel * 60, 1)
            b["s_alvo"] = s_alvo
            b["trecho"] = self._trecho(rota, b["s"], s_alvo)
            saida.append(b)
        saida.sort(key=lambda x: x["dist_ponto"])
        return saida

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

    def _montar_ponto(self, ref, destino, nome, parada=None):
        """Monta o ponto de embarque (coords, caminhada por ruas, alvo)."""
        destino = (float(destino[0]), float(destino[1]))
        alvo = {"pos": destino, "parada": parada,
                "passa_a_m": round(geo.haversine(ref, destino))}
        info = None
        try:
            info = rotas_ruas.caminhada(ref, destino)
        except Exception:
            info = None
        if info:
            dist, caminho, fonte = info["dist_m"], info["pontos"], info["fonte"]
        else:
            fator = float(self.cfg["ajustes"].get("fator_rota", 1.3))
            dist = geo.haversine(ref, destino) * fator
            caminho, fonte = [list(ref), list(destino)], "reta"
        return {"nome": nome, "lat": destino[0], "lon": destino[1],
                "dist_m": round(dist), "tempo_min": round(self._tempo_pe_min(dist), 1),
                "caminho": caminho, "fonte": fonte, "alvo": alvo}

    def _ponto_trajeto(self, pessoa, sigla, ref_pos=None):
        """Ponto de embarque (parada mais próxima) a partir de uma referência.

        Devolve ponto, distância/tempo a pé (por ruas) e o traçado da caminhada.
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
        if parada:
            return self._montar_ponto(ref, (parada["lat"], parada["lon"]), parada["nome"],
                                      parada=parada)
        # sem parada oficial: usa o ponto do traçado mais próximo
        melhor = None
        for rota in self._rotas_da_linha(sigla):
            s, off = rota.projetar(ref)
            if melhor is None or off < melhor[1]:
                melhor = (s, off, rota)
        if not melhor or melhor[1] > 3000:
            return None
        return self._montar_ponto(ref, melhor[2].ponto_em(melhor[0]), "onde o ônibus passa")

    def _candidatos_linha(self, sigla, destino, ref):
        """Paradas OFICIAIS da linha, no sentido do destino (antes dele).

        Só usa paradas de verdade (onde o ônibus para). Devolve
        (validas, ordenadas) — `ordenadas` por distância em linha reta; cada item
        tem 'parada', 'dist', 'its' (s por itinerário) e 'oficial'.

        As paradas e o traçado (que **não mudam com frequência**) ficam em cache
        por destino; só a distância até a pessoa é recalculada a cada chamada.
        """
        chave = (norm_sigla(sigla), round(float(destino[0]), 4), round(float(destino[1]), 4))
        its_atuais = tuple(c for c, _ in self.itinerarios.get(chave[0], {}).get("its", [])[:8])
        agora = time.time()
        base = self._cand_cache.get(chave)
        if not base or (agora - base["ts"]) > 1800 or base["cod_its"] != its_atuais:
            paradas = []
            for cod_it in its_atuais:
                try:
                    rota = api.rota_do_itinerario(cod_it)
                    lista = api.paradas_do_itinerario(cod_it)
                except Exception:
                    continue
                if not rota or not lista:
                    continue
                s_dest, off_dest = rota.projetar(destino)
                if s_dest is None or off_dest > DESTINO_TOL_M:
                    continue  # esta direção não passa no destino
                for p in lista:
                    if p.get("lat") is None or p.get("lon") is None:
                        continue
                    s_p, _ = rota.projetar((p["lat"], p["lon"]))
                    if s_p is None or s_p > s_dest + 50:
                        continue  # parada depois do destino: sentido errado
                    paradas.append((p, cod_it, s_p, s_dest, rota))
            base = {"ts": agora, "cod_its": its_atuais, "paradas": paradas}
            self._cand_cache[chave] = base
            if len(self._cand_cache) > 80:   # limpeza simples
                for k in sorted(self._cand_cache, key=lambda k: self._cand_cache[k]["ts"])[:20]:
                    self._cand_cache.pop(k, None)

        # monta os candidatos com a distância para a posição ATUAL da pessoa
        validas = {}
        for p, cod_it, s_p, s_dest, rota in base["paradas"]:
            k = p.get("cod") or (round(p["lat"], 5), round(p["lon"], 5))
            e = validas.get(k)
            if not e:
                e = {"parada": p, "dist": geo.haversine(ref, (p["lat"], p["lon"])),
                     "its": {}, "oficial": True}
                validas[k] = e
            e["its"][cod_it] = (s_p, s_dest, rota)
        return validas, sorted(validas.values(), key=lambda e: e["dist"])

    def _embarque_destino(self, sigla, destino, ref, t=None, ponto_fixo=None):
        """Ponto de embarque no sentido do destino + ônibus que vão passar nele.

        Só considera **paradas oficiais** de itinerários que **passam no destino**
        e que estejam **antes** dele (onde o ônibus realmente para). Escolhe a
        parada **mais próxima da pessoa pela caminhada a pé** (entre as mais
        próximas em linha reta). Casa o ônibus pela **mesma parada (itinerário)**,
        não por projeção geométrica. Se `ponto_fixo` for informado, usa esse ponto
        (quando ele for uma parada válida para a linha).
        """
        vel_min = float(self.cfg["ajustes"].get("velocidade_min_kmh", 12))
        with self.lock:
            buses = [dict(b) for b in self.onibus.values()
                     if norm_sigla(b["linha"]) == norm_sigla(sigla)]

        validas, ordenadas = self._candidatos_linha(sigla, destino, ref)
        if not validas:
            return None, []

        def cands_da(e):
            saida = []
            for b in buses:
                cod_it = b.get("cod_it")
                if cod_it not in e["its"] or b.get("s") is None:
                    continue
                s_p, s_dest, rota = e["its"][cod_it]
                if b["s"] > s_p + 30:
                    continue  # já passou da parada (tolerância p/ GPS)
                d = max(0.0, s_p - b["s"])
                vel = max(b.get("vel_kmh") or 0.0, vel_min)
                bb = dict(b)
                bb["dist_ponto"] = d
                bb["eta_min"] = round((d / 1000) / vel * 60, 1)
                bb["s_alvo"] = s_p
                bb["trecho"] = self._trecho(rota, b["s"], s_p)
                # tempo de viagem do ponto de embarque até o destino
                bb["tempo_viagem_min"] = round(
                    (max(0.0, s_dest - s_p) / 1000.0) / vel * 60, 1)
                saida.append(bb)
            saida.sort(key=lambda x: x["dist_ponto"])
            return saida

        # ponto escolhido à mão pelo usuário: usa se for válido para a linha
        if ponto_fixo and ponto_fixo.get("lat") is not None:
            alvo_fixo = (ponto_fixo["lat"], ponto_fixo["lon"])
            melhor = None
            for c in ordenadas:
                d = geo.haversine(alvo_fixo, (c["parada"]["lat"], c["parada"]["lon"]))
                if melhor is None or d < melhor[1]:
                    melhor = (c, d)
            if melhor and melhor[1] <= 80:
                return melhor[0]["parada"], cands_da(melhor[0])
        # escolhe a parada mais próxima pela caminhada REAL (a pé). Em linha reta
        # duas paradas podem parecer equivalentes, mas uma exigir atravessar a
        # avenida; consulta o roteador para as até 6 mais próximas em linha reta.
        perto = [c for c in ordenadas if c["dist"] - ordenadas[0]["dist"] <= 500][:6] or ordenadas[:1]
        if ref and len(perto) > 1:
            for c in perto:
                try:
                    info = rotas_ruas.caminhada(ref, (c["parada"]["lat"], c["parada"]["lon"]))
                    c["dist_pe"] = info["dist_m"] if info else c["dist"]
                except Exception:
                    c["dist_pe"] = c["dist"]
        perto.sort(key=lambda x: x.get("dist_pe", x["dist"]))
        _pe = lambda c: c.get("dist_pe", c["dist"])
        # PREFERE a parada mais próxima (a pé) que tenha ônibus indo ao destino —
        # senão o ponto não bate com o ônibus que aparece no mapa (e ele não é
        # destacado). Se nenhuma tiver, usa a mais próxima mesmo.
        escolhida, cands = perto[0], None
        for c in perto:
            cs = cands_da(c)
            if cs:
                escolhida, cands = c, cs
                break
        if cands is None:
            cands = cands_da(escolhida)
        if t is not None:
            amostra = ", ".join(f"{c['parada']['nome'][:26]} {round(_pe(c))}m"
                                for c in ordenadas[:4])
            self._diag(t, f"linha {self.sigla_exib(sigla)}: paradas: {amostra}")
        return escolhida["parada"], cands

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
                    info = rotas_ruas.caminhada(pos, (c["parada"]["lat"], c["parada"]["lon"]))
                    dist_pe = info["dist_m"] if info else c["dist"]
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
        já monitoradas (ou as que atendem o destino, conforme o ajuste).
        """
        pessoa = next((p for p in self.cfg.get("pessoas", []) if p["id"] == t.get("pessoa")), None)
        if not pessoa or not pessoa.get("ativo", True):
            return None
        linhas = self.linhas_do_trajeto(t)
        if not linhas:
            return None
        pos_pessoa, idade_gps = self.posicao_com_idade(pessoa.get("entidade"))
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
        try:
            prox = self.ocorrencia(t)
        except Exception:
            prox = None
        alvo_min = prox[1] if prox else None   # minutos até o horário (None = sem horário hoje)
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

        # ponto de embarque é o MESMO para todos os ônibus da linha (estável)
        coletados = []
        pontos_linha = []   # pontos válidos mesmo quando não há ônibus indo ao destino
        origem = ref
        for sigla in linhas:
            if destino_pos:
                try:
                    parada, candidatos = self._embarque_destino(sigla, destino_pos, ref, t=t,
                                                                ponto_fixo=t.get("ponto"))
                except Exception as e:
                    log.debug(f"trajeto {t.get('id')} linha {sigla} (destino): {e}")
                    parada, candidatos = None, []
                if not parada:
                    self._diag(t, f"linha {self.sigla_exib(sigla)}: nenhum ponto no sentido do destino")
                    continue
                ponto = self._montar_ponto(ref, (parada["lat"], parada["lon"]),
                                           parada["nome"], parada=parada)
                if not origem:
                    origem = ponto["alvo"]["pos"]
                pontos_linha.append((self.sigla_exib(sigla), ponto))
                self._diag(t, f"linha {self.sigla_exib(sigla)}: ponto '{ponto['nome']}' "
                              f"({ponto['dist_m']} m a pé) · {len(candidatos)} ônibus indo ao destino")
            else:
                try:
                    ponto = self._ponto_trajeto(pessoa, sigla, ref_pos=ref)
                except Exception as e:
                    log.debug(f"trajeto {t.get('id')} linha {sigla}: {e}")
                    ponto = None
                if not ponto:
                    self._diag(t, f"linha {self.sigla_exib(sigla)}: nenhuma parada no traçado")
                    continue
                if not origem:
                    origem = ponto["alvo"]["pos"]
                pontos_linha.append((self.sigla_exib(sigla), ponto))
                candidatos = self.candidatos(sigla, ponto["alvo"], 10 ** 7)
                self._diag(t, f"linha {self.sigla_exib(sigla)}: ponto '{ponto['nome']}' "
                              f"({ponto['dist_m']} m a pé) · {len(candidatos)} ônibus")
            for b in candidatos:
                eta = b.get("eta_min")
                risco = self._risco(ponto["tempo_min"], eta, margem)
                viagem = b.get("tempo_viagem_min")
                coletados.append({
                    "linha": self.sigla_exib(sigla),
                    "ponto": ponto,
                    "bus": {
                        "id": b["id"], "linha": self.sigla_exib(sigla),
                        "eta_min": eta, "dist_m": round(b.get("dist_ponto") or 0),
                        "risco": risco, "trecho": b.get("trecho") or [],
                        "tempo_viagem_min": viagem,
                        "sair_min": round(eta - ponto["tempo_min"] - margem, 1) if eta is not None else None,
                        "chega_min": round(eta + (viagem or 0), 1) if eta is not None else None,
                        "tempo_total_min": eta if (eta is not None and risco != "perdeu") else None,
                    },
                })
        def montar(ponto, linha_principal, onibus, agora_bool, bus_id, bus_ids, longe):
            if chegou:
                # viagem finalizada: não destaca ônibus nem rota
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
                "chegou": chegou,
                "dist_destino_m": round(d_dest) if d_dest is not None else None,
                "bus_id": bus_id, "bus_ids": bus_ids,
                "ponto": {k: ponto[k] for k in ("nome", "lat", "lon", "dist_m", "tempo_min")},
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
                # horário = quando a pessoa fica livre; pega o PRÓXIMO que dá tempo
                cands = [c for c in coletados if c["bus"]["eta_min"] is not None
                         and c["bus"]["eta_min"] >= max(alvo_min or 0, 0) and _reach(c)]
                if not cands:
                    return None, "nenhum ônibus depois de liberar que dê tempo"
                return min(cands, key=lambda c: (_far(c), _eta(c))), "próximo depois de liberar"
            # tipo == "chegar": horário = quando quer chegar no destino
            cands = [c for c in coletados if c["bus"].get("chega_min") is not None
                     and alvo_min is not None and c["bus"]["chega_min"] <= alvo_min and _reach(c)]
            if not cands:
                return None, "nenhum ônibus chega no destino a tempo"
            # o mais tardio que ainda chega a tempo (= sair o mais tarde possível)
            return max(cands, key=lambda c: (not _far(c), c["bus"]["chega_min"])), \
                   "último que ainda chega a tempo"

        agora_bool = bool(prox and prox[2])
        if alvo_min is None:
            self._diag(t, "fora do horário: nenhum horário para hoje "
                          "(confira os dias da semana do trajeto)")
        elif not agora_bool:
            self._diag(t, f"fora da janela: próximo às {prox[0]:%H:%M} "
                          f"(faltam {prox[1]:.0f} min; janela {janela:.0f} min)")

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
        ordem = ([escolhido] if escolhido else []) + sorted(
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
            if len(onibus) >= 3:
                break

        bus_id, bus_ids = None, []
        if escolhido and not longe:
            bus_id = escolhido["bus"]["id"]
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
                             and escolhido["bus"].get("risco") in ("ok", "correr") else None)
        self._log_trajeto(t, info)
        return info

    # ------------------------------------------------- horário do trajeto
    def ocorrencia(self, t):
        """Horário do trajeto que vale agora: (datetime, minutos, ativa) ou None.

        Horários já resolvidos (chegou, parou, recusou) não contam mais.
        """
        aj = self.cfg["ajustes"]
        return viagem.ocorrencia_atual(
            t, datetime.now(_tz(aj["fuso"])), float(aj.get("janela_saida_min", 30)),
            self.encerradas.get(str(t.get("id")), {}))

    def encerrar_viagem(self, trajeto_id, motivo):
        """Não avisa mais sobre os horários deste trajeto que estão valendo agora."""
        t = self._trajeto(trajeto_id)
        if not t:
            return
        aj = self.cfg["ajustes"]
        agora = datetime.now(_tz(aj["fuso"]))
        feitas = self.encerradas.setdefault(str(trajeto_id), {})
        for dt in [d for d in feitas if agora - d > timedelta(days=2)]:
            del feitas[dt]
        novas = [dt for dt, ini, fim in
                 viagem.ocorrencias(t, agora, float(aj.get("janela_saida_min", 30)))
                 if ini <= agora <= fim and dt not in feitas]
        for dt in novas:
            feitas[dt] = time.time()
        if novas:
            self.registrar(f"Trajeto {trajeto_id}: {motivo}; sem novos avisos para "
                           + ", ".join(f"{dt:%H:%M}" for dt in novas))

    def _trajeto(self, trajeto_id):
        return next((t for t in self.cfg.get("trajetos", [])
                     if str(t.get("id")) == str(trajeto_id)), None)

    # ------------------------------------------------------------ embarque
    def atualizar_gps(self, pessoa):
        """Lê a posição da pessoa no HA e devolve o histórico de posições."""
        st = ha.estado(pessoa.get("entidade")) or {}
        a = st.get("attributes") or {}
        lat, lon = viagem.numero(a.get("latitude")), viagem.numero(a.get("longitude"))
        idade = _idade_estado(st)
        with self.lock:
            fixes = self.fixes.setdefault(pessoa["id"], [])
            if lat is not None and lon is not None and idade is not None:
                vel = viagem.numero(a.get("speed"))      # m/s, só no device_tracker
                viagem.guardar_fix(fixes, viagem.Fix(
                    round(time.time() - idade, 1), lat, lon,
                    viagem.numero(a.get("gps_accuracy")),
                    vel * 3.6 if vel is not None and vel >= 0 else None))
            return list(fixes)

    def _itinerarios_destino(self, t):
        """{cod_it: (rota, s_destino)} das linhas do trajeto que vão ao destino."""
        linhas = self.linhas_do_trajeto(t)
        d = self._destino_trajeto(t.get("destino") or {}, linhas) or {}
        tem_destino = d.get("lat") is not None and d.get("lon") is not None
        saida = {}
        for sigla in linhas:
            for cod_it, _ in self.itinerarios.get(norm_sigla(sigla), {}).get("its", []):
                try:
                    rota = api.rota_do_itinerario(cod_it)
                except Exception:
                    rota = None
                if not rota:
                    continue
                s_dest = None
                if tem_destino:
                    s_dest, off = rota.projetar((d["lat"], d["lon"]))
                    if off > DESTINO_TOL_M:
                        continue
                saida[cod_it] = (rota, s_dest, self.sigla_exib(sigla))
        return saida, d

    def detectar_embarque(self, t, pessoa):
        """Descobre se a pessoa está num ônibus do trajeto.

        Vale qualquer ônibus que vá ao destino, não só o que era acompanhado.
        Devolve {'linha','bus_id','cod_it','destino'} ou None.
        """
        fixes = self.atualizar_gps(pessoa)
        if len(fixes) < 2 or time.time() - fixes[-1].ts > 600:
            return None
        fixes = [f for f in fixes if fixes[-1].ts - f.ts <= 900]
        its, destino = self._itinerarios_destino(t)
        em_veiculo = self.atividade_pessoa(pessoa)[0] in self._ATIVIDADE_VEICULO
        with self.lock:
            buses = [dict(b) for b in self.onibus.values() if b.get("cod_it") in its]
            trilhas = {b["id"]: list(self.trilhas.get(b["id"], [])) for b in buses}
        melhor = None
        for b in buses:
            _, s_dest, _ = its[b["cod_it"]]
            if s_dest is not None and b.get("s") is not None and b["s"] > s_dest:
                continue
            trilha = trilhas[b["id"]]
            m = viagem.trecho_junto(fixes, trilha)
            if not m and viagem.mesmo_rumo(fixes, trilha, em_veiculo):
                m = 1.0
            if m and (melhor is None or m > melhor[0]):
                melhor = (m, b)
        if melhor:
            b = melhor[1]
            return {"linha": b["linha"], "bus_id": b["id"], "cod_it": b["cod_it"],
                    "destino": destino}
        for cod_it, (rota, s_dest, linha) in its.items():
            if viagem.segue_rota(fixes, rota, s_dest):
                return {"linha": linha, "bus_id": None, "cod_it": cod_it, "destino": destino}
        return None

    def marcar_embarque(self, t, pessoa, emb):
        """Passa o trajeto para o modo "a bordo"."""
        chave = str(t.get("id"))
        d = emb["destino"]
        pos = (d["lat"], d["lon"]) if d.get("lat") is not None and d.get("lon") is not None else None
        self.iniciar_rastreio(pessoa["id"], emb["linha"], emb["bus_id"], trajeto_id=t.get("id"),
                              destino=pos, destino_nome=d.get("nome") or "", a_bordo=True)
        with self.lock:
            r = self.rastreios.get(chave)
            if not r or r.get("bordo_ts"):
                return
            fixes = self.fixes.get(pessoa["id"]) or []
            tags = r["tags"]
            r.update(a_bordo=True, bordo_ts=time.time(), linha=emb["linha"],
                     bus_id=emb["bus_id"], cod_it=emb["cod_it"], destino=pos,
                     destino_nome=d.get("nome") or "", tags=[],
                     fix_visto=fixes[-1].ts if fixes else 0)
        self._espera.pop(chave, None)
        self.registrar(f"{pessoa['nome']} embarcou na linha {emb['linha']} "
                       + (f"(veículo {emb['bus_id']})" if emb["bus_id"]
                          else "(pelo traçado, veículo não identificado)"))
        self.limpar(pessoa, *tags)

    def avaliar_trajetos(self):
        """Avisa e começa a acompanhar o ônibus, só no horário do trajeto."""
        cooldown = float(self.cfg["ajustes"].get("cooldown_min", 45)) * 60
        limiar = float(self.cfg["ajustes"].get("limiar_aviso_m", 2500))
        janela = float(self.cfg["ajustes"].get("janela_saida_min", 30))
        ativos = {str(t.get("id")) for t in self.cfg.get("trajetos", []) if t.get("ativo", True)}
        for chave in [c for c in list(self.rastreios) if c not in ativos]:
            self.parar_rastreio(chave)      # trajeto apagado ou desligado
        for k in [k for k, ts in list(self.avisos.items()) if time.time() - ts > 6 * 3600]:
            self.avisos.pop(k, None)
        for t in self.cfg.get("trajetos", []):
            chave = str(t.get("id"))
            r = self.rastreios.get(chave)
            if chave not in ativos or (r and r.get("a_bordo")):
                continue   # a bordo: quem cuida é o tick do rastreio
            pessoa = self._pessoa(t.get("pessoa"))
            if not pessoa or not pessoa.get("ativo", True):
                if r:
                    self.parar_rastreio(chave)
                continue
            oc = self.ocorrencia(t)
            if not oc or not oc[2]:
                # fora do horário não avisa nada; o rastreio que já começou
                # termina sozinho quando o ônibus passar
                continue
            try:
                if not r:
                    emb = self.detectar_embarque(t, pessoa)
                    if emb:
                        self.marcar_embarque(t, pessoa, emb)
                        continue
                    if self._espera.get(chave, 0) > time.time():
                        continue
                info = self.calcular_trajeto(t)
            except Exception as e:
                self.registrar(f"trajeto {chave}: {e}", "warning")
                continue
            if not info:
                continue
            if info.get("chegou"):
                self.parar_rastreio(chave)
                self.encerrar_viagem(chave, f"{pessoa['nome']} já está no destino")
                continue
            if info.get("longe"):
                self.parar_rastreio(chave)
                continue
            alvo_id = r["bus_id"] if r else info.get("avisar_id")
            bus = next((x for x in info.get("onibus", []) if str(x["id"]) == str(alvo_id)), None)
            if not bus or bus.get("sair_min") is None:
                continue
            if not r:
                if info["tipo_horario"] == "chegar" and \
                        (info["alvo_min"] - bus["chega_min"]) > janela:
                    continue   # chegaria cedo demais; um próximo deve servir melhor
                if bus["sair_min"] > SAIR_ANTES_MIN and bus["dist_m"] > limiar:
                    continue   # ainda está longe: não precisa acompanhar
                n = (chave, oc[0].isoformat())
                if self._inicios.get(n, 0) >= RASTREIOS_POR_HORARIO:
                    continue
                d = info.get("destino") or {}
                pos = (d["lat"], d["lon"]) if d.get("lat") is not None \
                    and d.get("lon") is not None else None
                self.iniciar_rastreio(pessoa["id"], bus["linha"], bus["id"],
                                      trajeto_id=t.get("id"), ponto=info["ponto"],
                                      destino=pos, destino_nome=d.get("nome") or "")
                self._inicios[n] = self._inicios.get(n, 0) + 1
                while len(self._inicios) > 200:
                    self._inicios.pop(next(iter(self._inicios)))
            # hora de sair: avisa uma vez por ônibus, enquanto ainda dá tempo e
            # só se a pessoa ainda não está no ponto
            if bus["sair_min"] <= 2 and bus.get("risco") in ("ok", "correr") \
                    and info["ponto"]["dist_m"] > 100:
                k = (t.get("id"), bus["id"], "saida")
                if time.time() - self.avisos.get(k, 0) >= cooldown:
                    self.avisos[k] = time.time()
                    self.enviar_saida(info, bus)

    # ------------------------------------------------------------ notificações
    def _dentro_da_cota(self, pessoa, essencial):
        """Conta os envios do dia e corta os automáticos ao passar do limite.

        O app do HA aceita 500 por dia por celular, somando tudo que o HA manda;
        o dia vira à meia-noite UTC.
        """
        maximo = int(self.cfg["ajustes"].get("max_notificacoes_dia", 100) or 0)
        dia = datetime.now(timezone.utc).date().isoformat()
        with self.lock:
            c = self._envios.setdefault(pessoa["id"], [dia, 0])
            if c[0] != dia:
                c[:] = [dia, 0]
            c[1] += 1
            n = c[1]
        if essencial or maximo <= 0 or n <= maximo:
            return True
        if n == maximo + 1:
            self.registrar(f"Limite de {maximo} notificações por dia atingido para "
                           f"{pessoa['nome']}; as próximas ficam só no painel", "warning")
        return False

    def _notificar(self, pessoa, titulo, mensagem, extra=None, essencial=False):
        servico = (pessoa.get("notify") or "").replace("notify.", "")
        if not servico:
            self.registrar(f"{pessoa['nome']} sem serviço de notificação configurado", "warning")
            return False
        dados = {"title": titulo, "message": mensagem}
        dados_extra = dict(extra or {})
        # tocar na notificação abre o painel do App (já na aba do mapa)
        try:
            ing = ha.ingress_url()
        except Exception:
            ing = ""
        if ing and not dados_extra.get("clickAction"):
            dados_extra["clickAction"] = ing
        if dados_extra:
            dados["data"] = dados_extra
        if self.cfg["ajustes"].get("simulacao"):
            self.registrar(f"[SIMULAÇÃO] {pessoa['nome']} ← {titulo} · {mensagem}")
            return True
        if not self._dentro_da_cota(pessoa, essencial):
            return False
        try:
            codigo = ha.chamar_servico("notify", servico, dados)
        except Exception as e:
            self.registrar(f"falha ao notificar {pessoa['nome']}: {e}", "error")
            return False
        if codigo and codigo >= 400:
            self.registrar(f"falha ao notificar {pessoa['nome']} (HTTP {codigo})", "error")
            return False
        return True

    def _texto_ponto(self, alvo, curto=False):
        """Complemento do aviso: ponto mais próximo ou onde o ônibus passa."""
        parada = alvo.get("parada") if alvo else None
        if parada:
            nome = parada["nome"]
            if curto and len(nome) > 32:
                nome = nome[:31].rstrip() + "…"
            return f"ponto {nome}", parada["dist_pessoa"]
        if alvo and alvo.get("passa_a_m") is not None:
            return f"passa a {_fmt_dist(alvo['passa_a_m'])}", alvo["passa_a_m"]
        return "", None

    def enviar_aviso(self, regra, pessoa, bus, alvo):
        eta = bus.get("eta_min")
        eta_txt = f"~{eta:.0f} min" if eta is not None else "chegando"
        complemento, _ = self._texto_ponto(alvo)
        msg = f"{eta_txt} até você" + (f" · {complemento}" if complemento else "")
        recusar = f"RECUSAR|{pessoa['id']}|{bus['linha']}|{bus['id']}"
        ok = self._notificar(
            pessoa,
            f"Ônibus {bus['linha']} chegando",
            msg,
            {
                "tag": f"onibus_aviso_{pessoa['id']}",
                "group": f"onibus_{pessoa['id']}",
                "channel": "Bus Tracker",
                "color": "#FFB300",
                "notification_icon": "mdi:bus",
                "interruption_level": "time-sensitive",
                "actions": [
                    {"action": recusar, "title": "Agora não"},
                ],
            },
        )
        if ok:
            self.registrar(f"Aviso enviado a {pessoa['nome']}: {bus['linha']} · {msg}")

    def _pessoa(self, pessoa_id):
        return next((p for p in self.cfg.get("pessoas", []) if p["id"] == pessoa_id), None)

    def enviar_saida(self, info, bus):
        """Avisa para sair de casa e ir ao ponto."""
        pessoa = self._pessoa(info["pessoa_id"])
        if not pessoa:
            return
        eta = bus.get("eta_min")
        caminhada = info["ponto"]["tempo_min"]
        if bus.get("risco") == "perdeu":
            titulo = f"Pode perder a linha {info['linha']}"
            msg = (f"Ônibus em ~{eta:.0f} min e você a ~{caminhada:.0f} min a pé. "
                   "Corra ou pegue o próximo.")
        else:
            titulo = f"Sai agora para pegar a linha {info['linha']}"
            msg = (f"Ônibus em ~{eta:.0f} min · ~{caminhada:.0f} min a pé "
                   f"até {info['ponto']['nome']}.")
        self._notificar(pessoa, titulo, msg, {
            "tag": f"trajeto_saida_{info['pessoa_id']}",
            "group": f"trajeto_{info['pessoa_id']}",
            "channel": "Bus Tracker",
            "color": _cor_risco(bus.get("risco")),
            "notification_icon": "mdi:walk",
            "interruption_level": "time-sensitive",
            "actions": [
                {"action": f"RECUSAR|{info['pessoa_id']}|{info['linha']}|{bus['id']}|{info['id']}", "title": "Agora não"},
            ],
        })
        self.registrar(f"Saída sugerida a {info['pessoa']}: linha {info['linha']} · {msg}")

    def _vale_atualizar(self, r, resumo, cadencia):
        """Só reenvia o cartão ao vivo se passou a cadência e algo mudou."""
        agora = time.time()
        if r.get("ultimo_push") and (agora - r["ultimo_push"] < cadencia
                                     or r.get("resumo") == resumo):
            return False
        r["ultimo_push"] = agora
        r["resumo"] = resumo
        return True

    def _marcar_tag(self, r, tag):
        """Guarda o que foi mostrado, para limpar só isso no fim."""
        if tag not in r["tags"]:
            r["tags"].append(tag)
        return tag

    def _caminhada_ate(self, pessoa, ponto):
        """(metros, minutos) a pé da pessoa até o ponto de embarque agora."""
        pos = self.posicao(pessoa.get("entidade"))
        if not pos or ponto.get("lat") is None:
            return ponto.get("dist_m"), ponto.get("tempo_min")
        m = round(geo.haversine(pos, (ponto["lat"], ponto["lon"]))
                  * float(self.cfg["ajustes"].get("fator_rota", 1.3)))
        return m, round(self._tempo_pe_min(m), 1)

    def push_rastreio(self, pessoa, rastreio, bus, eta, d, caminhada, risco, primeiro=False):
        chave = rastreio.get("chave") or pessoa["id"]
        caminhada_m, caminhada_min = caminhada
        cor = _cor_risco(risco)
        partes = []
        if eta is not None and d is not None:
            partes.append(f"🚌 ônibus a {_fmt_dist(d)} (~{eta:.0f} min)")
        elif eta is not None:
            partes.append(f"🚌 ônibus ~{eta:.0f} min")
        else:
            partes.append("🚌 ônibus chegando")
        if caminhada_m is not None:
            partes.append(f"🚶 você a {_fmt_dist(caminhada_m)} (~{caminhada_min:.0f} min)")
        risco_txt = {"ok": "dá tempo", "correr": "corra!",
                     "perdeu": "não dá mais", "sem-previsao": "sem previsão"}.get(risco, "")
        if risco_txt:
            partes.append(risco_txt)
        self._notificar(
            pessoa,
            f"Ônibus {bus['linha']}",
            " · ".join(partes),
            {
                "tag": self._marcar_tag(rastreio, f"onibus_rastreio_{chave}"),
                "group": f"onibus_{chave}",
                "channel": "Bus Tracker",
                "live_update": True,
                "silent": not primeiro,        # iOS: atualização silenciosa
                "alert_once": not primeiro,    # Android: alerta só uma vez
                "sticky": True,                # Android: mantém ao tocar
                "notification_icon": "mdi:bus",
                "notification_icon_color": cor,  # iOS
                "color": cor,                      # Android
                "actions": [{"action": f"PARAR|{chave}", "title": "Parar rastreio"}],
            },
        )

    def push_chegou(self, pessoa, rastreio, bus, alvo, d):
        chave = rastreio.get("chave") or pessoa["id"]
        complemento, distancia = self._texto_ponto(alvo)
        onde = f"passa a {_fmt_dist(distancia or d)} de você" if complemento else f"a {_fmt_dist(d)}"
        self._notificar(
            pessoa,
            "🚌 Ônibus chegando!",
            f"Linha {bus['linha']} {onde}",
            {
                "tag": f"onibus_chegou_{chave}",
                "group": f"onibus_{chave}",
                "channel": "Bus Tracker",
                "color": "#4CAF50",
                "notification_icon": "mdi:bus",
                "interruption_level": "time-sensitive",
                "actions": [{"action": f"PARAR|{chave}", "title": "Encerrar rastreio"}],
            },
        )

    def push_a_bordo(self, pessoa, rastreio, bus, eta_dest=None, restante_m=None, primeiro=False):
        """Aviso ao vivo enquanto está a bordo, até o destino."""
        chave = rastreio.get("chave") or pessoa["id"]
        partes = ["🚌 a bordo"]
        if eta_dest is not None:
            partes.append(f"chega ~{eta_dest:.0f} min")
        if restante_m is not None:
            partes.append(_fmt_dist(restante_m))
        dest = rastreio.get("destino_nome")
        if dest:
            partes.append(f"→ {dest}")
        linha = (bus or {}).get("linha") or rastreio.get("linha") or ""
        self._notificar(
            pessoa,
            f"Linha {linha} · a caminho" if linha else "A caminho",
            " · ".join(partes),
            {
                "tag": self._marcar_tag(rastreio, f"onibus_bordo_{chave}"),
                "group": f"onibus_{chave}",
                "channel": "Bus Tracker",
                "live_update": True,
                "silent": not primeiro,
                "alert_once": not primeiro,
                "sticky": True,
                "notification_icon": "mdi:bus",
                "color": "#22c55e",
                "actions": [{"action": f"PARAR|{chave}", "title": "Parar"}],
            },
        )

    def push_destino(self, pessoa, rastreio, bus):
        """Aviso de chegada ao destino (para descer)."""
        chave = rastreio.get("chave") or pessoa["id"]
        dest = rastreio.get("destino_nome") or "seu destino"
        self._notificar(
            pessoa,
            "🏁 Chegando ao destino",
            f"Desça em {dest}.",
            {
                "tag": f"onibus_chegou_destino_{chave}",
                "group": f"onibus_{chave}",
                "channel": "Bus Tracker",
                "color": "#22c55e",
                "notification_icon": "mdi:flag-checkered",
                "interruption_level": "time-sensitive",
                "actions": [{"action": f"PARAR|{chave}", "title": "Ok"}],
            },
            essencial=True,
        )

    _ATIVIDADE_VEICULO = ("automotive", "in_vehicle", "driving")

    def atividade_pessoa(self, pessoa):
        """Estado do sensor de atividade do HA (derivado do acelerômetro).

        Usa `atividade` da pessoa se informado; senão tenta `sensor.<base>_activity`
        a partir do device_tracker. Devolve (estado, entidade) — estado "" se não
        houver sensor.
        """
        ent = (pessoa.get("atividade") or "").strip()
        base = (pessoa.get("entidade") or "").strip()
        if not ent and base.startswith("person."):
            # a pessoa do HA aponta para o celular que está valendo
            base = str(((ha.estado(base) or {}).get("attributes") or {}).get("source") or "")
        if not ent and base.startswith("device_tracker."):
            ent = f"sensor.{base.split('.', 1)[1]}_activity"
        if not ent:
            return "", ""
        st = ha.estado(ent) or {}
        estado = str(st.get("state") or "").lower().replace(" ", "_")
        return ("" if estado in ("unknown", "unavailable", "none") else estado), ent

    def limpar(self, pessoa, *tags):
        for tag in tags:
            self._notificar(pessoa, "", "clear_notification", {"tag": tag}, essencial=True)

    # -------------------------------------------------------------- rastreio
    def iniciar_rastreio(self, pessoa_id, sigla, bus_id, trajeto_id=None, ponto=None,
                         destino=None, destino_nome="", a_bordo=False):
        """Liga o rastreio automático de um trajeto (Live Activity)."""
        pessoas = {p["id"]: p for p in self.cfg.get("pessoas", [])}
        pessoa = pessoas.get(pessoa_id)
        if not pessoa:
            return False
        chave = str(trajeto_id or pessoa_id)
        with self.lock:
            if chave in self.rastreios:
                return True
        alvo = None
        if ponto:
            alvo = {"pos": (ponto["lat"], ponto["lon"]),
                    "parada": {"nome": ponto.get("nome") or "ponto",
                               "lat": ponto["lat"], "lon": ponto["lon"],
                               "dist_pessoa": ponto.get("dist_m")},
                    "passa_a_m": ponto.get("dist_m")}
        with self.lock:
            bus = self.onibus.get(str(bus_id)) if bus_id else None
        d = None
        if bus and alvo and bus.get("s") is not None:
            for c in self.candidatos(sigla, alvo, 10 ** 7):
                if c["id"] == str(bus_id):
                    d = c["dist_ponto"]
                    break
        with self.lock:
            self.rastreios[chave] = {
                "chave": chave,
                "pessoa_id": pessoa_id,
                "trajeto_id": trajeto_id,
                "linha": sigla,
                "bus_id": str(bus_id) if bus_id else None,
                "inicio": time.time(),
                "ultimo_push": 0.0,
                "d0": d or 0,
                "ponto": ponto,
                "destino": destino,
                "destino_nome": destino_nome,
                "a_bordo": bool(a_bordo),
                "tags": [],
            }
        self.registrar(f"Rastreio automático: {pessoa['nome']} → linha {sigla}"
                       + (f" (veículo {bus_id})" if bus_id else " (a bordo)"))
        return True

    def parar_rastreio(self, chave):
        """Encerra o rastreio e tira o cartão ao vivo do celular, sem avisar.

        O aviso "chegando" fica na tela.
        """
        with self.lock:
            r = self.rastreios.pop(str(chave), None)
        if not r:
            return False
        pessoa = self._pessoa(r.get("pessoa_id"))
        if pessoa:
            self.limpar(pessoa, *r["tags"])
        self.registrar(f"Rastreio encerrado: {chave} (linha {r['linha']})")
        return True

    def parar_pelo_usuario(self, chave):
        """Botão "Parar": encerra e não recomeça neste horário."""
        r = self.rastreios.get(str(chave))
        ok = self.parar_rastreio(chave)
        self.encerrar_viagem((r or {}).get("trajeto_id") or chave, "parado por você")
        return ok

    def tick_rastreios(self):
        """Atualiza os rastreios: espera, a bordo e destino."""
        with self.lock:
            ativos = list(self.rastreios.values())
        for r in ativos:
            try:
                self._tick(r)
            except Exception as e:
                log.exception("rastreio %s", r.get("chave"))
                self.registrar(f"rastreio {r.get('chave')}: {e}", "error")

    def _tick(self, r):
        chave = r["chave"]
        pessoa = self._pessoa(r["pessoa_id"])
        t = self._trajeto(r.get("trajeto_id"))
        if not pessoa or not t:
            self.parar_rastreio(chave)
            return
        cadencia = float(self.cfg["ajustes"].get("atualizacao_rastreio_s", 90))
        if r.get("a_bordo"):
            self._tick_a_bordo(pessoa, r, cadencia)
            return
        if time.time() - r["inicio"] > RASTREIO_MAX_MIN * 60:
            self.registrar(f"Rastreio de {pessoa['nome']} expirou ({RASTREIO_MAX_MIN} min)")
            self.parar_rastreio(chave)
            return
        emb = self.detectar_embarque(t, pessoa)
        if emb:
            self.marcar_embarque(t, pessoa, emb)
            self._tick_a_bordo(pessoa, r, cadencia)
            return

        alvo = self._alvo_rastreio(pessoa, r)
        with self.lock:
            bus = dict(self.onibus.get(r["bus_id"]) or {}) or None
        if not bus:
            # veículo sumiu: assume o próximo da mesma linha que vá ao destino
            lista = self.candidatos(r["linha"], alvo, 10 ** 7, r.get("destino")) if alvo else []
            if not lista:
                self.parar_rastreio(chave)
                return
            self.registrar(f"Veículo {r['bus_id']} saiu do mapa; seguindo {lista[0]['id']}")
            r["bus_id"], r["d0"] = lista[0]["id"], lista[0]["dist_ponto"]
            r["avisou_chegou"] = False
            return
        try:
            rota = api.rota_do_itinerario(bus["cod_it"])
        except Exception:
            rota = None
        s_alvo = self.s_do_alvo(alvo, rota) if alvo and rota else None
        if s_alvo is None or bus.get("s") is None:
            return

        ponto = r.get("ponto") or {}
        caminhada = self._caminhada_ate(pessoa, ponto)
        dr = s_alvo - bus["s"]
        if dr <= -PASSOU_M:
            # passou do ponto. Se a pessoa estava lá, deve ter embarcado: segura
            # o próximo aviso até o GPS do celular confirmar
            if caminhada[0] is not None and caminhada[0] <= 400:
                self._espera[chave] = time.time() + ESPERA_EMBARQUE_S
            self.parar_rastreio(chave)
            return
        d = max(dr, 0.0)
        vel = max(bus.get("vel_kmh") or 0.0,
                  float(self.cfg["ajustes"].get("velocidade_min_kmh", 12)))
        eta = (d / 1000) / vel * 60
        if d <= CHEGADA_M and not r.get("avisou_chegou"):
            r["avisou_chegou"] = True
            self.push_chegou(pessoa, r, bus, alvo, d)
        margem = float(self.cfg["ajustes"].get("margem_embarque_min", 2))
        risco = self._risco(caminhada[1], eta, margem) if caminhada[1] is not None \
            else "sem-previsao"
        primeiro = not r.get("ultimo_push")
        if self._vale_atualizar(r, f"{risco}|{round(eta)}", cadencia):
            # só o primeiro toca; os demais atualizam o cartão em silêncio
            self.push_rastreio(pessoa, r, bus, eta, d, caminhada, risco, primeiro=primeiro)

    def _tick_a_bordo(self, pessoa, r, cadencia):
        """Dentro do ônibus: mostra quanto falta e avisa a hora de descer.

        A chegada vale pela posição da pessoa ou pela do ônibus em que ela está,
        o que vier primeiro: o GPS do celular pode levar minutos para atualizar.
        """
        chave = r["chave"]
        agora = time.time()
        aj = self.cfg["ajustes"]
        if agora - r["bordo_ts"] > BORDO_MAX_MIN * 60:
            self.encerrar_viagem(r["trajeto_id"], "viagem longa demais")
            self.parar_rastreio(chave)
            return
        fixes = self.atualizar_gps(pessoa)
        with self.lock:
            bus = dict(self.onibus.get(r["bus_id"]) or {}) or None
            trilha = list(self.trilhas.get(r["bus_id"]) or [])
        try:
            rota = api.rota_do_itinerario(r["cod_it"])
        except Exception:
            rota = None
        if bus and bus.get("cod_it") != r["cod_it"]:
            bus = None      # já virou outra viagem; segue pela posição da pessoa
        dest = r.get("destino")
        s_dest = rota.projetar(dest)[0] if rota and dest else None
        raio = float(aj.get("raio_chegada_destino_m", 200) or 0)
        vel_min = float(aj.get("velocidade_min_kmh", 12))

        s = bus.get("s") if bus else None
        vel = max((bus or {}).get("vel_kmh") or 0.0, vel_min)
        if s is None and rota and fixes:
            s, off = rota.projetar((fixes[-1].lat, fixes[-1].lon))
            if off > 500:
                s = None
        restante = max(0.0, s_dest - s) if s is not None and s_dest is not None else None

        if dest and raio > 0:
            if "dest_0" not in r:
                r["dest_0"] = geo.haversine((fixes[-1].lat, fixes[-1].lon), dest) if fixes else 1e9
            na_viagem = [f for f in fixes if f.ts >= r["fix_visto"]]
            chegou = r["dest_0"] > raio * 1.5 and viagem.passou_perto(na_viagem, dest, raio)
            # pelo ônibus: conta o que ele anda até a próxima leitura da API
            folga = raio + vel / 3.6 * float(aj.get("intervalo_segundos", 30))
            if not chegou and bus and restante is not None and restante <= folga:
                chegou = True
            if chegou:
                self.registrar(f"{pessoa['nome']} chegou a {r.get('destino_nome') or 'seu destino'}")
                self.push_destino(pessoa, r, bus)
                self.encerrar_viagem(r["trajeto_id"], "viagem concluída")
                self.parar_rastreio(chave)
                return

        # desceu antes? precisa de duas posições novas seguidas longe do ônibus
        if trilha and fixes and fixes[-1].ts > r.get("fix_conferido", r["fix_visto"]):
            r["fix_conferido"] = fixes[-1].ts
            d = viagem.dist_ao_rastro(trilha, fixes[-1])
            if d is not None:
                r["fora"] = r.get("fora", 0) + 1 if d > 500 else 0
        if r.get("fora", 0) >= 2:
            self.registrar(f"{pessoa['nome']} saiu do ônibus antes do destino")
            self.encerrar_viagem(r["trajeto_id"], "viagem interrompida")
            self.parar_rastreio(chave)
            return

        eta = (restante / 1000) / vel * 60 if restante is not None else None
        primeiro = f"onibus_bordo_{chave}" not in r["tags"]
        if primeiro:
            r["ultimo_push"] = 0.0
        resumo = f"bordo|{round(eta) if eta is not None else '-'}"
        if self._vale_atualizar(r, resumo, cadencia):
            self.push_a_bordo(pessoa, r, bus, eta, restante, primeiro=primeiro)

    def _alvo_rastreio(self, pessoa, r):
        """Alvo do rastreio: o ponto do trajeto, se houver; senão o da linha."""
        ponto = r.get("ponto")
        if ponto and ponto.get("lat") is not None:
            return {"pos": (ponto["lat"], ponto["lon"]),
                    "parada": {"nome": ponto.get("nome") or "ponto",
                               "lat": ponto["lat"], "lon": ponto["lon"],
                               "dist_pessoa": ponto.get("dist_m")},
                    "passa_a_m": ponto.get("dist_m")}
        return self.alvo(pessoa, r["linha"])

    # --------------------------------------------------------------- eventos
    def tratar_evento(self, evento):
        if evento.get("event_type") != "mobile_app_notification_action":
            return
        acao = (evento.get("data") or {}).get("action") or ""
        partes = acao.split("|")
        if partes[0] == "PARAR" and len(partes) >= 2:
            self.parar_pelo_usuario(partes[1])
        elif partes[0] == "RECUSAR" and len(partes) >= 5:
            self.parar_pelo_usuario(partes[4])
        elif partes[0] == "RECUSAR":
            self.registrar(f"Aviso recusado pelo usuário ({acao})", "info")

    # ------------------------------------------------------------------ extra
    def rotas_render(self, max_pts=400):
        """Traçados das linhas observadas, simplificados, para desenhar no mapa."""
        saida = {}
        for sigla in self.linhas_observadas():
            its = self.itinerarios.get(sigla, {}).get("its", [])
            linhas = []
            for cod_it, _ in its[:6]:
                try:
                    rota = api.rota_do_itinerario(cod_it)
                except Exception:
                    continue
                if not rota:
                    continue
                passo = max(1, len(rota.pts) // max_pts)
                linhas.append([[round(p[0], 5), round(p[1], 5)] for p in rota.pts[::passo]])
            if linhas:
                saida[sigla] = linhas
        return saida

    def percursos_render(self):
        """Percurso REAL (mais percorrido) por linha — o caminho que os ônibus
        de fato fazem, reconstruído a partir das posições observadas."""
        modo = str(self.cfg.get("mapa", {}).get("rotas_modo", "ambas"))
        if modo == "sistema":
            return {}
        saida = {}
        for sigla in self.linhas_observadas():
            its = self.itinerarios.get(norm_sigla(sigla), {}).get("its", [])
            linhas = []
            for cod_it, _ in its[:6]:
                try:
                    rota = api.rota_do_itinerario(cod_it)
                except Exception:
                    rota = None
                info = percurso.percurso_real(rota, sigla, cod_it) if rota else None
                if info:
                    pts = info["pontos"]
                    passo = max(1, len(pts) // 500)
                    if passo > 1:
                        pts = pts[::passo]
                    linhas.append({"cod_it": cod_it, "pontos": pts,
                                   "amostras": info["amostras"],
                                   "desvio_max_m": info["desvio_max_m"]})
            if linhas:
                saida[sigla] = linhas
        return saida

    def estado_publico(self, com_rotas=True):
        agora = time.time()
        pessoas_cfg = {p["id"]: p for p in self.cfg.get("pessoas", [])}
        with self.lock:
            onibus = []
            for b in self.onibus.values():
                idade = agora - b.get("ts", agora)
                onibus.append({
                    "id": b["id"], "linha": b["linha"], "lat": b["lat"], "lon": b["lon"],
                    "em_movimento": b["em_movimento"], "vel_kmh": b.get("vel_kmh"),
                    "cod_it": b.get("cod_it"),
                    "rumo": b.get("direcao") if b.get("direcao") is not None else b.get("rumo"),
                    "cor": b.get("cor"),
                    "visto_ha_s": round(idade),
                    "eta": None,
                })
            rastreios = [dict(r) for r in self.rastreios.values()]
        lugares = {}
        # todas as pessoas cadastradas (e ativas) que tenham GPS no HA
        for pid, pessoa in pessoas_cfg.items():
            if not pessoa.get("ativo", True):
                continue
            pos, idade_gps = self.posicao_com_idade(pessoa.get("entidade"))
            if pos:
                lugares[pid] = {"id": pid, "nome": pessoa["nome"],
                                "lat": pos[0], "lon": pos[1],
                                "idade_s": None if idade_gps is None else round(idade_gps)}
        mapa = self.cfg.get("mapa", {})
        trajetos = []
        for t in self.cfg.get("trajetos", []):
            if not t.get("ativo", True):
                continue
            try:
                info = self.calcular_trajeto(t)
            except Exception:
                info = None
            if info:
                trajetos.append(info)
        pontos = []
        for (pid, sigla), alvo in list(self.alvos.items()):
            if not alvo.get("pos"):
                continue
            if sigla not in [norm_sigla(s) for s in mapa.get("onibus", [])] and pid not in mapa.get("pessoas", []):
                continue
            parada = alvo.get("parada")
            if parada:
                ponto = {"nome": parada["nome"], "lat": parada["lat"], "lon": parada["lon"],
                         "dist_pessoa": parada["dist_pessoa"]}
            else:
                # ponto do traçado onde o ônibus encontra a pessoa
                melhor = None
                for rota in self._rotas_da_linha(sigla):
                    s, off = rota.projetar(alvo["pos"])
                    if melhor is None or off < melhor[1]:
                        melhor = (s, off, rota)
                if not melhor or melhor[1] > 2000:
                    continue
                p = melhor[2].ponto_em(melhor[0])
                ponto = {"nome": "onde o ônibus passa", "lat": p[0], "lon": p[1],
                         "dist_pessoa": melhor[1]}
            ponto.update({"pessoa": pessoas_cfg.get(pid, {}).get("nome", pid),
                          "linha": self.sigla_exib(sigla),
                          "passa_a_m": alvo.get("passa_a_m")})
            pontos.append(ponto)
        return {
            "agora": agora,
            "ultimo_ciclo": self.ultimo_ciclo,
            "erro": self.erro_ciclo,
            "onibus": sorted(onibus, key=lambda x: (x["linha"], x["id"])),
            "lugares": list(lugares.values()),
            "pontos": pontos,
            "trajetos": trajetos,
            "casa": (lambda p, c: {"lat": p[0], "lon": p[1], "raio": c.get("raio", 150)}
                     if p else None)(self.posicao_casa(), self.cfg.get("casa") or {}),
            "rotas": self.rotas_render() if (com_rotas and mapa.get("rotas")) else {},
            "percursos": self.percursos_render() if com_rotas else {},
            "rastreios": rastreios,
            "log": list(self.log)[:60],
            "avisos_recentes": [
                {"regra": k[0], "pessoa": k[1], "bus": k[2], "quando": ts}
                for k, ts in sorted(self.avisos.items(), key=lambda kv: -kv[1])[:10]
            ],
        }
