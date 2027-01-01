"""Simular uma viagem com um ônibus que já passou (modo desenvolvedor, para achar erros).

Quem roda a simulação é `simulador.py`, num processo à parte: o mesmo motor e o mesmo painel, com
relógio próprio e uma cópia do que o App aprendeu. Daqui só saem os dados e o repasse da tela:

1. A lista vem de `voltas` (veículo, itinerário, início e fim). O HA guarda as posições por uns
   10 dias, mas não o itinerário: por isso a viagem precisa estar nos dois.
2. Para cada veículo das linhas acompanhadas que rodou naquela hora, lê as posições no HA e diz em
   qual itinerário ele estava em cada uma (`_itinerario`).
3. Copia `COPIAR` para uma pasta temporária, só com as viagens que já tinham terminado naquela hora.
4. Abre o simulador e repassa a ele tudo o que a tela pede em `/sim/`.

Nada volta de lá: a pasta é apagada no fim. Uma simulação por vez.
"""

import copy
import glob
import http.client
import json
import logging
import os
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

from app import RAIZ
from app.base import ha, siumobile as api, store
from app.memoria import aprendizado, voltas

log = logging.getLogger("bus_tracker.simulacao")

DIAS = 10                   # o que o HA guarda por padrão
ANTES_S = 12 * 60           # começa isto antes de o ônibus passar no ponto
CARREGA_S = 20 * 60         # posições lidas antes do começo, para o ônibus não surgir do nada
DEPOIS_S = 10 * 60
FOLGA_S = 15 * 60           # parado no terminal, antes ou depois da viagem gravada
MAX_VEICULOS = 25
ABRIR_S = 60                # tempo para o simulador responder
PREFIXO = "bustracker-sim-"
MODOS = ("pega", "perde", "real")
COPIAR = ("percursos.json", "tempos.json", "acessos.json", "saidas.json", "desvios.json", "modelos.json",
          "modelos_estado.json", "clima.json", "linhas_cidade.json", "rotina.json", "semgps.json",
          "caminhadas.json", "origem", "guardado", "importados")

_lock = threading.RLock()
_atual = None               # {"p": processo, "porta", "pasta", "tela"} da simulação aberta
_andamento = {"etapa": "", "erro": "", "vez": 0}


class Recusada(Exception):
    """O pedido não dá para simular; o texto vai para a tela."""


# ------------------------------------------------------------------ escolha
def _id(v):
    return f"{v['k'].replace('|', '-')}-{v['v']}-{v['i']}"


def _achar(vid):
    return next((v for v in voltas.minhas() if _id(v) == vid), None)


def tela(motor, dia="", linha=""):
    """As viagens que dá para simular num dia, a mais recente em cima."""
    tz, limite = motor.fuso(), time.time() - DIAS * 86400
    data = lambda v: datetime.fromtimestamp(v["i"], tz).date().isoformat()       # noqa: E731
    todas = sorted((v for v in voltas.minhas() if v["i"] > limite), key=lambda v: -v["i"])
    dias = sorted({data(v) for v in todas}, reverse=True)
    dia = dia if dia in dias else (dias[0] if dias else "")
    do_dia = [v for v in todas if data(v) == dia]
    siglas = sorted({v["k"].split("|")[0] for v in do_dia})
    linha = linha if linha in siglas else ""
    nomes, lista = {}, []
    for v in do_dia:
        sigla, cod = v["k"].split("|")
        if linha and sigla != linha:
            continue
        if v["k"] not in nomes:
            rota = aprendizado._rota(int(cod))
            paradas = aprendizado._paradas(sigla, int(cod), rota) if rota else []
            nomes[v["k"]] = paradas[-1]["nome"] if len(paradas) > 1 else ""
        if not nomes[v["k"]]:
            continue                # sem as paradas não há onde subir
        lista.append({"id": _id(v), "linha": motor.sigla_exib(sigla), "para": nomes[v["k"]], "veiculo": v["v"],
                      "ini": v["i"], "fim": v["f"], "sem_sinal_m": round(sum(b - a for a, b in v.get("g") or []))})
    return {"ok": True, "dias": dias, "dia": dia, "linhas": [{"id": s, "linha": motor.sigla_exib(s)} for s in siglas],
            "linha": linha, "viagens": lista, "rodando": rodando()}


