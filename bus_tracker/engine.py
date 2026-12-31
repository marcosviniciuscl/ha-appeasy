"""Motor: observa os ônibus, decide os avisos e conduz a viagem até descer."""

import copy
import hashlib
import json
import logging
import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import acesso
import avisos
import calcadas
import clima
import desvios
import diario
import embarque
import geo
import guardado
import ha
import modelos
import no_onibus
from outro import OutroTransporte
import percurso
import previsoes
import provisorio
import rotas as rotas_ruas
import rotina
import saidas
import semgps
import siumobile as api
import store
import tempos
import variacoes
import viagem
import voltas
from siumobile import norm_sigla

log = logging.getLogger("bus_tracker.motor")

DIAS = ["seg", "ter", "qua", "qui", "sex", "sab", "dom"]
RASTREIO_MAX_MIN = 90       # esperando o mesmo ônibus
VOLTAR_S = 600             # tempo para voltar à viagem depois do "Já desci"
BORDO_MAX_MIN = 150         # dentro do ônibus
SUMIDO_S = 180              # ônibus fora da API por menos que isso continua valendo
CARTOES_POR_HORARIO = 4     # vezes que o cartão pode recomeçar no mesmo horário
PERGUNTAS_COM_SOM = 4       # "você pegou?" que toca, na mesma viagem; depois a pergunta só fica no cartão
ALERTAS_POR_HORARIO = 4     # "saia agora" no mesmo horário
ESPERA_EMBARQUE_S = 360     # ônibus passou com a pessoa no ponto: espera confirmar
JA_PASSOU_S = 1800          # por este tempo, o ônibus que já chegou ao ponto não é "o próximo"
PERGUNTAR_S = 120           # sem confirmação depois disso, a pergunta toca
SAIR_JA_MIN = 0.5          # "saia agora" só quando faltar isso; a tela segue r["sair"]
SAIR_VOLTA_MIN = 6         # depois do "agora", só volta a contar se a saída adiar isso
SAIR_ANTES_MIN = 10         # começa a acompanhar quando faltar isso para sair
NO_PONTO_M = 100
SAIU_PONTO_M = 200          # mais longe que isso saiu do ponto; entre os dois, fica como estava
SAIU_PONTO_S = 600          # saiu do ponto: ainda espera isto pelo GPS que confirma o embarque
OUTRO_PONTO_S = 120         # parado noutro ponto por isto, a espera passa a ser nele
CADENCIA_PONTO_S = 300      # horas de espera não podem gastar a cota de notificações
MUDOU_S = 90                # previsão mudou menos que isso: não reenvia o cartão
VEL_MEDIA_KMH = 18.0        # sem ônibus na rua nem tempos aprendidos
RETOMAR_MAX_S = 3 * 3600    # viagem guardada há mais tempo que isso já acabou
TENTAR_ENVIO_S = 600        # HA fora do ar: insiste no mesmo aviso por este tempo
DESTINO_TOL_M = 500         # a linha atende o destino se passar a menos que isso
CHEGADA_M = 200
PASSOU_M = 60
FOLGA_BOA_MIN = 5           # chegar ao ponto com mais folga que isso não vale andar mais
TROCAR_PONTO_MIN = 1.5      # ganho para trocar o ponto de um ônibus já acompanhado
SEM_SINAL_S = 180           # fora do terminal, posição repetida por isso não é parada
SEM_SINAL_FOLGA_MIN = 5     # sem sinal: até quanto depois da hora prevista ainda espera
ITINERARIO_S = 3600         # sentido da linha que não apareceu na última consulta
DESCOBRIR_S = 300           # procura itinerários novos de uma linha
DESCOBRIR_PERTO_S = 60      # linha sem ônibus, perto de uma saída conhecida ou do trajeto
SEM_ONIBUS_S = 60           # posição num itinerário sem ônibus; com ônibus, todo ciclo
PREVISAO_TELA_S = 30        # previsão da cidade com um ônibus aberto no mapa
SAIDA_ANTES_MIN, SAIDA_DEPOIS_MIN = 10, 15     # "perto" de uma saída conhecida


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


def _rumo_mapa(b, rota):
    """Para onde o ônibus vai, em graus (0 = norte), ou None.

    Vem do traçado da linha, que vale mesmo com o ônibus parado ou sem sinal. A
    `direcao` da cidade é um índice de 8 direções (0 norte, 2 leste, 4 sul, 6 oeste) e
    só desempata quando a linha vai e volta pela mesma rua, ou fora do traçado.

    Fora do traçado, vale o desvio conhecido ou o movimento do ônibus: no retorno feito
    mais adiante que o oficial, o traçado aponta para o lado contrário."""
    if (b.get("desvio") or {}).get("rumo") is not None:
        return b["desvio"]["rumo"]
    if b.get("offset") is not None and b["offset"] > percurso.NA_ROTA_M and b.get("rumo") is not None:
        return round(b["rumo"]) % 360
    d = b.get("direcao")
    if d is not None:
        d = d * 45 if 0 <= d <= 7 else d % 360
    else:
        d = b.get("rumo")
    if not rota or b.get("s") is None or b["offset"] > percurso.DESVIO_MAX_M:
        return None if d is None else round(d)
    rumo = rota.rumo_em(b["s"])
    if d is not None and rumo is not None and geo.diferenca_rumo(rumo, d) > 90:
        outros = [rota.rumo_em(s) for s, _ in rota.projecoes((b["lat"], b["lon"]), 40)]
        rumo = min([rumo] + [r for r in outros if r is not None],
                   key=lambda r: geo.diferenca_rumo(r, d))
    return None if rumo is None else round(rumo) % 360


