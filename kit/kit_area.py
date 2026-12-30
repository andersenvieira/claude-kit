"""Área de teste: ~/testes/<PROJETO>/<AAAAMMDD>-<assunto>. Usado por `kit area`, pelo `kit shot` e pelo guarda-sistema.
Apagar nunca sai de ~/testes: nome validado; atalho (link simbólico ou junção do Windows) e montagem não são percorridos."""
import datetime
import errno
import os
import re
import shutil
import stat
import sys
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
    """Sempre uma pasta nova (`<data>-<assunto>`, depois `+2`, `+3`...): outra sessão com o mesmo assunto tem a dela."""
    _validar(assunto)
    base = pasta_projeto(projeto)
    nome = f"{datetime.date.today():%Y%m%d}-{assunto}"
    for n in range(1, 1000):
        caminho = base / (nome if n == 1 else f"{nome}+{n}")  # `+` não entra em nome de assunto: não se confunde
        _sem_atalho(caminho)
        try:
            os.makedirs(base, mode=0o700, exist_ok=True)
            os.mkdir(caminho, 0o700)
            return caminho
        except (FileExistsError, FileNotFoundError):  # de outra sessão, ou o `fechar` dela tirou o projeto vazio agora
            continue
    raise Recusa(f"não consegui criar a área {base / nome}")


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
    """Apaga a árvore. De atalho sai só o próprio link. Somente leitura é liberado (o Windows não apaga arquivo assim,
    como os do .git; no Linux é a pasta que trava). O que não sair vai para `falhas` e o resto segue; o que já saiu (outro
    `fechar` ao mesmo tempo) não é falha."""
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
            elif _preparar(caminho):
                _um_a_um(caminho, st, falhas)
            else:  # o rmtree não segue link trocado no meio do caminho (no Linux)
                _apagar_arvore(caminho, falhas)
        else:
            try:
                os.unlink(caminho)
            except PermissionError:
                _liberar(caminho, st, stat.S_IWUSR)
                os.unlink(caminho)
    except FileNotFoundError:
        return
    except OSError as e:
        falhas.append((caminho, e.strerror or str(e)))


def _preparar(caminho):
    """Libera as pastas sem permissão e diz se há junção ou montagem dentro (aí o rmtree não serve: ele entraria)."""
    fila, especial = [str(caminho)], False
    while fila:
        pasta = fila.pop()
        try:
            st = os.lstat(pasta)
            if _atalho(st):
                especial = especial or stat.S_ISDIR(st.st_mode)
                continue
            if os.path.ismount(pasta):
                especial = True
                continue
            _liberar(pasta, st, stat.S_IRWXU)
            with os.scandir(pasta) as itens:
                fila += [i.path for i in itens if i.is_dir(follow_symlinks=False)]
        except OSError:
            continue
    return especial


def _um_a_um(caminho, st, falhas):
    _liberar(caminho, st, stat.S_IRWXU)
    with os.scandir(caminho) as itens:
        nomes = [i.path for i in itens]
    antes = len(falhas)
    for nome in nomes:
        apagar(nome, falhas)
    if len(falhas) == antes:
        os.rmdir(caminho)


def _apagar_arvore(caminho, falhas):
    def tratar(funcao, item, erro):
        erro = erro if isinstance(erro, BaseException) else erro[1]  # Python antes do 3.12 manda o exc_info
        if isinstance(erro, PermissionError) and funcao in (os.unlink, os.rmdir):
            try:
                st = os.lstat(item)
                if not _atalho(st):
                    _liberar(item, st, stat.S_IWUSR)
                funcao(item)
                return
            except OSError as e:
                erro = e
        if isinstance(erro, FileNotFoundError):
            return
        if erro.errno == errno.ENOTEMPTY and any(c.startswith(str(item) + os.sep) for c, _ in falhas):
            return  # a pasta só ficou porque algo dentro dela já está na lista
        falhas.append((str(item), erro.strerror or str(erro)))

    shutil.rmtree(caminho, **{"onexc" if sys.version_info >= (3, 12) else "onerror": tratar})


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


def fechar(projeto, nome):
    """Apaga uma área: pelo nome da pasta que o `criar` imprimiu, ou pelo assunto quando só há uma dele (com mais de uma,
    recusa: pode ser de outra sessão). Devolve (apagadas, atalhos deixados, falhas)."""
    if not re.fullmatch(r"[0-9]{8}-" + NOME.pattern + r"\+[0-9]+", nome):
        _validar(nome)
    base = pasta_projeto(projeto)
    try:
        existentes = sorted(os.listdir(base)) if base.is_dir() else []
    except FileNotFoundError:
        existentes = []
    if re.match(r"[0-9]{8}-", nome) and nome in existentes:
        achadas = [base / nome]
    else:
        padrao = re.compile(r"[0-9]{8}-" + re.escape(nome) + r"(?:\+[0-9]+)?")
        achadas = [base / n for n in existentes if padrao.fullmatch(n)]
        if len(achadas) > 1:
            raise Recusa(f"há mais de uma área com o assunto {nome} ({', '.join(a.name for a in achadas)}): outra sessão pode "
                         "estar usando. Feche pelo nome da pasta que o `criar` imprimiu")
    atalhos = [a for a in achadas if eh_atalho(a)]
    alvos = [a for a in achadas if a not in atalhos and a.is_dir()]
    if not alvos and not atalhos:
        raise Recusa(f"nada aberto para {projeto} {nome}")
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