def paradas(v):
    """As paradas da viagem com a hora em que o ônibus passou; sem leitura ali, a parada fica de fora."""
    sigla, cod = v["k"].split("|")
    rota = aprendizado._rota(int(cod))
    saida = []
    for n, p in enumerate(aprendizado._paradas(sigla, int(cod), rota) if rota else []):
        i = min(int(p["s"] // voltas.PASSO_M), len(v["t"]) - 1)
        if v["t"][i] is not None and v["t"][i] >= 0:
            saida.append({"i": n, "nome": p["nome"], "lat": p["lat"], "lon": p["lon"], "ts": v["i"] + 60 * v["t"][i]})
    return saida


def uma(vid):
    v = _achar(vid)
    return {"ok": True, "id": vid, "antes_min": ANTES_S // 60, "paradas": paradas(v)} if v else None


# ------------------------------------------------------------------ posições
def _itinerario(viagens, ts):
    """cod_it em que o veículo estava, ou None: a viagem em curso, a próxima ou a que acabou de terminar."""
    for v in viagens:
        if v["i"] <= ts <= v["f"]:
            return int(v["k"].split("|")[1])
    perto = [(v["i"] - ts, v) for v in viagens if 0 < v["i"] - ts <= FOLGA_S] or \
            [(ts - v["f"], v) for v in viagens if 0 < ts - v["f"] <= FOLGA_S]
    return int(min(perto, key=lambda x: x[0])[1]["k"].split("|")[1]) if perto else None


def _ler_onibus(motor, principal, ini, fim):
    """{veículo: [[ts, lat, lon, em movimento, cod_it]]}; lat None é o momento em que saiu do mapa."""
    siglas = set(motor.linhas_observadas()) | {principal["k"].split("|")[0]}
    por_veiculo = {}
    for v in voltas.minhas():
        if v["k"].split("|")[0] in siglas and v["i"] < fim and v["f"] > ini - FOLGA_S:
            por_veiculo.setdefault(v["v"], []).append(v)
    ordem = sorted(por_veiculo, key=lambda x: x != principal["v"])[:MAX_VEICULOS]
    saida = {}
    for vid in ordem:
        lidos = ha.historico_bruto(f"device_tracker.bustracker_{vid}", ini, fim)
        if lidos is None:
            raise Recusada("O Home Assistant não respondeu com o histórico. Tente de novo.")
        pontos = []
        for st in lidos:
            a, ts = st.get("attributes") or {}, ha.quando(st)
            if a.get("latitude") is None or a.get("longitude") is None:
                pontos.append([ts, None, None, False, None])
                continue
            cod = _itinerario(por_veiculo[vid], ts)
            if cod:
                pontos.append([ts, float(a["latitude"]), float(a["longitude"]), bool(a.get("em_movimento")), cod])
        if any(p[1] is not None for p in pontos):
            saida[vid] = sorted(pontos, key=lambda p: p[0])
    if sum(p[1] is not None for p in saida.get(principal["v"], [])) < 5:
        raise Recusada("O Home Assistant não guarda mais as posições deste ônibus.")
    return saida


def _ler_pessoa(motor, pessoa, ini, fim):
    """Os estados do celular naquele dia, com velocidade e atividade: {entidade: [estado]}."""
    entidades = [pessoa.get("entidade"), pessoa.get("atividade") or motor.sensor_do_celular(pessoa, "activity")]
    lidos = {e: ha.historico_bruto(e, ini, fim) for e in entidades if e}
    if not any((s.get("attributes") or {}).get("latitude") is not None for s in lidos.get(pessoa.get("entidade")) or []):
        raise Recusada(f"Não há GPS de {pessoa['nome']} guardado nessa hora.")
    return {e: s for e, s in lidos.items() if s}


# ------------------------------------------------------------------ cópia
def _copiar(pasta, ini):
    """A cópia do que o App aprendeu. As viagens que ainda não tinham terminado ficam de fora."""
    for nome in COPIAR:
        de = os.path.join(store.DIR_DADOS, nome)
        if os.path.isdir(de):
            shutil.copytree(de, os.path.join(pasta, nome))
        elif os.path.isfile(de):
            shutil.copy(de, pasta)
    with open(os.path.join(pasta, "voltas.jsonl"), "w", encoding="utf-8") as f:
        f.writelines(json.dumps(v, separators=(",", ":")) + "\n" for v in voltas.minhas() if v["f"] < ini)


def _config(motor, pessoa, v, sobe, desce, modo, ini):
    """A configuração da cópia. Fora do GPS real, vale um trajeto só, feito para esta viagem."""
    cfg = copy.deepcopy(motor.cfg)
    cfg["cidade"] = api.cidade_atual()
    cfg["ajustes"].update(simulacao=False, diagnostico=True, modo_dev=False)      # os avisos são recolhidos, não enviados
    cfg["inicio"]["feito"] = True
    if modo == "real":
        cfg["trajetos"] = [t for t in cfg.get("trajetos", []) if t.get("pessoa") == pessoa["id"]]
        return cfg
    lugar = lambda p: {"cod": "", "nome": p["nome"], "lat": p["lat"], "lon": p["lon"]}       # noqa: E731
    cfg["trajetos"] = [{
        "id": "simulado", "ativo": True, "pessoa": pessoa["id"], "linhas": [motor.sigla_exib(v["k"].split("|")[0])],
        "tipo_horario": "liberado", "destino": lugar(desce), "ponto": lugar(sobe), "zona_saida": "",
        "dias": list(range(7)), "horarios": [datetime.fromtimestamp(ini, motor.fuso()).strftime("%H:%M")],
        "limite": "", "avisar": {}, "completar": {}}]
    return cfg


def _zonas():
    try:
        return [s for s in ha.estados() if s.get("entity_id", "").startswith(("zone.", "person."))]
    except Exception as e:
        log.debug(f"zonas: {e}")
        return []


def _montar(motor, pedido, etapa):
    """Lê tudo e abre o simulador; devolve o que `_atual` guarda."""
    v = _achar(str(pedido.get("id") or ""))
    pessoa = motor._pessoa(str(pedido.get("pessoa") or ""))
    modo = pedido.get("modo") if pedido.get("modo") in MODOS else "pega"
    if not v:
        raise Recusada("Esta viagem não está mais guardada.")
    if not pessoa:
        raise Recusada("Escolha quem viaja.")
    lista = {p["i"]: p for p in paradas(v)}
    if modo == "real":
        sobe = desce = None
        ini, fim = v["i"] - ANTES_S, v["f"] + DEPOIS_S
    else:
        sobe, desce = lista.get(pedido.get("sobe")), lista.get(pedido.get("desce"))
        if not sobe or not desce or sobe["i"] >= desce["i"]:
            raise Recusada("Escolha um ponto de descida depois do ponto de subida.")
        ini, fim = sobe["ts"] - ANTES_S, desce["ts"] + DEPOIS_S
    ini = ini // 60 * 60
    fim = min(fim, time.time())

    etapa("Lendo as posições do ônibus no Home Assistant")
    onibus = _ler_onibus(motor, v, ini - CARREGA_S, fim)
    celular = _ler_pessoa(motor, pessoa, ini - CARREGA_S, fim) if modo == "real" else {}
    its = {}                    # os itinerários em que havia ônibus: é o que a cidade diria na hora
    for w in voltas.minhas():
        if w["v"] in onibus and w["i"] < fim and w["f"] > ini - CARREGA_S - FOLGA_S:
            sigla, cod = w["k"].split("|")
            its[sigla] = sorted({*its.get(sigla, []), int(cod)})
    etapa("Copiando o que o app aprendeu")
    pasta = tempfile.mkdtemp(prefix=PREFIXO)
    try:
        _copiar(pasta, ini)
        cfg = _config(motor, pessoa, v, sobe, desce, modo, ini)
        with open(os.path.join(pasta, "bus_tracker.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
        with open(os.path.join(pasta, "pedido.json"), "w", encoding="utf-8") as f:
            json.dump({"ini": ini, "fim": fim, "modo": modo, "pessoa": pessoa["id"], "veiculo": v["v"],
                       "sigla": v["k"].split("|")[0], "sobe": sobe, "desce": desce, "onibus": onibus,
                       "celular": celular, "its": its, "zonas": _zonas()}, f, ensure_ascii=False)
        etapa("Abrindo a cópia do app")
        return _abrir(pasta)
    except BaseException:
        shutil.rmtree(pasta, ignore_errors=True)
        raise


def _abrir(pasta):
    ambiente = {k: x for k, x in os.environ.items() if "TOKEN" not in k}
    ambiente.update(DIR_DADOS=pasta, PYTHONUNBUFFERED="1", LOG_LEVEL="WARNING")
    p = subprocess.Popen([sys.executable, "-m", "app.simulador.simulador", pasta], cwd=RAIZ,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=ambiente)
    pronto, _, _ = select.select([p.stdout], [], [], ABRIR_S)
    linha = p.stdout.readline() if pronto else ""
    try:
        porta = int(json.loads(linha)["porta"])
    except (ValueError, KeyError, TypeError):
        p.kill()
        p.wait()
        log.error("o simulador não abriu: %s", linha[:300])
        raise Recusada("A cópia do app não abriu. Veja o erro no registro do app.")
    threading.Thread(target=_vigiar, args=(p, pasta), daemon=True, name="simulacao").start()
    return {"p": p, "porta": porta, "pasta": pasta}


def _vigiar(p, pasta):
    """Quando o simulador termina, por qualquer motivo, a pasta dele some."""
    global _atual
    p.wait()
    shutil.rmtree(pasta, ignore_errors=True)
    with _lock:
        if _atual and _atual["p"] is p:
            _atual = None


# ------------------------------------------------------------------ comandos
def rodando():
    with _lock:
        return bool(_atual and _atual["p"].poll() is None)


def andamento():
    return {"ok": True, "etapa": _andamento["etapa"], "erro": _andamento["erro"], "rodando": rodando()}


def comecar(motor, pedido):
    """Troca a simulação aberta por esta, em segundo plano; a tela acompanha por `andamento`."""
    parar()
    for velha in glob.glob(os.path.join(tempfile.gettempdir(), PREFIXO + "*")):      # sobra de uma queda
        shutil.rmtree(velha, ignore_errors=True)
    with _lock:
        _andamento["vez"] += 1
        vez = _andamento["vez"]
        _andamento.update(etapa="Procurando a viagem", erro="")

    def etapa(texto):
        if _andamento["vez"] == vez:
            _andamento["etapa"] = texto

    def rodar():
        global _atual
        erro, nova = "", None
        try:
            nova = _montar(motor, pedido, etapa)
        except Recusada as e:
            erro = str(e)
        except Exception as e:
            log.exception("simulação")
            erro = f"Não consegui montar a simulação: {e}"
        with _lock:
            if _andamento["vez"] != vez:            # parou ou pediu outra enquanto esta abria
                if nova:
                    nova["p"].kill()
                return
            _atual = nova
            _andamento.update(etapa="", erro=erro)
        motor.registrar(f"Simulação: {erro}" if erro else "Simulação de viagem aberta", "warning" if erro else "info")
    threading.Thread(target=rodar, daemon=True, name="simular").start()


def parar():
    global _atual
    with _lock:
        _andamento["vez"] += 1
        _andamento.update(etapa="", erro="")
        aberta, _atual = _atual, None
    if aberta:
        aberta["p"].kill()


def repassar(metodo, caminho, corpo, cabecalhos):
    """(código, tipo, extras, bytes) da resposta do simulador, ou None se não há simulação."""
    with _lock:
        porta = _atual["porta"] if _atual else None
    if not porta:
        return None
    con = http.client.HTTPConnection("127.0.0.1", porta, timeout=60)
    try:
        con.request(metodo, caminho, body=corpo, headers=cabecalhos)
        r = con.getresponse()
        dados = r.read()
        extras = {k: r.getheader(k) for k in ("Content-Disposition",) if r.getheader(k)}
        return r.status, r.getheader("Content-Type") or "application/json", extras, dados
    except OSError as e:
        log.debug(f"simulador: {e}")
        return None
    finally:
        con.close()
