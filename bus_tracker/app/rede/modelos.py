"""Os modelos que aprendem o erro da conta atual, e a regra para começar a usá-los.

Há dois: árvores de decisão somadas (gradient boosting) e uma rede neural pequena. Os dois
respondem por quanto multiplicar o tempo da conta atual. `treino.py` treina os dois num
processo à parte, de madrugada, com o que `previsoes` gravou.

Um modelo treinado fica em teste: prevê junto, sem mudar nada na tela. Só entra em uso se
errar menos que a conta atual em viagens que ainda não tinham acontecido quando ele previu
(`avaliar`), e sai sozinho se deixar de ser melhor. O treino é um só, com todas as linhas;
a aprovação é linha por linha.

Aqui não há numpy: se ele faltar, só o treino para.
"""

import json
import logging
import math
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

from app import RAIZ

log = logging.getLogger("bus_tracker.modelos")

DIR_DADOS = os.environ.get("DIR_DADOS", "/data")
ARQ = os.path.join(DIR_DADOS, "modelos.json")
ARQ_ESTADO = os.path.join(DIR_DADOS, "modelos_estado.json")

NOMES = ("arvore", "rede")
# rótulos de `previsoes._entrada`, na ordem, para o desenho da rede
ENTRADAS = ["hora (seno)", "hora (cosseno)", "sábado", "domingo e feriado", "distância", "conta atual",
            "onde ele está", "onde é o ponto", "velocidade", "ritmo do ônibus", "ônibus da frente",
            "chuva no caminho", "trecho já medido", "pista molhada"]
CLIMA = (11, 13)             # ficam em zero até a prova de `treino.provar_clima`
CAMADAS = (24, 12)           # as mesmas de treino.OCULTAS
CORRECAO_MAX = 0.6           # em log: de 0,55 a 1,8 vez a conta atual

# para treinar
DIAS_TREINO = 3
VIAGENS_TREINO = 40
AMOSTRAS_TREINO = 800
TREINAR_A_CADA_S = 20 * 3600
TREINO_MAX_S = 1200
HORAS_TREINO = (1, 2, 3, 4)
ETAPAS = ("Lendo os dados", "Provando se a chuva ajuda", "Treinando as árvores", "Treinando a rede neural",
          "Medindo o erro nos dias separados", "Gerando a versão final")

# para entrar em uso
JANELA_S = 14 * 24 * 3600
DIAS_USO = 5
VIAGENS_USO = 100
MELHORA_MIN = 0.05
SORTEIOS = 400
TROCAR = 0.97                # o outro aprovado precisa errar 3% menos para tomar o lugar

_lock = threading.RLock()
_modelo = None
_estado = {"uso": {}, "historico": [], "tentou": 0, "erro": "", "treinos": [], "ultimo": None}
_andamento = None            # o treino que está rodando, no formato de `_estado["ultimo"]`
_numpy = {"versao": None, "erro": ""}
_recados = []                # (texto, nível) para o log do App
_treinando = False
_aval = (0, None)


def limpar():
    global _modelo, _treinando, _aval, _andamento
    with _lock:
        _modelo, _treinando, _aval, _andamento = None, False, (0, None), None
        _estado.update(uso={}, historico=[], tentou=0, erro="", treinos=[], ultimo=None)
        _numpy.update(versao=None, erro="")
        _recados.clear()


def carregar():
    global _modelo
    refazer = False
    for arq, alvo in ((ARQ, "modelo"), (ARQ_ESTADO, "estado")):
        try:
            with open(arq, encoding="utf-8") as f:
                d = json.load(f)
            with _lock:
                if alvo == "modelo":
                    _modelo = d if _serve(d) else None
                    refazer = not _modelo
                else:
                    _estado.update({k: d[k] for k in _estado if k in d})
        except FileNotFoundError:
            pass
        except Exception as e:
            log.warning("%s inválido: %s", os.path.basename(arq), e)
    if not _modelo or not isinstance(_estado["uso"], dict):      # até a 0.529 era um só para todas
        _estado["uso"] = {}
    if refazer:                          # as entradas mudaram: treina logo, sem esperar a madrugada
        _estado["tentou"] = 0


