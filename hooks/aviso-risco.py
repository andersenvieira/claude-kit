#!/usr/bin/env python3
"""Aviso de risco do Claude Code.

Com `permissions.defaultMode: bypassPermissions` quase nada pede confirmação.
Este hook (PreToolUse, matcher Bash|PowerShell) compensa isso: olha o comando prestes a
rodar e, se bater num padrão arriscado, mostra um aviso curto ao usuário.

Avisa (systemMessage) nos padrões de risco. No que está em BLOQUEAR a resposta depende do motivo (veja `resposta`):
- PERGUNTA ao dono (permissionDecision "ask", botões na tela): arriscado, mas pode ser o que ele quer;
- NEGA e ensina o caminho (REFAZER): há um jeito seguro que o agente segue sozinho, sem parar o dono;
- NEGA sempre (NUNCA): não tem volta (formatar, apagar o sistema, zerar banco, mandar segredo pela rede).
Comando sem risco: sai calado. Sem ninguém para responder (claude -p, cron), a pergunta vira negação.

Limite honesto: é um filtro por texto que pega o erro e o descuido. Não é proteção contra injeção nem contra
quem quer contornar (variável, alias, base64, nome montado em pedaços). O que está entre aspas ou num heredoc
(echo, grep, git commit -m) é texto e só avisa; o que roda de verdade (bash -c, ssh, $(...), | sh) continua valendo.
"""
import fnmatch
import json
import os
import re
import posixpath
import shlex
import signal
import stat
import sys
import tempfile
import time
from bisect import bisect_left, bisect_right
from pathlib import Path

# Registro dos bloqueios (um por linha, segredos mascarados). Para o teste: AVISO_RISCO_LOG=<arquivo>.
LOG = Path(os.environ.get("AVISO_RISCO_LOG") or (Path.home() / ".claude/state/aviso-risco-bloqueios.log"))
# Aviso de sudo: 1 vez por sessão (estado com TTL). Para o teste: AVISO_RISCO_ESTADO=<arquivo>.
ESTADO = Path(os.environ.get("AVISO_RISCO_ESTADO") or (Path.home() / ".claude/state/aviso-risco-sudo.json"))
SUDO_TTL_S = 60 * 60
MSG_SUDO = "comando com privilégio elevado — revise antes de rodar: sudo"
_SEGREDO = re.compile(
    r"(?i)(?:senha|password|passwd|token|secret|api[_-]?key)\s*[=:]\s*(?!\$[\w{(])(?:[^\s\"']|[\"'][^\s\"'])"
    r"|(?<![\w$])(?:senha|password|passwd|token|secret|api[_-]?key)\s+(?:[^\s\"']|[\"'][^\s\"'])")


# Orcamento do hook inteiro: 2 s (o settings.json dá 5 s e estourar deixaria o comando passar sem conferência).
# Comando maior que o limite nem passa pelas regex: vira "revisar" (deny curto). Abaixo dele, as regex são
# lineares (quantificadores com teto) e, no Linux/macOS, um alarme de ORCAMENTO_S corta a análise e também pede revisão.
LIMITE_COMANDO = 16 * 1024
ORCAMENTO_S = 1.5
MAX_ATRIBUICOES = 16  # "A=1 B=2 ... comando": até 16 atribuições antes do comando; com mais, o comando fica fora do padrão
MSG_GRANDE = "comando grande demais para conferir (mais de 16 KB): divida em partes menores"
MSG_TRECHO = "um trecho do comando é longo demais para conferir (mais de 2000 caracteres seguidos): divida em partes menores"
MSG_DEMOROU = "a conferência do comando passou do tempo: divida em partes menores"
# Dentro de um mesmo comando ("rm ... -rf", "git push ... --force"), o regex olha no máximo TRECHO_MAX caracteres adiante.
# Sem esse teto, "rm rm rm ..." (uma palavra repetida) faz o regex reler o resto do texto a cada repetição (tempo quadrático).
TRECHO_MAX = 2000
# Tetos dos prefixos de posição de comando (_LEAD e _P): valor de atribuição, caminho antes do nome do comando e texto
# entre "sudo/env/time..." e o comando. Passou de um deles, o padrão não enxerga o comando: o hook encolhe o comando e confere de novo (encolher).
VALOR_MAX = 200
CAMINHO_MAX = 120
ENVOLTORIO_MAX = 300
ARTISAN_CAMINHO_MAX = 200


# Comando que recebe a senha por texto (no próprio comando, num cano ou num heredoc): sudo -S/--stdin, sshpass,
# docker login --password-stdin, chpasswd. Nesses, o comando INTEIRO sai do log: a senha pode estar em qualquer
# lugar (echo, printf com formato, <<<, heredoc, variável, antes de um ";"), então não se tenta achar onde.
# Tempo: o filtro roda sobre o comando antes de qualquer decisão. Só buscas lineares (sem quantificador aninhado nem
# "tudo até o fim" a cada partida) e, acima de LIMITE_COMANDO, o comando nem é lido: o log só diz que era grande.
_SUDO = re.compile(r"\bsudo\b")
# uma opção por vez ("-S", "-nS", "--stdin", "--db-password=x"): começa só depois de espaço/pontuação, então cada caractere é visto uma vez
_OPCAO = re.compile(r"(?<![\w-])(--?)([A-Za-z][\w-]*)")
_PALAVRA = re.compile(r"(?<![\w.-])[A-Za-z][\w.-]*")
# NOME=valor (valor que não é só uma referência a variável): MYSQL_PWD=x, DB_PASS=x, APP_KEY=x, AWS_SECRET_ACCESS_KEY=x
_ATRIB_SEGREDO = re.compile(r"(?<![\w.-])([A-Za-z_]\w*)=(?![\s;&|]|\Z)(?![\"']?\$[\w{(])")
_NOME_DE_SEGREDO = ("pass", "pwd", "secret", "token", "senha", "key", "cred", "bearer", "cookie")
_OPCAO_DE_SEGREDO = _NOME_DE_SEGREDO + ("auth",)
# cabeçalho de autenticação, usuário:senha@host numa URL, "campo":"valor" de JSON/YAML, SQL "identified by"
_CREDENCIAL = re.compile(
    r"(?:authorization|cookie)\s*:|(?<![\w-])bearer\s+\S|(?<![\w-])basic\s+[a-z0-9+/=]{16,}|x-(?:api-key|auth-token|access-token|token)\b"
    r"|://[^\s/@:]*:[^\s/@]*@"
    r"|(?:password|passwd|passphrase|secret|token|api[_-]?key|senha|pwd)[\"']?[ \t]*[:=][ \t]*(?!\$[\w{(])[\"']?[^\s\"']"
    r"|(?<![\w-])identified\s+(?:with\s+\w+\s+)?by\b|(?<![\w-])pass:\S"
    # -u/--user usuário:senha, também colado em outras opções (-su, -sSu); usuário com teto (sem ele cada "-u" varria até o fim)
    r"|(?<![\w-])(?:-[a-z]{0,8}u|--user)[ \t=]?[\"']?(?:[A-Za-z_][^\s:\"'@]{0,63})?:[^\s\"']"
    # URL com segredo no caminho (bot do Telegram, webhook do Slack/Discord) ou na consulta (assinatura, auth)
    r"|api\.telegram\.org/(?:file/)?bot[\w:-]{4}|hooks\.slack\.com/(?:services|triggers|workflows)/\w|discord(?:app)?\.com/api/webhooks/\d"
    r"|[?&](?:sig|signature|x-amz-signature|auth|credential)=[^\s&]", re.IGNORECASE)
_BANCOS = frozenset(("redis-cli", "mysql", "mysqldump", "mysqladmin", "mariadb", "mongo", "mongosh", "mongodump",
                     "mongorestore", "psql", "pg_dump", "cqlsh"))
_SENHA_EM_P_MAIUSCULO = frozenset(("unzip", "zip", "sqlcmd"))
_OUTRO_LE_SENHA = re.compile(r"\bsshpass\b|\bchpasswd\b|--password-stdin\b")
# "-pSENHA" colado, em comando que não é de banco: só vale se tiver algo além de letras minúsculas (senão é "-pv", "-pxf")
_P_COLADO = re.compile(r"(?<![\w-])-p(?=\S*[^a-z\s])\S{4,}")
MSG_OCULTO = "[comando oculto: leva senha no texto]"
MSG_OCULTO_GRANDE = "[comando oculto: grande demais para o registro]"


def _tem_credencial(texto):
    """Achou forma de credencial: sudo -S/--stdin (sudo aceita abreviar: --std), sshpass, senha em cano para su/passwd,
    opção ou variável com nome de segredo, cabeçalho, URL, JSON, SQL. Só buscas lineares: cada uma anda o texto uma vez."""
    if _OUTRO_LE_SENHA.search(texto) or _CREDENCIAL.search(texto) or _P_COLADO.search(texto) or _SEGREDO.search(texto):
        return True
    minusculo = texto.lower()
    palavras = set(_PALAVRA.findall(minusculo))
    opcoes = [m.groups() for m in _OPCAO.finditer(texto)]
    if "sudo" in palavras:
        for traco, nome in opcoes:
            if traco == "-" and "S" in nome:
                return True
            if traco == "--" and len(nome) >= 2 and "stdin".startswith(nome):
                return True
    if palavras & _SENHA_EM_P_MAIUSCULO and any(traco == "-" and "P" in nome for traco, nome in opcoes):
        return True  # unzip/zip -P senha, sqlcmd -P senha
    if "htpasswd" in palavras and any(traco == "-" and ("b" in nome or "i" in nome) for traco, nome in opcoes):
        return True  # htpasswd -b usuário senha (-i lê do cano)
    if ("su" in palavras or "passwd" in palavras) and ("|" in texto or "<" in texto):
        return True  # senha entrando por cano ou <<< em su/passwd
    curtas = {nome for traco, nome in opcoes if traco == "-"}
    if "login" in palavras and ("p" in curtas):
        return True  # docker/podman login -p
    if "ssh-keygen" in palavras and ("N" in {nome for traco, nome in opcoes if traco == "-"}):
        return True  # ssh-keygen -N frase
    if palavras & _BANCOS and ("a" in curtas or any(n.startswith("p") for n in curtas)):
        return True  # redis-cli -a, mysql -pSENHA, mongosh -p
    for traco, nome in opcoes:
        n = nome.lower()
        if any(h in n for h in _OPCAO_DE_SEGREDO):
            return True
    for m in _ATRIB_SEGREDO.finditer(texto):
        n = m.group(1).lower()
        if any(h in n for h in _NOME_DE_SEGREDO):
            return True
    return False


def mascarar(texto):
    """O texto que pode ir para o log: o único filtro de segredo do kit. Achou forma de credencial: só o aviso de que o
    comando foi ocultado (o comando inteiro, não só o valor: a senha pode estar em qualquer lugar). Acima de LIMITE_COMANDO
    nem lê. Comando comum fica como está, para o registro continuar servindo ao reprocessar casos reais."""
    if not isinstance(texto, str):
        texto = str(texto)
    if len(texto) > LIMITE_COMANDO:  # nem passa pelas buscas: o tempo não pode crescer com o tamanho
        return MSG_OCULTO_GRANDE
    return MSG_OCULTO if _tem_credencial(texto) else texto


class _PrazoDoLog(BaseException):
    """Estouro do prazo total do registro (BaseException: um `except Exception` do caminho não a engole)."""


def registrar(motivo, comando):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # o filtro olha o texto INTEIRO, antes de cortar: o sudo -S pode estar depois do corte e a senha antes dele
        c = mascarar(comando)[:200].replace("\n", " ")
        motivo = mascarar(motivo).replace("\n", " ")[:300]
        # 0600 já na criação (sem chmod depois: entre criar e fechar a permissão outro usuário podia abrir o arquivo)
        # O_NONBLOCK: se o log for um cano (FIFO) sem leitor, abrir falha na hora em vez de esperar para sempre
        fd = os.open(LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NONBLOCK", 0), 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            if hasattr(os, "fchmod"):  # registro antigo com permissão larga: aperta pelo descritor aberto (não pelo caminho)
                try:
                    os.fchmod(fd, 0o600)
                except OSError:
                    pass  # não é nosso: ainda assim o registro é gravado
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\t" + motivo + "\t" + c + "\n")
    except _PrazoDoLog:
        raise  # o alarme de gravar_pendentes vale para todos os registros juntos: nada aqui pode engoli-lo
    except Exception:
        pass  # o registro nunca pode travar a sessão


# A decisão sai primeiro; o registro vem depois, com prazo próprio (LOG_S). Falha ou demora ao gravar nunca muda nem atrasa a negação.
LOG_S = 0.3
_PENDENTES = []


_ORIGINAL = [None]  # o comando como chegou: o hook confere uma versão encolhida, mas o registro olha sempre o original


def registrar_depois(motivo, comando):
    if len(_PENDENTES) < 8:
        _PENDENTES.append((motivo, _ORIGINAL[0] if _ORIGINAL[0] is not None else comando))


def gravar_pendentes():
    """Grava o que a decisão deixou para o registro, com alarme de LOG_S (POSIX) e sem nunca levantar erro."""
    try:
        pendentes, _PENDENTES[:] = list(_PENDENTES), []
        if not pendentes:
            return
        if hasattr(signal, "setitimer"):
            def _alarme(signum, frame):
                raise _PrazoDoLog()
            antigo = signal.signal(signal.SIGALRM, _alarme)
            signal.setitimer(signal.ITIMER_REAL, LOG_S)  # um prazo só, para todos os pendentes juntos
            try:
                for motivo, comando in pendentes:
                    registrar(motivo, comando)
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, antigo)
        else:  # sem alarme (Windows): o mesmo prazo total, conferido entre um registro e outro
            fim = time.monotonic() + LOG_S
            for motivo, comando in pendentes:
                if time.monotonic() >= fim:
                    break
                registrar(motivo, comando)
    except BaseException:
        pass


# Windows usa cp1252 por padrão: entrada/saída do hook sempre em UTF-8.
for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

# ------------------------------------------------------------- posição de comando
# Início da linha, depois de ; & | ( { crase, $(, then/do/else, de "-c"/"eval"/"ssh host" (o texto que vai rodar),
# opcionalmente com sudo/env/xargs... na frente. Evita bloquear a palavra solta em echo/grep/commit.
def _teto(padrao):
    """Troca "[^...]*" por "[^...]{0,TRECHO_MAX}" no texto do padrão (o "?" de preguiçoso, se houver, continua valendo)."""
    return re.sub(r"(\[\^(?:[^\]\\]|\\.)*\])\*", lambda m: m.group(1) + "{0,%d}" % TRECHO_MAX, padrao)


_PREFIXO = (r"(?:(?:^\s*|[;&|(\n{`]\s*|[\"']|\$\(\s*|\bthen\s+|\bdo\s+|\belse\s+"
            r"|(?<=\s)-\w*c\s+[\"']?"
            r"|\b(?:eval|exec)\s+[\"']?|\bssh\s+(?:-\S+\s+)*\S+\s+[\"']?)"
            # if/elif/while/until: so valem em posição de comando real (início, depois de ; & | ( { ou de aspas de -c/ssh)
            r"(?:(?:if|elif|while|until)\s+)?)")