class Motor:
    def __init__(self, cfg, salvar_cb, linhas_extras=None):
        self.cfg = cfg
        self.salvar = salvar_cb
        self.linhas_extras = linhas_extras or []
        self.lock = threading.RLock()
        self._lendo = threading.Lock()
        self.onibus = {}          # id -> dados do veículo
        self.rastreios = {}       # pessoa_id -> estado do rastreio
        self.avisos = {}          # (regra_id, pessoa_id, bus_id) -> ts
        self.log = deque(maxlen=300)
        self.log_diag = deque(maxlen=400)   # separado para não empurrar o resto para fora
        self.itinerarios = {}     # sigla -> {'its': [(cod_it, ts)], 'ts': quando procurou}
        self._lidos = {}          # cod_it -> ts da última consulta de posição
        self._leitura_ts = 0.0    # hora da última leitura das posições
        self.ultimo_ciclo = 0.0
        self.erro_ciclo = ""
        self.ultimo_ok = 0.0     # última vez que a cidade respondeu
        self.pausado = False
        self._trajeto_log = {}    # trajeto_id -> assinatura do último log (evita repetir)
        self._aviso_gps = {}      # pessoa_id -> ts do último aviso de GPS parado
        self._cand_cache = {}     # (sigla, lat4, lon4) -> paradas/itinerários do destino
        self.infos = {}           # trajeto_id -> {"ts", "info"} a última conta, para `entidades`
        self._saidas_pe = {}      # pessoa_id -> posição de onde a caminhada começou
        self.fixes = {}           # pessoa_id -> [viagem.Fix] posições recebidas
        self._repetida = {}       # pessoa -> (ts, lat, lon) da última vez que o celular repetiu a posição
        self.trilhas = {}         # veículo -> [(ts, lat, lon)] últimos 30 min
        self.encerradas = {}      # trajeto_id -> {horário: ts} viagens já resolvidas
        self._inicios = {}        # (trajeto_id, horário) -> cartões iniciados
        self._presenca = {}       # trajeto_id -> {dt, dentro, saiu_ts} do local de saída
        self._envios = {}         # pessoa_id -> [dia UTC, notificações enviadas]
        self._retomado_ts = 0.0   # quando as viagens foram retomadas do disco
        self._falha_ts = {}       # pessoa_id -> ts da primeira falha de envio seguida
        self._atividades = {}     # pessoa_id -> [(ts, estado)] do sensor de atividade
        self._pedidos_gps = {}    # pessoa_id -> [ts] pedidos de posição da última hora
        self.desfazer = {}        # chave -> viagem que o "Já desci" encerrou, por VOLTAR_S
        self.no_onibus = no_onibus.NoOnibus(self)     # a pergunta da tela
        self.outro = OutroTransporte(self)      # van, carona ou carro
        self._fotos = {}          # entidade de localização -> endereço da foto no HA
        self._usuarios = {}       # usuário do HA -> entidades de localização dele
        self._limpezas = []       # [pessoa_id, tag, ts] que falharam e serão refeitas
        self._viagens_txt = ""    # última gravação, para não escrever à toa
        self._zonas = []          # zonas do HA, para o formulário de trajeto
        self._servicos_notify = set()       # serviços notify.* que existem no HA
        self.feitos = {}          # aviso único (`avisos`) -> ts em que saiu
        self.conferido = {}       # trajeto_id -> ts da última conta do último ônibus
        self.vazias = {}          # sigla -> desde quando não há ônibus dela na cidade
        self._perc_ult = {}       # veículo -> (ts, lat, lon) do último ponto gravado

    # ------------------------------------------------------------------ log
    def registrar(self, msg, nivel="info", diag=False):
        with self.lock:
            (self.log_diag if diag else self.log).appendleft({
                "ts": time.time(),
                "hora": datetime.now(_tz(self.cfg["ajustes"]["fuso"])).strftime("%H:%M:%S"),
                "nivel": nivel,
                "msg": msg,
            })
        getattr(log, nivel if nivel in ("info", "warning", "error") else "info")(msg)

    def _diag(self, t, msg):
        """Log detalhado de um trajeto (só quando o modo diagnóstico está ligado)."""
        if self.cfg["ajustes"].get("diagnostico"):
            self.registrar(f"[diag trajeto {t.get('id')}] {msg}", diag=True)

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
                    "posicao_desde": datetime.fromtimestamp(b["pos_ts"], timezone.utc).isoformat(),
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
        pessoas, rastreadores, notificacoes, zonas = [], [], [], []
        servicos, donos, usuarios, fotos = set(), {}, {}, {}
        try:
            for s in ha.estados():
                eid = s.get("entity_id", "")
                if eid.startswith("person."):
                    a = s.get("attributes", {})
                    if a.get("user_id"):
                        usuarios[a["user_id"]] = {eid, *(a.get("device_trackers") or [])}
                    if a.get("entity_picture"):
                        fotos.update(dict.fromkeys([eid, *(a.get("device_trackers") or [])],
                                                   a["entity_picture"]))
                    for d in a.get("device_trackers") or []:
                        # o rastreador costuma ter o nome do celular, às vezes com "_2"
                        nome = d.replace("device_tracker.", "")
                        for x in (nome, re.sub(r"_\d+$", "", nome)):
                            donos.setdefault(x, a.get("friendly_name") or "")
                    pessoas.append({
                        "entity_id": eid,
                        "nome": s.get("attributes", {}).get("friendly_name") or eid,
                        "tem_gps": s.get("attributes", {}).get("latitude") is not None,
                    })
                elif eid.startswith("zone."):
                    zonas.append({"entity_id": eid, "nome":
                                  s.get("attributes", {}).get("friendly_name") or eid})
                elif eid.startswith("device_tracker.") and not eid.startswith("device_tracker.bustracker_"):
                    eid_txt = eid.replace("device_tracker.", "")
                    if "bustracker" in eid_txt or "bus_tracker" in eid_txt:
                        continue
                    rastreadores.append({
                        "entity_id": eid,
                        "nome": s.get("attributes", {}).get("friendly_name") or eid_txt,
                        "tem_gps": s.get("attributes", {}).get("latitude") is not None,
                    })
            self._usuarios, self._fotos = usuarios, fotos
        except Exception as e:
            self.registrar(f"não consegui listar pessoas no HA: {e}", "warning")
        try:
            for dom in ha.servicos():
                if dom.get("domain") != "notify":
                    continue
                for srv in dom.get("services", {}):
                    servicos.add(srv)
                    if srv.startswith("mobile_app_"):
                        apelido = srv.replace("mobile_app_", "").replace("_", " ").title()
                        notificacoes.append({"servico": srv, "nome": apelido, "dono":
                                             donos.get(srv.replace("mobile_app_", ""), "")})
        except Exception as e:
            log.debug(f"serviços: {e}")
        self._zonas, self._servicos_notify = zonas, servicos
        self._cache_pessoas = (agora, (pessoas, rastreadores, notificacoes))
        return pessoas, rastreadores, notificacoes

    def foto_da_pessoa(self, pessoa):
        """Endereço, no HA, da foto de quem usa esta entidade de localização; "" se não há."""
        self.pessoas_ha(ttl=600)
        foto = self._fotos.get(pessoa.get("entidade")) or ""
        return foto if foto.startswith("/api/image/serve/") else ""

    def pessoa_do_usuario(self, usuario_id):
        """A pessoa do app que é este usuário do HA, pela entidade de localização; ou None."""
        self.pessoas_ha()
        ents = self._usuarios.get(usuario_id or "") or ()
        return next((p for p in self.cfg.get("pessoas", [])
                     if p.get("ativo", True) and p.get("entidade") in ents), None)

    def quem_abriu(self, usuario_id):
        """De quem é a tela: a pessoa deste usuário ou, se o app só tem uma pessoa, ela; ou None."""
        todas = self.cfg.get("pessoas", [])
        return self.pessoa_do_usuario(usuario_id) or (todas[0] if len(todas) == 1 else None)

    def dono_da_viagem(self, chave):
        """Id de quem faz (ou acabou de fazer) a viagem; None se não há viagem nem trajeto."""
        chave = str(chave)
        r = self.rastreios.get(chave) or (self.desfazer.get(chave) or {}).get("r")
        return r.get("pessoa_id") if r else (self._trajeto(chave) or {}).get("pessoa")

    def celular_existe(self, notify):
        """O serviço de notificação existe no HA? None se não deu para saber."""
        self.pessoas_ha()
        if not self._servicos_notify:
            return None
        return str(notify or "").replace("notify.", "") in self._servicos_notify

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
        modelos.talvez_treinar(previsoes.resumo(), agora, self._hora(agora))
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

    # ---------------------------------------------- viagens entre reinícios
    def guardar_viagens(self):
        """Grava as viagens em andamento e o que já foi avisado hoje."""
        with self.lock:
            d = {
                "rastreios": self.rastreios,
                "presenca": {k: {**p, "dt": p["dt"].isoformat()}
                             for k, p in self._presenca.items()},
                "encerradas": {k: {dt.isoformat(): ts for dt, ts in v.items()}
                               for k, v in self.encerradas.items()},
                "inicios": [[list(k), n] for k, n in self._inicios.items()],
                "avisos": [[list(k), ts] for k, ts in self.avisos.items()],
                "envios": self._envios,
                "pedidos_gps": self._pedidos_gps,
                "saidas_pe": self._saidas_pe,
                "limpezas": self._limpezas,
                "desfazer": self.desfazer,
                "feitos": self.feitos,
                # posições recentes: sem elas o embarque só seria percebido depois
                "fixes": self.fixes if self.rastreios or self._presenca or self.desfazer else {},
                "trilhas": self.trilhas if self.rastreios or self.desfazer else {},
            }
            txt = json.dumps(d, separators=(",", ":"))
            if txt == self._viagens_txt:
                return
        if store.salvar_viagens(f'{{"ts":{time.time()},"dados":{txt}}}'):
            self._viagens_txt = txt

    def retomar_viagens(self):
        """Volta ao ponto em que estava antes de um reinício ou atualização."""
        bruto = store.carregar_viagens()
        if not bruto:
            return
        try:
            d, idade = bruto["dados"], time.time() - bruto["ts"]
            quando = datetime.fromisoformat
            novo = {
                "rastreios": dict(d["rastreios"]),
                "_presenca": {k: {**p, "dt": quando(p["dt"])} for k, p in d["presenca"].items()},
                "encerradas": {k: {quando(dt): ts for dt, ts in v.items()}
                               for k, v in d["encerradas"].items()},
                "_inicios": {tuple(k): n for k, n in d["inicios"]},
                "avisos": {tuple(k): ts for k, ts in d["avisos"]},
                "_envios": dict(d["envios"]),
                "_limpezas": list(d["limpezas"]),
                "desfazer": dict(d.get("desfazer") or {}),
                "_pedidos_gps": dict(d.get("pedidos_gps") or {}),
                "feitos": dict(d.get("feitos") or {}),
                "_saidas_pe": {k: tuple(p) for k, p in (d.get("saidas_pe") or {}).items()},
                "fixes": {k: [viagem.Fix(*f) for f in v] for k, v in d["fixes"].items()},
                "trilhas": {k: [tuple(p) for p in v] for k, v in d["trilhas"].items()},
            }
        except Exception as e:
            self.registrar(f"viagens guardadas inválidas ({e}); começando do zero", "warning")
            return
        with self.lock:
            for campo, valor in novo.items():
                setattr(self, campo, valor)
            self._retomado_ts = time.time()
        for chave, r in list(self.rastreios.items()):
            if idade > RETOMAR_MAX_S:
                self.parar_rastreio(chave, "o app ficou desligado")   # só para tirar o cartão do celular
            else:
                self.registrar(f"Viagem retomada: linha {r['linha']}, "
                               + ("a bordo" if r.get("a_bordo") else
                                  "em outro transporte" if r.get("outro") else
                                  f"veículo {r['bus_id']}" if r["bus_id"] else "procurando ônibus"))

    # ------------------------------------------------- horário do trajeto
    def ocorrencia(self, t):
        """Horário do trajeto que vale agora: (datetime, minutos, ativa) ou None.

        Horários já resolvidos (chegou, parou, recusou) não contam mais.
        """
        aj = self.cfg["ajustes"]
        agora, margem = datetime.now(_tz(aj["fuso"])), float(aj.get("janela_saida_min", 30))
        oc = viagem.ocorrencia_atual(t, agora, margem, self.encerradas.get(str(t.get("id")), {}))
        if oc and oc[2]:
            return oc
        dt = self._segura_no_ponto(t, agora, margem)
        return (dt, (dt - agora).total_seconds() / 60, True) if dt else oc

    def _segura_no_ponto(self, t, agora, margem):
        """Horário que já acabou, mas segue valendo porque a pessoa espera no ponto; ou None."""
        r = self.rastreios.get(str(t.get("id"))) or {}
        np = r.get("no_ponto")
        if not np or r.get("a_bordo") or not r.get("horario") \
                or (np["saiu"] and time.time() - np["saiu"] >= SAIU_PONTO_S):
            return None
        return next((dt for dt, ini, fim in
                     viagem.ocorrencias(t, agora, margem, viagem.NO_PONTO_MAX_MIN)
                     if dt.timestamp() == r["horario"] and ini <= agora <= fim), None)

    def _anotar_no_ponto(self, pessoa, r, ponto, sit):
        """Atualiza `r["no_ponto"]`: onde a pessoa espera e quando se soube que ela saiu dali.

        Sem posição nova nada muda: parado, o iPhone fica muitos minutos sem mandar.
        """
        fixes = self.fixes.get(pessoa["id"]) or []
        if sit["ativa"] and sit["dt"]:
            r["horario"] = sit["dt"].timestamp()
        if not fixes or not ponto:
            return
        f, np, folga = fixes[-1], r.get("no_ponto"), min(fixes[-1].acc or 0, 50)
        # quem mora ou trabalha ao lado do ponto não está esperando
        fora = sit["local"] == "dentro" or not self.no_onibus.ler_gps(pessoa)
        d = geo.haversine((f.lat, f.lon), (np["lat"], np["lon"])) if np else None
        if np and not fora and d <= NO_PONTO_M + folga:
            np["saiu"] = None
            return
        desde = None if fora else avisos.chegou_ao_ponto(fixes, ponto, NO_PONTO_M)
        if desde and (not np or time.time() - desde >= OUTRO_PONTO_S):
            r["no_ponto"] = {"lat": ponto["lat"], "lon": ponto["lon"], "saiu": None}
        elif np and not np["saiu"] and (fora or d > SAIU_PONTO_M + folga):
            np["saiu"] = time.time()

    def _zona(self, t):
        """(lat, lon, raio, nome) do local de saída do trajeto, ou None."""
        ent = t.get("zona_saida")
        if not ent or t.get("tipo_horario") != "liberado":
            return None
        a = (ha.estado(ent) or {}).get("attributes") or {}
        lat, lon = viagem.numero(a.get("latitude")), viagem.numero(a.get("longitude"))
        if lat is None or lon is None:
            return None
        return lat, lon, viagem.numero(a.get("radius")) or 100.0, a.get("friendly_name") or ent

    def atualizar_presenca(self, t, pessoa):
        """Anota se a pessoa está no local de saída e quando saiu dele."""
        chave = str(t.get("id"))
        oc = self.ocorrencia(t)
        if not oc or not oc[2] or not t.get("zona_saida"):
            self._presenca.pop(chave, None)
            return
        zona = self._zona(t)
        if not zona:
            return            # HA reiniciando: vale o que já se sabia
        fixes = self.atualizar_gps(pessoa)
        p = self._presenca.get(chave)
        if not p or p["dt"] != oc[0]:
            p = self._presenca[chave] = {"dt": oc[0], "dentro": None, "saiu_ts": None}
        if not fixes:
            return
        dentro = viagem.na_zona(fixes[-1], zona)
        if dentro:
            p.update(dentro=True, saiu_ts=None)
            foi = f"foi|{chave}"           # o aviso do último ônibus olha isto mais tarde
            if fixes[-1].ts - self.feitos.get(foi, 0) > 600:
                self.feitos[foi] = fixes[-1].ts
        elif dentro is False:
            if p["dentro"]:
                p["saiu_ts"] = fixes[-1].ts
                self.registrar(f"{pessoa['nome']} saiu de {zona[3]}")
            p["dentro"] = False

    def situacao(self, t, pessoa):
        """O que vale agora para o trajeto.

        `ativa`: pode avisar. `livre`: a pessoa já pode ir para o ponto.
        `local`: "dentro"/"saiu"/"fora" do local de saída, ou None se não usa.
        """
        try:
            oc = self.ocorrencia(t)
        except Exception:
            oc = None
        sit = {"dt": None, "alvo_min": None, "ativa": False, "livre": False, "local": None}
        if not oc:
            return sit
        dt, alvo, ativa = oc
        margem = float(self.cfg["ajustes"].get("janela_saida_min", 30))
        sit.update(dt=dt, alvo_min=alvo, ativa=ativa, livre=alvo <= 0)
        if not t.get("zona_saida") or t.get("tipo_horario") != "liberado":
            return sit
        p = self._presenca.get(str(t.get("id")))
        if p and p["dt"] == dt and p["dentro"] is not None:
            if p["saiu_ts"]:
                sit.update(local="saiu", livre=True, alvo_min=min(alvo, 0))
            elif p["dentro"]:
                sit.update(local="dentro", ativa=ativa and alvo <= margem)
            else:
                sit.update(local="fora", ativa=False)    # hoje não foi para lá
        else:
            # sem GPS ou zona: vale só o relógio, com a janela normal
            sit["ativa"] = ativa and alvo <= margem and (alvo >= -viagem.LIVRE_DEPOIS_MIN
                                                         or self._esperando(t))
        return sit

    def _esperando(self, t):
        aj = self.cfg["ajustes"]
        return bool(self._segura_no_ponto(t, datetime.now(_tz(aj["fuso"])),
                                          float(aj.get("janela_saida_min", 30))))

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

    def _viagem_encerrada(self, t):
        """A viagem do horário que está valendo já foi resolvida?"""
        feitas = self.encerradas.get(str(t.get("id")))
        if not feitas:
            return False
        aj = self.cfg["ajustes"]
        agora = datetime.now(_tz(aj["fuso"]))
        abertas = [dt for dt, ini, fim in
                   viagem.ocorrencias(t, agora, float(aj.get("janela_saida_min", 30)))
                   if ini <= agora <= fim]
        return bool(abertas) and all(dt in feitas for dt in abertas)

    def _trajeto(self, trajeto_id):
        return next((t for t in self.cfg.get("trajetos", []) + self._avulsas()
                     if str(t.get("id")) == str(trajeto_id)), None)

    def _avulsas(self):
        """Trajetos que só existem durante a viagem, de quem disse na tela onde desce."""
        with self.lock:
            rs = list(self.rastreios.values()) + [v["r"] for v in self.desfazer.values()]
        return [r["avulsa"] for r in rs if r.get("avulsa")]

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
                if fixes and (lat, lon) == (fixes[-1].lat, fixes[-1].lon):
                    self._repetida[pessoa["id"]] = (time.time() - idade, lat, lon)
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
            if not m and (viagem.mesmo_rumo(fixes, trilha, em_veiculo)
                          or self._seguiu_do_ponto(t, b["id"], fixes[-1], trilha, its[b["cod_it"]][0])):
                m = 1.0
            if m and (melhor is None or m > melhor[0]):
                melhor = (m, b)
        if melhor:
            b = melhor[1]
            return {"linha": b["linha"], "bus_id": b["id"], "cod_it": b["cod_it"],
                    "destino": destino}
        # seguir o traçado sem ônibus junto não basta: van e carona fazem o mesmo caminho
        return None

    def _seguiu_do_ponto(self, t, bus_id, fix, trilha, rota):
        """A pessoa estava no ponto quando este ônibus passou e agora está longe
        dali, junto dele. Basta uma posição: no iPhone a segunda pode demorar 5 min.

        Se a cidade parou de atualizar o ônibus, vale ela ter seguido pela rota dele."""
        r = self.rastreios.get(str(t.get("id"))) or {}
        p = r.get("passou")
        if not p or p["bus_id"] != bus_id or not 0 < fix.ts - p["ts"] < 900:
            return False
        if provisorio.uma_posicao(fix, trilha, (p["lat"], p["lon"])):
            return True
        return bool(geo.haversine((fix.lat, fix.lon), (p["lat"], p["lon"])) >= 300
                    and (viagem.junto(trilha, fix) or viagem.onibus_sem_sinal(trilha, fix, rota)))

    def _filtro_em_paralelo(self, t, pessoa, r):
        """Roda o filtro de `embarque` ao lado das regras. Só grava e pede GPS: não decide nada."""
        fixes = self.atualizar_gps(pessoa)
        if not fixes:
            return
        agora = time.time()
        f = r.setdefault("filtro", embarque.novo())
        its = self._itinerarios_destino(t)[0]
        ativ = self.atividade_pessoa(pessoa)[0]
        with self.lock:
            f["ids"] = sorted(set(f["ids"]) | {b["id"] for b in self.onibus.values()
                                                if b.get("cod_it") in its})
            trilhas = {b: list(self.trilhas[b]) for b in f["ids"] if self.trilhas.get(b)}
            hist = self._atividades.setdefault(pessoa["id"], [])
            if not hist or hist[-1][1] != ativ:
                hist.append((agora, ativ))
                del hist[:-60]
            hist = list(hist)
        est = embarque.estimar(fixes, trilhas, hist)
        if embarque.anotar(f, fixes, trilhas, est, agora):
            self.registrar(f"Filtro (em teste): {pessoa['nome']} teria embarcado no veículo "
                           f"{est['bus']}, chance de {est['embarcou']:.0%}")
        if not r.get("a_bordo"):
            self.outro.conferir(pessoa, r, fixes, trilhas, hist)
        if not r.get("a_bordo") and not r.get("outro"):      # mesmo com o filtro certo: quem começa a viagem são as regras
            feitos = self._pedidos_gps.get(pessoa["id"]) or []
            duvida = r.get("espera_ate", 0) > agora and r.get("passou")
            if embarque.hora_de_conferir(duvida["desde"], feitos, agora) if duvida and "desde" in duvida \
                    else embarque.hora_de_pedir(fixes[-1], trilhas, feitos, agora):
                self._pedir_gps(pessoa, f)

    def _pedir_gps(self, pessoa, f):
        """Pede uma posição nova ao celular, sem nada aparecer nele.

        Não passa por `_notificar`: o servidor do HA não conta esse pedido na cota do dia. Só
        o app do HA entende; em outro serviço de notificação o texto apareceria.
        """
        servico = (pessoa.get("notify") or "").replace("notify.", "")
        if not servico.startswith("mobile_app_") or self.cfg["ajustes"].get("simulacao"):
            return
        agora = time.time()
        with self.lock:
            feitos = self._pedidos_gps.get(pessoa["id"]) or []
            self._pedidos_gps[pessoa["id"]] = [x for x in feitos if agora - x < 3600] + [agora]
        f["pedidos"].append([round(agora, 1), None])
        try:
            codigo = ha.chamar_servico("notify", servico, {"message": "request_location_update"})
            erro = f"HTTP {codigo}" if codigo and codigo >= 400 else ""
        except Exception as e:
            erro = str(e)
        self.registrar(f"Pedi a posição ao celular de {pessoa['nome']}"
                       + (f", mas falhou: {erro}" if erro else ""))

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
            r.pop("outro", None)
            r.update(a_bordo=True, bordo_ts=time.time(), linha=emb["linha"],
                     bus_id=emb["bus_id"], cod_it=emb["cod_it"], destino=pos,
                     destino_nome=d.get("nome") or "",
                     fix_visto=fixes[-1].ts if fixes else 0)
            d = self._diario(r)
            d["embarque"] = [r["bordo_ts"], emb["bus_id"], emb["linha"]]
            if emb["bus_id"] and r.get("ponto"):
                self._anotar_passagem(r, emb["bus_id"], emb["cod_it"], emb["linha"])
        self.registrar(f"{pessoa['nome']} embarcou na linha {emb['linha']} "
                       + (f"(veículo {emb['bus_id']})" if emb["bus_id"]
                          else "(pelo traçado, veículo não identificado)"))
        self._limpar_alerta(pessoa, r)

    def avaliar_trajetos(self):
        """Avisa e acompanha o ônibus de cada trajeto, só no horário dele."""
        ativos = {str(t.get("id")) for t in self.cfg.get("trajetos", []) + self._avulsas() if t.get("ativo", True)}
        for chave in [c for c in list(self.rastreios) if c not in ativos]:
            self.parar_rastreio(chave, "trajeto apagado ou desligado")
        for k in [k for k, ts in list(self.avisos.items()) if time.time() - ts > 6 * 3600]:
            self.avisos.pop(k, None)
        for t in self.cfg.get("trajetos", []):
            chave = str(t.get("id"))
            r = self.rastreios.get(chave)
            if chave not in ativos or (r and (r.get("a_bordo") or r.get("outro"))):
                continue   # a bordo ou em outro transporte: quem cuida é o tick do rastreio
            pessoa = self._pessoa(t.get("pessoa"))
            if not pessoa or not pessoa.get("ativo", True):
                self.parar_rastreio(chave, "pessoa desligada")
                continue
            try:
                self._avaliar(t, pessoa, chave, r)
            except Exception as e:
                log.exception("trajeto %s", chave)
                self.registrar(f"trajeto {chave}: {e}", "error")
        avisos.avaliar(self)

    def _avaliar(self, t, pessoa, chave, r):
        self.atualizar_presenca(t, pessoa)
        sit = self.situacao(t, pessoa)
        if not sit["ativa"] and (not r or not r["bus_id"]):
            # fora do horário não começa nada; o ônibus que já era acompanhado
            # segue até passar, e o embarque ainda pode ser confirmado
            if r and r.get("espera_ate", 0) <= time.time():
                self.parar_rastreio(chave, "saiu do ponto sem embarque confirmado"
                                    if (r.get("no_ponto") or {}).get("saiu")
                                    else "acabou o horário sem embarque confirmado")
            return
        if not r:
            emb = self.detectar_embarque(t, pessoa)
            if emb:
                self.marcar_embarque(t, pessoa, emb)
                return
        elif r.get("espera_ate", 0) > time.time() or self._saiu_no_onibus(pessoa, r):
            return
        info = self.calcular_trajeto(t)
        if not info:
            self.infos.pop(chave, None)
            return
        self.infos[chave] = {"ts": time.time(), "info": info}
        if info.get("chegou"):
            self.parar_rastreio(chave, "já estava no destino")
            self.encerrar_viagem(chave, f"{pessoa['nome']} já está no destino")
            return
        if info["perto_destino"] and not r:
            return            # sem encerrar: a pessoa ainda pode sair e precisar do ônibus
        if info.get("longe"):
            self.parar_rastreio(chave, "longe do ponto")
            return
        novo = self._onibus_novo(t, info, sit, r)
        if not r:
            r = self._comecar_cartao(pessoa, t, info, sit, novo)
            if not r:
                return
        self._anotar_no_ponto(pessoa, r, info.get("ponto"), sit)
        self._escolher_onibus(r, info, novo)
        self._mostrar_espera(pessoa, t, r, info, sit)

    def _onibus_novo(self, t, info, sit, r):
        """Ônibus que vale a pena começar a acompanhar agora, ou None."""
        bus = next((b for b in info["onibus"] if b["id"] == info.get("avisar_id")), None)
        if not bus or not sit["ativa"] or bus["id"] in (r or {}).get("pulados", []):
            return None
        p = (r or {}).get("passou")
        if p and p["bus_id"] == bus["id"] and time.time() - p["ts"] < JA_PASSOU_S:
            return None       # já esteve no ponto; a cidade pode estar repetindo a posição dele
        if info["tipo_horario"] == "chegar" and info["alvo_min"] - bus["chega_min"] > \
                float(self.cfg["ajustes"].get("janela_saida_min", 30)):
            return None       # chegaria cedo demais; um próximo deve servir melhor
        if r and r["alertas"] and sit["local"] == "dentro":
            return None       # já avisou e a pessoa não saiu: espera ela sair
        return bus

    def _avisar_saida(self):
        return float(self.cfg["ajustes"].get("avisar_saida_min", 5) or 0)

    @staticmethod
    def _sair_min(info, bus):
        """Minutos até sair para este ônibus, nunca antes de a pessoa ficar livre."""
        livre = max(info["alvo_min"] or 0, 0) if info["tipo_horario"] == "liberado" else 0
        return max(bus["sair_min"], livre)

    def _comecar_cartao(self, pessoa, t, info, sit, bus):
        """Abre o cartão da viagem se for a hora. Devolve o rastreio ou None."""
        if info["tipo_horario"] == "liberado":
            # antes da hora de ficar livre, só abre para dizer "saia em X min"
            if not sit["livre"] and (not bus or self._sair_min(info, bus) > self._avisar_saida()):
                return None
        elif not bus or (bus["sair_min"] > SAIR_ANTES_MIN and bus["dist_m"] >
                         float(self.cfg["ajustes"].get("limiar_aviso_m", 2500))):
            return None       # ainda está longe: não precisa acompanhar
        n = (str(t["id"]), sit["dt"].isoformat())
        if self._inicios.get(n, 0) >= CARTOES_POR_HORARIO:
            return None
        self._inicios[n] = self._inicios.get(n, 0) + 1
        while len(self._inicios) > 200:
            self._inicios.pop(next(iter(self._inicios)))
        d = info.get("destino") or {}
        pos = (d["lat"], d["lon"]) if d.get("lat") is not None and d.get("lon") is not None \
            else None
        self.iniciar_rastreio(pessoa["id"], info["linha"], None, trajeto_id=t["id"],
                              destino=pos, destino_nome=d.get("nome") or "")
        return self.rastreios.get(str(t["id"]))

    def _escolher_onibus(self, r, info, novo):
        """Mantém o ônibus acompanhado ou troca, se ele não serve mais."""
        atual = next((b for b in info["onibus"] if b["id"] == r["bus_id"]), None)
        if r["bus_id"] and not atual:
            return            # sumiu ou acabou de passar: o tick resolve
        if atual:
            self._acompanhar_ponto(r, atual["ponto"])
            # a posição da pessoa pode estar atrasada: só desiste com folga e
            # em duas leituras seguidas
            if novo and novo["id"] != atual["id"] and info.get("destino") \
                    and r.get("fase") in (None, "esperando") \
                    and atual["chega_min"] - novo["chega_min"] >= 5:
                self.registrar(f"A {novo['linha']} (veículo {novo['id']}) deve chegar antes; "
                               f"troquei a {atual['linha']}")
                self._usar_onibus(r, novo)
                return
            falta = r["ponto"]["tempo_min"] - atual["eta_min"]
            perdeu = falta > 3 and r["ponto"]["dist_m"] > NO_PONTO_M
            r["perdeu_n"] = r.get("perdeu_n", 0) + 1 if perdeu else 0
            if r["perdeu_n"] < 2:
                return
            self.registrar(f"Não dá mais tempo para o veículo {atual['id']} "
                           f"(linha {atual['linha']})")
            self._largar_onibus(r, pular=True)
            if novo and novo["id"] == atual["id"]:
                return
        if novo:
            self._usar_onibus(r, novo)

    def _usar_onibus(self, r, novo):
        with self.lock:
            r.update(bus_id=novo["id"], linha=novo["linha"], ponto=novo["ponto"],
                     bus_ts=time.time(), d0=novo["dist_m"], perdeu_n=0, sair=False,
                     avisou_chegou=False)
            r.pop("perdido", None)
        self.registrar(f"Acompanhando linha {novo['linha']} (veículo {novo['id']}): "
                       f"~{novo['eta_min']:.0f} min até {novo['ponto']['nome']}, "
                       f"previsão por {novo.get('fonte') or '?'}")

    def _acompanhar_ponto(self, r, novo):
        """O ponto do cartão é sempre o do mapa: quem decide trocar é `calcular_trajeto`."""
        velho = r["ponto"]
        if (velho["lat"], velho["lon"]) != (novo["lat"], novo["lon"]):
            self.registrar(f"Ponto mudou para {novo['nome']} ({_fmt_dist(novo['dist_m'])})")
            r.update(avisou_chegou=False, perdeu_n=0)
        r["ponto"] = novo

    def _largar_onibus(self, r, pular=False):
        with self.lock:
            if pular and r["bus_id"]:
                r["pulados"].append(r["bus_id"])
            r.update(bus_id=None, perdeu_n=0, sair=False)

    def _mostrar_espera(self, pessoa, t, r, info, sit):
        """Atualiza o cartão antes do embarque e manda o "saia agora"."""
        agora = time.time()
        bus = next((b for b in info["onibus"] if b["id"] == r["bus_id"]), None)
        if not bus:
            if r["bus_id"]:
                return
            if r["alertas"] and sit["local"] == "dentro":
                self._cartao(pessoa, r, "aguardando",
                             "Quando você sair, mostro o próximo ônibus.")
                return
            livre = agora + 60 * max(sit["alvo_min"] or 0, 0)
            prox = self.proxima_saida(t, info["ponto"], livre) if info.get("destino") else None
            perdido = r.get("perdido")
            if prox:
                txt = (f"Nenhum ônibus vindo agora. A {prox['linha']} costuma sair do terminal "
                       f"~{self._hhmm(prox['saida_ts'])} e passa ~{self._hhmm(prox['passa_ts'])}. "
                       f"Saia às {self._hhmm(max(prox['sair_ts'], agora))}.")
                self._cartao(pessoa, r, "procurando", txt, ref=prox["passa_ts"])
            elif perdido:
                self._cartao(pessoa, r, "procurando",
                             f"A {perdido['linha']} está sem sinal desde "
                             f"{self._hhmm(perdido['desde'])} e já pode ter passado. "
                             "Aviso quando aparecer outro.")
            else:
                self._cartao(pessoa, r, "procurando",
                             "Nenhum ônibus vindo agora. Aviso quando aparecer.")
            return

        ponto, eta = r["ponto"], bus["eta_min"]
        margem = float(self.cfg["ajustes"].get("margem_embarque_min", 2))
        pe, risco = ponto["tempo_min"], self._risco(ponto["tempo_min"], eta, margem)
        sair_min = eta - pe - margem
        desde = bus.get("sem_sinal")
        atraso = bus["atraso_min"] if desde else 0
        passa_ts = agora + (eta - atraso) * 60
        passa = f"{bus['linha']} passa ~{self._hhmm(passa_ts)}{{em}}" if not desde else \
            (f"{bus['linha']} sem sinal novo desde {self._hhmm(desde)}, "
             f"{'devia ter passado' if atraso >= 1 else 'deve passar'} "
             f"~{self._hhmm(passa_ts)}{{em}}")
        with self.lock:
            d = self._diario(r)
            diario.previsao(diario.onibus(d, bus["id"], bus["linha"], ponto["nome"]),
                            passa_ts, bus.get("fonte"))
            diario.sinal(d, desde)
        livre = max(info["alvo_min"] or 0, 0) if info["tipo_horario"] == "liberado" else 0
        sair_min = max(sair_min, livre)
        r["sair"] = sair_min <= (SAIR_VOLTA_MIN if r.get("sair") else SAIR_JA_MIN) and not livre
        ref, compara = passa_ts, avisos.comparar(info, bus, self._hhmm)
        som = r.get("fase") in (None, "procurando", "aguardando")
        k, alertar = (r["chave"], bus["id"], "saida"), False
        k_antes = (r["chave"], bus["id"], "preparar")
        if r.get("fase") == "chegando" and ponto["dist_m"] <= NO_PONTO_M:
            return                # já tocou; o próximo passo é passar no ponto
        if ponto["dist_m"] <= NO_PONTO_M:
            fase, txt = "ponto", f"Você está no ponto. {passa}."
        elif risco == "perdeu":
            fase, txt = "correr", f"{passa} e o ponto está a {pe:.0f} min a pé. Corra!"
        elif sit["local"] == "saiu":
            fase = "indo"
            txt = f"{passa}, {ponto['nome']} a {pe:.0f} min a pé. " + \
                  ("Dá tempo." if risco == "ok" else "Corra!")
        elif r["sair"]:
            fase, txt = "sair", f"Saia agora. {passa}, {pe:.0f} min a pé até {ponto['nome']}."
            espera = float(self.cfg["ajustes"].get("cooldown_min", 45)) * 60
            alertar = (sair_min <= SAIR_JA_MIN and r["alertas"] < ALERTAS_POR_HORARIO
                       and agora - self.avisos.get(k, 0) >= espera)
            # o "saia em X min" acabou de tocar: este só troca o texto
            som = alertar and agora - self.avisos.get(k_antes, 0) > 60
        elif sair_min <= self._avisar_saida():
            fase, ref = "preparar", agora + sair_min * 60
            sai = f"Saia às {self._hhmm(ref)}{{em}} para pegar a {bus['linha']}"
            txt = (f"{sai}. {passa.replace('{em}', '')}" if desde else
                   f"{sai}, que passa ~{self._hhmm(passa_ts)}") + \
                f". São {pe:.0f} min a pé até {ponto['nome']}."
            som = k_antes not in self.avisos and k not in self.avisos
        else:
            fase = "esperando"
            txt = (f"{passa}. Saia às {self._hhmm(agora + sair_min * 60)}, "
                   f"{pe:.0f} min a pé até {ponto['nome']}.")
        if compara and fase in ("esperando", "preparar", "sair"):
            txt += f" {compara}"
        ok = self._cartao(pessoa, r, fase, txt, ref=ref, som=som, cor=_cor_risco(risco),
                          sinal=(2 if atraso >= 1 else 1) if desde else 0)
        if fase == "preparar" and ok:
            self.avisos.setdefault(k_antes, agora)
        if alertar and ok is not None:
            self.avisos[k] = agora
            r["alertas"] += 1
            self.registrar(f"Saída sugerida a {pessoa['nome']}: {r.get('texto')}")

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
        """True se enviou, False se não é para enviar, None se vale tentar de novo.

        Depois de `TENTAR_ENVIO_S` só com falhas devolve False, para um celular mal
        configurado não ser tentado para sempre.
        """
        servico = (pessoa.get("notify") or "").replace("notify.", "")
        if not servico:
            self.registrar(f"{pessoa['nome']} sem serviço de notificação configurado", "warning")
            return False
        dados = {"title": titulo, "message": mensagem}
        dados_extra = dict(extra or {})
        # tocar na notificação abre o painel do App (já na aba do mapa)
        ing = ha.painel_url()
        if ing:
            dados_extra.setdefault("clickAction", ing)     # Android
            dados_extra.setdefault("url", ing)             # iOS
        if dados_extra:
            dados["data"] = dados_extra
        if self.cfg["ajustes"].get("simulacao"):
            self.registrar(f"Aviso não enviado a {pessoa['nome']} ← {titulo} · {mensagem}")
            return True
        if not self._dentro_da_cota(pessoa, essencial):
            return False
        try:
            codigo = ha.chamar_servico("notify", servico, dados)
            erro = f"HTTP {codigo}" if codigo and codigo >= 400 else ""
        except Exception as e:
            erro = str(e)
        if not erro:
            self._falha_ts.pop(pessoa["id"], None)
            return True
        with self.lock:
            self._envios[pessoa["id"]][1] -= 1
        if pessoa["id"] not in self._falha_ts:
            self._falha_ts[pessoa["id"]] = time.time()
            self.registrar(f"falha ao notificar {pessoa['nome']}: {erro}. Vou tentar de novo",
                           "warning")
        return None if time.time() - self._falha_ts[pessoa["id"]] < TENTAR_ENVIO_S else False

    def _pessoa(self, pessoa_id):
        return next((p for p in self.cfg.get("pessoas", []) if p["id"] == pessoa_id), None)

    def enviar_saida(self, info, bus):
        """Aviso de teste do trajeto (botão "Testar aviso")."""
        pessoa = self._pessoa(info["pessoa_id"])
        if not pessoa:
            return
        eta = bus.get("eta_min")
        eta_txt = f"~{eta:.0f} min" if eta is not None else "horário incerto"
        caminhada = info["ponto"]["tempo_min"]
        if bus.get("risco") == "perdeu":
            titulo = f"Pode perder a linha {info['linha']}"
            msg = (f"Ônibus em {eta_txt} e você a ~{caminhada:.0f} min a pé. "
                   "Corra ou pegue o próximo.")
        else:
            titulo = f"Sai agora para pegar a linha {info['linha']}"
            msg = f"Ônibus em {eta_txt} · ~{caminhada:.0f} min a pé até {info['ponto']['nome']}."
        ok = self._alerta(pessoa, info["id"], titulo, msg, "mdi:walk",
                          _cor_risco(bus.get("risco")),
                          {"action": f"RECUSAR|{info['pessoa_id']}|{info['linha']}|{bus['id']}|"
                                     f"{info['id']}", "title": "Agora não"})
        if ok:
            self.registrar(f"Saída sugerida a {info['pessoa']}: linha {info['linha']} · {msg}")
        return ok

    def _alerta(self, pessoa, chave, titulo, msg, icone, cor, acao, r=None, essencial=False):
        """Notificação que toca. Uma por trajeto: a nova substitui a anterior.

        Separada do cartão porque o aviso de descer continua na tela depois da viagem.
        """
        ok = self._notificar(pessoa, titulo, msg, {
            "tag": f"onibus_alerta_{chave}",
            "group": f"onibus_{chave}",
            "channel": "Bus Tracker",
            "color": cor,
            "notification_icon": icone,
            "push": {"interruption-level": "time-sensitive"},
            "actions": [acao],
        }, essencial=essencial)
        if r is not None and ok:
            r["alerta"] = True
            diario.aviso(self._diario(r), f"{titulo}: {msg}", True)
        return ok

    def _limpar_alerta(self, pessoa, r):
        if r.pop("alerta", None):
            self.limpar(pessoa, f"onibus_alerta_{r['chave']}")

    def _cartao(self, pessoa, r, fase, texto, ref=None, som=None, cor="#FFB300", sinal=0,
                acoes=None):
        """Cartão único da viagem, da espera até descer.

        É uma notificação comum, trocada pela tag. Live Activity não serve: no iPhone
        ela pode não aparecer ou congelar, sem erro nenhum aqui (home-assistant/iOS
        #6332 e #6455).

        Só reenvia quando a fase ou o ônibus mudam, ou quando a previsão (`ref`,
        ts) ou o sinal do ônibus mudaram e já passou a cadência. `{em}` no texto vira
        " (em X min)" e faz a contagem andar. Devolve o mesmo que `_notificar`.
        """
        agora = time.time()
        falta = max(0, round((ref - agora) / 60)) if ref and "{em}" in texto else None
        texto = texto.replace("{em}", f" (em {falta} min)" if falta else "")
        onde = (r.get("ponto") or {}).get("nome")
        # esperando no ponto há muito tempo: só toca quando o ônibus chega
        longa = not r.get("a_bordo") and agora - r.get("horario", agora) > viagem.LIVRE_DEPOIS_MIN * 60
        igual = (r.get("fase"), r.get("cartao_bus"), r.get("cartao_ponto")) == \
            (fase, r["bus_id"], onde)
        if igual:
            if ref is None or r.get("ref") is None:
                mudou = ref != r.get("ref")
            else:
                mudou = abs(ref - r["ref"]) >= MUDOU_S
            mudou = mudou or sinal != r.get("cartao_sinal", 0)
            if falta is not None and r.get("falta") is not None:
                mudou = mudou or r["falta"] - falta >= (2 if falta <= 10 else 5)
            cadencia = float(self.cfg["ajustes"].get("atualizacao_rastreio_s", 90))
            if longa:
                cadencia = max(cadencia, CADENCIA_PONTO_S)
            if not mudou or agora - r["ultimo_push"] < cadencia:
                return False
        if som is None:
            som = not r.get("fase")
        if longa and fase not in ("chegando", "pergunta", "passou"):
            som = False
        antes = {k: r.get(k) for k in ("fase", "cartao_bus", "cartao_ponto", "ref",
                                          "ultimo_push", "cartao_sinal", "falta")}
        r.update(fase=fase, cartao_bus=r["bus_id"], cartao_ponto=onde, ref=ref,
                 ultimo_push=agora, texto=texto, cartao_sinal=sinal, falta=falta)
        dados = {
            "tag": f"onibus_viagem_{r['chave']}",
            "group": f"onibus_{r['chave']}",
            "channel": "Bus Tracker",
            "alert_once": not som,             # Android
            "sticky": True,                    # Android: mantém ao tocar
            "notification_icon": "mdi:walk" if fase in ("preparar", "sair", "indo", "correr") else
                                 "mdi:car" if fase == "outro" else "mdi:bus",
            "notification_icon_color": cor,    # iOS
            "color": cor,                      # Android
            "actions": [{"action": a, "title": n} for a, n in
                        acoes or [(f"PARAR|{r['chave']}", "Parar")]],
        }
        dados["push"] = {"interruption-level": "time-sensitive"} if som else \
            {"interruption-level": "passive", "sound": "none"}
        ok = self._notificar(pessoa, f"Ônibus para {self._curto(r.get('destino_nome'))}",
                             texto, dados)
        if ok is None:
            r.update(antes)       # não chegou: tenta de novo na próxima volta
        elif ok:
            diario.aviso(self._diario(r), texto, som)
        return ok

    @staticmethod
    def _curto(nome, n=28):
        nome = str(nome or "o destino").split(" (")[0].strip().title()
        return nome if len(nome) <= n else nome[:n - 1].rstrip() + "…"

    def push_destino(self, pessoa, r):
        """Aviso para descer. Continua na tela depois que a viagem termina."""
        ok = self._alerta(pessoa, r["chave"], "🏁 Chegando ao destino",
                          f"Desça em {r.get('destino_nome') or 'seu destino'}.",
                          "mdi:flag-checkered", "#22c55e",
                          {"action": f"DESCI|{r['chave']}", "title": "Já desci"}, r=r, essencial=True)
        if ok is not None:
            r.pop("alerta", None)       # não limpar: este aviso fica na tela
        return ok

    _ATIVIDADE_VEICULO = ("automotive", "in_vehicle", "driving")

    def sensor_do_celular(self, pessoa, qual):
        """`sensor.<celular>_<qual>` do celular da pessoa, ou "" se não dá para saber."""
        base = (pessoa.get("entidade") or "").strip()
        if base.startswith("person."):
            # a pessoa do HA aponta para o celular que está valendo
            base = str(((ha.estado(base) or {}).get("attributes") or {}).get("source") or "")
        return f"sensor.{base.split('.', 1)[1]}_{qual}" if base.startswith("device_tracker.") else ""

    def atividade_pessoa(self, pessoa):
        """Estado do sensor de atividade do HA (derivado do acelerômetro).

        Usa `atividade` da pessoa se informado; senão tenta `sensor.<base>_activity`
        a partir do device_tracker. Devolve (estado, entidade) — estado "" se não
        houver sensor.
        """
        ent = (pessoa.get("atividade") or "").strip() or self.sensor_do_celular(pessoa, "activity")
        if not ent:
            return "", ""
        st = ha.estado(ent) or {}
        estado = str(st.get("state") or "").lower().replace(" ", "_")
        return ("" if estado in ("unknown", "unavailable", "none") else estado), ent

    def limpar(self, pessoa, *tags):
        for tag in tags:
            if self._notificar(pessoa, "", "clear_notification", {"tag": tag},
                               essencial=True) is None:
                self._limpezas.append([pessoa["id"], tag, time.time()])

    def _refazer_limpezas(self):
        """Tira do celular os cartões que não deu para tirar com o HA fora do ar."""
        pendentes, self._limpezas = self._limpezas, []
        for pessoa_id, tag, ts in pendentes:
            pessoa = self._pessoa(pessoa_id)
            chave = tag.rsplit("_", 1)[-1]
            em_uso = chave in self.rastreios or chave in self.desfazer
            if pessoa and not em_uso and time.time() - ts < RETOMAR_MAX_S:
                self.limpar(pessoa, tag)

    # -------------------------------------------------------------- rastreio
    def iniciar_rastreio(self, pessoa_id, sigla, bus_id, trajeto_id, destino=None,
                         destino_nome="", a_bordo=False):
        """Começa a viagem de um trajeto. Sem `bus_id`, ainda procura o ônibus."""
        pessoa = self._pessoa(pessoa_id)
        chave = str(trajeto_id)
        with self.lock:
            if not pessoa or chave in self.rastreios:
                return
            self.rastreios[chave] = {
                "chave": chave,
                "pessoa_id": pessoa_id,
                "trajeto_id": trajeto_id,
                "linha": sigla,
                "bus_id": str(bus_id) if bus_id else None,
                "inicio": time.time(),
                "bus_ts": time.time(),
                "ultimo_push": 0.0,
                "d0": 0,
                "ponto": None,
                "destino": destino,
                "destino_nome": destino_nome,
                "a_bordo": bool(a_bordo),
                "alertas": 0,        # "saia agora" já enviados
                "pulados": [],       # ônibus que não serviram neste horário
                "diario": diario.nova(pessoa["nome"], trajeto_id, destino_nome),
            }
        self.registrar(f"Viagem iniciada: {pessoa['nome']} → {destino_nome or 'sem destino'}")

    def _diario(self, r):
        """Diário da viagem (as iniciadas numa versão antiga não tinham)."""
        if "diario" not in r:
            nome = (self._pessoa(r.get("pessoa_id")) or {}).get("nome", "")
            r["diario"] = diario.nova(nome, r.get("trajeto_id"), r.get("destino_nome"))
        return r["diario"]

    def _anotar_passagem(self, r, bus_id, cod_it, linha):
        """Guarda no diário a hora em que o ônibus passou de verdade no ponto."""
        try:
            rota = api.rota_do_itinerario(cod_it)
        except Exception:
            rota = None
        with self.lock:
            trilha = list(self.trilhas.get(bus_id) or [])
            b = diario.onibus(self._diario(r), bus_id, linha, r["ponto"]["nome"])
        if rota and trilha and not b["passou"]:
            s_p = rota.projetar((r["ponto"]["lat"], r["ponto"]["lon"]))[0]
            b["passou"] = diario.passagem(trilha, rota, s_p)

    def parar_rastreio(self, chave, motivo="encerrada", manter_cartao=False):
        """Encerra o rastreio e tira o cartão e o alerta do celular, sem avisar.

        O aviso para descer fica na tela. A viagem vai para o diário com o `motivo`.
        """
        with self.lock:
            r = self.rastreios.pop(str(chave), None)
        if not r:
            return False
        self.no_onibus.terminou(r)
        pessoa = self._pessoa(r.get("pessoa_id"))
        self.outro.terminou(pessoa, r)
        if pessoa:
            self._limpar_alerta(pessoa, r)
            if r.get("fase") and not manter_cartao:
                self.limpar(pessoa, f"onibus_viagem_{r['chave']}")
        diario.fechar(self._diario(r), motivo)
        if r.get("filtro"):
            embarque.fechar(r["filtro"], r, motivo)
        self.registrar(f"Rastreio encerrado: {chave} (linha {r['linha']}), {motivo}")
        return True

    def parar_pelo_usuario(self, chave):
        """Botão "Parar": encerra e não recomeça neste horário."""
        r = self.rastreios.get(str(chave))
        ok = self.parar_rastreio(chave, "parada por você")
        self.encerrar_viagem((r or {}).get("trajeto_id") or chave, "parado por você")
        return ok

    def tick_rastreios(self):
        """Atualiza os rastreios: espera, a bordo e destino."""
        if self._limpezas:
            self._refazer_limpezas()
        for chave, v in list(self.desfazer.items()):
            if time.time() > v["ate"]:
                self.confirmar_descida(chave)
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
            self.parar_rastreio(chave, "trajeto ou pessoa apagados")
            return
        try:
            self._filtro_em_paralelo(t, pessoa, r)
        except Exception as e:        # em teste: não pode atrapalhar a viagem
            if not r.get("filtro_erro"):
                r["filtro_erro"] = True
                log.exception("filtro de embarque")
                self.registrar(f"filtro de embarque: {e}", "error")
        if r.get("a_bordo"):
            self._tick_a_bordo(pessoa, r)
            return
        emb = self.detectar_embarque(t, pessoa)
        if emb:
            self.marcar_embarque(t, pessoa, emb)
            self._tick_a_bordo(pessoa, r)
            return
        if r.get("outro"):
            self.outro.tick(pessoa, t, r)
            return
        if r.get("ponto") and not r.get("passou"):
            with self.lock:
                saiu = (self._presenca.get(chave) or {}).get("saiu_ts") or 0
                diario.no_ponto(self._diario(r), r["ponto"]["nome"], avisos.chegou_ao_ponto(
                    self.fixes.get(pessoa["id"]) or [], r["ponto"], NO_PONTO_M, saiu))
        if not r["bus_id"]:
            p = r.get("passou")
            if p and r.get("espera_ate", 0) > time.time() and self._nao_embarcou(pessoa, r):
                return
            if p and r.get("espera_ate", 0) > time.time() and \
                    time.time() - p.get("desde", p["ts"] + 60) >= PERGUNTAR_S and \
                    (r.get("fase") == "pergunta" or r.get("perguntas", 0) < PERGUNTAS_COM_SOM):
                if r.get("fase") != "pergunta":
                    r["perguntas"] = r.get("perguntas", 0) + 1
                self._perguntar_embarque(pessoa, r, som=True)
            return            # procurando: quem escolhe o ônibus é avaliar_trajetos
        if time.time() - r["bus_ts"] > RASTREIO_MAX_MIN * 60:
            self.registrar(f"Veículo {r['bus_id']} demorou demais ({RASTREIO_MAX_MIN} min)")
            self._largar_onibus(r, pular=True)
            return
        with self.lock:
            bus = dict(self.onibus.get(r["bus_id"]) or {}) or None
        if not bus:
            if time.time() - self._retomado_ts < SUMIDO_S:
                return        # acabou de reiniciar: espera o ônibus voltar ao mapa
            self.registrar(f"Veículo {r['bus_id']} saiu do mapa")
            self._largar_onibus(r)
            return
        try:
            rota = api.rota_do_itinerario(bus["cod_it"])
        except Exception:
            rota = None
        if not rota or bus.get("s") is None:
            return
        ponto = r["ponto"]
        s_p = desvios.onde_para(voltas.chave(bus["linha"], bus["cod_it"]), rota, (ponto["lat"], ponto["lon"]))
        if bus.get("acesso") and bus["s"] > s_p + PASSOU_M:
            self.registrar(f"Veículo {bus['id']} entra na rota depois do ponto")
            self._largar_onibus(r)
            return
        if self._saiu_no_onibus(pessoa, r):
            return
        falta = self._falta_m(bus, s_p)
        pos = self.posicao(pessoa.get("entidade"))
        perto = not pos or geo.haversine(pos, (ponto["lat"], ponto["lon"])) <= 300
        fixes = self.fixes.get(pessoa["id"]) or []
        if falta <= -PASSOU_M:
            # passou do ponto. Se a pessoa estava lá, deve ter embarcado: segura
            # o próximo aviso até o GPS do celular confirmar
            if perto:
                self._embarque_provisorio(pessoa, r, bus, time.time() - 60)
            else:
                self._anotar_passagem(r, bus["id"], bus["cod_it"], bus["linha"])
                self._largar_onibus(r)
        elif abs(falta) <= PASSOU_M and bus["s"] >= tempos.TERMINAL_M and fixes \
                and provisorio.no_ponto(fixes[-1], (ponto["lat"], ponto["lon"])):
            # chegou ao ponto com a pessoa lá: não espera a cidade mostrar que ele já saiu
            self._embarque_provisorio(pessoa, r, bus, time.time())
        elif falta <= CHEGADA_M and perto and not r.get("avisou_chegou"):
            ok = self._cartao(pessoa, r, "chegando", f"A {bus['linha']} está chegando ao "
                              f"ponto, a {_fmt_dist(max(falta, 0))}.", som=True)
            r["avisou_chegou"] = ok is not None
        elif self._sem_sinal(bus) and \
                self._eta(bus, s_p, ponto.get("cod"))[0] < -SEM_SINAL_FOLGA_MIN:
            self.registrar(f"Veículo {bus['id']} sem sinal desde "
                           f"{self._hhmm(bus['pos_ts'])} e já devia ter passado")
            r["perdido"] = {"linha": bus["linha"], "desde": bus["pos_ts"]}
            self._largar_onibus(r)

    def _embarque_provisorio(self, pessoa, r, bus, ts):
        """O ônibus chegou ao ponto com a pessoa nele: assume que ela subiu, até confirmar ou desfazer.

        `ts`: desde quando uma posição do celular já pode ser de dentro do ônibus.
        """
        ponto, agora = r["ponto"], time.time()
        som = not r.get("avisou_chegou") and agora - ts < 5       # o "está chegando" não chegou a tocar
        self._anotar_passagem(r, bus["id"], bus["cod_it"], bus["linha"])
        self._largar_onibus(r)
        with self.lock:
            r["espera_ate"] = agora + ESPERA_EMBARQUE_S
            r["passou"] = {"bus_id": bus["id"], "ts": ts, "desde": agora,
                           "lat": ponto["lat"], "lon": ponto["lon"],
                           "linha": bus["linha"], "cod_it": bus["cod_it"]}
        self.registrar(f"A {bus['linha']} (veículo {bus['id']}) chegou ao ponto de {pessoa['nome']}: "
                       "embarque provisório")
        self._perguntar_embarque(pessoa, r, som=som, assumido=True)

    def _saiu_no_onibus(self, pessoa, r):
        """A pessoa deixou o ponto em ritmo de veículo com o ônibus quase nele? Começa o provisório.

        A posição da cidade atrasa: o celular pode mostrar a saída antes do ônibus.
        """
        ponto = r.get("ponto")
        if not r.get("bus_id") or not ponto or r.get("a_bordo") or r.get("outro"):
            return False
        fixes, pos = self.atualizar_gps(pessoa), (ponto["lat"], ponto["lon"])
        with self.lock:
            bus = dict(self.onibus.get(r["bus_id"]) or {})
        if not fixes or provisorio.no_ponto(fixes[-1], pos) or bus.get("s") is None:
            return False
        try:
            rota = api.rota_do_itinerario(bus["cod_it"])
        except Exception:
            rota = None
        if not rota or not provisorio.saiu_em_veiculo(
                fixes, pos, rota, time.time(), self._repetida.get(pessoa["id"])):
            return False
        s_p = desvios.onde_para(voltas.chave(bus["linha"], bus["cod_it"]), rota, pos)
        if self._falta_m(bus, s_p) > PASSOU_M and \
                self._eta(bus, s_p, ponto.get("cod"))[0] > provisorio.SAIU_MIN_ONIBUS:
            return False
        # a posição que mostrou a saída já é de dentro do ônibus
        self._embarque_provisorio(pessoa, r, bus, fixes[-1].ts - 1)
        return True

    def _nao_embarcou(self, pessoa, r):
        """Desfaz o provisório se o GPS provar que ela não está no ônibus."""
        p, f = r["passou"], r.get("filtro") or {}
        with self.lock:
            trilha = list(self.trilhas.get(p["bus_id"]) or [])
        # a mesma posição só vale como nova se for a resposta a um pedido
        _, idade = self.posicao_com_idade(pessoa.get("entidade"))
        lida = None if idade is None else time.time() - idade
        pedido = (f.get("pedidos") or [[None]])[-1][0]
        motivo = provisorio.nao_embarcou(self.fixes.get(pessoa["id"]) or [], trilha, p,
                                         lida if lida and pedido and lida >= pedido - 2 else None)
        if not motivo:
            return False
        self.registrar(f"{pessoa['nome']} {motivo}: não pegou a {p['linha']}; procurando o próximo")
        with self.lock:
            r["pulados"].append(p["bus_id"])
            r.update(espera_ate=0, passou=None)
        return True

    def _perguntar_embarque(self, pessoa, r, som=False, assumido=False):
        """"Você pegou?" no cartão. Responder é opcional: o GPS continua valendo."""
        k, linha = r["chave"], r["passou"]["linha"]
        self._cartao(pessoa, r, "passou" if assumido else "pergunta",
                     f"A {linha} chegou ao ponto. Você deve estar nela, confirmando pelo GPS." if assumido else
                     f"A {linha} passou no ponto. Você pegou? Toque para responder.", som=som,
                     acoes=[(f"PEGUEI|{k}", "Peguei"), (f"NAOPEGUEI|{k}", "Não peguei")])

    def responder_embarque(self, chave, pegou):
        """Resposta da pessoa à pergunta do cartão."""
        r = self.rastreios.get(str(chave))
        p = (r or {}).get("passou")
        if not p or r.get("a_bordo") or r["bus_id"]:
            return            # resposta atrasada: a viagem já seguiu
        r.setdefault("filtro", embarque.novo())["respostas"].append(
            [round(time.time()), bool(pegou), p["bus_id"]])
        pessoa, t = self._pessoa(r["pessoa_id"]), self._trajeto(r["trajeto_id"])
        if not pessoa or not t:
            return
        if pegou:
            self.registrar(f"{pessoa['nome']} confirmou que pegou a {p['linha']}")
            self.marcar_embarque(t, pessoa, {
                "linha": p["linha"], "bus_id": p["bus_id"], "cod_it": p["cod_it"],
                "destino": self._itinerarios_destino(t)[1]})
        else:
            self.registrar(f"{pessoa['nome']} não pegou a {p['linha']}; procurando o próximo")
            with self.lock:
                r["pulados"].append(p["bus_id"])
                r.update(espera_ate=0, passou=None)

    def responder_desceu(self, chave, no_celular=False):
        """Botão "Já desci": encerra a viagem ou, se ela já acabou, anota a hora real.

        A viagem fica guardada por `VOLTAR_S`, para quem tocou sem querer. A notificação
        não tem como perguntar antes: com `no_celular`, o cartão dela vira o de voltar.
        """
        r = self.rastreios.get(str(chave))
        if not r:
            diario.desceu(chave)
            return
        chave, tid, agora = str(chave), str(r["trajeto_id"]), time.time()
        self._diario(r)
        copia, antes = copy.deepcopy(r), set(self.encerradas.get(tid, {}))
        r["diario"]["desceu"] = agora
        ate = agora + VOLTAR_S
        pessoa = self._pessoa(r.get("pessoa_id"))
        no_celular = bool(no_celular and pessoa and r.get("a_bordo") and self._notificar(
            pessoa, f"Viagem da {r['linha']} encerrada",
            f"Tocou sem querer? Dá para voltar até {self._hhmm(ate)}.",
            {"tag": f"onibus_viagem_{chave}", "group": f"onibus_{chave}", "channel": "Bus Tracker",
             "alert_once": True, "timeout": VOLTAR_S, "notification_icon": "mdi:bus",
             "push": {"interruption-level": "passive", "sound": "none"},
             "actions": [{"action": f"VOLTAR|{chave}", "title": "Voltar à viagem"}]},
            essencial=True))
        self.parar_rastreio(chave, "você avisou que desceu", manter_cartao=no_celular)
        self.encerrar_viagem(tid, "você avisou que desceu")
        if copia.get("a_bordo"):
            novas = [dt.isoformat() for dt in self.encerradas.get(tid, {}) if dt not in antes]
            with self.lock:
                self.desfazer[chave] = {"r": copia, "ts": agora, "ate": ate, "horarios": novas,
                                        "no_celular": no_celular}

    def confirmar_descida(self, chave):
        """Desceu mesmo, ou passou o tempo de voltar: esquece a viagem guardada."""
        with self.lock:
            v = self.desfazer.pop(str(chave), None)
        pessoa = v and self._pessoa(v["r"].get("pessoa_id"))
        if pessoa and v["no_celular"] and str(chave) not in self.rastreios:
            self.limpar(pessoa, f"onibus_viagem_{chave}")

    def voltar_viagem(self, chave):
        """Botão "Voltar à viagem": continua a bordo, como se o "Já desci" não existisse."""
        chave = str(chave)
        v = self.desfazer.get(chave)
        if not v or time.time() > v["ate"] or chave in self.rastreios \
                or not self._trajeto(v["r"]["trajeto_id"]):
            self.registrar(f"Não dá mais para voltar à viagem {chave}")
            return False
        r = v["r"]
        r.pop("alerta", None)                   # já saiu do celular
        r.update(fase="voltou", fora=0)         # refaz o cartão na próxima volta, sem som
        diario.reabrir(r["diario"])
        embarque.reabrir(r)
        feitas = self.encerradas.get(str(r["trajeto_id"]), {})
        for h in v["horarios"]:
            feitas.pop(datetime.fromisoformat(h), None)
        with self.lock:
            self.desfazer.pop(chave, None)
            self.rastreios[chave] = r
        self.registrar(f"Viagem retomada por você: linha {r['linha']}, a bordo")
        return True

    def _tick_a_bordo(self, pessoa, r):
        """Dentro do ônibus: mostra quanto falta e avisa a hora de descer.

        A chegada vale pela posição da pessoa ou pela do ônibus em que ela está,
        o que vier primeiro: o GPS do celular pode levar minutos para atualizar.
        """
        chave = r["chave"]
        agora = time.time()
        aj = self.cfg["ajustes"]
        if agora - r["bordo_ts"] > BORDO_MAX_MIN * 60:
            self.encerrar_viagem(r["trajeto_id"], "viagem longa demais")
            self.parar_rastreio(chave, "viagem longa demais")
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

        # a cidade às vezes repete a mesma posição por muitos minutos: aí quem
        # vale é o celular, até o ônibus voltar a se mexer no mapa
        desde = viagem.parado_desde(trilha)
        if r.get("sem_sinal") is not None and r["sem_sinal"] != desde:
            r["sem_sinal"] = None
        if fixes and r.get("sem_sinal") is None and viagem.onibus_sem_sinal(trilha, fixes[-1], rota):
            r["sem_sinal"] = desde
            r["fora"] = 0
            self.registrar(f"Ônibus {r['bus_id']} sem sinal novo; seguindo pelo celular de "
                           f"{pessoa['nome']}")
        sem_sinal = r.get("sem_sinal") is not None
        diario.sinal(self._diario(r), r.get("sem_sinal"))
        if sem_sinal:
            bus = None

        s = bus.get("s") if bus else None
        vel = max((bus or {}).get("vel_kmh") or 0.0, vel_min)
        off, idade_min = None, 0.0
        if s is None and rota and fixes:
            s, off = rota.projetar((fixes[-1].lat, fixes[-1].lon))
            idade_min = max(0.0, agora - fixes[-1].ts) / 60
            if off > 500:
                s = None
        s_ts = agora
        if bus and s is not None and rota and fixes:
            # o ônibus chega a cada 30 s, mas repete posição: vale quem está mais à frente
            s_cel = viagem.posicao_mais_nova(s, bus.get("pos_ts") or agora,
                                             (bus["lat"], bus["lon"]), fixes[-1], rota)
            if s_cel is not None:
                s, s_ts = s_cel, fixes[-1].ts
                idade_min = max(0.0, agora - s_ts) / 60
        elif idade_min:
            s_ts = fixes[-1].ts
        restante = max(0.0, s_dest - s) if s is not None and s_dest is not None else None
        if s is not None:
            r["s_bordo"] = s      # onde a pessoa está na rota, para a tela
            if r.get("bordo_s") is None:
                r["bordo_s"], r["bordo_s_ts"] = s, s_ts
        r["bordo_pos"] = self._pos_a_bordo(bus, rota, s, fixes) or r.get("bordo_pos")

        if dest and raio > 0:
            if "dest_0" not in r:
                r["dest_0"] = geo.haversine((fixes[-1].lat, fixes[-1].lon), dest) if fixes else 1e9
            na_viagem = [f for f in fixes if f.ts >= r["fix_visto"]]
            chegou = r["dest_0"] > raio * 1.5 and viagem.passou_perto(na_viagem, dest, raio)
            # pelo ônibus: conta o que ele anda até a próxima leitura da API
            folga = raio + vel / 3.6 * float(aj.get("intervalo_segundos", 30))
            if not chegou and bus and restante is not None and restante <= folga:
                chegou = True
            # sem ônibus no mapa e com o GPS espaçado: já apareceu depois do ponto
            if (not chegou and r.get("avisou_preparar") and not bus and restante == 0
                    and geo.haversine((fixes[-1].lat, fixes[-1].lon), dest) <= 1000):
                chegou = True
            if chegou or r.get("chegou"):
                r["chegou"] = True
                if self.push_destino(pessoa, r) is None:
                    return        # HA fora do ar: insiste, este aviso não pode se perder
                self.registrar(f"{pessoa['nome']} chegou a {r.get('destino_nome') or 'seu destino'}")
                self.encerrar_viagem(r["trajeto_id"], "viagem concluída")
                self.parar_rastreio(chave, "chegou ao destino")
                return

        # desceu antes? precisa de duas posições novas seguidas longe do ônibus
        if trilha and fixes and fixes[-1].ts > r.get("fix_conferido", r["fix_visto"]):
            r["fix_conferido"] = fixes[-1].ts
            d = off if sem_sinal else viagem.dist_ao_rastro(trilha, fixes[-1])
            if d is not None:
                r["fora"] = r.get("fora", 0) + 1 if d > 500 else 0
        if r.get("fora", 0) >= 2:
            self.registrar(f"{pessoa['nome']} saiu do ônibus antes do destino")
            self.encerrar_viagem(r["trajeto_id"], "viagem interrompida")
            self.parar_rastreio(chave, "desceu antes do destino")
            return

        desci = [(f"DESCI|{chave}", "Já desci")]
        if restante is None:
            self._cartao(pessoa, r, "bordo", f"A bordo da {r['linha']}. Aviso quando for descer.",
                         cor="#22c55e", acoes=desci)
            return
        # tempo aprendido (ou média de ônibus urbano) corrigido pelo ritmo real desta
        # viagem, que conta as paradas; a velocidade do momento enganava
        base = {"linha": r["linha"], "cod_it": r["cod_it"]}
        # num desvio confirmado: o que já andou dele não é atraso, e o que falta entra na conta
        d = (bus or {}).get("desvio")
        d = d if d and d["resto"] is not None and s <= d["b"] <= s_dest else None
        feito = d["a"] if d else s
        no_desvio = d["seg"] - d["resto"] if d else 0
        ritmo = viagem.fator_ritmo(s_ts - r["bordo_s_ts"] - no_desvio, 60 * self._minutos(
            base, r["bordo_s"], max(min(s, feito), r["bordo_s"]), VEL_MEDIA_KMH))
        base["desvio"] = d
        # pelo celular: desconta o tempo desde a última posição dele
        eta = max(0.0, self._minutos_do_onibus(base, s, s + restante, VEL_MEDIA_KMH) * ritmo - idade_min)
        r["chega_ts"] = agora + eta * 60
        self._diario(r).setdefault("chegada_prevista", r["chega_ts"])
        falta_avisar = avisos.contato(self, self._trajeto(r["trajeto_id"]), r)
        if falta_avisar:
            desci.append((f"AVISAR|{chave}", f"Avisar {falta_avisar}"))
        antes = float(aj.get("aviso_descer_min", 3) or 0)
        if not bus:
            antes = max(antes, 2)     # o próximo GPS do celular pode chegar só depois do ponto
        if antes and eta <= antes and not r.get("avisou_preparar"):
            nome = r.get("destino_nome") or "seu destino"
            msg = (f"Falta ~{max(1, round(eta))} min para {nome}." if bus else
                   f"{nome[:1].upper() + nome[1:]} deve estar perto. "
                   "O ônibus está sem sinal, então confira pela janela.")
            if self._alerta(pessoa, chave, "🔔 Prepare-se para descer", msg,
                            "mdi:bell-ring", "#f59e0b",
                            {"action": f"DESCI|{chave}", "title": "Já desci"}, r=r,
                            essencial=True):
                r["avisou_preparar"] = True
        self._cartao(pessoa, r, "bordo",
                     f"A bordo da {r['linha']}. Desça ~{self._hhmm(agora + eta * 60)}{{em}} em "
                     f"{self._curto(r.get('destino_nome'))}."
                     + (f" Quer avisar {falta_avisar}? Toque aqui." if falta_avisar else ""),
                     ref=agora + eta * 60, cor="#22c55e", acoes=desci)

    # --------------------------------------------------------------- eventos
    def tratar_evento(self, evento):
        if evento.get("event_type") != "mobile_app_notification_action":
            return
        self.tratar_acao((evento.get("data") or {}).get("action") or "", no_celular=True)

    def tratar_acao(self, acao, no_celular=False):
        """Botão da notificação ou do mapa. No iPhone, o da notificação só aparece
        com o dedo pressionado nela, por isso o mapa tem os mesmos botões."""
        partes = acao.split("|")
        if partes[0] == "PARAR" and len(partes) >= 2:
            self.parar_pelo_usuario(partes[1])
        elif partes[0] in ("PEGUEI", "NAOPEGUEI") and len(partes) >= 2:
            self.responder_embarque(partes[1], partes[0] == "PEGUEI")
        elif partes[0] == "DESCI" and len(partes) >= 2:
            self.responder_desceu(partes[1], no_celular)
        elif partes[0] == "VOLTAR" and len(partes) >= 2:
            self.voltar_viagem(partes[1])
        elif partes[0] == "DESCIMESMO" and len(partes) >= 2:
            r = (self.desfazer.get(partes[1]) or {}).get("r")
            if r and r.get("bus_id"):
                self.no_onibus.recusar(r.get("pessoa_id"), r["bus_id"])
            self.confirmar_descida(partes[1])
        elif partes[0] == "AVISAR" and len(partes) >= 2:
            r = self.rastreios.get(partes[1])
            if r and r.get("a_bordo") and not r.get("contato"):
                r["contato"] = "pedido"
                avisos.contato(self, self._trajeto(r["trajeto_id"]), r)
        elif partes[0] == "RECUSAR" and len(partes) >= 5:
            self.parar_pelo_usuario(partes[4])

    # ------------------------------------------------------------------ extra
    def _pos_a_bordo(self, bus, rota, s, fixes):
        """Onde desenhar o ônibus com a pessoa dentro: a posição mais avançada dos dois.

        `s` já é a escolhida em `_tick_a_bordo`; `bus` é None quando ele está sem sinal ou
        fora do mapa, e aí só o celular diz onde a pessoa está."""
        if bus and (s is None or s == bus.get("s")):
            return {"lat": bus["lat"], "lon": bus["lon"], "rumo": bus.get("rumo_mapa"),
                    "fonte": "onibus", "ts": bus.get("pos_ts"), "so_celular": False}
        if not fixes:
            return None
        f = fixes[-1]
        lat, lon = f.lat, f.lon
        # o GPS erra alguns metros para o lado; no traçado, o ônibus fica na rua
        if rota and s is not None and rota.projetar((lat, lon))[1] <= 120:
            lat, lon = rota.ponto_em(s)
        return {"lat": lat, "lon": lon, "rumo": rota.rumo_em(s) if rota and s is not None else None,
                "fonte": "celular", "ts": f.ts, "so_celular": not bus or self._sem_sinal(bus) is not None}

    def _paradas_a_bordo(self, r):
        """Paradas que faltam até descer: {"faltam": n, "proximas": [{nome, eta_min}]}."""
        if not r.get("a_bordo") or r.get("s_bordo") is None or not r.get("destino") or not r.get("chega_ts"):
            return {}
        try:
            rota = api.rota_do_itinerario(r["cod_it"])
            paradas = calcadas.paradas(self, r["linha"], r["cod_it"], rota)
        except Exception:
            return {}
        if not rota:
            return {}
        s, fim = r["s_bordo"], rota.projetar(r["destino"])[0]
        faltam = sorted((p["s"], p["nome"]) for p in paradas if "s" in p and s + 40 < p["s"] <= fim + 60)
        # as horas seguem a de chegada, que já tem o ritmo desta viagem
        base = {"linha": r["linha"], "cod_it": r["cod_it"]}
        total = self._minutos(base, s, fim, VEL_MEDIA_KMH) if fim > s else 0
        ritmo = max(0.0, r["chega_ts"] - time.time()) / 60 / total if total else 0
        return {"faltam": len(faltam), "proximas": [
            {"nome": nome, "eta_min": round(self._minutos(base, s, min(x, fim), VEL_MEDIA_KMH) * ritmo, 1)}
            for x, nome in faltam[:4]]}

    def _rota_da_viagem(self, info):
        """Só o caminho que interessa: (o que falta até o destino, o que já andou a bordo)."""
        r = self.rastreios.get(str(info.get("id"))) or {}
        bus_id = r.get("bus_id") or info.get("bus_id")
        with self.lock:
            b = dict(self.onibus.get(str(bus_id)) or {})
        d = info.get("destino") or {}
        linha, cod_it, s, subiu = b.get("linha"), b.get("cod_it"), b.get("s"), None
        if r.get("a_bordo") and r.get("s_bordo") is not None:
            # a bordo vale onde a pessoa está, mesmo com o ônibus sem sinal
            linha, cod_it, s, subiu = r["linha"], r["cod_it"], r["s_bordo"], r.get("bordo_s")
        if s is None or info.get("chegou"):
            return [], []
        try:
            rota = api.rota_do_itinerario(cod_it)
        except Exception:
            return [], []
        if not rota:
            return [], []
        fim = rota.comprimento
        if d.get("lat") is not None and d.get("lon") is not None:
            fim = rota.projetar((d["lat"], d["lon"]))[0]
        return (self._trecho(linha, cod_it, rota, s, fim),
                self._trecho(linha, cod_it, rota, subiu, s) if subiu is not None else [])

    def estado_publico(self):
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
                    "rumo": b.get("rumo_mapa"),
                    "cor": b.get("cor"),
                    "visto_ha_s": round(idade),
                    "parado_s": round(agora - b["pos_ts"]),
                    "sem_sinal": self._sem_sinal(b) is not None,
                })
            rastreios = [{k: v for k, v in r.items() if k != "diario"}
                         for r in self.rastreios.values()]
            for r in rastreios:
                if r.get("outro"):
                    r["outro"] = {k: r["outro"][k] for k in ("ts", "chega_ts")}
            registros = list(self.log)[:60]
            if self.cfg["ajustes"].get("diagnostico"):
                registros = sorted(registros + list(self.log_diag)[:60], key=lambda x: -x["ts"])
        for r in rastreios:
            r.update(self._paradas_a_bordo(r))
        lugares = {}
        # todas as pessoas cadastradas (e ativas) que tenham GPS no HA
        for pid, pessoa in pessoas_cfg.items():
            if not pessoa.get("ativo", True):
                continue
            pos, idade_gps = self.posicao_com_idade(pessoa.get("entidade"))
            if pos:
                foto = self.foto_da_pessoa(pessoa)
                lugares[pid] = {"id": pid, "nome": pessoa["nome"],
                                "lat": pos[0], "lon": pos[1],
                                # muda com a foto: é a versão no endereço dela, para o cache
                                "foto": hashlib.md5(foto.encode()).hexdigest()[:8] if foto else "",
                                "idade_s": None if idade_gps is None else round(idade_gps),
                                "outro": any(r.get("outro") and r.get("pessoa_id") == pid for r in rastreios)}
        trajetos = []
        for t in self.cfg.get("trajetos", []) + [r["avulsa"] for r in rastreios if r.get("avulsa")]:
            if not t.get("ativo", True):
                continue
            try:
                info = self.calcular_trajeto(t)
            except Exception:
                info = None
            if info:
                # com horário cadastrado, o mapa só mostra a viagem no horário dela
                info["fora_do_horario"] = bool(t.get("horarios")) and not info["agora"] \
                    and str(t.get("id")) not in self.rastreios
                if info["fora_do_horario"]:
                    info["bus_id"], info["bus_ids"] = None, []
                info["rota"], info["feito"] = self._rota_da_viagem(info)
                info["a_bordo"] = bool((self.rastreios.get(str(t.get("id"))) or {}).get("a_bordo"))
                info["encerrada"] = self._viagem_encerrada(t)
                p = info.get("ponto")
                if p and info.get("agora"):
                    ja = {}
                    for b in (b for b in info["onibus"] if b.get("eta_min") is not None):
                        ja.setdefault(norm_sigla(b["linha"]), []).append(b["eta_min"])
                    info["talvez"] = semgps.na_tela(self, p["lat"], p["lon"], ja=ja,
                                                    siglas={norm_sigla(s) for s in self.linhas_do_trajeto(t)})
                em_outro = bool((self.rastreios.get(str(t.get("id"))) or {}).get("outro"))
                if info["a_bordo"] or info["encerrada"] or em_outro:
                    # já embarcou ou já terminou: não há ponto de embarque a mostrar
                    info["bus_id"], info["bus_ids"] = None, []
                    if not info["a_bordo"]:
                        info["rota"], info["feito"] = [], []
                trajetos.append(info)
        return {
            "agora": agora,
            "ultimo_ciclo": self.ultimo_ciclo,
            "erro": self.erro_ciclo,
            "ultimo_ok": self.ultimo_ok,
            "onibus": sorted(onibus, key=lambda x: (x["linha"], x["id"])),
            "lugares": list(lugares.values()),
            "trajetos": trajetos,
            "casa": (lambda p, c: {"lat": p[0], "lon": p[1], "raio": c.get("raio", 150)}
                     if p else None)(self.posicao_casa(), self.cfg.get("casa") or {}),
            "rastreios": rastreios,
            "encerrou": [{"chave": k, "linha": v["r"]["linha"], "ts": v["ts"], "ate": v["ate"],
                          "pessoa_id": v["r"].get("pessoa_id"),
                          "pessoa": (self._pessoa(v["r"].get("pessoa_id")) or {}).get("nome", "")}
                         for k, v in list(self.desfazer.items())
                         if v["ate"] > agora and k not in self.rastreios],
            "foi_onibus": [{"id": x["id"], "ts": x["ts"], "linhas": sorted(x["linhas"]), "pessoa_id": x["quem"],
                            "pessoa": (self._pessoa(x["quem"]) or {}).get("nome", "")} for x in semgps.perguntas()],
            "log": registros,
        }