def _entradas(mod, k, x):
    """O que entra no modelo: sem o clima, se ele ainda não provou que ajuda, e com a linha."""
    x = list(x)
    if not mod.get("clima"):
        for i in CLIMA:
            x[i] = 0.0
    return x + [float(k == c) for c in mod["chaves"]]


def _serve(d):
    """O modelo guardado responde e dá número finito com as entradas de hoje?"""
    try:
        if d["entradas"] != len(ENTRADAS):
            return False
        r = _calcular(d, d["chaves"][0], [0.0] * d["entradas"])
        return all(math.isfinite(v) for v in r.values())
    except Exception:
        return False


def _salvar_estado():
    try:
        os.makedirs(DIR_DADOS, exist_ok=True)
        with open(ARQ_ESTADO + ".novo", "w", encoding="utf-8") as f:
            json.dump(_estado, f)
        os.replace(ARQ_ESTADO + ".novo", ARQ_ESTADO)
    except Exception as e:
        log.warning("não salvei o estado dos modelos: %s", e)


# -------------------------------------------------------------------- prever
def _calcular(mod, k, x):
    if len(x) != mod["entradas"]:
        raise ValueError("entradas mudaram")
    x = _entradas(mod, k, x)
    soma = mod["arvore"]["ini"]
    for no in mod["arvore"]["arvores"]:
        while len(no) == 4:                             # [entrada, corte, esquerda, direita]
            no = no[2] if x[no[0]] <= no[1] else no[3]
        soma += no[0]
    z = [(v - m) / d for v, m, d in zip(x, mod["media"], mod["desvio"])]
    redes = []
    for camadas in mod["redes"]:
        a = z
        for n, (pesos, vies) in enumerate(camadas):
            a = [sum(p * v for p, v in zip(linha, a)) + b for linha, b in zip(pesos, vies)]
            if n < len(camadas) - 1:
                a = [math.tanh(v) for v in a]
        redes.append(a[0])
    return {n: math.exp(max(-CORRECAO_MAX, min(CORRECAO_MAX, v)))
            for n, v in (("arvore", soma), ("rede", sum(redes) / len(redes)))}


def prever(k, x):
    """{'arvore': fator, 'rede': fator} sobre a conta atual, ou None sem modelo treinado."""
    mod = _modelo
    if not mod:
        return None
    try:
        return _calcular(mod, k, x)
    except Exception as e:
        log.debug("modelo não respondeu: %s", e)
        return None


def linha(k):
    """'85|7' -> '85'. Os dois sentidos são aprovados juntos."""
    return k.split("|")[0]


def em_uso(k):
    """O modelo aprovado para a linha do itinerário `k`, ou None."""
    return _estado["uso"].get(linha(k)) if _modelo else None


def usos():
    return dict(_estado["uso"]) if _modelo else {}


# ------------------------------------------------------------------- validar
def _p90(v):
    return sorted(v)[min(len(v) - 1, int(0.9 * len(v)))]


def _barras(medias, quantas=40):
    """Os sorteios em barras, com o zero sempre à vista, para o desenho da tela."""
    de, ate = min(0.0, medias[0]), max(0.0, medias[-1])
    largura = (ate - de) / quantas or 1.0
    n = [0] * quantas
    for x in medias:
        n[min(quantas - 1, int((x - de) / largura))] += 1
    return {"de": round(de, 4), "ate": round(ate, 4), "n": n}


