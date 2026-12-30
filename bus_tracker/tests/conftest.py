import pytest

import acesso
import calcadas
import caminhada
import clima
import consultas
import entidades
import guardado
import rotas
import rotina
import semgps
import tracado
import variacoes


@pytest.fixture(autouse=True)
def disco_limpo(monkeypatch, tmp_path):
    """O que um teste guarda em disco não chega ao outro."""
    monkeypatch.setattr(guardado, "DIR", str(tmp_path / "guardado"))
    monkeypatch.setattr(guardado, "_desde", 0.0)
    monkeypatch.setattr(consultas, "ARQ", str(tmp_path / "consultas.json"))
    monkeypatch.setattr(consultas, "_dias", {})
    monkeypatch.setattr(tracado, "_pedir", lambda *_: None)       # nada de rede
    monkeypatch.setattr(tracado, "_formas", {})
    monkeypatch.setattr(acesso, "ARQ", str(tmp_path / "acessos.json"))
    monkeypatch.setattr(rotas, "de_carro", lambda *_: None)
    monkeypatch.setattr(rotina, "ARQ", str(tmp_path / "rotina.json"))
    monkeypatch.setattr(caminhada, "ARQ", str(tmp_path / "caminhadas.json"))
    caminhada.limpar()
    entidades.limpar()
    monkeypatch.setattr(semgps, "ARQ", str(tmp_path / "semgps.json"))
    rotina.limpar()
    semgps.limpar()
    acesso.limpar()
    guardado.limpar()
    clima.limpar()
    monkeypatch.setattr(clima, "ARQ", str(tmp_path / "clima.json"))
    monkeypatch.setattr(clima, "DIR_DADOS", str(tmp_path))
    yield
    guardado.limpar()


@pytest.fixture(autouse=True)
def sem_variacoes():
    calcadas.limpar()
    variacoes.limpar()