# Antes do nome do comando pode vir: "!" (nega o resultado), atribuições "X=1 Y='a b'" (no máximo MAX_ATRIBUICOES, cada uma
# com "=" obrigatório: sem ambiguidade), "builtin" e a barra "\\rm" (ignora alias). Valor com teto de 200 caracteres e sem
# ; & | (o valor sem aspas acaba na primeira metacaractere), para o regex nunca andar o comando inteiro a cada partida.
_VALOR = (r"(?:\"[^\"]{0,%d}\"|'[^']{0,%d}'|[^\s;&|\"']{0,%d})" % (VALOR_MAX, VALOR_MAX, VALOR_MAX))
_LEAD = r"(?:!\s*)?(?:[A-Za-z_]\w{0,60}=" + _VALOR + r"\s+){0,%d}(?:builtin\s+)?\\?" % MAX_ATRIBUICOES
# \b(?!/): "env/bin/python" é a pasta do ambiente virtual, não o comando env; "sudo>/dev/null" e 'sudo""' são o sudo
_ENVOLTORIOS = r"(?:sudo|doas|nohup|time|env|nice|ionice|xargs|command|builtin|exec|stdbuf|timeout)\b(?!/)"
_P = (_PREFIXO + _LEAD + r"(?:(?:[^\s;&|]{0,%d}/)?" % CAMINHO_MAX + _ENVOLTORIOS + r"[^;&|\n]{0,%d}?\s)?" % ENVOLTORIO_MAX +
      r"(?:!\s*)?\\?(?:[^\s;&|]{0,%d}/)?" % CAMINHO_MAX)
_RM = _P + r"rm\b(?=[^;&|]*(?:\s-\w*r|--recursive))(?=[^;&|]*(?:\s-\w*f|--force))[^;&|]*\s[\"']?"
# argumentos entre ; & |, aceitando esses sinais DENTRO de aspas (grep -E "A|B" .env)
_ARG_CITADO = r"(?:[^;&|\"']|\"[^\"]*\"|'[^']*')*"
_ENV = r"(?:^|[\s/\"'])\.env(?:\.(?!(?:example|sample|template|dist|defaults?)\b)\w+)*(?![\w.])"