def _comparar(notas, coluna, tz):
    """Erro do modelo e da conta atual nas mesmas previsões, em minutos."""
    if not notas:
        return {"n": 0, "viagens": 0, "dias": 0}
    base = [abs(x[4] - x[3]) / 60 for x in notas]
    mod = [abs(x[coluna] - x[3]) / 60 for x in notas]
    viagens, dias = {}, {}
    for x, b, m in zip(notas, base, mod):
        for grupo, chave in ((viagens, x[1]), (dias, datetime.fromtimestamp(x[0], tz).date())):
            g = grupo.setdefault(chave, [0.0, 0])
            g[0] += b - m
            g[1] += 1
    # previsões da mesma viagem erram juntas: sorteia viagens inteiras
    sorteio, grupos = random.Random(7), list(viagens.values())
    medias = []
    for _ in range(SORTEIOS if len(grupos) > 1 else 0):
        am = sorteio.choices(grupos, k=len(grupos))
        medias.append(sum(g[0] for g in am) / sum(g[1] for g in am))
    medias.sort()
    mb, mm = sum(base) / len(base), sum(mod) / len(mod)
    return {"n": len(notas), "viagens": len(viagens), "dias": len(dias),
            "erro_base": round(mb, 2), "erro": round(mm, 2),
            "melhora": round((mb - mm) / mb, 3) if mb else 0.0,
            "ganho_min": [round(medias[int(len(medias) * q)], 2) for q in (0.025, 0.975)] if medias else None,
            "sorteio": _barras(medias) if medias else None,
            "p90_base": round(_p90(base), 1), "p90": round(_p90(mod), 1),
            "dias_melhor": sum(g[0] > 0 for g in dias.values())}


def _criterios(c):
    g = c.get("ganho_min")
    return [
        {"nome": "dias", "ok": c["dias"] >= DIAS_USO, "tem": c["dias"], "alvo": DIAS_USO},
        {"nome": "viagens", "ok": c["viagens"] >= VIAGENS_USO, "tem": c["viagens"], "alvo": VIAGENS_USO},
        {"nome": "melhora", "ok": c.get("melhora", 0) >= MELHORA_MIN, "tem": c.get("melhora"), "alvo": MELHORA_MIN},
        {"nome": "certeza", "ok": bool(g) and g[0] > 0, "tem": g, "alvo": 0},
        {"nome": "piores", "ok": bool(g) and c["p90"] <= c["p90_base"], "tem": c.get("p90"), "alvo": c.get("p90_base")},
        {"nome": "maioria", "ok": bool(g) and 2 * c["dias_melhor"] > c["dias"], "tem": c.get("dias_melhor"), "alvo": c["dias"]},
    ]


def _placar(notas, tz):
    saida = {}
    for n, coluna in (("arvore", 5), ("rede", 6)):
        c = _comparar(notas, coluna, tz)
        c["criterios"] = _criterios(c)
        c["aprovado"] = all(x["ok"] for x in c["criterios"])
        saida[n] = c
    return saida


def _decidir(uso, p):
    """(modelo que a linha deve usar, por quê), dado o que ela usa e o placar dela."""
    novo, motivo = uso, ""
    aprovados = sorted((n for n in NOMES if p[n]["aprovado"]), key=lambda n: p[n]["erro"])
    if uso and p[uso]["n"] and p[uso]["melhora"] <= 0:
        novo, motivo = None, "deixou de errar menos que a conta atual"
    if aprovados and (not novo or (aprovados[0] != novo and p[aprovados[0]]["erro"] < TROCAR * p[novo]["erro"])):
        novo = aprovados[0]
        motivo = f"errou {p[novo]['melhora'] * 100:.0f}% menos em {p[novo]['viagens']} viagens"
    return novo, motivo


def avaliar(notas, agora, tz):
    """Compara nos últimos 14 dias e decide, linha por linha, qual está em uso.

    Devolve {"geral": placar, "linhas": {linha: placar}}."""
    juntas = [x for x in notas if x[0] >= agora - JANELA_S and x[5] is not None and x[6] is not None]
    linhas = {linha(x[2]): [] for x in notas if x[0] >= agora - JANELA_S}
    for x in juntas:
        linhas[linha(x[2])].append(x)
    saida = {"geral": _placar(juntas, tz), "linhas": {s: _placar(xs, tz) for s, xs in sorted(linhas.items())}}
    nomes = {None: "a conta atual", "arvore": "as árvores", "rede": "a rede neural"}
    with _lock:
        if not _modelo:
            return saida
        mudou = False
        for s, p in saida["linhas"].items():
            uso = _estado["uso"].get(s)
            novo, motivo = _decidir(uso, p)
            if novo == uso:
                continue
            mudou = True
            _estado["uso"].pop(s, None)
            if novo:
                _estado["uso"][s] = novo
            _estado["historico"] = (_estado["historico"] + [
                {"ts": round(agora), "linha": s, "de": uso, "para": novo, "motivo": motivo}])[-40:]
            _recados.append((f"previsão de chegada da linha {s} agora usa {nomes[novo]}: {motivo}", "info"))
        if mudou:
            _salvar_estado()
    return saida


