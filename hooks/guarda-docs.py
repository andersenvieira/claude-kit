#!/usr/bin/env python3
"""Guarda dos documentos (PreToolUse Edit|Write|MultiEdit em .../docs/...).

Também PEDE OK DO DONO (permissionDecision "ask") para qualquer Write/Edit/MultiEdit no settings.json,
settings.local.json e em hooks/ da pasta do Claude (~/.claude ou CLAUDE_CONFIG_DIR): é onde ficam as proteções
do kit; o agente não as muda sozinho (o instalador escreve por fora, com backup).
Também pede ok para gravar docs/aprovacoes.md (o ok durável do dono): o agente não se autoaprova.

Também pede ok para dado pessoal (CPF, telefone) no texto novo: pode ser o contato público da empresa.

Kit roteamento F1. NEGA: segredo no texto novo; Write sobre
ESTADO_*.md que já existe (use Edit); `assunto:` diferente do que já está no arquivo; Edit que
acrescenta um 2º `ultimo:` num ESTADO (assunto misturado). SÓ AVISA: arquivo > 12 KB, `ultimo:` com
data futura.
"""
import datetime
import json
import os
import re
import sys
from pathlib import Path

LIMITE = 12 * 1024
SEGREDOS = [
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "chave privada"),
    (r"\b(?:sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|re_[A-Za-z0-9]{20,})", "chave de API"),
    (r"(?i)\b(?:senha|password|passwd|token|secret|api[_-]?key)\s*[=:]\s*[`'\"]?(?=[^\s`'\"]*\d)(?=[^\s`'\"]*[A-Za-z])[^\s`'\"]{12,}", "senha/token com valor"),
]
# Valor curto demais para ser negado sozinho; junto de dado pessoal, a pergunta esconderia a senha
SENHA_CURTA = r"(?i)\b(?:senha|password|passwd|token|secret|api[_-]?key)\s*[=:]\s*[`'\"]?(?=[^\s`'\"]*\d)[^\s`'\"]{4,}"
PII = [
    (r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", "CPF"),
    (r"(?<!\d)(?:\+?55\s?)?\(?\d{2}\)?\s?9\d{4}[-\s]?\d{4}(?!\d)", "telefone pessoal"),
]


def saida(tipo, msg):
    if tipo in ("deny", "ask"):
        prefixo = "Bloqueado pela guarda-docs: " if tipo == "deny" else "guarda-docs: "
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
              "permissionDecision": tipo,
              "permissionDecisionReason": prefixo + msg}}, ensure_ascii=False))
    else:
        print(json.dumps({"systemMessage": "⚠ " + msg}, ensure_ascii=False))


def _pastas_do_claude():
    pastas = {os.path.normcase(os.path.realpath(os.path.expanduser("~/.claude")))}
    cfg = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    if cfg:
        pastas.add(os.path.normcase(os.path.realpath(os.path.expanduser(cfg))))
    return pastas


def protegido(caminho):
    """True se for o settings.json/settings.local.json ou algo dentro de hooks/ da pasta do Claude (segue .. e links)."""
    real = os.path.normcase(os.path.realpath(os.path.expanduser(caminho)))
    for base in _pastas_do_claude():
        if real.startswith(base + os.sep):
            partes = real[len(base) + 1:].replace("\\", "/").split("/")
            if partes[0] == "hooks" and len(partes) > 1:
                return True
            if len(partes) == 1 and partes[0] in ("settings.json", "settings.local.json"):
                return True
    return False


def textos(ti, nome):
    if nome == "Write":
        return [ti.get("content") or ""]
    if nome == "MultiEdit":
        return [e.get("new_string") or "" for e in ti.get("edits") or []]
    return [ti.get("new_string") or ""]


