"""Área de teste: ~/testes/<PROJETO>/<AAAAMMDD>-<assunto>. Usado por `kit area`, pelo `kit shot` e pelo guarda-sistema.
Apagar nunca sai de ~/testes: nome validado; atalho (link simbólico ou junção do Windows) e montagem não são percorridos."""
import datetime
import os
import re
import stat
import time
from pathlib import Path

NOME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9_-])?")  # sem ponto no fim: o Windows o ignora
RESERVADOS = re.compile(r"(?i)(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?")  # dispositivos do Windows
ATRIBUTO_REPARSE = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT: junção e link do Windows
DIAS_SOBRA = 7


class Recusa(Exception):
    pass


def raiz():
    return Path.home() / "testes"


def _atalho(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & ATRIBUTO_REPARSE)


def eh_atalho(caminho):
    try:
        return _atalho(os.lstat(caminho))
    except OSError:
        return False


def raiz_segura():
    """~/testes resolvido, para quem libera gravação ali; None se ela é um atalho (aí aponta para fora)."""
    if eh_atalho(raiz()):
        return None
    try:
        return raiz().resolve()
    except (OSError, RuntimeError):
        return None


def _validar(nome, reservado=False):
    if not NOME.fullmatch(nome) or (reservado and RESERVADOS.fullmatch(nome)):
        raise Recusa(f"nome inválido: {nome!r} (letras, números, ponto, traço e sublinhado)")


def _sem_atalho(caminho):
    if eh_atalho(caminho):
        raise Recusa(f"é um atalho (link), não mexo: {caminho}")


def pasta_projeto(projeto):
    _validar(projeto, reservado=True)
    _sem_atalho(raiz())
    base = raiz() / projeto
    _sem_atalho(base)
    return base


def criar(projeto, assunto):
    _validar(assunto)
    caminho = pasta_projeto(projeto) / f"{datetime.date.today():%Y%m%d}-{assunto}"
    _sem_atalho(caminho)
    os.makedirs(caminho, mode=0o700, exist_ok=True)
    return caminho


def _subpastas(pasta):
    """Pastas de verdade dentro de `pasta` (nem arquivo, nem atalho), em ordem. Pasta que não dá para ler: nada."""
    try:
        nomes = sorted(os.listdir(pasta))
    except OSError:
        return []
    return [pasta / n for n in nomes if not eh_atalho(pasta / n) and (pasta / n).is_dir()]


def medir(caminho):
    """(bytes, dias sem mudança) sem entrar em atalho."""
    total, recente, fila = 0, os.lstat(caminho).st_mtime, [str(caminho)]
    while fila:
        try:
            with os.scandir(fila.pop()) as itens:
                nomes = [i.path for i in itens]
        except OSError:
            continue
        for nome in nomes:
            try:
                st = os.lstat(nome)
            except OSError:
                continue
            total += st.st_size
            recente = max(recente, st.st_mtime)
            if stat.S_ISDIR(st.st_mode) and not _atalho(st):
                fila.append(nome)
    return total, int((time.time() - recente) // 86400)


def abertas():
    """[(projeto, nome da área, caminho)]."""
    _sem_atalho(raiz())
    return [(projeto.name, area.name, area) for projeto in _subpastas(raiz()) for area in _subpastas(projeto)]


def apagar(caminho, falhas):
    """Apaga a árvore. De atalho sai só o próprio link. Somente leitura é liberado antes (o Windows não apaga arquivo
    assim, como os do .git; no Linux é a pasta que trava). O que não sair vai para `falhas` e o resto segue."""
    try:
        st = os.lstat(caminho)
        if _atalho(st):
            try:
                os.unlink(caminho)
            except OSError:
                os.rmdir(caminho)  # junção ou link de pasta do Windows: tira o link, não o que está lá
        elif stat.S_ISDIR(st.st_mode):
            if os.path.ismount(caminho):
                falhas.append((caminho, "é um ponto de montagem: desmonte antes"))
                return
            _liberar(caminho, st, stat.S_IRWXU)
            with os.scandir(caminho) as itens:
                nomes = [i.path for i in itens]
            antes = len(falhas)
            for nome in nomes:
                apagar(nome, falhas)
            if len(falhas) == antes:
                os.rmdir(caminho)
        else:
            try:
                os.unlink(caminho)
            except PermissionError:
                _liberar(caminho, st, stat.S_IWUSR)
                os.unlink(caminho)
    except OSError as e:
        falhas.append((caminho, e.strerror or str(e)))


def _liberar(caminho, st, bits):
    """Só para o que não é atalho (chmod seguiria o link). Sem poder mudar, quem apaga em seguida relata o erro."""
    if st.st_mode & bits != bits:
        try:
            os.chmod(caminho, stat.S_IMODE(st.st_mode) | bits)
        except OSError:
            pass


def _caminho_longo(caminho):
    """No Windows, caminho com mais de 260 letras (node_modules) só abre com o prefixo \\\\?\\."""
    inteiro = os.path.abspath(str(caminho))
    if os.name == "nt" and not inteiro.startswith("\\\\"):
        return "\\\\?\\" + inteiro
    return inteiro


def fechar(projeto, assunto):
    """Apaga as áreas desse assunto (qualquer data). Devolve (apagadas, atalhos deixados, falhas)."""
    _validar(assunto)
    base = pasta_projeto(projeto)
    padrao = re.compile(r"[0-9]{8}-" + re.escape(assunto))
    achadas = [base / n for n in sorted(os.listdir(base)) if padrao.fullmatch(n)] if base.is_dir() else []
    atalhos = [a for a in achadas if eh_atalho(a)]
    alvos = [a for a in achadas if a not in atalhos and a.is_dir()]
    if not alvos and not atalhos:
        raise Recusa(f"nada aberto para {projeto} {assunto}")
    apagadas, falhas = [], []
    for alvo in alvos:
        antes = len(falhas)
        apagar(_caminho_longo(alvo), falhas)
        if len(falhas) == antes:
            apagadas.append(alvo)
    try:
        base.rmdir()  # só sai se ficou vazia
    except OSError:
        pass
    return apagadas, atalhos, falhas