def placar(notas_fn, agora, tz, ttl=600):
    """`avaliar` com cache: a conta sorteia viagens centenas de vezes."""
    global _aval
    ts, feito = _aval
    if feito is None or agora - ts > ttl:
        feito = avaliar(notas_fn(), agora, tz)
        _aval = (agora, feito)
    return feito


# ------------------------------------------------------------------- treinar
def _python(args, prazo):
    """Roda à parte: o numpy ocupa memória, e o App só precisa dele para treinar."""
    r = subprocess.run([sys.executable, *args], capture_output=True, text=True, timeout=prazo,
                       env={**os.environ, "DIR_DADOS": DIR_DADOS, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
    return r.stdout.strip(), (r.stderr.strip().splitlines() or ["parou sem dizer por quê"])[-1][:200] if r.returncode else ""


def conferir_numpy():
    """Vê ao iniciar se dá para treinar, sem esperar o primeiro treino para descobrir."""
    try:
        versao, erro = _python(["-c", "import numpy; print(numpy.__version__)"], 120)
    except Exception as e:
        versao, erro = "", f"{type(e).__name__}: {e}"[:200]
    with _lock:
        _numpy.update(versao=None if erro else versao, erro=erro)
        _recados.append((f"numpy não carregou, os modelos não serão treinados: {erro}", "warning") if erro
                        else (f"numpy {versao} instalado: os modelos podem ser treinados", "info"))


def recados():
    with _lock:
        saida = _recados[:]
        _recados.clear()
        return saida


def falta_treinar(resumo):
    """O que falta juntar para o primeiro treino: [(nome, tem, alvo)]."""
    return [{"nome": n, "tem": resumo[c], "alvo": alvo} for n, c, alvo in (
        ("dias", "dias", DIAS_TREINO), ("viagens", "viagens", VIAGENS_TREINO),
        ("comparações", "comparacoes", AMOSTRAS_TREINO))]


def talvez_treinar(resumo, agora, hora, hoje=""):
    """Dispara o treino num processo à parte, uma vez por dia, quando há dados. `hoje` (AAAA-MM-DD) não entra no ensaio."""
    global _treinando
    with _lock:
        if _treinando or agora - _estado["tentou"] < TREINAR_A_CADA_S \
                or any(x["tem"] < x["alvo"] for x in falta_treinar(resumo)) \
                or (_modelo and hora not in HORAS_TREINO):
            return False
        _treinando = True
        _estado["tentou"] = agora
        _salvar_estado()
    threading.Thread(target=_treinar, args=(hoje,), daemon=True, name="treino").start()
    return True


def _rodar_treino(hoje=""):
    """Roda `treino.py` e acompanha as etapas que ele escreve. Devolve o erro ou ""."""
    with tempfile.TemporaryFile("w+", encoding="utf-8") as falhas:
        p = subprocess.Popen([sys.executable, "-m", "app.rede.treino"], cwd=RAIZ,
                             stdout=subprocess.PIPE, stderr=falhas, text=True, env={
                                 **os.environ, "DIR_DADOS": DIR_DADOS, "HOJE": hoje, "PYTHONIOENCODING": "utf-8",
                                 "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
        demorou = threading.Timer(TREINO_MAX_S, p.kill)
        demorou.start()
        try:
            for texto in p.stdout:
                try:
                    _anotar(json.loads(texto))
                except (ValueError, KeyError, TypeError, IndexError):
                    continue
            codigo = p.wait()
        finally:
            acabou = demorou.is_alive()
            demorou.cancel()
        if not codigo:
            return ""
        if not acabou:
            return f"passou de {TREINO_MAX_S // 60} min"
        falhas.seek(0)
        return (falhas.read().strip().splitlines() or ["parou sem dizer por quê"])[-1][:200]


def _comecar_andamento():
    global _andamento
    agora = time.time()
    _andamento = {"ini": round(agora), "fim": None, "erro": "", "curva": [], "passos": [
        {"nome": n, "estado": "espera", "detalhe": "", "feito": 0.0, "s": None} for n in ETAPAS]}
    _andamento["passos"][0].update(estado="agora", _ini=agora)


def _anotar(m):
    """Uma linha do treino: {p: etapa, d: detalhe, f: fração feita, c: [erro no treino, no teste],
    regua: o que falta para usar os pesos, w: [época, pesos da 1ª rede]}."""
    agora = time.time()
    with _lock:
        for n, passo in enumerate(_andamento["passos"]):
            if n < m["p"] and passo["estado"] != "feito":
                passo.update(estado="feito", feito=1.0, s=round(agora - passo.get("_ini", agora), 1))
            elif n == m["p"]:
                if passo["estado"] == "espera":
                    passo.update(estado="agora", _ini=agora)
                passo["detalhe"], passo["feito"] = m.get("d", passo["detalhe"]), m.get("f", passo["feito"])
        if m.get("c"):
            _andamento["curva"].append(m["c"])
        for c in ("regua", "w"):                # só enquanto treina: `_fechar_andamento` descarta
            if m.get(c):
                _andamento[c] = m[c]


def _fechar_andamento(erro):
    global _andamento
    _andamento.update(fim=round(time.time()), erro=erro)
    _andamento.pop("regua", None), _andamento.pop("w", None)
    for passo in _andamento["passos"]:
        ini = passo.pop("_ini", None)
        if passo["estado"] == "agora":
            passo.update(estado="erro" if erro else "feito", feito=1.0, s=round(time.time() - ini, 1))
    _estado["ultimo"], _andamento = _andamento, None


def andamento():
    """O treino de agora, ou o último, etapa por etapa."""
    with _lock:
        d = _andamento or _estado["ultimo"]
        if not d:
            return {"treinando": _treinando, "treino": None}
        passos = [{k: v for k, v in p.items() if k != "_ini"} for p in d["passos"]]
        return {"treinando": bool(_andamento), "treino": {**d, "passos": passos, "curva": list(d["curva"])}}


def _treinar(hoje=""):
    global _modelo, _treinando, _aval
    with _lock:
        _comecar_andamento()
    _recados.append(("treino dos modelos começou", "info"))
    try:
        erro = _rodar_treino(hoje)
        if not erro:
            with open(ARQ + ".treinado", encoding="utf-8") as f:
                novo = json.load(f)
            if _serve(novo):
                os.replace(ARQ + ".treinado", ARQ)
                with _lock:
                    _modelo, _aval = novo, (0, None)
                    r, e = novo["relatorio"], novo["relatorio"]["ensaio"]
                    _estado["treinos"] = (_estado["treinos"] + [
                        {"ts": r["ts"], "amostras": r["amostras"], **{n: e[n] for n in ("base", *NOMES)}}])[-90:]
                    _recados.append((
                        f"modelos treinados em {r['durou_s']:.0f} s com {r['amostras']} comparações; erro no ensaio: "
                        f"conta atual {e['base']} min, árvores {e['arvore']} min, rede {e['rede']} min "
                        f"(parou na época {r['epoca']})", "info"))
            else:
                erro = "o modelo treinado não passou na conferência"
    except Exception as e:
        erro = f"{type(e).__name__}: {e}"[:200]
    with _lock:
        _treinando = False
        _estado["erro"] = erro
        _fechar_andamento(erro)
        _salvar_estado()
        if erro:
            _recados.append((f"treino dos modelos falhou: {erro}", "warning"))


# -------------------------------------------------------------------- painel
def _por_dia(notas, tz):
    dias = {}
    for x in notas:
        d = dias.setdefault(datetime.fromtimestamp(x[0], tz).date().isoformat(), [0, 0.0, 0, 0.0, 0.0])
        d[0] += 1
        d[1] += abs(x[4] - x[3]) / 60
        if x[5] is not None and x[6] is not None:
            d[2] += 1
            d[3] += abs(x[5] - x[3]) / 60
            d[4] += abs(x[6] - x[3]) / 60
    return [{"dia": d, "n": n, "base": round(b / n, 2),
             "arvore": round(a / m, 2) if m else None, "rede": round(r / m, 2) if m else None}
            for d, (n, b, m, a, r) in sorted(dias.items())]


def _por_distancia(notas):
    grupos = {}
    for x in notas:
        grupos.setdefault(x[7], []).append(x)
    saida = []
    for m, xs in sorted(grupos.items()):
        ys = [x for x in xs if x[5] is not None and x[6] is not None]
        media = lambda c, v: round(sum(abs(x[c] - x[3]) for x in v) / len(v) / 60, 2) if v else None  # noqa: E731
        # com modelo, os três nas mesmas previsões; sem, só a conta atual
        saida.append({"m": m, "n": len(ys or xs), "base": media(4, ys or xs),
                      "arvore": media(5, ys), "rede": media(6, ys)})
    return saida


def desenho(chaves, nome):
    """Tudo o que a tela precisa para refazer a conta da rede no aparelho: pesos, vieses e régua.

    Antes do primeiro treino só há o formato: os pesos vão vazios, para a tela não inventar.
    As linhas vistas depois do treino vêm no fim de `chaves`: a rede ainda não as conhece."""
    mod = _modelo
    minhas = list(mod["chaves"]) if mod else []
    todas = minhas + sorted(set(chaves) - set(minhas))
    conhece = len(minhas) if mod else len(todas)
    d = {"ok": True, "treinada": bool(mod), "entradas": ENTRADAS, "etapas": ETAPAS, "chaves": todas, "conhece": conhece,
         "nomes": [nome(k) for k in todas], "corte": CORRECAO_MAX, "epocas": 80,
         "camadas": [len(ENTRADAS) + conhece, *CAMADAS, 1], "clima": bool(mod and mod.get("clima")),
         "indices_clima": CLIMA, "redes": [], "filme": None}
    if not mod:
        return d
    d.update({c: [round(v, 6) for v in mod[c]] for c in ("media", "desvio")})
    d["redes"] = [[[[[round(p, 4) for p in li] for li in pesos], [round(v, 4) for v in vies]]
                   for pesos, vies in rede] for rede in mod["redes"]]
    if mod.get("regua_filme"):              # os modelos de antes da 0.565 não guardavam
        d["filme"] = {**mod["regua_filme"], "quadros": mod["filme"]}
    return d


def tela(notas_fn, resumo, agora, tz, nome=str):
    notas = notas_fn()
    p = placar(notas_fn, agora, tz)
    ult = [x for x in notas if x[0] >= agora - JANELA_S]
    with _lock:
        mod = _modelo
        uso = usos()
        fase = "uso" if uso else "teste" if mod else "juntando"
        return {"ok": True, "fase": fase, "uso": uso, "dados": resumo,
                "falta": falta_treinar(resumo), "treinando": _treinando, "erro": _estado["erro"],
                "numpy": dict(_numpy), "treinos": _estado["treinos"],
                "historico": [{**h, "linha": nome(h["linha"])} for h in _estado["historico"][::-1]],
                "linhas": [{"linha": nome(s), "uso": uso.get(s), "placar": x} for s, x in p["linhas"].items()], "placar": p["geral"], "janela_dias": JANELA_S // 86400,
                "erro_base": round(sum(abs(x[4] - x[3]) for x in ult) / len(ult) / 60, 2) if ult else None,
                "por_dia": _por_dia(notas, tz), "por_distancia": _por_distancia(ult),
                "treino": mod["relatorio"] if mod else None}