def avaliar(dados, hoje=None):
    nome = dados.get("tool_name")
    ti = dados.get("tool_input") or {}
    if nome not in ("Write", "Edit", "MultiEdit"):
        return None
    caminho = ti.get("file_path") or ""
    if caminho and protegido(caminho):
        return ("ask", "isto muda o settings.json ou um hook do kit (as proteções da máquina). Só com o ok do dono; "
                "para atualizar o kit use /kit-atualizar.")
    if caminho:
        caminho = os.path.normpath(caminho)  # docs/./aprovacoes.md, docs//aprovacoes.md e docs/x/../aprovacoes.md valem o mesmo arquivo
    real = os.path.realpath(os.path.expanduser(caminho)) if caminho else ""  # atalho (link) para o mesmo arquivo
    if caminho and any(re.search(r"(?:^|[\\/])docs[\\/]aprovacoes\.md\Z", c) for c in (caminho, real)):
        return ("ask", "docs/aprovacoes.md é o ok durável do dono: só registre depois de o dono dizer ok na conversa "
                "(formato `data | ação | alvo | \"ok <dono>\"`). Sem o ok dele, não grave.")
    if "/docs/" not in caminho.replace("\\", "/"):
        return None
    novo = "\n".join(textos(ti, nome))
    for padrao, rotulo in SEGREDOS:
        if re.search(padrao, novo):
            return ("deny", rotulo + " no texto novo de " + Path(caminho).name + ". Tire do documento; segredo vai pro cofre.")
    pessoal = next((rotulo for padrao, rotulo in PII if re.search(padrao, novo)), None)
    if pessoal and re.search(SENHA_CURTA, novo):
        return ("deny", pessoal + " e senha no texto novo de " + Path(caminho).name + ". Tire a senha; segredo vai pro cofre.")
    arq = Path(caminho)
    existe = arq.is_file()
    if nome == "Write" and existe and re.fullmatch(r"ESTADO_.*\.md", arq.name):
        return ("deny", "Write sobre ESTADO existente apaga o histórico. Use Edit na parte que muda.")
    avisos = []
    atual = arq.read_text(encoding="utf-8", errors="replace") if existe else ""
    tam = len(novo.encode()) if nome == "Write" else len(atual.encode()) + len(novo.encode()) - len((ti.get("old_string") or "").encode())
    if tam > LIMITE:
        avisos.append("%s passa de 12 KB (%d KB): divida ou enxugue" % (arq.name, tam // 1024))
    hoje = hoje or datetime.date.today()
    for d, m in re.findall(r"(?m)^ultimo:\s*(\d{1,2})/(\d{1,2})", novo):
        try:
            data = datetime.date(hoje.year, int(m), int(d))
        except ValueError:
            continue
        if data > hoje:
            avisos.append("`ultimo:` com data futura (%s/%s)" % (d, m))
    m_novo = re.search(r"(?m)^assunto:\s*(.+)$", novo)
    m_vel = re.search(r"(?m)^assunto:\s*(.+)$", atual)
    if m_novo and m_vel and m_novo.group(1).strip() != m_vel.group(1).strip():
        return ("deny", "assunto mudou: '%s' → '%s'. Outro assunto vai em ESTADO próprio; no mesmo assunto, atualize com Edit sem trocar o `assunto:`." % (m_vel.group(1).strip(), m_novo.group(1).strip()))
    if existe and nome == "Edit" and re.fullmatch(r"ESTADO_.*\.md", arq.name):
        conta = lambda s: len(re.findall(r"(?m)^ultimo:", s))
        depois = atual.replace(ti.get("old_string") or "", ti.get("new_string") or "", 1)
        if conta(atual) >= 1 and conta(depois) > conta(atual):
            return ("deny", "%s já tem `ultimo:`; um 2º indica assunto misturado. Atualize o `ultimo:` existente ou crie ESTADO próprio." % arq.name)
    if pessoal:  # por último: o que é negado acima não vira pergunta
        return ("ask", pessoal + " no texto novo de " + arq.name + ". Aprove só se for público (ex.: contato da empresa).")
    return ("warn", "; ".join(avisos)) if avisos else None


def main():
    try:
        dados = json.load(sys.stdin)
    except Exception:
        return
    r = avaliar(dados)
    if r:
        saida(*r)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a guarda nunca pode travar a sessão