# ------------------------------------------------------------- padrões
# (regex, mensagem) — primeira que bater vence. case-insensitive.
PADROES = [
    (r"\brm\s+(-\w*r\w*f\w*|-\w*f\w*r\w*)\b",
     "comando apaga arquivos recursivamente sem confirmação — revise antes de rodar: rm -rf"),
    (r"\bgit\s+push\b.*(--force\b(?!-with-lease)|(?<!--force-with-lease)\s-f\b)",
     "push força sobrescrita do histórico remoto — revise antes de rodar: git push --force"),
    (r"\bgit\s+push\b.*--force-with-lease\b",
     "push sobrescreve o remoto (mesmo com --force-with-lease) — revise antes de rodar"),
    (r"\bgit\s+(?:-C\s+\S+\s+)?reset\s+--hard\b",
     "reset duro descarta alterações locais sem volta — revise antes de rodar: git reset --hard"),
    (r"\b(drop\s+table|drop\s+database)\b|\btruncate\b(?!\s+-)",
     "comando apaga tabela/banco inteiro no SQL — revise antes de rodar"),
    (r"\btruncate\s+-", "truncate esvazia ou corta o arquivo sem volta — revise o arquivo antes de rodar"),
    (r"\brm\b[^;&|]*(\s-\w*r\b|--recursive)",
     "rm recursivo — revise antes de rodar (flags separadas ou longas também)"),
    (r"\bgit\s+clean\b[^;&|]*-\w*f", "git clean apaga arquivos não versionados — revise"),
    (r"\bfind\b[^;&|]*-delete\b", "find -delete apaga arquivos — revise"),
    (r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(python3?|perl|ruby|node)\b", "executa script baixado direto no interpretador — revise"),
    (r"/etc/ssh/sshd_config", "mexe na configuração do SSH — faça backup antes e teste o acesso"),
    (r"\bsudo\b", MSG_SUDO),
    (r"\b(ufw|iptables)\b(?!\s+(?:-\w+\s+)*(?:status|-L|-S|--list)\b)",
     "comando mexe no firewall — revise antes de rodar"),
    # unidade só de staging ("php8.3-fpm-staging", "app-staging.service") não avisa; nginx (compartilhado, mesmo o "nginx-staging") e o que não é de staging avisam; reload não está na lista
    (r"\bsystemctl\s+(stop|disable|restart)\b(?!(?:\s+(?:-\S+|(?!nginx)[\w.@:+-]*-staging(?:\.\w+)?))+\s*(?=$|[;&|\n]))",
     "comando para/reinicia um serviço do sistema — revise antes de rodar"),
    (r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(sh|bash)\b",
     "executa script baixado da internet direto no shell — revise antes de rodar"),
    (r"\bmkfs\b",
     "comando formata disco — revise antes de rodar: mkfs"),
    (r"\bgit\s+push\b[^;&|\n]*(?:\s--delete\b|\s-d\b|\s\+?:\S)",
     "apaga branch/tag no remoto — revise antes de rodar: git push --delete"),
    (r"\brsync\b[^;&|\n]*\s--(?:delete[\w-]*|del)\b",
     "rsync --delete apaga no destino o que não existe na origem — revise o destino"),
    (r"\bnmcli\b[^;&|\n]*\b(?:down|delete|disconnect)\b", "derruba conexão de rede — pode perder o acesso remoto"),
    (r"\bbase64\s+(?:-d|--decode)\b[^;&|\n]*\|\s*(?:ba|z)?sh\b", "executa texto decodificado direto no shell — revise"),
    (r"\bdd\s+(if|of)=",
     "escrita bruta em disco/dispositivo — revise antes de rodar: dd"),
    (r"\b(migrate:fresh|migrate:refresh|db:wipe)\b",
     "comando reinicializa o banco de dados (apaga dados) — revise antes de rodar"),
]

# Windows / PowerShell / CMD: só avisa.
PADROES += [
    (r"\b(?:irm|iwr|invoke-restmethod|invoke-webrequest|curl|wget)\b[^;&\n|]*\|\s*(?:iex|invoke-expression)\b",
     "executa script baixado direto no PowerShell — revise antes de rodar"),
    (r"\b(?:iex|invoke-expression)\b[^;&\n]*\b(?:irm|iwr|invoke-restmethod|invoke-webrequest|downloadstring|downloadfile)\b",
     "executa script baixado direto no PowerShell — revise antes de rodar"),
    (r"\b(?:remove-item|ri|del|erase|rd|rmdir)\b[^;&|\n]*\s-r(?:e\w*)?(?=[\s:]|$)",
     "Remove-Item recursivo — revise antes de rodar"),
    (r"\b(?:rd|rmdir|del|erase)\b[^;&|\n]*\s/s\b", "apaga pastas/arquivos recursivamente — revise antes de rodar"),
    (r"\b(?:stop-service|restart-service|disable-service)\b|\bset-service\b[^;&|\n]*disabled|\bnet\s+stop\b|\bsc(?:\.exe)?\s+(?:stop|config)\b",
     "comando para/desativa um serviço do Windows — revise antes de rodar"),
    (r"\b(?:set-itemproperty|new-itemproperty|new-item|remove-itemproperty)\b[^;&|\n]*\bhklm\b|\breg\s+add\s+hklm\b",
     "altera o registro do computador (HKLM) — revise antes de rodar"),
    (r"\bstart-process\b[^;&|\n]*-verb\s*:?\s*[\"']?runas\b", "abre processo como administrador — revise antes de rodar"),
    (r"\bschtasks(?:\.exe)?\b[^;&|\n]*\s/create\b|\bregister-scheduledtask\b",
     "cria tarefa agendada — agendamento só com ok do dono"),
    (r"\bwevtutil(?:\.exe)?\s+(?:cl|clear-log)\b|\bclear-eventlog\b", "apaga o registro de eventos do Windows — revise"),
    (r"\b(?:powershell|pwsh)(?:\.exe)?\b[^;&|\n]*\s-e(?:c|nc\w*)?\s+[A-Za-z0-9+/=]{12,}",
     "comando PowerShell codificado (-EncodedCommand): não dá para ler o que vai rodar — revise"),
    (r"\[convert\]::frombase64string", "decodifica base64 para executar — revise o que vai rodar"),
    (r"(?:^|[;&|(\n{]\s*|\|\s*|\$[\w:]+\s*=\s*|\[void\]\s*)(?:iex|invoke-expression)\b", "executa texto como comando (Invoke-Expression) — revise o texto"),
    (r"&\s*\(\s*[\"'][^)]*[\"']\s*\+", "nome de comando montado em pedaços — revise o que vai rodar"),
    (r"\b(?:set-alias|new-alias)\b", "cria apelido de comando — revise"),
    (r"\bnet1?(?:\.exe)?\s+(?:user|localgroup|group)\b[^;&|\n]*/add\b", "cria usuário ou grupo — só com ok do dono"),
    (r"\b(?:new-aduser|new-adgroup|new-adcomputer|new-adorganizationalunit|set-aduser|set-adaccountpassword"
     r"|disable-adaccount|enable-adaccount|unlock-adaccount|add-adgroupmember|remove-adgroupmember)\b",
     "muda usuário ou grupo do domínio (AD) — só com ok do dono"),
    (r"\b(?:new-gpo|set-gpregistryvalue|new-gplink|set-gplink|import-gpo|invoke-gpupdate)\b"
     r"|\bgpupdate(?:\.exe)?\b[^;&|\n]*/force\b",
     "mexe em política de grupo (GPO) ou força a aplicação — só com ok do dono"),
    (r"\b(?:invoke-command|enter-pssession|new-pssession)\b|\bpsexec\w*(?:\.exe)?\b|\bwinrs(?:\.exe)?\b",
     "executa comando em outra máquina da rede — só com ok do dono"),
    (r"\bnet1?(?:\.exe)?\s+use\b[^;&|\n]*\s/user:", "conecta em recurso de rede com credencial — revise"),
    (r"\bsend-mailmessage\b|\bcomobject\s+[\"']?outlook\.application|\$\w+\.send\(\)",
     "envia mensagens de correio pelo shell (cuidado com envio em massa) — só com ok do dono"),
    (r"\|\s*stop-process\b[^;&|\n]*\s-f", "Stop-Process -Force em pipeline — revise quais processos"),
]

# php [opções] [caminho/]artisan <subcomando que apaga o banco>: pedaços usados pelo php direto, pelo Sail e pelo docker exec
_ARTISAN_PHP = (r"(?:php[\d.]*(?:\.exe)?\s+(?:[^\s;&|]+\s+){0,6}?)?(?:[^\s;&|]{0,%d}[/\\])?" % ARTISAN_CAMINHO_MAX)
_ARTISAN_SUB = r"artisan\s+(?:-\S+\s+){0,4}(?:migrate:fresh|migrate:refresh|db:wipe)\b"

# Catastróficos: bloqueados. Cobre rm com flags separadas/longas, sudo/bash -c, find -delete etc.
BLOQUEAR = [
    (_RM + r"(/|~|\$HOME|/home|/etc|/var|/usr|/opt)(/?\*?)[\"']?(?:\s|$|[)`;&|])", "rm recursivo em diretório de sistema/home"),
    (_PREFIXO + _LEAD + r"(?:[^\s;&|]{0,%d}/)?" % CAMINHO_MAX + r"sudo\b[^;&|\n]*\b(dd|mkfs\w*|shred|wipefs|fdisk|parted)\b",
     "sudo com comando destrutivo de disco"),
    (_P + r"(?:mkfs(?:\.\w+|\w*)|wipefs|shred)\s", "formatação/apagamento de disco"),
    (_P + r"dd\s+[^|;&]*\bof=/dev/", "escrita bruta em dispositivo"),
    (r">\s*/dev/(sd|nvme|vd)\w+", "redirecionamento para disco"),
    (_P + r"find\b[^;&|]*\s/(\s|$)[^;&|]*-delete", "find -delete na raiz"),
    (_P + r"chmod\s+-R\s+[0-7]*7\s+/(\s|$)", "chmod -R aberto na raiz"),
    # php [opções] [caminho/]artisan, ou ./artisan direto: com caminho e com opções do php (-d x) também;
    # e o mesmo pelo Sail ("sail artisan", "sail php artisan") e dentro do contêiner (docker [compose] exec|run ...)
    (_P + _ARTISAN_PHP + _ARTISAN_SUB, "reinicializa o banco (regra: nunca)"),
    (_P + r"sail\s+" + _ARTISAN_PHP + _ARTISAN_SUB, "reinicializa o banco pelo Sail (regra: nunca)"),
    (_P + r"docker(?:-compose|\s+compose)?\b[^;&|\n]{0,300}?\s(?:exec|run)\s[^;&|\n]{0,300}?\s" + _ARTISAN_PHP + _ARTISAN_SUB,
     "reinicializa o banco dentro do contêiner (regra: nunca)"),
]
# (_P, _RM e _PREFIXO ficam definidos antes de PADROES.)
# Não é destino: arquivo de redirecionamento (">> ~/r.log") nem valor de opção ("--log-file ~/r.log"). Aqui a maiúscula
# conta: "-T" recebe valor, "-t" não.
_NAO_DESTINO = "".join(r"(?<!(?-i:%s))" % re.escape(o) for o in (
    "<", ">", "< ", "> ", " -e", " -f", " -T", "ssh -i", "--rsh", "--filter", "--exclude", "--include", "--log-file",
    "--exclude-from", "--include-from", "--files-from", "--password-file", "--partial-dir", "--temp-dir",
    "--compare-dest", "--copy-dest", "--link-dest"))
_RSYNC = _P + r"rsync\b(?=[^;&|\n]*\s--(?:delete[\w-]*|del)\b)[^;&|\n]*" + _NAO_DESTINO + r"\s[\"']?"
_FIM_DESTINO = r"[\"']?(?:\s+-\S+)*\s*(?:$|[;&|\n<>)`]|\d>)"
_RSYNC_SISTEMA = (r"(?:/var/www|/etc|/home|/root|/usr|/var/lib|/opt|/srv|/boot|/bin|/sbin|/lib|~|\$home\b|\$\{home\})"
                  r"[^\s;&|]*" + _FIM_DESTINO)
# Destino que pergunta em vez de negar: staging e pasta dentro da home (não a home, ~/dev inteiro nem pasta oculta), escrito
# por extenso (sem .., chaves, curinga ou variável).
_NOME = r"[\w+@-][\w.+@-]*"
_RSYNC_LIVRE = (r"(?![^\s;&|]*(?:\.\.|/\.))(?:(?:/home/" + _NOME + r"|~|\$home|\$\{home\})/(?:dev/|(?!dev(?![\w.+@-])))" + _NOME +
                r"|/var/www/(?:" + _NOME + r"/){0,6}?" + _NOME + r"-staging(?=[/\s;&|\"']|$))(?:/[\w./+@-]*)?" + _FIM_DESTINO)
BLOQUEAR_EXTRA = [
    # apagar dados
    (r"\b(?:mysql|mariadb|psql)\b[^|]*\bdrop\s+(?:database|schema)\b", "DROP DATABASE/SCHEMA"),
    (_P + r"mysqladmin\b[^;&|]*\bdrop\b", "mysqladmin drop"),
    (r"\b(?:mysql|mariadb|psql)\b[^|]*\btruncate\b", "TRUNCATE em banco (regra: nunca)"),
    (r"\b(?:mysql|mariadb|psql)\b[^|]*\bdelete\s+from\s+[\w.`\"]+\s*(?:;|\"|'|$(?!\s*where\b))", "DELETE sem WHERE"),
    (r"\bredis-cli\b[^;&|]*\bflush(?:all|db)\b", "redis flush"),
    (r"\bcrontab\b[^;&|]*\s-r\b", "crontab -r apaga todas as rotinas"),
    (_RM + r"(?:/var/lib/mysql|/var/www|/root|~/\.ssh|\$HOME/\.ssh|/home/\w+|\.git)/?\*?[\"']?(?:\s|$|[)`;&|])", "rm recursivo em dados/home/.git"),
    (_P + r"truncate\s+-s\s*0\s+\S*(?:/var/lib/|\.sqlite|\.db\b)", "truncate em arquivo de banco"),
    # perder o acesso à máquina
    (_P + r"ufw\s+(?:--force\s+)?(?:disable|reset)\b", "ufw disable/reset"),
    (_P + r"iptables\b[^;&|]*(?:\s-F\b|\s-X\b|-P\s+INPUT\s+DROP)", "iptables derruba regras/entrada"),
    (_P + r"nft\s+flush\s+ruleset", "nft flush ruleset"),
    (_P + r"systemctl\s+(?:disable|stop|mask)\s+[^;&|]*\b(?:ssh|sshd)(?:\.service)?\b", "desligar o SSH"),
    (_P + r"service\s+(?:ssh|sshd)\s+(?:stop|disable)\b", "desligar o SSH"),
    (_P + r"(?:[^\s;&|]{0,120}/)?init\.d/(?:ssh|sshd)\s+stop\b", "desligar o SSH"),
    (_P + r"ip\s+(?:-\S+\s+)*link\s+set\b[^;&|\n]*\bdown\b", "derrubar a placa de rede (perde o acesso remoto)"),
    (_P + r"(?:ifdown\b|ifconfig\s+\S+\s+down\b)", "derrubar a placa de rede (perde o acesso remoto)"),
    (_P + r"nmcli\s+(?:-\S+\s+)*(?:networking|radio\s+all)\s+off\b", "desligar a rede (perde o acesso remoto)"),
    (_P + r"passwd\s+(?:-\w+\s+)*-l\b", "passwd -l trava conta"),
    (_P + r"userdel\b", "userdel remove usuário"),
    # derrubar a máquina
    (_P + r"(?:reboot|shutdown|poweroff|halt)\b", "reiniciar/desligar a máquina"),
    (_P + r"systemctl\s+(?:reboot|poweroff|halt)\b", "reiniciar/desligar a máquina"),
    (_P + r"init\s+[06]\b", "init 0/6"),
    (_P + r"kill\s+-9\s+(?:-1|1)\s*$", "kill -9 no init"),
    (r":\s*\(\s*\)\s*\{[^}]*:\s*\|\s*:", "fork bomb"),
    # backup no Drive e docker
    (_P + r"rclone\s+(?:sync|purge|delete|deletefile|cleanup)\b", "rclone apaga no destino"),
    (_P + r"docker\s+system\s+prune\b[^;&|]*(?:\s-\w*a\w*\b|--all\b|--volumes\b)", "docker system prune -a/--volumes"),
    (_RSYNC + r"(?!" + _RSYNC_LIVRE + r")" + _RSYNC_SISTEMA,
     "rsync --delete com destino em diretório de sistema/dados"),
    (_RSYNC + _RSYNC_LIVRE,
     "rsync --delete em staging ou em pasta da sua home (apaga no destino o que não existe na origem)"),
    (_P + r"docker\s+volume\s+(?:rm|prune)\b", "docker volume rm/prune"),
    (_P + r"docker(?:\s+compose|-compose)\s+down\b[^;&|]*(?:\s-v\b|--volumes)", "docker compose down -v"),
    # arquivos de sistema e git
    (_P + r"(?:chmod|chown)\s+-R\s+[^;&|]*\s/(?:\s|$)", "chmod/chown -R na raiz"),
    (_P + r"mv\s+(?:-\w+\s+)*(?:/|/home|/etc|/var|/usr|/opt|/home/\w+)/?\s", "mv de diretório de sistema/home"),
    (_P + r"git\s+filter-(?:branch|repo)\b", "git filter-branch/repo reescreve o histórico"),
    (r"\bgit\s+push\b(?=[^;&|]*(?:--force\b(?!-with-lease)|\s-f\b))[^;&|]*\b(?:main|master)\b", "git push --force na main/master"),
    (r"\bgit\s+push\b[^;&|\n]*\s(?:--delete|-d)\b[^;&|\n]*\b(?:main|master)\b", "git push --delete apaga a main/master do remoto"),
    (r"\bgit\s+push\b[^;&|\n]*\s\+?:\s*(?:refs/heads/)?(?:main|master)\b", "git push :main apaga a main/master do remoto"),
    (_P + r"git\s+clean\b[^;&|]*\s-\w*[xX]", "git clean -x/-X apaga também os ignorados (.env, uploads)"),
    # segredo pelo Bash (o deny Read não cobre cat)
    (r"\b(?:cat|less|more|head|tail|cp|scp|base64|xxd|strings|grep|egrep|awk|sed|cut|tr|od|hexdump|nl|tac|paste|rev|sort|uniq|diff|tee)\b[^;&|]*(?:\.ssh/id_\w+\b(?!\.pub)|_rsa\b(?!\.pub)|\.credentials\.json|\.claude/\.api-key)", "ler chave/credencial pelo Bash"),
]
BLOQUEAR_EXTRA += [
    # derrubar a sessão remota (tmux "remote" e claude remote-control) — kit roteamento F1
    (_P + r"tmux\s+(?:-\S+\s+)*kill-(?:server|session)\b", "tmux kill derruba a sessão remota (celular)"),
    (_P + r"(?:pkill|killall)\s+(?:-\S+\s+)*(?:(?:claude|tmux)\b|node(?![\w.-]))", "pkill/killall em claude/tmux derruba a sessão"),
    (_P + r"kill\s+(?:-\S+\s+)*\$\(\s*(?:pgrep|pidof)\s+(?:-\S+\s+)*(?:claude|tmux)", "kill em claude/tmux derruba a sessão"),
    (_P + r"systemctl\s+(?:--user\s+)?(?:stop|kill|restart)\s+[^;&|]*\b(?:claude|remote-control|tmux)", "parar o serviço da sessão remota"),
]
BLOQUEAR_EXTRA += [
    (_P + r"(?:cat|less|more|head|tail|base64|xxd|strings|grep|egrep|fgrep|rg|awk|sed|cut|nl|tac|od)\b" + _ARG_CITADO + _ENV, "ler .env pelo Bash (segredo)"),
    (_P + r"scp\b" + _ARG_CITADO + _ENV, "mandar .env pela rede (segredo)"),
    (_P + r"cp\b" + _ARG_CITADO + _ENV, "copiar ou mover .env (o arquivo tem as senhas do projeto)"),
]
# Cópia que na prática lê ou manda o .env: destino que é a tela ou outra máquina (aqui e em BLOQUEAR_WINDOWS), ou a
# cópia usada no mesmo comando (_copia_env_e_usa).
_COPIA = r"(?:cp|mv|install|copy-item|copy|xcopy|robocopy|move-item|move)\b"
_USA_COPIA = (r"(?:cat|less|more|head|tail|base64|xxd|strings|[ef]?grep|rg|awk|sed|cut|nl|tac|od|get-content|gc|type|select-string"
              r"|sls|scp|sftp|rsync|curl|wget|nc|ncat|socat|ssh|rclone|mail)\b")
BLOQUEAR_EXTRA += [
    (_P + _COPIA + r"(?=" + _ARG_CITADO + _ENV + r")[^;&|\n]*?\s[\"']?(?:/(?:dev/(?!null\b)|proc/)|con:?(?=[\s\"';&|]|$)|\\\\|//)",
     "copiar .env para a tela ou para outra máquina (segredo)"),
]
BLOQUEAR_EXTRA += [
    (r"\binstalar\.py\b[^;&|\n]*\s--aplicar\b", "aplicar o kit nesta máquina (troca hooks, regras e agentes em ~/.claude)"),
]
# Gravar .env pelo shell e mandar o arquivo pela rede. O que é permitido (".env.<ambiente de teste>" dentro de ~/dev/<proj>,
# sem imprimir valor) é retirado do comando ANTES por liberar_env(); o que sobrar aqui é bloqueado.
_ENV_ALVO = (r"[\"']?(?:[^\s;&|\"']*/)?\.env(?:\.(?!(?:example|sample|template|dist|defaults?)\b)\w+)*(?![\w.])")
BLOQUEAR_ENV = [
    (r"(?<![<>0-9&])>>?\s*" + _ENV_ALVO,
     "gravar .env pelo shell: só .env.<ambiente de teste> dentro de ~/dev/<projeto>, nunca o de produção"),
    (_P + r"tee\b[^;&|]*\s" + _ENV_ALVO,
     "tee em .env: só .env.<ambiente de teste> dentro de ~/dev/<projeto> e com a saída em /dev/null (não imprima valores)"),
    (_P + r"(?:curl|wget)\b[^;&|\n]*?(?:@|\s-T\s*|--upload-file[=\s]+|--post-file[=\s]+|--body-file[=\s]+)" + _ENV_ALVO,
     "mandar .env pela rede (segredo)"),
    (_P + r"curl\b[^;&|\n]*?\bfile:[^\s;&|\"']*\.env(?:\.(?!(?:example|sample|template|dist|defaults?)\b)\w+)*(?![\w.])",
     "ler .env pelo curl file: (segredo)"),
    (_P + r"curl\b[^;&|\n]*?\bfile:[^\s;&|\"']*[%{}\[\]*?\\]",
     "curl file: com %xx, chaves ou curinga pode esconder um .env: escreva o caminho por extenso"),
    (r"(?<!<)<(?![<(])>?\s*" + _ENV_ALVO, "ler .env por redireção (segredo)"),
    (_P + r"dd\b[^;&|\n]*?\bif=" + _ENV_ALVO, "ler .env pelo dd (segredo)"),
    (_P + r"git\s+(?:(?:-[Cc]\s+\S+|--?[\w-]+(?:=\S+)?)\s+)*(?:show|cat-file)\b[^;&|\n]*?[\s:]" + _ENV_ALVO,
     "ler .env de um commit pelo git (segredo)"),
]
BLOQUEAR += BLOQUEAR_EXTRA + BLOQUEAR_ENV

# ---- Windows / PowerShell / CMD (não testado em Windows real: validado só pelo texto do comando) ----
# Posição de comando: início, depois de ; & | ( { e crase, de "-Command"/"-c"/"/c" (powershell, cmd, bash -c),
# depois de & (operador de chamada). Evita bloquear a palavra solta em echo/commit/grep.
_PW = (r"(?:^|[;&|(\n{`]\s*|\bthen\s+|\bdo\s+|-command\s+[\"']?|-c\s+[\"']?|/c\s+[\"']?|\bstart-process\s+"
       r"|\b(?:iex|invoke-expression)\s+\(?\s*[\"']?)"
       # atribuição "$null = cmd" / "[void]cmd": sem aspas depois (aspas aí seriam só texto atribuído)
       r"(?:(?:\$[\w:]+\s*=\s*|\[void\]\s*)(?:&\s*)?|(?:&\s*)?[\"']?)(?:[^\s;&|]{0,%d}[/\\])?" % CAMINHO_MAX)
_FIM = r"[\"']?(?=\s|$|[;|&)}])"
_RES = r"(?:[\\/]*(?:\*(?:\.\*)?)?)"  # barra final e curinga opcionais
_PERFIL = r"(?:%userprofile%|%homepath%|\$env:userprofile|\$env:homepath|\$home|~|[a-z]:[\\/]+users[\\/]+[^\\/\s\"']+)"
# Alvos protegidos: raiz de unidade, Windows, Users (e o perfil), Program Files, perfil do usuário e suas pastas pessoais.
_ALVO_WIN = (r"(?<![\w.\\/-])[\"']?(?:"
             r"[a-z]:" + _RES +
             r"|[\\/]+(?:\*(?:\.\*)?)?"
             r"|[a-z]:[\\/]+(?:windows(?:[\\/]+(?:system32|syswow64|winsxs))?|users(?:[\\/]+[^\\/\s\"']+)?"
             r"|program\s?files(?:\s\(x86\))?|programdata)" + _RES +
             r"|(?:%systemroot%|%windir%|%systemdrive%|\$env:systemroot|\$env:windir|\$env:systemdrive|\$env:programfiles)" + _RES +
             r"|" + _PERFIL + _RES +
             r"|" + _PERFIL + r"[\\/]+(?:documents|desktop|downloads|pictures|onedrive[^\\/\s\"']*)" + _RES +
             r")" + _FIM)
_REC_PS = r"(?=[^;&|\n]*\s-r(?:e\w*)?(?=[\s:]|$))"
_REC_CMD = r"(?=[^;&|\n]*\s/s\b)"
_SEG_WIN = (r"(?:\.ssh[\\/]id_\w+\b(?!\.pub)|_rsa\b(?!\.pub)|\.credentials\.json|\.claude[\\/]\.api-key"
            r"|(?:appdata|user\sdata|profiles)[^;&|\n]*(?:cookies|login\sdata|logins\.json|key4\.db|web\sdata|local\sstate))")
_ENV_WIN = r"(?:^|[\s\\/\"'])\.env(?:\.(?!(?:example|sample|template|dist|defaults?)\b)\w+)*(?![\w.])"
_LER_WIN = r"(?:get-content|gc|type|cat|more|less|select-string|sls|certutil|get-item|get-itemproperty|base64|strings)"
_COPIA_WIN = r"(?:copy-item|copy|cp|xcopy|robocopy|move-item|mv|move)"
BLOQUEAR_WINDOWS = [
    # apagar em massa
    (_PW + r"(?:remove-item|ri|rm|rmdir|rd|del|erase)\b" + _REC_PS + r"[^;&|\n]*" + _ALVO_WIN,
     "Remove-Item recursivo em raiz de unidade, Windows, Users ou pasta pessoal"),
    (_PW + r"(?:rd|rmdir)\b" + _REC_CMD + r"[^;&|\n]*" + _ALVO_WIN,
     "rd/rmdir /s em raiz de unidade, Windows, Users ou pasta pessoal"),
    (_PW + r"(?:del|erase)\b(?=[^;&|\n]*\s/[sfq]\b)[^;&|\n]*" + _ALVO_WIN,
     "del em raiz de unidade, Windows, Users ou pasta pessoal"),
    (r"\bget-childitem\b[^;&|\n]*" + _ALVO_WIN + r"[^;&|\n]*\|\s*(?:remove-item|ri|rm|del)\b",
     "Get-ChildItem | Remove-Item em raiz, Windows, Users ou pasta pessoal"),
    # disco e boot
    (_PW + r"(?:format-volume|clear-disk|initialize-disk|remove-partition|clear-partition)\b", "formata ou apaga disco/partição"),
    (_PW + r"diskpart(?:\.exe)?\b", "diskpart (partições)"),
    (_PW + r"format(?:\.com|\.exe)?\s+[a-z]:", "format de unidade"),
    (_PW + r"vssadmin(?:\.exe)?\b[^;&|\n]*\bdelete\s+shadows\b", "apaga cópias de sombra (restauração)"),
    (_PW + r"(?:wbadmin(?:\.exe)?\b[^;&|\n]*\bdelete\b|wmic(?:\.exe)?\b[^;&|\n]*\bshadowcopy\b[^;&|\n]*\bdelete\b)",
     "apaga backups/cópias de sombra"),
    (_PW + r"cipher(?:\.exe)?\s+[^;&|\n]*/w\b", "cipher /w apaga o espaço livre do disco"),
    (_PW + r"bcdedit(?:\.exe)?\b(?=\s+/)(?![^;&|\n]*\s/enum\b)", "bcdedit altera a inicialização do Windows"),
    # desligar a máquina
    (_PW + r"(?:stop|restart)-computer\b", "reiniciar/desligar a máquina"),
    (_PW + r"shutdown(?:\.exe)?\s+[^;&|\n]*[/-](?:s|r|p)\b", "reiniciar/desligar a máquina"),
    # registro
    (_PW + r"reg(?:\.exe)?\s+delete\s+[\"']?(?:hklm|hkey_local_machine|hkcu[\\/]+software|hkey_current_user[\\/]+software)\b",
     "reg delete em HKLM ou HKCU\\Software"),
    (_PW + r"(?:remove-item|remove-itemproperty|ri|rm|del)\b[^;&|\n]*\b(?:hklm:|hkcu:[\\/]+software)", "apaga chave do registro (HKLM/HKCU\\Software)"),
    # firewall, Defender, rede
    (_PW + r"netsh(?:\.exe)?\s+advfirewall\b[^;&|\n]*\b(?:off|reset)\b", "desligar/zerar o firewall do Windows"),
    (_PW + r"set-netfirewallprofile\b[^;&|\n]*-enabled\s*:?\s*(?:false|0|\$false)\b", "desligar o firewall do Windows"),
    (_PW + r"set-mppreference\b[^;&|\n]*-disable\w+\s*:?\s*(?:\$true|true|1)\b", "desligar a proteção do Defender"),
    (_PW + r"disable-netadapter\b", "desligar a placa de rede"),
    # contas
    (_PW + r"net1?(?:\.exe)?\s+(?:user|localgroup|group)\b[^;&|\n]*(?:/delete|/del\b|/active:\s*no)", "apagar/travar conta de usuário ou grupo"),
    (_PW + r"(?:remove-aduser|remove-adgroup|remove-adcomputer|remove-adorganizationalunit|remove-adobject|remove-gpo"
           r"|remove-gplink|dsrm(?:\.exe)?)\b", "apagar usuário, grupo, máquina ou política do domínio (AD/GPO)"),
    (_PW + r"(?:remove-localuser|disable-localuser|remove-localgroupmember)\b", "apagar/travar conta de usuário"),
    # derrubar a sessão remota e a tarefa agendada do kit
    (_PW + r"taskkill(?:\.exe)?\b[^;&|\n]*\b(?:claude|node)(?:\.exe)?(?![\w.-])", "taskkill em claude/node derruba a sessão"),
    (_PW + r"stop-process\b[^;&|\n]*-name\s*:?\s*[\"']?(?:claude|node)(?![\w.-])", "Stop-Process em claude/node derruba a sessão"),
    (_PW + r"get-process\b[^;&|\n]*\b(?:claude|node)(?![\w.-])[^;&|\n]*\|\s*stop-process\b", "Stop-Process em claude/node derruba a sessão"),
    (_PW + r"(?:get-process|gps|ps)\s*\|\s*stop-process\b", "Stop-Process em todos os processos"),
    (_PW + r"(?:sc(?:\.exe)?\s+delete\b|remove-service\b)", "apagar serviço do Windows"),
    (_PW + r"robocopy(?:\.exe)?\s+(?=[^;&|\n]*\s/(?:mir|purge)\b)(?:\"[^\"]*\"|[^\s/\"][^\s\"]*)\s+" + _ALVO_WIN,
     "robocopy /mir ou /purge apaga o destino (raiz, Windows, Users ou pasta pessoal)"),
    (_PW + r"schtasks(?:\.exe)?\b[^;&|\n]*\s/delete\b", "schtasks /delete (agendamento: só com ok do dono)"),
    (_PW + r"unregister-scheduledtask\b", "Unregister-ScheduledTask (agendamento: só com ok do dono)"),
    # política de execução
    (_PW + r"set-executionpolicy\b[^;&|\n]*\b(?:bypass|unrestricted)\b", "Set-ExecutionPolicy Bypass/Unrestricted"),
    # segredo pelo shell
    (_PW + r"(?:" + _LER_WIN + "|" + _COPIA_WIN + r")\b[^;&|\n]*" + _SEG_WIN, "ler chave/credencial/cookie pelo shell"),
    (_PW + _LER_WIN + r"\b[^;&|\n]*" + _ENV_WIN, "ler .env pelo shell (segredo)"),
    (_PW + _COPIA_WIN + r"\b[^;&|\n]*" + _ENV_WIN, "copiar ou mover .env (o arquivo tem as senhas do projeto)"),
    (_PW + _COPIA_WIN + r"\b(?=[^;&|\n]*" + _ENV_WIN + r")[^;&|\n]*?\s[\"']?(?:con:?(?=[\s\"';&|]|$)|\\\\|//)",
     "copiar .env para a tela ou para outra máquina (segredo)"),
]
BLOQUEAR += BLOQUEAR_WINDOWS

_FLAGS = re.IGNORECASE | re.MULTILINE


def _grupo_por_prefixo(brutos, prefixo, so=None):
    """Junta numa regex só todos os padrões que começam com o mesmo prefixo de posição de comando: o prefixo (a parte
    cara) é conferido uma vez por posição do texto, e não uma vez por padrão. Devolve (regex, índices em BLOQUEAR)."""
    indices = [k for k, (p, m) in enumerate(brutos) if p.startswith(prefixo) and (so is None or m in so)]
    restos = ["(?:" + brutos[k][0][len(prefixo):] + ")" for k in indices]
    return re.compile(prefixo + "(?:" + "|".join(restos) + ")", _FLAGS), frozenset(indices)


# Só um atalho de velocidade: se a regex do grupo não casa, nenhum padrão do grupo casa e eles nem são testados um a um.
# Quem casa continua sendo achado um a um (na ordem de BLOQUEAR), então a mensagem não muda.
BLOQUEAR = [(_teto(p), m) for p, m in BLOQUEAR]
_GRUPOS_BLOQUEAR = [_grupo_por_prefixo(BLOQUEAR, pre) for pre in (_P, _PW)]
_BRUTOS_BLOQUEAR = BLOQUEAR
BLOQUEAR = [(re.compile(p, _FLAGS), m) for p, m in BLOQUEAR]
_BLOQUEAR_DO_KIT = BLOQUEAR

PADROES = [(re.compile(_teto(p), re.IGNORECASE), m) for p, m in PADROES]


# ---- o que é só texto (aspas, heredoc) não bloqueia ----
_EXECUTOR = re.compile(r"(?i)\b(?:(?:ba|z|da|k|c|fi)?sh|su|ssh|eval|exec|xargs|iex|invoke-expression|invoke-command"
                       r"|start-process|watch|parallel|pwsh|powershell(?:\.exe)?|cmd(?:\.exe)?)\b[^\"'\n]*$")
_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")
_HEREDOC_EXECUTA = re.compile(r"(?i)(?:^|[;&|\s(])(?:sudo\s+)?(?:(?:ba|z|da|k|c|fi)?sh|pwsh|powershell(?:\.exe)?|iex|source)\b")


_SEPS = re.compile(r"[;&|\n]")
_SEPS_FIM = re.compile(r"[;&\n]")
_FECHA_DUPLA = re.compile(r'(?<!\\)(\\*)"')
_PIPE_SHELL = re.compile(r"(?i)\|\s*(?:sudo\s+)?(?:(?:ba|z|da|k|c|fi)?sh|pwsh|powershell(?:\.exe)?|iex"
                         r"|invoke-expression|xargs)\b")


def _aspas_duplas_que_fecham(cmd):
    """Posições de aspa dupla que fecham: as que vêm depois de um número par de barras (\\" não fecha).
    Vale para qualquer ponto de partida, porque as barras nunca atravessam a aspa de abertura."""
    return [m.end() - 1 for m in _FECHA_DUPLA.finditer(cmd) if len(m.group(1)) % 2 == 0]


def _fecha_aspas(cmd, i, duplas=None):
    """Índice da aspa que fecha a aberta em i, ou -1 (aspa sem par: trata como caractere comum)."""
    if cmd[i] == "'":
        return cmd.find("'", i + 1)
    if duplas is None:
        duplas = _aspas_duplas_que_fecham(cmd)
    k = bisect_right(duplas, i)
    return duplas[k] if k < len(duplas) else -1


def _pipe_para_shell(canos, seps_fim, pos, n):
    """True se, a partir de pos e antes do próximo ; & ou quebra de linha, há "| sh" (ou bash, xargs...)."""
    k = bisect_left(canos, pos)
    if k >= len(canos):
        return False
    e = bisect_left(seps_fim, pos)
    limite = seps_fim[e] if e < len(seps_fim) else n
    return canos[k] < limite


def trechos_de_texto(cmd):
    """(aspas, corpos): trechos (inicio, fim) que são só texto, entre aspas ou corpo de heredoc.
    Não conta como texto o que vai rodar de verdade: bash -c '...', ssh host '...', "$(...)" e `...`,
    aspas seguidas de | sh, e heredoc de bash/sh/PowerShell.
    Tempo linear no tamanho do comando: nada aqui copia ou varre o resto do texto a cada aspa."""
    spans, corpos, pendentes = [], [], []
    i, n = 0, len(cmd)
    duplas = _aspas_duplas_que_fecham(cmd)
    seps = [m.start() for m in _SEPS.finditer(cmd)]
    seps_fim = [m.start() for m in _SEPS_FIM.finditer(cmd)]
    canos = [m.start() for m in _PIPE_SHELL.finditer(cmd)]
    cabecalhos = {}      # início da linha do heredoc -> a linha executa o corpo?
    ultima_aspa = -1     # a regex _EXECUTOR só vale depois da última aspa e do último separador antes desta aspa
    while i < n:
        c = cmd[i]
        if c == "\n":
            i += 1
            for palavra, tabs, executa in pendentes:
                ini, j = i, i
                while j <= n:
                    k = cmd.find("\n", j)
                    linha = cmd[j:k if k != -1 else n].rstrip("\r")
                    if (linha.lstrip("\t") if tabs else linha) == palavra:
                        i = (k + 1) if k != -1 else n
                        break
                    if k == -1:
                        i = n
                        break
                    j = k + 1
                if not executa:
                    corpos.append((ini, i))
            pendentes = []
            continue
        if c == "<" and cmd.startswith("<<<", i):
            i += 3
            continue
        if c == "<" and cmd.startswith("<<", i):
            m = _HEREDOC.match(cmd, i)
            if m:
                ini = cmd.rfind("\n", 0, i) + 1
                if ini not in cabecalhos:
                    fim = cmd.find("\n", i)
                    cabecalhos[ini] = bool(_HEREDOC_EXECUTA.search(cmd[ini:fim if fim != -1 else n]))
                pendentes.append((m.group(2), cmd.startswith("<<-", i), cabecalhos[ini]))
                if m.group(1):
                    ultima_aspa = m.end() - 1
                i = m.end()
                continue
        if c in "'\"":
            j = _fecha_aspas(cmd, i, duplas)
            if j == -1:
                ultima_aspa = i
                i += 1
                continue
            a = bisect_left(seps, i) - 1
            comeco = max(seps[a] + 1 if a >= 0 else 0, ultima_aspa + 1)
            roda = (bool(_EXECUTOR.search(cmd[comeco:i])) or cmd.find("$(", i + 1, j) != -1
                    or cmd.find("`", i + 1, j) != -1 or _pipe_para_shell(canos, seps_fim, j + 1, n))
            if not roda:
                spans.append((i, j + 1))
            ultima_aspa = j
            i = j + 1
            continue
        i += 1
    return spans, corpos


def sem_corpo_de_heredoc(cmd, corpos):
    """O comando com o corpo dos heredocs de texto trocado por espaços (mesmo tamanho)."""
    partes, pos = [], 0
    for a, b in corpos:
        partes.append(cmd[pos:a])
        partes.append(" " * (b - a))
        pos = b
    partes.append(cmd[pos:])
    return "".join(partes)


def casa_fora_do_texto(padrao, cmd, spans):
    """True se o padrão casa em algum ponto que NÃO está dentro de aspas de texto."""
    inicios = [a for a, _ in spans]
    pos = 0
    while pos <= len(cmd):
        m = padrao.search(cmd, pos)
        if not m:
            return False
        k = bisect_right(inicios, m.start()) - 1
        if k < 0 or m.start() >= spans[k][1]:
            return True
        pos = spans[k][1]  # começou dentro de um trecho de texto: o próximo início possível é depois dele
    return False


# ---- escrita em ~/.claude/{settings*.json, hooks/, backups/}: só avisa ----
# Quem muda isso muda o que protege a máquina (hooks, permissões) ou o que desfaz uma instalação (backups).
_HOMES = (r"(?:~|\$home|\$\{home\}|%userprofile%|%homepath%|\$env:userprofile|/home/[^/\s\"']{1,100}|/root"
          r"|[a-z]:[\\/]+users[\\/]+[^\\/\s\"']{1,100})")
# ~/.claude e as formas de chegar nele: $CLAUDE_CONFIG_DIR (e ${...}, $env:..., %...%) é a pasta do kit quando definida
_CLAUDE = (r"(?:(?:" + _HOMES + r"[\\/]+)?\.claude|\$claude_config_dir|\$\{claude_config_dir\}"
           r"|\$env:claude_config_dir|%claude_config_dir%)")
_KIT_ALVO = r"[\"']?" + _CLAUDE + r"[\\/]+(?:settings[\w.-]*\.json|hooks|backups)(?!\w)[^\s;&|\"']*"
# a própria pasta (mv/rm/chmod de ~/.claude inteira, tar -C ~/.claude)
_KIT_RAIZ = r"[\"']?" + _CLAUDE + r"[\\/]*[\"']?(?=\s|$|[;&|)])"
# pasta atual dentro de ~/.claude ("cd ~/.claude && sed -i ... settings.json"): só vale se o comando cita .claude
_KIT_ALVO_CURTO = r"(?<![\w./\\~-])(?:settings[\w.-]*\.json|(?:hooks|backups)[\\/])[^\s;&|\"']*"
# caminho relativo (depois de "cd ~/.claude/hooks"): não começa com / \ ~ $ % - nem com unidade (C:\)
_REL = r"(?<![\w./\\~$%:-])(?![a-z]:[\\/])[\w.][^\s;&|\"']*"
_FIM_ARG = r"[\"']?(?=\s*(?:$|[;&|)\n]))"  # o alvo é o último argumento (destino de cp/ln/install)
_TAR_EXTRAI = r"(?:\s-?[a-z]*x[a-z]*(?=\s|$)|\s--(?:extract|get)\b)"
_GIT_ESCREVE = r"(?:checkout|reset|restore|clean|stash|merge|pull|apply|rm|mv|switch|rebase|cherry-pick|revert|am)\b"
_VERBOS_MUDAM = (r"mv|rm|unlink|truncate|shred|chmod|chown|chgrp|chattr|setfacl|touch|icacls|takeown|attrib|set-acl")


def _rx_escrita(alvo):
    alvo = "(?:" + alvo + ")"
    verbos_ps = (r"set-content|add-content|clear-content|out-file|tee-object|new-item|remove-item|move-item|rename-item"
                 r"|export-\w+|set-itemproperty|del|erase|ri|mi|rni|ren")
    return [re.compile(_teto(p), re.IGNORECASE) for p in (
        r">>?\|?\s*" + alvo,                                                                    # redirecionamento
        r"\bsed\b[^;&|\n]*\s(?:-[a-z]*i[\w.]*|--in-place\S*)(?=\s)[^;&|\n]*" + alvo,            # sed -i
        r"\bperl\b[^;&|\n]*\s-[a-z]*i[\w.]*(?=\s)[^;&|\n]*" + alvo,                             # perl -pi
        r"\bawk\b[^;&|\n]*\s-i\s+inplace\b[^;&|\n]*" + alvo,
        r"\b(?:tee|sponge)\b(?:\s+[^\s;&|<>\n]+)*?\s+(?!<)" + alvo,                             # tee (não a entrada "< arq")
        r"\b(?:" + _VERBOS_MUDAM + r")\b[^;&|\n]*" + alvo,                                      # mv/rm/chmod: origem também muda
        # cp/install/ln: o último argumento é o destino (com -t o destino é o do -t, regra abaixo)
        r"\b(?:cp|install|ln)\b(?![^;&|\n]*\s(?:-[a-z]*t\s|--target-directory))[^;&|\n]*\s" + alvo + _FIM_ARG,
        r"\b(?:scp|rsync|copy|xcopy|robocopy|copy-item|cpi)\b[^;&|\n]*\s" + alvo + _FIM_ARG,
        r"\b(?:cp|install|mv|ln)\b[^;&|\n]*\s(?:-[a-z]*t\s*|--target-directory[=\s]\s*)" + alvo,  # cp -t DESTINO
        r"\b(?:" + verbos_ps + r")\b[^;&|\n]*" + alvo,
        r"(?:\bwriteall\w+|\bappendall\w+|\bopenwrite|::(?:copy|move|delete)\b)[^;&|\n]*" + alvo,         # [IO.File]::WriteAllText(..)
    )]


_ESCRITA_KIT = _rx_escrita(_KIT_ALVO)
_ESCRITA_KIT_CURTO = _rx_escrita(_KIT_ALVO + "|" + _KIT_ALVO_CURTO)
_ESCRITA_KIT_PASTA = [re.compile(_teto(p), re.IGNORECASE) for p in (
    # mv/rm/chmod da pasta inteira (~/.claude)
    r"\b(?:" + _VERBOS_MUDAM + r"|rmdir|move-item|remove-item|rename-item|mi|ri|rni|ren|del|erase|rd|move)\b[^;&|\n]*\s"
    + _KIT_RAIZ,
    # tar x ... -C ~/.claude[/hooks]: extrai por cima (criar arquivo ou listar não muda nada)
    r"\btar\b(?=[^;&|\n]*" + _TAR_EXTRAI + r")[^;&|\n]*\s(?:-C\s*|--directory[=\s]\s*)(?:" + _KIT_ALVO + "|" + _KIT_RAIZ + ")",
    # git -C ~/.claude checkout|stash|pull|apply...
    r"\bgit\b[^;&|\n]*\s-C\s*[\"']?" + _CLAUDE + r"(?:[\\/]+(?:hooks|backups)[^\s;&|\"']*|[\\/]*)[\"']?\s+(?:-\S+\s+)*"
    + _GIT_ESCREVE,
)]
# Depois de "cd ~/.claude/hooks" (ou backups) o que for relativo é do kit; depois de "cd ~/.claude" só git e tar mudam o kit.
_ESCRITA_NO_CWD = [re.compile(_teto(p), re.IGNORECASE) for p in (
    r"\bgit\s+(?:-\S+\s+)*" + _GIT_ESCREVE,
    r"\btar\b(?=[^;&|\n]*" + _TAR_EXTRAI + r")(?![^;&|\n]*\s(?:-C|--directory))",
)]
_ESCRITA_NO_CWD_SUB = _rx_escrita(_REL)
_CD = re.compile(r"(?:^|[;&|(\n{]\s*)(?:cd|pushd|chdir|set-location|sl)\s+(?:-\S+\s+)*[\"']?([^\s;&|\"']+)", re.IGNORECASE)
_CD_KIT_SUB = re.compile(r"^" + _CLAUDE + r"[\\/]+(?:hooks|backups)(?!\w)", re.IGNORECASE)
_CD_KIT_RAIZ = re.compile(r"^" + _CLAUDE + r"[\\/]*$", re.IGNORECASE)
_LINGUAGEM = re.compile(r"\b(?:python[\d.]*|py|node|perl|ruby|php)(?:\.exe)?\b", re.IGNORECASE)
_GRAVA_EM_CODIGO = re.compile(r"json\.dump\b|\.write(?:_text|_bytes|lines)?\(|open\([^)]*[\"'][wax][+bt]*[\"']"
                              r"|shutil\.(?:copy\w*|move)|os\.(?:replace|rename|remove|unlink)|writefilesync|fs\.write",
                              re.IGNORECASE)
_AVISO_ESCRITA_KIT = ("mexe em settings, hooks ou backups do Claude (~/.claude): isso muda a proteção da máquina "
                      "— só com ok do dono e backup antes")


def _escreve_depois_de_cd(cmd):
    """Caminho relativo: "cd ~/.claude/hooks && rm aviso-risco.py". Vale até o próximo cd/pushd para outro lugar."""
    marcas = list(_CD.finditer(cmd))
    for k, m in enumerate(marcas):
        alvo = m.group(1)
        sub = _CD_KIT_SUB.match(alvo) is not None
        if not sub and _CD_KIT_RAIZ.match(alvo) is None:
            continue
        fim = marcas[k + 1].start() if k + 1 < len(marcas) else len(cmd)
        cauda = cmd[m.end():fim]
        if any(rx.search(cauda) for rx in _ESCRITA_NO_CWD + (_ESCRITA_NO_CWD_SUB if sub else [])):
            return True
    return False


def escreve_no_kit(cmd):
    baixo = cmd.lower()
    if ".claude" not in baixo and "claude_config_dir" not in baixo:
        return False
    if any(rx.search(cmd) for rx in _ESCRITA_KIT_CURTO + _ESCRITA_KIT_PASTA):
        return True
    if _escreve_depois_de_cd(cmd):
        return True
    if _LINGUAGEM.search(cmd) and _GRAVA_EM_CODIGO.search(cmd):
        return re.search(_KIT_ALVO, cmd, re.IGNORECASE) is not None
    return False


# ---- estouro dos tetos: o padrão não enxerga o comando, então o hook encolhe o que passou do teto e confere de novo ----
# Valor de atribuição, caminho, opções em série e texto entre aspas acima do teto fazem os padrões de BLOQUEAR errarem o
# comando ("A=<300 caracteres> rm -rf /"). O comando é então "encolhido" (cada pedaço longo vira um curto, mantendo o nome
# do comando) e conferido de novo: se bloquearia, bloqueia com o motivo de verdade. O que ainda tiver um trecho acima de
# TRECHO_MAX depois de encolhido (centenas de palavras curtas seguidas) vira "revisar". Só entra o que o regex lê:
# o corpo de heredoc sai e o texto entre aspas até VALOR_MAX fica como está.
_TOKEN_LONGO = re.compile(r"[^\s;&|]{%d,}" % (CAMINHO_MAX + 1))
_ATRIBUICAO = re.compile(r"([A-Za-z_]\w{0,60}=)(.*)", re.DOTALL)
_OPCOES_EM_SERIE = re.compile(r"(?<!\S)(?:-\S*[ \t]+){8,}")


def _curto(t):
    cauda = t[max(t.rfind("/"), t.rfind("\\")) + 1:]
    return cauda if 0 < len(cauda) <= CAMINHO_MAX else "x"


def _token_curto(m):
    t = m.group(0)
    a = _ATRIBUICAO.match(t)
    return a.group(1) + _curto(a.group(2)) if a else _curto(t)


def _opcoes_curtas(m):
    t = m.group(0).split()
    return " ".join(t[:3] + t[-3:]) + " "


def encolher(cmd, spans, corpos):
    """O comando com o que passa dos tetos trocado por pedaços curtos: corpo de heredoc só com a linha final, texto entre
    aspas acima de VALOR_MAX vira "x", palavra acima de CAMINHO_MAX vira o último pedaço do caminho (ou o valor, se for
    atribuição) e 8 ou mais opções seguidas viram as 3 primeiras e as 3 últimas."""
    cortes = sorted([(a, b, True) for a, b in corpos] + [(a, b, False) for a, b in spans])
    partes, pos = [], 0
    for a, b, heredoc in cortes:
        if a < pos:
            continue
        partes.append(cmd[pos:a])
        trecho = cmd[a:b]
        if heredoc:
            corpo = trecho.rstrip("\r\n")
            partes.append(corpo[corpo.rfind("\n") + 1:] + trecho[len(corpo):])
        elif len(trecho) - 2 > VALOR_MAX:
            partes.append(trecho[0] + "x" + trecho[-1])
        else:
            partes.append(trecho)
        pos = b
    partes.append(cmd[pos:])
    return _OPCOES_EM_SERIE.sub(_opcoes_curtas, _TOKEN_LONGO.sub(_token_curto, "".join(partes)))


# ---- docs/aprovacoes.md: o ok durável do dono. O agente não grava pelo shell (autoaprovação); Edit/Write passam pelo guarda-docs ----
# docs/./aprovacoes.md, docs//aprovacoes.md e docs/x/../aprovacoes.md valem o mesmo arquivo. Limite conhecido: o shell tem mil
# jeitos de escrever (variável, glob, link); este filtro cobre os comuns e o devops só confia na linha com data, ação e alvo.
_ESCRITA_APROVACOES = _rx_escrita(r"[\"']?(?:[^\s;&|\"']*/)?docs/+(?:(?:\.|[^\s;&|\"'/]+/+\.\.)/+)*aprovacoes\.md")
MSG_APROVACOES = ("docs/aprovacoes.md é o ok durável do dono: o agente não grava pelo shell. "
                  "Peça o ok pelo botão (pergunta 'Ok: <ação>' com a opção Aprovar): o hook do kit grava a linha")


# ---- botao-ok.py: rodar o hook à mão, com um JSON inventado, seria autoaprovação. Ler, versionar e testar passa. ----
MSG_BOTAO = "botao-ok é o hook que registra o ok do dono: só o Claude Code o roda, pela resposta dada na tela"


# Olha comando a comando (aspas de texto não separam nada): só bloqueia quem roda o arquivo, não quem cita o nome.
_BOTAO_CORTE = re.compile(r"[<>]&|&>|>\||\|\||&&|\|&|[;&|\n()`]")
_BOTAO_PALAVRA = re.compile(r"""(?:"(?:\\.|[^"\\])*"?|'[^']*'?|\\.|[^\s"'\\])+""")
_BOTAO_INTERPRETE = re.compile(r"(?:python[\d.]*w?|pypy[\d.]*|py|(?:ba|z|da|k|c|fi)?sh|source|\.|eval|exec|pwsh|powershell|iex"
                               r"|perl|ruby|node|php)"
                               r"(?:\.exe)?")
_BOTAO_ENVOLVE = frozenset(("sudo", "doas", "su", "env", "nohup", "nice", "ionice", "timeout", "setsid", "stdbuf", "flock",
                            "command", "builtin", "xargs", "parallel", "watch", "busybox", "time", "coproc", "if", "then",
                            "elif", "else", "while", "until", "do", "!", "{", "}"))
_BOTAO_COPIA = frozenset(("cp", "mv", "ln", "install", "rsync", "dd"))
_BOTAO_OPCAO_COM_VALOR = frozenset(("-u", "-g", "-s", "-k", "-I", "-d", "-P"))
_BOTAO_REDIRECIONA = re.compile(r"[\d&]*[<>]+")  # "< arquivo comando": o arquivo não é o comando
_BOTAO_VALOR = re.compile(r"[A-Za-z_]\w*=.*|\d+[smhd]?|[\d&]*[<>].*", re.DOTALL)


def _nome_do_programa(palavra):
    return palavra.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _quem_roda(trecho):
    """O programa que o trecho roda, passando por sudo, env, timeout, VAR=1, find -exec... ("" se nenhum)."""
    palavras = [p.replace('"', "").replace("'", "") for p in _BOTAO_PALAVRA.findall(trecho)]
    pula = False
    for i, p in enumerate(palavras):
        nome = _nome_do_programa(p)
        if nome == "botao-ok.py" or _BOTAO_INTERPRETE.fullmatch(nome):
            return nome
        if pula:
            pula = False
        elif p.startswith("-"):
            pula = p in _BOTAO_OPCAO_COM_VALOR
        elif _BOTAO_REDIRECIONA.fullmatch(p):
            pula = True
        elif nome == "find":
            for j in range(i + 1, len(palavras)):
                if palavras[j] in ("-exec", "-execdir", "-ok", "-okdir"):
                    return _quem_roda(" ".join(palavras[j + 1:j + 8]))
            return nome
        elif nome not in _BOTAO_ENVOLVE and not _BOTAO_VALOR.fullmatch(p):
            return nome
    return ""


def _sem_heredoc_de_dados(cmd, spans):
    """(comando sem o corpo dos heredocs que só viram texto, True se um interpretador recebe um corpo que cita o hook)."""
    linhas = cmd.split("\n")
    inicio, posicoes, sem_tab = [], {}, {}
    pos = 0
    for n, linha in enumerate(linhas):
        inicio.append(pos)
        pos += len(linha) + 1
        posicoes.setdefault(linha.rstrip("\r"), []).append(n)
        sem_tab.setdefault(linha.lstrip("\t").rstrip("\r"), []).append(n)
    abre = [a for a, _ in spans]
    n = 0
    while n < len(linhas):
        cabecalho, achados = linhas[n], []
        for m in _HEREDOC.finditer(cabecalho):
            p = inicio[n] + m.start()
            k = bisect_right(abre, p) - 1
            if not (k >= 0 and p < spans[k][1]) and cabecalho[m.start() - 1:m.start()] != "<":
                achados.append(m)
        n += 1
        if not achados:
            continue
        interpreta = any(_BOTAO_INTERPRETE.fullmatch(_quem_roda(s)) for s in _BOTAO_CORTE.split(cabecalho))
        for m in achados:
            onde = (sem_tab if m.group(0).startswith("<<-") else posicoes).get(m.group(2), [])
            k = bisect_left(onde, n)
            if k == len(onde):
                break            # sem fim: não é heredoc (ex.: 1<<n); o resto continua sendo comando
            fim = onde[k]
            corpo = "\n".join(linhas[n:fim])
            if interpreta and "botao-ok" in corpo:
                return cmd, True
            if m.group(1) or ("$(" not in corpo and "`" not in corpo):
                linhas[n:fim] = [" " * len(x) for x in linhas[n:fim]]  # mesmo tamanho: as posições continuam valendo
            n = fim + 1
    return "\n".join(linhas), False


def _roda_o_botao(comando, spans=None):
    """True se o comando executa o botao-ok.py: direto, por interpretador, por cano, substituição, heredoc ou cópia."""
    if spans is None:
        spans = trechos_de_texto(comando)[0]
    visivel, por_heredoc = _sem_heredoc_de_dados(comando, spans)
    if por_heredoc:
        return True
    citou = interpretando = copiou = False
    ini = t = 0
    anterior = ""
    cortes = [(m.start(), m.end(), m.group()) for m in _BOTAO_CORTE.finditer(visivel)]
    for a, b, sep in cortes + [(len(visivel), len(visivel), ";")]:
        while t < len(spans) and spans[t][1] <= a:
            t += 1
        if (t < len(spans) and spans[t][0] <= a < spans[t][1]) or sep in (">&", "<&", "&>", ">|"):
            continue
        trecho, ini = visivel[ini:a], b
        cita = "botao-ok" in trecho
        quem = _quem_roda(trecho)
        interpreta = bool(_BOTAO_INTERPRETE.fullmatch(quem))
        if quem == "botao-ok.py" or (interpreta and (cita or citou or copiou)) or (cita and interpretando):
            return True
        copiou = copiou or (cita and quem in _BOTAO_COPIA)
        citou, interpretando = citou or cita, interpretando or interpreta
        if sep in ("|", "|&"):
            interpretando = False
        elif sep in ("&&", "||", ";", "&") or (sep == "\n" and (trecho.strip() or anterior not in ("|", "|&"))):
            citou = interpretando = False  # "a |" no fim da linha continua o cano
        anterior = sep
    return False


# ---- .env de ambiente que não é produção ----
# Libera (tira do comando antes da conferência) só o que não lê nem imprime segredo e não escreve onde não deve:
#  - URL ("curl https://site/.env"): não é arquivo local;
#  - grep só de chave sem segredo (APP_DEBUG, APP_ENV, APP_URL, APP_NAME), sem -v/-r/-A/-B/-f;
#  - criar/atualizar .env.<ambiente de teste> (redirecionamento, cp, mv, install, sed -i, tee com saída em /dev/null)
#    SÓ dentro de ~/dev/<projeto> (pasta "dev" do config do kit), nunca na produção ("prod") e sem variável/curinga no caminho.
# O resto continua bloqueado (cat/head/etc., cp de .env real, tee que imprime, .env de produção).
AMBIENTES_TESTE = ("staging", "stage", "homolog", "homologacao", "hml", "test", "testing", "dev", "development", "local", "ci", "qa")
_NOME_ENV_TESTE = re.compile(r"\.env\.(?:" + "|".join(AMBIENTES_TESTE) + r")\Z", re.IGNORECASE)
CHAVES_SEM_SEGREDO = ("APP_DEBUG", "APP_ENV", "APP_URL", "APP_NAME")
_ALT_SEM_SEGREDO = re.compile(r"(?:" + "|".join(CHAVES_SEM_SEGREDO) + r")(?:=(?:\.\*)?)?", re.IGNORECASE)
_GREP_FLAGS = frozenset("nqcsiwxEFHh")
_GREP_LONGAS = frozenset(("--quiet", "--silent", "--count", "--line-number", "--ignore-case", "--no-messages",
                          "--extended-regexp", "--fixed-strings", "--word-regexp", "--no-filename", "--with-filename"))
_REDIRECIONA = re.compile(r"(?<![\w])\d?>>?\s*\S+|&>\s*\S+")
_FIM_PALAVRA = " \t\r\n\"';&|)<>`"
# beta.9: grep/rg que só PROCURA o nome. O padrão tem de ser o próprio nome (".env", "^\.env$", ".env.staging") e
# nada mais; só estas opções (nenhuma recursiva, nem que leia arquivo oculto ou siga link).
_PADRAO_E_O_NOME = re.compile(r"\^?\\?\.env(?:\\?\.\w+)*(?:\$|\\b|\\>)?", re.IGNORECASE)
_OPCOES_SO_NOME = {"grep": frozenset("nilLcwxFEGHhqsoI"), "rg": frozenset("nilcwxFqSso")}
_DESCARTA = re.compile(r"(?<![\w])(?:[12]?>>?\s*/dev/null|2>&1)(?![\w./])")
# depois do grep do nome, só o que mostra na tela: sem opção que grave arquivo (sort -o) nem operando
_SO_MOSTRA = re.compile(r"(?:head(?:\s+-\d+|\s+-[nc]\s*\d+)*|wc(?:\s+-[lwcm]+)*|sort(?:\s+-[urnfVb]+)*)")
_SO_NOMES = re.compile(r"(?:ls|git\s+ls-files)(?:\s+[\w./~-]+)*")  # o que pode vir antes do grep, pelo cano
MAX_OCORRENCIAS_ENV = 40


def _config_kit():
    """(dev, prod) do config do kit (KIT_CONFIG ou ~/.config/kit/config.json). dev padrão ~/dev; prod vazio = nenhum."""
    arq = Path(os.environ.get("KIT_CONFIG") or "~/.config/kit/config.json").expanduser()
    cfg = {}
    try:
        lido = json.loads(arq.read_text(encoding="utf-8"))
        cfg = lido if isinstance(lido, dict) else {}
    except (OSError, ValueError):
        pass
    dev = cfg.get("dev") if isinstance(cfg.get("dev"), str) and cfg.get("dev").strip() else "~/dev"
    prod = cfg.get("prod") if isinstance(cfg.get("prod"), str) else ""
    return Path(dev).expanduser().resolve(), (Path(prod).expanduser().resolve() if prod.strip() else None)


def _segmento(cmd, pos):
    """(inicio, fim) do trecho entre separadores ; & | e quebra de linha que contém pos (separador entre aspas não conta)."""
    ini, aspa, i, n = 0, "", 0, len(cmd)
    while i < n:
        c = cmd[i]
        if aspa:
            if c == "\\" and aspa == '"':
                i += 2
                continue
            if c == aspa:
                aspa = ""
        elif c == "\\":
            i += 2
            continue
        elif c in "'\"":
            aspa = c
        elif c in ";&|\n":
            if i >= pos:
                return ini, i
            ini = i + 1
        i += 1
    return ini, n


def _padrao_sem_segredo(padrao):
    p = re.sub(r"[\^()$]", "", padrao.replace("\\|", "|"))
    return all(_ALT_SEM_SEGREDO.fullmatch(alt) for alt in p.split("|"))


_SUBSTITUICAO = re.compile(r"\$\(|`|<\(|>\(")
_LIMITE_LEITURA_ENV = 1_000_000


def _linhas_so_de_chave_sem_segredo(padrao, caminhos):
    """O grep só imprimiria linhas "CHAVE=valor" de chave da lista (chave exata, não prefixo nem comentário)?
    APP_URL só se o valor não trouxer usuário/senha na URL. Simula o padrão em Python (aceita o mesmo ou mais que o grep)."""
    try:
        er = re.compile(padrao.replace("\\|", "|"), re.IGNORECASE)
    except re.error:
        return False
    for caminho in caminhos:
        try:
            if not caminho.is_file() or caminho.stat().st_size > _LIMITE_LEITURA_ENV:
                continue
            linhas = caminho.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for linha in linhas:
            if not er.search(linha):
                continue
            corpo = re.sub(r"^\s*export\s+", "", linha)
            chave, igual, valor = corpo.partition("=")
            if not igual or chave.strip().upper() not in CHAVES_SEM_SEGREDO:
                return False
            if re.search(r"://[^/\s]*@", valor):
                return False
    return True


def _grep_sem_segredo(trecho, palavra=None, base=None):
    """grep/egrep/fgrep que só procura chave sem segredo, com flags que não despejam o arquivo, e em que `palavra`
    (o .env liberado) é argumento de arquivo do próprio grep. Substituição de comando ($(, crase, <(, >() reprova."""
    if _SUBSTITUICAO.search(trecho) or base is None:
        return False
    try:
        t = shlex.split(_REDIRECIONA.sub(" ", trecho), posix=True)
    except ValueError:
        return False
    if not t or t[0] not in ("grep", "egrep", "fgrep"):
        return False
    padrao, arquivos, so_posicional = None, [], False
    for a in t[1:]:
        if not so_posicional and a == "--":
            so_posicional = True
        elif not so_posicional and a.startswith("--"):
            if a not in _GREP_LONGAS:
                return False
        elif not so_posicional and a.startswith("-") and len(a) > 1:
            if not set(a[1:]) <= _GREP_FLAGS:
                return False
        elif padrao is None:
            padrao = a
        else:
            arquivos.append(a)
    if padrao is None or not arquivos or not _padrao_sem_segredo(padrao):
        return False
    if palavra is not None and palavra not in arquivos:
        return False
    if any(re.search(r"[$*?\[\]{}!\\]", a) or a == "-" for a in arquivos):
        return False
    caminhos = [Path(os.path.normpath(os.path.join(base, os.path.expanduser(a)))) for a in arquivos]
    return _linhas_so_de_chave_sem_segredo(padrao, caminhos)


def _estagios(cmd):
    """Os estágios de um comando que é UM cano só ("a | b | c"), já sem o que descarta saída (2>/dev/null, 2>&1).
    None se houver qualquer outra coisa (inclusive cd antes): ; & ( ) { } < > ou $' fora de aspas, "$(",
    crase ou quebra de linha."""
    if re.search(r"[`\n]|\$\(", cmd):
        return None
    resto = _DESCARTA.sub(" ", cmd)
    estagios, ini, aspa, i = [], 0, "", 0
    while i < len(resto):
        c = resto[i]
        if aspa:
            if c == "\\" and aspa == '"':
                i += 2
                continue
            if c == aspa:
                aspa = ""
        elif c == "\\":
            i += 2
            continue
        elif c in "'\"":
            aspa = c
        elif c == "|":
            estagios.append(resto[ini:i])
            ini = i + 1
        elif c in ";&(){}<>" or resto[i:i + 2] in ("$'", '$"'):
            return None
        i += 1
    estagios.append(resto[ini:])
    return estagios if not aspa and all(e.strip() for e in estagios) else None


def _arquivo_sem_disfarce(palavra, base):
    """Sem link no caminho, sem hard link e sem nome de .env. Arquivo que não existe passa (o comando é único)."""
    caminho = os.path.join(base, os.path.expanduser(palavra))
    real = os.path.realpath(caminho)
    if real != os.path.normpath(os.path.join(os.path.realpath(base), os.path.expanduser(palavra))):
        return False
    try:
        info = os.stat(real)
    except FileNotFoundError:
        info = None
    except OSError:
        return False
    if info is not None and stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
        return False
    return not re.search(_ENV, "/" + os.path.basename(real), re.IGNORECASE)


def _grep_so_do_nome(cmd, base):
    """O comando só procura o NOME ".env" e o resultado só vai para a tela: o padrão é o nome, nenhum arquivo aberto
    é um .env nem link ou hard link, pelo cano só entra lista de nomes (ls, git ls-files) e nada do que o grep
    imprime alimenta outro comando ou arquivo. Lista fechada:
    na dúvida (forma de comando, opção ou destino fora dela): False, e a regra de sempre bloqueia."""
    estagios = _estagios(cmd)
    if base is None or estagios is None or cmd.lower().count(".env") != 1:
        return False
    k = next((k for k, e in enumerate(estagios) if ".env" in e.lower()), None)
    if k is None or k > 1 or (k == 1 and not _SO_NOMES.fullmatch(estagios[0].strip())):
        return False
    if not all(_SO_MOSTRA.fullmatch(e.strip()) for e in estagios[k + 1:]):
        return False
    trecho = estagios[k]
    try:
        t = shlex.split(trecho, posix=True)
    except ValueError:
        return False
    if not t or t[0] not in ("grep", "egrep", "fgrep", "rg"):
        return False
    if t[0] == "rg" and os.environ.get("RIPGREP_CONFIG_PATH"):  # o arquivo pode ligar --hidden
        return False
    opcoes = _OPCOES_SO_NOME["rg" if t[0] == "rg" else "grep"]
    padrao, arquivos, so_posicional = None, [], False
    for x in t[1:]:
        if not so_posicional and x == "--":
            so_posicional = True
        elif not so_posicional and x.startswith("-") and len(x) > 1:
            if not set(x[1:]) <= opcoes:  # opção longa cai aqui também
                return False
        elif padrao is None:
            padrao = x
        else:
            arquivos.append(x)
    if padrao is None or not _PADRAO_E_O_NOME.fullmatch(padrao):
        return False
    if arquivos and k:
        return False
    for x in arquivos:
        if x == "-" or re.search(r"[$*?\[\]{}()!\\<>]", x) or not _arquivo_sem_disfarce(x, base):
            return False
    return True


def _base_do_comando(cmd, ate, cwd):
    """Pasta em que o comando está na posição `ate`: o cwd da sessão, mudado pelos `cd` anteriores. None se não dá para saber."""
    base = os.path.abspath(os.path.expanduser(cwd or os.getcwd()))
    for m in _CD.finditer(cmd):
        if m.end() > ate:
            break
        alvo = m.group(1)
        if re.search(r"[$`*?\[{]|^-$", alvo):
            return None
        base = os.path.normpath(os.path.join(base, os.path.expanduser(alvo)))
    return base


def _destino_env_de_teste(palavra, base, dev, prod):
    """True se `palavra` é .env.<ambiente de teste> e fica dentro de ~/dev/<projeto> (e fora da produção)."""
    if base is None or re.search(r"[$`*?\[\]{}!\\]", palavra) or not _NOME_ENV_TESTE.search(palavra):
        return False
    try:
        alvo = Path(os.path.normpath(os.path.join(base, os.path.expanduser(palavra)))).resolve()
        if prod is not None:
            try:
                alvo.relative_to(prod)
                return False
            except ValueError:
                pass
        return len(alvo.relative_to(dev).parts) >= 2
    except (ValueError, OSError, RuntimeError):
        return False


def _escrita_sem_imprimir(cmd, ini, fim, trecho_ini, trecho_fim):
    """O .env em cmd[ini:fim] é só gravado (nada volta para a tela)?"""
    antes = cmd[:ini]
    trecho = cmd[trecho_ini:trecho_fim]
    if re.search(r"(?<![<>0-9&])>>?\s*[\"']?$", antes):
        return True
    verbo = trecho.split(None, 1)[0] if trecho.strip() else ""
    if "/dev/stdout" in trecho or "/dev/stderr" in trecho or "/dev/fd" in trecho:
        return False
    fim_ok = cmd[fim:trecho_fim].strip(" \t\"'") == ""
    if verbo in ("cp", "install", "mv") and fim_ok:
        return True
    if verbo == "sed" and fim_ok and re.search(r"\s(?:-[A-Za-z]*i[\w.]*|--in-place\S*)(?=\s)", trecho):
        return not re.search(r"\s-[A-Za-z]*n", trecho)
    if verbo == "tee":
        return re.search(r">>?\s*/dev/null(?=[\s;&|)]|$)", trecho) is not None
    return False


def _comando_de_url(segmento):
    """So curl, wget e test tratam o endereco como texto (o .env faz parte da URL, nao e lido do disco)."""
    palavras = segmento.split()
    while palavras and (palavras[0] in ("sudo", "env", "command") or re.match(r"^\w+=", palavras[0])):
        palavras.pop(0)
    return bool(palavras) and palavras[0].rsplit("/", 1)[-1] in ("curl", "wget", "test", "[", "[[")


def liberar_env(cmd, cwd=None):
    """O comando com os usos de .env que o kit libera trocados por um marcador (o resto vai para a conferência normal)."""
    if ".env" not in cmd.lower():
        return cmd
    try:
        dev, prod = _config_kit()
        trocas = []
        for k, m in enumerate(re.finditer(_ENV, cmd, re.IGNORECASE)):
            if k >= MAX_OCORRENCIAS_ENV:
                break
            ini = m.start() + (0 if cmd[m.start()] == "." else 1)
            fim = m.end()
            while fim < len(cmd) and cmd[fim] not in _FIM_PALAVRA:
                fim += 1
            ini_palavra = ini
            while ini_palavra > 0 and cmd[ini_palavra - 1] not in _FIM_PALAVRA + "=":
                ini_palavra -= 1
            palavra = cmd[ini_palavra:fim]
            a, b = _segmento(cmd, ini)
            liberado = False
            if "://" in palavra and not palavra.lower().startswith("file:") and _comando_de_url(cmd[a:b]):
                liberado = True
            elif _grep_sem_segredo(cmd[a:b], palavra, _base_do_comando(cmd, ini, cwd)):
                liberado = True
            elif _grep_so_do_nome(cmd, _base_do_comando(cmd, ini, cwd)):
                liberado = True
            elif _destino_env_de_teste(palavra, _base_do_comando(cmd, ini, cwd), dev, prod):
                liberado = _escrita_sem_imprimir(cmd, ini_palavra, fim, a, b)
            if liberado:
                trocas.append((ini_palavra, fim))
        for ini, fim in reversed(trocas):
            cmd = cmd[:ini] + "__ENV_LIBERADO__" + cmd[fim:]
    except Exception:
        pass  # na dúvida, o comando segue como veio e a conferência normal decide
    return cmd


_VERBOS_LEITURA = frozenset("cat less more head tail cp scp base64 xxd strings grep egrep fgrep rg awk sed cut nl tac od"
                            " sort wc curl".split())
_NOMES_ENV = (".env", ".env.local", ".env.development", ".env.production", ".env.staging", ".env.test", ".env.testing")
_CHAVES = re.compile(r"\{([^{}]*,[^{}]*)\}")
MAX_PALAVRAS_DISCO = 400


def _trechos_em_palavras(cmd):
    """Trechos (separados por ; & | ( ) crase e quebra de linha fora de aspas), cada um uma lista de palavras
    (texto, padrão do shell, tem curinga solto). Curinga entre aspas ou escapado vira literal no padrão."""
    trechos, palavras, texto, padrao = [], [], [], []
    curinga = aberta = False
    aspa, i = "", 0

    def letra(c, solta):
        nonlocal curinga, aberta
        aberta = True
        texto.append(c)
        padrao.append(c if solta or c not in "*?[" else f"[{c}]")
        curinga = curinga or (solta and c in "*?[{")

    while i < len(cmd):
        c = cmd[i]
        if aspa:
            if c == aspa:
                aspa = ""
            else:
                if c == "\\" and aspa == '"' and cmd[i + 1:i + 2] in ('"', "\\", "$", "`"):
                    i += 1
                    c = cmd[i]
                letra(c, False)
        elif c == "\\":
            i += 1
            if i < len(cmd) and cmd[i] != "\n":
                letra(cmd[i], False)
        elif c in "'\"":
            aspa, aberta = c, True
        elif c in " \t<>;&|\n()`":
            if aberta:
                palavras.append(("".join(texto), "".join(padrao), curinga))
                texto, padrao, curinga, aberta = [], [], False, False
            if c in ";&|\n()`" and palavras:
                trechos.append(palavras)
                palavras = []
        else:
            letra(c, True)
        i += 1
    if aberta:
        palavras.append(("".join(texto), "".join(padrao), curinga))
    if palavras:
        trechos.append(palavras)
    return trechos


def _expandir_chaves(padrao):
    prontos, fila = [], [padrao]
    while fila and len(prontos) + len(fila) <= 64:
        p = fila.pop()
        m = _CHAVES.search(p)
        if m:
            fila.extend(p[:m.start()] + alt + p[m.end():] for alt in m.group(1).split(","))
        else:
            prontos.append(p)
    return prontos


def _curinga_pega_env(padrao):
    """O curinga pode virar um .env? (o shell só casa arquivo oculto se o padrão começa com ".")"""
    for p in _expandir_chaves(padrao):
        nome = p.rsplit("/", 1)[-1].lower()
        if nome.startswith(".") and any(fnmatch.fnmatchcase(n, nome) for n in _NOMES_ENV):
            return True
    return False


def _env_disfarcado(cmd, cwd):
    """Motivo do bloqueio quando um comando de leitura chega ao .env sem escrever o nome: por curinga
    (cat .e*) ou por link (cat atalho, curl file://.../atalho). None se nada disso."""
    cmd = sem_corpo_de_heredoc(cmd, trechos_de_texto(cmd)[1])
    base = os.path.abspath(os.path.expanduser(cwd or os.getcwd()))
    vistas = 0
    for palavras in _trechos_em_palavras(cmd):
        if palavras[0][0] == "cd":
            if len(palavras) == 2 and not palavras[1][2] and "$" not in palavras[1][0]:
                base = os.path.normpath(os.path.join(base, os.path.expanduser(palavras[1][0])))
            continue
        verbo = next((k for k, p in enumerate(palavras) if p[0].rsplit("/", 1)[-1] in _VERBOS_LEITURA), None)
        if verbo is None:
            continue
        curl = palavras[verbo][0].rsplit("/", 1)[-1] == "curl"
        for texto, padrao, curinga in palavras[verbo + 1:]:
            vistas += 1
            if vistas > MAX_PALAVRAS_DISCO:
                return None
            if curinga and not curl:
                if _curinga_pega_env(padrao):
                    return "ler .env por curinga (segredo): use o nome do arquivo que você quer"
                continue
            if curl:  # file://caminho e -d @arquivo
                if texto.lower().startswith("file:"):
                    texto = re.sub(r"(?i)^file:(?://(?:localhost)?)?", "", texto)
                elif "@" in texto:
                    texto = texto.split("@", 1)[1]
            if not texto or re.search(_ENV, "/" + os.path.basename(texto), re.IGNORECASE):
                continue  # nome à vista: as regras de texto cuidam
            caminho = os.path.join(base, os.path.expanduser(texto.replace("$PWD", base)))
            try:
                real = os.path.realpath(caminho)
                if real != caminho and os.path.exists(real) and re.search(_ENV, "/" + os.path.basename(real), re.IGNORECASE):
                    return "ler .env por um link (segredo)"
            except (OSError, ValueError):
                continue
    return None


def _analisar_com_env(comando, cwd):
    r = _analisar(liberar_env(comando, cwd))
    if _decidido(r):
        return r
    motivo = _env_disfarcado(comando, cwd)
    if motivo:
        registrar_depois(motivo, comando)
        return ("deny", motivo)
    return r


def _estado_sudo():
    try:
        d = json.loads(ESTADO.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _avisou_sudo_agora(sessao, tipo=""):
    """True se o aviso (sudo; `tipo` "rm:" para o rm recursivo) já foi dado nesta sessão há menos de 60 min; senão grava a hora e devolve False."""
    agora = time.time()
    chave = tipo + sessao
    estado = {k: v for k, v in _estado_sudo().items() if isinstance(v, (int, float)) and agora - v < SUDO_TTL_S}
    if chave in estado:
        return True
    estado[chave] = agora
    try:
        ESTADO.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = ESTADO.with_name(ESTADO.name + ".tmp")
        tmp.unlink(missing_ok=True)  # um .tmp antigo, com outro modo, não pode ser reaproveitado
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            f.write(json.dumps(estado))
        os.replace(tmp, ESTADO)
    except Exception:
        pass  # sem estado, só avisa de novo
    return False


# Os dois avisos de `rm` recursivo (só avisos: nenhuma pergunta nem negação muda) ficam calados quando o comando é
# SÓ um `rm` e todo alvo é caminho completo dentro da pasta temporária desta sessão (<tmp>/claude-<uid>/<qualquer>/<sessão>/...).
# Na dúvida (variável, "..", atalho para fora, outro comando junto, a própria pasta), o aviso continua.
MSGS_RM = frozenset(("comando apaga arquivos recursivamente sem confirmação — revise antes de rodar: rm -rf",
                     "rm recursivo — revise antes de rodar (flags separadas ou longas também)"))
_SO_PALAVRAS = re.compile(r"[\w.,:=+@%/ \"'-]+\Z")  # sem $ ` ; & | ( ) < > * ? [ ] { } ~ # ! \ nem quebra de linha
_FLAG_RM = re.compile(r"-[rRfvdiI]+\Z")
_SESSAO = re.compile(r"[\w.-]{1,120}\Z")


def _raiz_temporaria():
    return Path(tempfile.gettempdir()) / f"claude-{os.getuid()}"


def _pastas_da_sessao(sessao):
    """Pastas <tmp>/claude-<uid>/<qualquer>/<sessão> que existem de verdade. A raiz tem de ser do próprio usuário e não ser atalho."""
    raiz = _raiz_temporaria()
    st = os.lstat(raiz)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        return []
    achadas = []
    with os.scandir(raiz) as it:
        for sub in it:
            cand = os.path.join(sub.path, sessao)
            if sub.is_dir(follow_symlinks=False) and os.path.isdir(cand) and not os.path.islink(cand):
                achadas.append(cand)
    return achadas


def _rm_na_pasta_da_sessao(dados):
    sessao, comando = dados.get("session_id"), comando_de(dados).strip()
    ferramenta = dados.get("tool_name")
    if os.name == "nt" or not (isinstance(ferramenta, str) and ferramenta.strip().lower() == "bash"):
        return False
    if not isinstance(sessao, str) or not _SESSAO.match(sessao) or sessao.strip(".") == "":
        return False
    if not comando or not _SO_PALAVRAS.match(comando):
        return False
    palavras = shlex.split(comando)
    if not palavras or palavras[0] != "rm":
        return False
    alvos, recursivo, so_alvos = [], False, False
    for p in palavras[1:]:
        if not so_alvos and p == "--":
            so_alvos = True
        elif not so_alvos and p.startswith("-"):
            if p in ("--recursive", "--force", "--verbose"):
                recursivo = recursivo or p == "--recursive"
            elif _FLAG_RM.match(p):
                recursivo = recursivo or "r" in p.lower()
            else:
                return False  # opção que não conheço
        else:
            alvos.append(p)
    if not recursivo or not alvos:
        return False
    pastas = _pastas_da_sessao(sessao)
    for alvo in alvos:
        if not alvo.startswith("/") or ".." in alvo.split("/"):
            return False
        n = posixpath.normpath(alvo)
        pasta = next((c for c in pastas if n.startswith(c + "/")), None)
        if pasta is None or not os.path.realpath(n).startswith(os.path.realpath(pasta) + os.sep):
            return False  # fora da pasta da sessão, ou atalho que sai dela
    return bool(alvos)


def _sem_aviso_de_rm_na_sessao(dados, r):
    """Tira só o aviso de `rm` recursivo do que está na pasta temporária da sessão; outro aviso do mesmo comando fica."""
    if not (r and r[0] == "warn" and r[1] in MSGS_RM):
        return r
    try:
        calar = _rm_na_pasta_da_sessao(dados)
    except Exception:
        calar = False  # na dúvida, avisa
    if not calar:
        return r
    outro = next((m for m in avisos(comando_de(dados)) if m not in MSGS_RM), None)
    return ("warn", outro) if outro else None


def ler_entrada():
    try:
        return json.load(sys.stdin)
    except Exception:
        return {}


def avaliar(comando, sem_sudo=False):
    """Primeira mensagem de aviso que o comando merece. sem_sudo: pula o aviso de sudo (já dado nesta sessão)."""
    if not comando:
        return None
    if escreve_no_kit(comando):  # primeiro: a mensagem do kit (settings, hooks, backups) vale mais que a do verbo
        return _AVISO_ESCRITA_KIT
    for padrao, mensagem in PADROES:
        if padrao.search(comando) and not (sem_sudo and mensagem == MSG_SUDO):
            return mensagem
    return None


def avisos(comando):
    """Todas as mensagens de aviso do comando, menos a de sudo."""
    achados = [_AVISO_ESCRITA_KIT] if escreve_no_kit(comando) else []
    return achados + [m for p, m in PADROES if m != MSG_SUDO and p.search(comando)]


FERRAMENTAS = ("bash", "powershell")


def comando_de(dados):
    entrada = dados.get("tool_input")
    if not isinstance(entrada, dict):
        return ""
    c = entrada.get("command")
    return c if isinstance(c, str) else ""


class _Demorou(Exception):
    pass


def _com_prazo(f, *args):
    """Roda f; no Linux/macOS um alarme de ORCAMENTO_S interrompe a análise (levanta _Demorou). Sem setitimer
    (Windows) ou fora da thread principal, roda sem alarme: lá só vale o limite de tamanho."""
    if not hasattr(signal, "setitimer"):
        return f(*args)

    def _alarme(signum, frame):
        raise _Demorou()

    try:
        antigo = signal.signal(signal.SIGALRM, _alarme)
    except ValueError:
        return f(*args)
    signal.setitimer(signal.ITIMER_REAL, ORCAMENTO_S)
    try:
        return f(*args)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, antigo)


MSG_COPIA_ENV = "copiar .env e usar a cópia no mesmo comando (pode mostrar o segredo)"
_COPIAS_ENV = [re.compile(_teto(p), _FLAGS) for p in (_P + _COPIA + _ARG_CITADO + _ENV,
                                                     _PW + _COPIA_WIN + r"\b[^;&|\n]*" + _ENV_WIN)]
_USO_NA_LINHA = re.compile(r"[;&|]\s*(?:sudo\s+)?" + _USA_COPIA, re.IGNORECASE)
MAX_COPIAS_ENV = 50
_REDIRECAO = re.compile(r"\d?[<>]{1,2}\s*\S*")
# conferir ou proteger a cópia não mostra o conteúdo
_SO_CONFERE = re.compile(r"[;&|\n]\s*(?:sudo\s+)?(?:chmod|chown|ls|stat|test)\b[^;&|\n<>$`(]*(?=[;&\n]|\|\||$)")


def _copia_env_e_usa(cmd, spans):
    """True se o comando copia um .env e depois lê/manda algo na mesma linha, ou cita o destino da cópia outra vez."""
    if ".env" not in cmd.lower():
        return False
    inicios = [a for a, _ in spans]
    for padrao in _COPIAS_ENV:
        for n, m in enumerate(padrao.finditer(cmd)):
            if n >= MAX_COPIAS_ENV:
                return True
            k = bisect_right(inicios, m.start()) - 1
            if k >= 0 and m.start() < spans[k][1]:
                continue
            fim_linha = cmd.find("\n", m.end())
            if _USO_NA_LINHA.search(cmd, m.end(), fim_linha if fim_linha >= 0 else len(cmd)):
                return True
            fim = re.compile(r"[;&|\n]|$").search(cmd, m.end()).start()
            args = [a.strip("\"'()`{}") for a in _REDIRECAO.sub(" ", cmd[m.start():fim]).split()]
            destino = next((a for a in reversed(args) if a and not a.startswith("-")), "")
            nome = re.split(r"[\\/]", destino)[-1]
            # pasta ("/tmp/", ".") ou outro .env: ler o .env de lá já tem regra própria
            if nome.strip(".") and not nome.lower().startswith(".env") and re.search(
                    r"(?<![\w.-])" + re.escape(destino) + r"(?![\w-])", _SO_CONFERE.sub(";", cmd[fim:])):
                return True
    return False


def _analisar(comando):
    spans, corpos = trechos_de_texto(comando)
    r = _confere_bloqueio(comando, spans, corpos)
    if _decidido(r):  # se só pergunta, segue conferindo: o ok do dono não pode esconder um risco mais grave no mesmo comando
        return r
    if _copia_env_e_usa(sem_corpo_de_heredoc(comando, corpos), spans):
        registrar_depois(MSG_COPIA_ENV, comando)
        return ("deny", MSG_COPIA_ENV)
    if "aprovacoes" in comando and any(casa_fora_do_texto(rx, sem_corpo_de_heredoc(comando, corpos), spans)
                                       for rx in _ESCRITA_APROVACOES):
        registrar_depois(MSG_APROVACOES, comando)
        return ("deny", MSG_APROVACOES)
    if "botao-ok" in comando and _roda_o_botao(comando, spans):
        registrar_depois(MSG_BOTAO, comando)
        return ("deny", MSG_BOTAO)
    if len(comando) > CAMINHO_MAX:
        curto = encolher(comando, spans, corpos)
        if max(len(t) for t in _SEPS.split(curto)) > TRECHO_MAX:
            registrar_depois(MSG_TRECHO, comando)
            return ("deny", MSG_TRECHO)
        if curto != comando:
            spans2, corpos2 = trechos_de_texto(curto)
            r2 = _confere_bloqueio(curto, spans2, corpos2)
            r = r2 if _decidido(r2) else ("deny", _junta(r and r[1], r2 and r2[1])) if r or r2 else None
    if r:  # vai virar pergunta: cita também tudo o que sozinho só avisaria
        return ("deny", _junta(r[1], *avisos(comando)))
    mensagem = avaliar(comando)
    return ("warn", mensagem) if mensagem else None


# ---- O que fazer com cada motivo de BLOQUEAR ----
# Motivo novo que não estiver aqui vira pergunta ao dono. O teste confere que todo nome destas listas existe.
NUNCA = frozenset((
    "rm recursivo em diretório de sistema/home", "rm recursivo em dados/home/.git",
    "sudo com comando destrutivo de disco", "formatação/apagamento de disco", "escrita bruta em dispositivo",
    "redirecionamento para disco", "find -delete na raiz", "chmod -R aberto na raiz", "chmod/chown -R na raiz",
    "mv de diretório de sistema/home", "fork bomb", "kill -9 no init",
    "reinicializa o banco (regra: nunca)", "reinicializa o banco pelo Sail (regra: nunca)",
    "reinicializa o banco dentro do contêiner (regra: nunca)", "TRUNCATE em banco (regra: nunca)",
    "truncate em arquivo de banco", "DROP DATABASE/SCHEMA", "mysqladmin drop", "DELETE sem WHERE",
    "rsync --delete com destino em diretório de sistema/dados", "mandar .env pela rede (segredo)",
    # Windows
    "Remove-Item recursivo em raiz de unidade, Windows, Users ou pasta pessoal",
    "rd/rmdir /s em raiz de unidade, Windows, Users ou pasta pessoal",
    "del em raiz de unidade, Windows, Users ou pasta pessoal",
    "Get-ChildItem | Remove-Item em raiz, Windows, Users ou pasta pessoal",
    "formata ou apaga disco/partição", "diskpart (partições)", "format de unidade",
    "robocopy /mir ou /purge apaga o destino (raiz, Windows, Users ou pasta pessoal)",
    "Stop-Process em todos os processos", "apaga cópias de sombra (restauração)", "apaga backups/cópias de sombra",
))
# O que o dono perde se aprovar, quando o nome do motivo não diz.
CONSEQUENCIA = {
    "docker compose down -v": "apaga os volumes do projeto: se o banco estiver neles, os dados somem",
    "docker volume rm/prune": "se o banco estiver no volume, os dados somem",
    "docker system prune -a/--volumes": "apaga imagens paradas e, com --volumes, os dados dos volumes sem uso",
    "rclone apaga no destino": "o que for apagado lá, inclusive backup, pode não voltar",
    "redis flush": "apaga filas, sessões e cache de todos os projetos que usam este Redis",
    "copiar ou mover .env (o arquivo tem as senhas do projeto)": "a cópia, com outro nome, fica sem a proteção do kit",
    "ufw disable/reset": "a máquina fica sem firewall",
    "iptables derruba regras/entrada": "pode abrir a máquina ou cortar o acesso remoto",
    "nft flush ruleset": "a máquina fica sem firewall",
    "desligar o SSH": "perde o acesso remoto por SSH",
    "reiniciar/desligar a máquina": "derruba todos os sites; desligada, só volta pelo painel do provedor",
    "init 0/6": "desliga ou reinicia a máquina e derruba todos os sites",
    "userdel remove usuário": "com -r, apaga também a pasta dele",
}
_VER_ENV = ("para ver quais chaves existem sem mostrar senha, rode `python3 ~/.claude/kit/kit.py env <arquivo>` "
            "(no Windows, `py`). Precisa do valor de um segredo: explique ao dono e use o cofre dele")
_VER_CHAVE = ("ssh, git, gpg e rclone usam a chave sem você ler o arquivo; para identificar uma chave, leia a `.pub` "
              "ou use `ssh-keygen -lf`. Precisa mesmo do valor: explique ao dono e use o cofre dele")
REFAZER = {
    "ler chave/credencial pelo Bash": _VER_CHAVE,
    "ler chave/credencial/cookie pelo shell": _VER_CHAVE,
    "ler .env pelo Bash (segredo)": _VER_ENV,
    "ler .env pelo shell (segredo)": _VER_ENV,
    "ler .env por redireção (segredo)": _VER_ENV,
    "ler .env pelo dd (segredo)": _VER_ENV,
    "ler .env de um commit pelo git (segredo)": _VER_ENV,
    "ler .env pelo curl file: (segredo)": _VER_ENV,
    "ler .env por curinga (segredo): use o nome do arquivo que você quer": _VER_ENV,
    "ler .env por um link (segredo)": _VER_ENV,
    "copiar .env para a tela ou para outra máquina (segredo)": _VER_ENV,
    MSG_COPIA_ENV:
        "faça a cópia num comando só dela; " + _VER_ENV,
    "curl file: com %xx, chaves ou curinga pode esconder um .env: escreva o caminho por extenso": "",
    MSG_GRANDE: "", MSG_TRECHO: "", MSG_DEMOROU: "", MSG_APROVACOES: "", MSG_BOTAO: "",
}


def _peso(motivo):
    """0 nunca, 1 refazer, 2 perguntar. Num comando com vários riscos vale o mais grave."""
    return 0 if motivo in NUNCA else 1 if motivo in REFAZER else 2


def _decidido(r):
    """True se a decisão já é negar; pergunta ou aviso ainda podem perder para algo mais grave."""
    return bool(r) and r[0] == "deny" and _peso(r[1]) < 2


# Mesmo atalho de velocidade, só com os motivos graves (os que valem mais que um risco que apenas pergunta).
_GRUPOS_GRAVES = [_grupo_por_prefixo(_BRUTOS_BLOQUEAR, pre, NUNCA | set(REFAZER)) for pre in (_P, _PW)]


def _sem_chance(grupos, visivel, spans):
    """Índices de BLOQUEAR que nem precisam ser testados: a regex do grupo inteiro não casa."""
    fora = set()
    for grupo, indices in grupos:
        if not casa_fora_do_texto(grupo, visivel, spans):
            fora |= indices
    return fora


def resposta(motivo):
    """(permissionDecision, texto) para um motivo de BLOQUEAR."""
    if motivo in NUNCA:
        return "deny", ("Bloqueado pelo aviso-risco: " + motivo + ". Não tem volta e não há ok que libere pelo agente: "
                        "não tente de outro jeito. Explique ao dono e proponha um caminho com backup.")
    if motivo in REFAZER:
        caminho = REFAZER[motivo]
        return "deny", "Bloqueado pelo aviso-risco: " + motivo + "." + (" Siga assim: " + caminho + "." if caminho else "")
    return "ask", "aviso-risco: " + motivo + ". Aprovar roda o comando inteiro agora; na dúvida, negue."


LISTAGEM_S = 0.5  # tempo para listar os outros riscos de um comando que só pergunta
MSG_MAIS = "pode haver outros riscos: leia o comando inteiro"


def _junta(*partes):
    """Um texto só com os motivos, sem repetir."""
    return "; ".join(dict.fromkeys(p for parte in partes if parte for p in parte.split("; ")))


def _confere_bloqueio(cmd, spans, corpos):
    visivel = sem_corpo_de_heredoc(cmd, corpos)
    do_kit = BLOQUEAR is _BLOQUEAR_DO_KIT  # (o teste troca a lista por outra: aí vale a lista nova, sem atalho)
    pular = _sem_chance(_GRUPOS_BLOQUEAR, visivel, spans) if do_kit else set()
    if do_kit and any(not indices <= pular for _, indices in _GRUPOS_BLOQUEAR):
        pular |= _sem_chance(_GRUPOS_GRAVES, visivel, spans)
    negar, perguntas, inicio = None, [], time.monotonic()
    for k, (padrao, motivo) in enumerate(BLOQUEAR):
        peso = _peso(motivo)
        if k in pular or (negar and peso) or motivo in perguntas:
            continue
        if peso == 2 and perguntas and time.monotonic() - inicio > LISTAGEM_S:
            if MSG_MAIS not in perguntas:
                perguntas.append(MSG_MAIS)
            continue
        if casa_fora_do_texto(padrao, visivel, spans):
            if peso == 2:
                perguntas.append(motivo)
                continue
            negar = motivo
            if peso == 0:
                break
    if not negar and not perguntas:
        return None
    motivo = negar or _junta(*(m + (f" ({CONSEQUENCIA[m]})" if m in CONSEQUENCIA else "") for m in perguntas))
    registrar_depois(motivo, cmd)
    return ("deny", motivo)


def decidir(dados):
    """None (sem risco) | ("deny", motivo) | ("warn", mensagem). "deny" aqui é "não deixe passar calado": quem escolhe
    entre perguntar e negar é `resposta(motivo)`. Só olha as ferramentas Bash e PowerShell.
    Comando maior que LIMITE_COMANDO nem é analisado: vira "revisar" (deny curto). Estourou ORCAMENTO_S: idem."""
    if not isinstance(dados, dict):
        return None
    ferramenta = dados.get("tool_name")
    if not isinstance(ferramenta, str) or ferramenta.strip().lower() not in FERRAMENTAS:
        return None
    comando = comando_de(dados)
    _ORIGINAL[0] = comando
    del _PENDENTES[:]  # cada decisão tem o seu registro pendente
    if len(comando) > LIMITE_COMANDO:
        registrar_depois(MSG_GRANDE, comando)
        return ("deny", MSG_GRANDE)
    try:
        return _com_prazo(_analisar_com_env, comando, dados.get("cwd") if isinstance(dados.get("cwd"), str) else None)
    except _Demorou:
        registrar_depois(MSG_DEMOROU, comando)
        return ("deny", MSG_DEMOROU)


def _so_na_primeira_vez(dados, r):
    """Aviso de sudo e aviso de rm recursivo: cada um só uma vez por sessão (TTL 60 min), com contagem separada. Só mexe em
    AVISO: o que nega ou pergunta passa como veio e não gasta o aviso. Sem session_id avisa sempre. Vale o primeiro aviso do
    comando que ainda não foi dado; só o que aparece gasta a vez. Aviso de outro tipo do mesmo comando continua."""
    sessao = dados.get("session_id") if isinstance(dados, dict) else None
    if not (r and r[0] == "warn" and (r[1] in MSGS_RM or r[1] == MSG_SUDO)
            and isinstance(sessao, str) and re.fullmatch(r"[\w.-]{1,120}", sessao)):
        return r
    comando = comando_de(dados)
    todos = ([_AVISO_ESCRITA_KIT] if escreve_no_kit(comando) else []) + [m for p, m in PADROES if p.search(comando)]
    for msg in [r[1]] + [m for m in todos if m != r[1]]:
        if msg not in MSGS_RM and msg != MSG_SUDO:  # aviso de outro tipo: sempre aparece
            return ("warn", msg)
        if not _avisou_sudo_agora(sessao, "rm:" if msg in MSGS_RM else ""):
            return ("warn", msg)
    return None


def main():
    dados = ler_entrada()
    try:
        r = _so_na_primeira_vez(dados, _sem_aviso_de_rm_na_sessao(dados, decidir(dados)))
        if r is None:
            return
        if r[0] == "deny":
            decisao, texto = resposta(r[1])
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                  "permissionDecision": decisao, "permissionDecisionReason": texto}},
                  ensure_ascii=False))
        else:
            print(json.dumps({"systemMessage": "⚠ " + r[1]}, ensure_ascii=False))
        sys.stdout.flush()  # a resposta já saiu; o registro vem depois e não pode atrasá-la
    finally:
        gravar_pendentes()


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        # o aviso nunca pode travar a sessão; o erro fica no log
        try:
            registrar("ERRO no hook: " + repr(erro), "")
        except Exception:
            pass
