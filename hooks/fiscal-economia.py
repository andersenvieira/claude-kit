#!/usr/bin/env python3
"""Fiscal de economia do Claude Code.

Dois eventos, um script:

  SessionStart      aponta os arquivos de retomada (docs/ESTADO*.md) do projeto e
                    entrega o mais recente. As regras ficam no CLAUDE.md global.

  UserPromptSubmit  mede a conversa (tokens de contexto da última resposta e imagens
                    lidas). Passou do limite, avisa o modelo — que grava o estado
                    e pede o /clear — e mostra uma linha para o usuário.

O /clear em si é comando da interface: só o usuário pode dar. O fiscal garante
que a hora certa nunca passe despercebida.

Limites ajustáveis nas constantes abaixo.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# Windows usa cp1252 por padrão: entrada/saída do hook sempre em UTF-8.
for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

# ------------------------------------------------------------------ limites
CLEAR = {"ctx_k": 100, "imagens": 60}    # ponto único: fecha o pedido, caixa do /clear no fim; o próximo é travado
LINHA_CLEAR = ("Linha do /clear (mesmo formato SEMPRE, em todo modelo): no FIM da resposta, como última coisa, "
               "a linha \"👉 Digite `/clear` e cole (mudou algo? cole e, na mesma mensagem, diga o que mudou):\" "
               "e, na linha seguinte, um bloco de código (três crases) contendo SÓ \"continuar <projeto> <assunto exato>\" "
               "— nunca o continuar solto no texto. Sem pendência: \"👉 Digite `/clear` e mande o próximo pedido\", sem bloco.")
FURA_TRAVA = "++"                        # prefixo que deixa passar mesmo acima da trava
PENDENTE_VALE_S = 30 * 60                # pedido guardado vale 30 min para a sessão nova

ESTADO_DIR = Path.home() / ".claude/fiscal-estado"
USO_CACHE_S = 120                        # uso (5h/semana): 2 min de cache reduz as leituras do token OAuth


def uso_da_conta():
    """Percentual de 5h e semanal (mesma fonte do /usage), com cache; None se falhar."""
    cache = ESTADO_DIR / "uso.json"
    import time
    try:
        c = json.loads(cache.read_text(encoding="utf-8"))
        if time.time() - c["t"] < USO_CACHE_S:
            return c
    except Exception:
        pass
    try:
        import urllib.request
        cred = json.loads((Path.home() / ".claude/.credentials.json").read_text(encoding="utf-8"))
        req = urllib.request.Request("https://api.anthropic.com/api/oauth/usage", headers={
            "Authorization": "Bearer " + cred["claudeAiOauth"]["accessToken"],
            "anthropic-beta": "oauth-2025-04-20"})
        d = json.load(urllib.request.urlopen(req, timeout=3))
        c = {"t": time.time(), "h5": d["five_hour"]["utilization"], "sem": d["seven_day"]["utilization"],
             # franquia semanal separada por modelo: campos seven_day_<modelo> (antigos) e a lista
             # "limits" (kind weekly_scoped, scope.model.display_name), quando a conta devolve
             "por_modelo": {
                 **{k[10:]: v["utilization"] for k, v in d.items()
                    if k.startswith("seven_day_") and isinstance(v, dict)
                    and v.get("utilization") is not None},
                 **{lim["scope"]["model"]["display_name"].lower(): lim["percent"]
                    for lim in d.get("limits") or []
                    if lim.get("kind") == "weekly_scoped" and lim.get("percent") is not None
                    and ((lim.get("scope") or {}).get("model") or {}).get("display_name")}}}
        ESTADO_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(c), encoding="utf-8")
        return c
    except Exception:
        print("fiscal-economia: medidor de cota indisponível", file=sys.stderr)
        return None


def ler_entrada():
    try:
        return json.load(sys.stdin)
    except Exception:
        return {}


def responder(evento, contexto=None, mensagem=None):
    saida = {}
    if contexto:
        saida["hookSpecificOutput"] = {"hookEventName": evento, "additionalContext": contexto}
    if mensagem:
        saida["systemMessage"] = mensagem
    print(json.dumps(saida, ensure_ascii=False))


def _pendente_path(cwd):
    """Pastas genéricas (/, /home, ~) valem a mesma chave: o pedido guardado numa delas
    precisa ser achado por uma sessão nova aberta em outra."""
    c = "~" if pasta_generica(cwd) else str(cwd).rstrip("/\\") or "/"
    return ESTADO_DIR / ("pendente-" + re.sub(r"[^A-Za-z0-9]+", "_", c).strip("_") + ".json")


def ler_pendente(cwd, sessao):
    """Pedido guardado pela trava, de OUTRA sessão nesta pasta, com até 30 min. Velho é apagado."""
    p = _pendente_path(cwd)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    if datetime.now().timestamp() - d.get("ts", 0) > PENDENTE_VALE_S:
        p.unlink(missing_ok=True)
        return None
    if d.get("sessao") == sessao:
        return None
    return d


def reivindicar_pendente(cwd, sessao):
    """Só a sessão aberta por /clear (SessionStart source=clear) fica dona do pedido guardado.
    Sessão paralela na mesma pasta (startup/resume) nunca o recebe."""
    d = ler_pendente(cwd, sessao)
    if not d or d.get("para") not in (None, sessao):
        return None
    d["para"] = sessao
    _pendente_path(cwd).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def entregar_pendente(cwd, sessao):
    d = ler_pendente(cwd, sessao)
    if not d or d.get("para") != sessao:
        return ""
    _pendente_path(cwd).unlink(missing_ok=True)
    return (f"[pedido guardado pela trava às {d.get('hora', '?')}, assunto: "
            f"{d.get('assunto') or 'ver ESTADO mais recente'}]\n<pedido_guardado>\n{d.get('texto', '')}\n"
            "</pedido_guardado>\nLeia o ESTADO desse assunto e siga o pedido guardado. A mensagem atual do "
            "usuário MANDA sobre ele: se disser o que mudou (ou outra coisa), vale a mensagem atual. "
            "Na 1ª resposta, diga em 1 linha o que vai fazer antes de editar qualquer coisa.")


def eh_retorno_de_agente(prompt):
    """Hand-back de subagente/tarefa em segundo plano chega como UserPromptSubmit; não é pedido do usuário."""
    p = prompt.lstrip()
    return p.startswith(("<agent-message", "<task-notification")) or "[Subagent hand-back]" in p[:400]


def travar(dados, m, ja_avisado):
    """Depois do pedido de /clear (ponto único): guarda o pedido e bloqueia. Devolve True se bloqueou."""
    prompt = str(dados.get("prompt") or "")
    if not ja_avisado or not passou(m, CLEAR) or prompt.lstrip().startswith((FURA_TRAVA, "/")):
        return False
    if eh_retorno_de_agente(prompt):  # relatório de agente nunca é barrado: a sessão consolida antes do /clear
        return False
    cwd = dados.get("cwd") or os.getcwd()
    sessao = dados.get("session_id") or "sem-sessao"
    try:
        assunto = (ESTADO_DIR / "titulos" / sessao).read_text(encoding="utf-8").strip()
    except Exception:
        assunto = ""
    ESTADO_DIR.mkdir(parents=True, exist_ok=True)
    agora = datetime.now()
    _pendente_path(cwd).write_text(json.dumps({
        "texto": prompt, "assunto": assunto, "hora": agora.strftime("%H:%M"),
        "ts": agora.timestamp(), "sessao": sessao, "cwd": str(cwd)}, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"decision": "block", "reason": (
        f"Pedido guardado ({m['ctx_k']:.0f}k). Digite /clear e mande ok. "
        f"(Passar mesmo assim: comece com {FURA_TRAVA})")}, ensure_ascii=False))
    return True


def pasta_generica(cwd):
    # Raiz ou pasta dos usuários: /, /home, ~ (Linux/macOS) e C:\, C:\Users (Windows).
    p = Path(cwd)
    return p == Path(p.anchor) or p == Path.home() or p == Path.home().parent


def arquivos_de_retomada(cwd):
    # Só o projeto da pasta atual: ela mesma e o pai (app/ dentro do repo).
    # Subir mais traria os ESTADO de outros projetos vizinhos.
    achados = []
    bases = [Path(cwd), Path(cwd).parent]
    # Sessão da máquina (celular abre em /home; VS Code às vezes em /): ESTADOs de ~/docs.
    if pasta_generica(cwd):
        bases.append(Path.home())
    for base in bases:
        # docs/cerebro/ é o lugar novo dos ESTADO de projeto; arquivo/ fica de fora.
        for p in [*base.glob("docs/ESTADO*.md"), *base.glob("docs/cerebro/ESTADO*.md")]:
            if p not in achados:
                achados.append(p)
    # Mais recente primeiro: o assunto em andamento não pode ficar fora dos 5.
    # Vale a data de conversa (`atualizado:`), não a do arquivo: edição em massa de
    # cabeçalhos mexe no arquivo sem ninguém ter falado do assunto.
    achados.sort(key=data_de_conversa, reverse=True)
    return achados


def data_de_conversa(p):
    mtime = p.stat().st_mtime
    arq = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
    try:
        for l in p.read_text(encoding="utf-8", errors="ignore").splitlines()[1:12]:
            if l.startswith("atualizado:"):
                data = l.partition(":")[2].strip()[:16]
                # Mesmo dia: a hora do arquivo desempata; data antiga: só ela vale.
                return (arq if arq.startswith(data[:10]) else data, mtime)
    except OSError:
        pass
    return (arq, mtime)


def inicio_de_sessao(dados):
    partes = []
    cwd = dados.get("cwd") or os.getcwd()
    d = reivindicar_pendente(cwd, dados.get("session_id")) if dados.get("source") == "clear" else None
    if d:
        # Pedido guardado pela trava: só ele, sem lista de retomada nem menu.
        assunto = d.get("assunto") or "assunto anterior"
        linha = f"Pedido guardado ({assunto}, {d.get('hora', '?')}): mande ok."
        responder("SessionStart", linha + " Ao receber a próxima mensagem, siga o pedido guardado "
                  "(o hook o entrega); não mostre lista de assuntos.", linha)
        return
    generico = pasta_generica(cwd)
    todos = arquivos_de_retomada(cwd)
    retomada = todos[:5]
    if generico and len(retomada) > 1:
        # Pasta genérica: só o bloco curto do mapa (teto 1.200 caracteres), não a lista inteira.
        try:
            bloco = subprocess.run([sys.executable, str(Path.home() / ".claude/bin/mapa.py"), "abertura"],
                                   capture_output=True, text=True, timeout=5).stdout.strip()
        except OSError:
            bloco = ""
        if bloco:
            responder("SessionStart", bloco + "\nPedido claro: leia o ESTADO dele (caminho acima ou "
                      "`mapa.py busca <termo>`). Só \"continuar\": mostre a lista numerada (data + título em "
                      "palavras comuns + última ação, sem nome de arquivo) e pergunte o número. LONGO = enxugar.")
            return
    if retomada:
        linhas = []
        for p in retomada:
            try:
                n = sum(1 for _ in p.open(encoding="utf-8", errors="ignore"))
            except OSError:
                n = 0
            extra = " — LONGO: enxugue para ~40 linhas e mova o histórico para HISTORICO_*.md" if n > 60 else ""
            # O nome do arquivo não diz do que se falou: mostrar quando, assunto e resumo.
            campos = {}
            try:
                for l in p.read_text(encoding="utf-8", errors="ignore").splitlines()[1:12]:
                    if l.strip() == "---":
                        break
                    k, _, v = l.partition(":")
                    campos[k.strip()] = v.strip()
            except OSError:
                pass
            d = data_de_conversa(p)[0]
            quando = f"{d[8:10]}/{d[5:7]}" + (d[10:] if len(d) > 10 else "")
            desc = " — ".join(x for x in (campos.get("titulo") or campos.get("assunto"),
                                         campos.get("ultimo") or campos.get("resumo")) if x)
            linhas.append(f"- {quando} · {desc or p.stem} ({p}, {n} linhas){extra}")
        partes.append("Arquivos de retomada neste projeto, mais recente primeiro (HISTORICO_*.md não se lê na retomada):\n"
                      + "\n".join(linhas))
        if len(todos) > 5:
            # O usuário não quer assunto escondido: sempre oferecer a lista maior.
            partes.append(
                f"Há mais {len(todos) - 5} ESTADO aqui fora destes 5 (lista completa por data: "
                f"`ls -t {Path(todos[0]).parent}/ESTADO_*.md`; todos os projetos: ~/docs/MAPA.md). "
                "Ao mostrar a lista ao usuário (ele usa voz): numerar, cada item = data + título em palavras comuns + a última ação falada; sem nome de arquivo nem sublinhado. Termine oferecendo: \"ver 10 · ver 15 · ver todos\"."
            )
        if generico and len(retomada) > 1:
            # Pasta genérica (/, /home, ~) com vários assuntos em aberto: não dar prioridade
            # a nenhum. "Continuar" sozinho não escolhe — ver memória continuar-nao-presume-topico.
            mapa = ""
            try:
                mapa = subprocess.run(
                    [sys.executable, str(Path.home() / ".claude/bin/mapa.py"), "abertos"],
                    capture_output=True, text=True, timeout=5,
                ).stdout.strip()
            except OSError:
                pass
            if mapa:
                partes.append("Mapa de assuntos abertos em toda a máquina (`mapa.py abertos`):\n" + mapa)
            partes.append(
                "Vários assuntos em aberto nesta pasta genérica, nenhum é \"o atual\". Se o pedido "
                "já deixar claro o assunto (ou o fio desta conversa já deixou), leia o ESTADO "
                "correspondente (lista acima ou mapa). Se o pedido for só \"continuar\"/\"segue\" sem dizer "
                "qual, mostre a lista numerada e pergunte só o número — sem ler nenhum ESTADO ainda."
            )
        else:
            # Um único ESTADO em aberto (ou pasta de projeto específico): vem inteiro, o
            # usuário não precisa digitar "continuar de".
            atual = max(retomada, key=lambda p: p.stat().st_mtime)
            try:
                corpo = "\n".join(atual.read_text(encoding="utf-8", errors="ignore").splitlines()[:70])
            except OSError:
                corpo = ""
            if corpo:
                partes.append(
                    f"[retomada] ESTADO mais recente ({atual}):\n{corpo}\n\n"
                    "Se o pedido do usuário for \"continuar\"/\"segue\" ou tratar deste assunto, retome "
                    "daqui sem reler o arquivo. Se tiver pendência e o pedido for vago, siga a pendência. "
                    "Se o pedido for de outro assunto, leia o ESTADO desse assunto (lista acima), se houver."
                )
    if partes:
        responder("SessionStart", "\n\n".join(partes))


def medir(transcript):
    """Contexto = entrada total (nova + cache) da última resposta da conversa principal.
    Modelo: o esperado é o da primeira resposta depois do último /model; o atual, o da última."""
    ctx = imagens = 0
    esperado = atual = None
    try:
        with open(transcript, encoding="utf-8", errors="ignore") as f:
            for linha in f:
                imagens += linha.count('"type":"image"') + linha.count('"type": "image"')
                if "<command-name>/model</command-name>" in linha:
                    esperado = None  # troca pedida pelo usuário: vale o que vier depois
                if '"usage"' not in linha:
                    continue
                try:
                    msg = json.loads(linha)
                except Exception:
                    continue
                if msg.get("isSidechain"):
                    continue
                u = (msg.get("message") or {}).get("usage") or {}
                total = (u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                         + u.get("cache_creation_input_tokens", 0))
                if total:
                    ctx = total
                modelo = (msg.get("message") or {}).get("model") or ""
                if modelo and not modelo.startswith("<"):
                    esperado, atual = esperado or modelo, modelo
    except OSError:
        pass
    return {"ctx_k": ctx / 1000, "imagens": imagens, "esperado": esperado, "atual": atual}


def familia(modelo):
    return next((f for f in ("opus", "fable", "sonnet", "haiku") if f in (modelo or "")), modelo)


def caiu_de_modelo(m):
    """Troca que o usuário não pediu. No opusplan, opus<->sonnet é o normal."""
    de, para = familia(m["esperado"]), familia(m["atual"])
    if not de or not para or m["esperado"] == m["atual"]:
        return False
    try:
        cfg = json.loads((Path.home() / ".claude/settings.json").read_text()).get("model", "")
    except Exception:
        cfg = ""
    return not ("opusplan" in cfg and {de, para} <= {"opus", "sonnet"})


def passou(medida, limite):
    return [k for k in limite if medida[k] >= limite[k]]


def eh_pedido_vago(prompt):
    """Detecta pedido vago ou aberto (intenção ampla sem comando técnico direto)."""
    if not prompt:
        return False
    p = prompt.strip().lower()
    palavras = re.findall(r'\b\w+\b', p)
    if not palavras:
        return False
    padroes_vagos = [
        r'^(ainda\s+)?tem(os)?\s+pend[eê]ncia',
        r'\b(o\s+que\s+(mais\s+)?(d[aá]\s+(pra|para)\s+fazer|podemos|falta|fazer))\b',
        r'\b(melhor[ae]|arrum[ae]|ajust[ae]|otimiz[ae]|organiz[ae])\s+(isso|aqui|o\s+sistema|tudo)\s*[.!?]?$',
        r'\b(d[aá]|d[eê])\s+uma\s+olhada\s+(em\s+)?(tudo|geral|no\s+sistema)\b',
    ]
    for padrao in padroes_vagos:
        if re.search(padrao, p):
            return True
    if len(palavras) <= 4 and not p.startswith("/") and p not in ("sim", "não", "nao", "ok", "continuar", "segue"):
        vagos_curtos = {"melhorar", "arrumar", "ajustar", "analisar", "verificar", "olhar", "revisar", "pendencias", "pendências", "pendencia", "pendência"}
        if any(w in vagos_curtos for w in palavras):
            return True
    return False


def pede_opus(prompt):
    """Retorna (True, motivo) se o pedido exigir Opus (nível 3 ou vago)."""
    if not prompt:
        return False, ""
    p = prompt.strip().lower()
    if re.search(r'\[?n[ií]vel\s*3\]?', p):
        return True, "nível 3 explícito"
    if re.search(r'\b(planej[ae]|planejar|planejamento|brainstorm|desenhar|novo fluxo|nova funcionalidade|novo módulo|refatorar fluxo)\b', p):
        return True, "planejamento/fluxo novo"
    if eh_pedido_vago(prompt):
        return True, "pedido vago"
    return False, ""


def a_cada_mensagem(dados):
    transcript = dados.get("transcript_path")
    sessao = dados.get("session_id") or "sem-sessao"
    prompt = str(dados.get("prompt") or "")

    entrega = entregar_pendente(dados.get("cwd") or os.getcwd(), sessao)

    # Roteador de modelo (Fase 4: nível 3 / pedido vago pede Opus e ficha de 5 linhas)
    precisa_opus, motivo = pede_opus(prompt)
    modelo_sessao = ""
    try:
        cfg = json.loads((Path.home() / ".claude/settings.json").read_text()).get("model", "")
        modelo_sessao = familia(cfg)
    except Exception:
        pass

    if transcript and os.path.exists(transcript):
        m = medir(transcript)
        if m.get("atual"):
            modelo_sessao = familia(m["atual"])
        elif m.get("esperado"):
            modelo_sessao = familia(m["esperado"])
    else:
        m = {"ctx_k": 0.0, "imagens": 0, "esperado": None, "atual": None}

    roteador_ctx = ""
    roteador_msg = None
    if precisa_opus:
        if modelo_sessao != "opus":
            roteador_ctx = (f"🔴 ROTEADOR: pedido ({motivo}) é camada 3. Prancheta: skill brainstorm e EnterPlanMode "
                            "(no opusplan o Opus assume com a conversa inteira). Agent opus só para trabalho isolado "
                            "(arquiteto/revisor-seg). Não peça /model nem /effort ao usuário. "
                            "Abra obrigatoriamente com a ficha de 5 linhas da skill correspondente "
                            "(1. Entendi assim; 2. O que já existe; 3. Ferramentas; 4. O que falta decidir; 5. Critério de pronto) "
                            "antes de qualquer código ou execução.")
            roteador_msg = None
        else:
            roteador_ctx = (f"[roteador] Pedido ({motivo}): abra obrigatoriamente com a ficha de 5 linhas "
                            "(1. Entendi assim; 2. O que já existe; 3. Ferramentas; 4. O que falta decidir; 5. Critério de pronto) "
                            "antes de qualquer código ou execução.")

    if not transcript or not os.path.exists(transcript):
        ctx = "\n\n".join(x for x in (entrega, roteador_ctx) if x)
        if ctx:
            responder("UserPromptSubmit", ctx, roteador_msg)
        return

    ESTADO_DIR.mkdir(parents=True, exist_ok=True)
    marca = ESTADO_DIR / f"{sessao}.json"
    try:
        visto = json.loads(marca.read_text())
    except Exception:
        visto = {}

    if travar(dados, m, visto.get("clear")):
        return

    resumo = f"{m['ctx_k']:.0f}k tokens de contexto, {m['imagens']} imagens"
    nivel = None
    if passou(m, CLEAR) and not visto.get("clear"):
        nivel, visto["clear"] = "clear", True

    def delta(chave, valor):
        ini = visto.setdefault(chave + "_ini", valor)
        ult = visto.get(chave + "_ult", valor)
        visto[chave + "_ult"] = valor
        return f" (+{valor - ult:.0f})" if valor > ult else ""

    uso = uso_da_conta()
    medidor = f"💬{m['ctx_k']:.0f}k · {familia(m['atual']) or '?'}"
    if uso:
        medidor += f" · 5h {uso['h5']:.0f}%{delta('h5', uso['h5'])} · sem {uso['sem']:.0f}%{delta('sem', uso['sem'])}"
        fam = familia(m['atual'])
        do_modelo = next((v for k, v in (uso.get("por_modelo") or {}).items() if fam and fam in k), None)
        if do_modelo is not None:
            medidor += f" · sem {fam} {do_modelo:.0f}%"
    contexto, mensagem = "", None
    queda = ""
    if caiu_de_modelo(m) and visto.get("queda") != m["atual"]:
        visto["queda"] = m["atual"]
        queda = (f"🔴 MODELO: a sessão começou em {m['esperado']} e a última resposta veio de {m['atual']} "
                 "(troca que o usuário não pediu). Comece a resposta com a linha "
                 f"\"🔴 caiu para {familia(m['atual'])}\". Pedido de código nível 2–3: pause e pergunte ao usuário "
                 "se segue assim ou espera o modelo voltar; nível 0–1 pode seguir.")
        mensagem = f"Modelo trocou: {m['esperado']} → {m['atual']}"
    marca.write_text(json.dumps(visto))

    if nivel == "clear":
        contexto = (
            f"[fiscal-economia] HORA DO /clear: {resumo}. Se houver agente em segundo plano rodando, NÃO feche ainda: espere todos voltarem (o retorno deles não é barrado) e entregue UMA resposta consolidada com o resultado de cada um; só então a linha do /clear. Esta é a última resposta da sessão (a próxima "
            "mensagem do usuário fica travada e guardada pelo hook). Faça o mínimo para fechar o pedido atual, "
            "grave o estado no docs/ESTADO_*.md (feito, falta, decisões, número da suíte; pergunta em aberto vai "
            "para lá — não pergunte nada). Não fale de /clear no meio do texto. " + LINHA_CLEAR +
            f" Logo acima da linha 👉, em texto pequeno (entre crases), sem comentar: `{medidor}`"
        )

    if queda:
        contexto = queda + ("\n" + contexto if contexto else "")
        mensagem = mensagem if nivel else f"Modelo trocou: {m['esperado']} → {m['atual']}"

    if entrega:
        contexto = (entrega + ("\n\n" + contexto if contexto else "")).strip()

    if roteador_ctx:
        contexto = (roteador_ctx + ("\n\n" + contexto if contexto else "")).strip()
        if roteador_msg and not mensagem:
            mensagem = roteador_msg
        elif roteador_msg and mensagem:
            mensagem = f"{roteador_msg} · {mensagem}"

    responder("UserPromptSubmit", contexto, mensagem)


def main():
    dados = ler_entrada()
    evento = dados.get("hook_event_name") or (sys.argv[1] if len(sys.argv) > 1 else "")
    if evento == "SessionStart":
        inicio_de_sessao(dados)
    elif evento == "UserPromptSubmit":
        a_cada_mensagem(dados)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # o fiscal nunca pode travar a sessão
        pass
