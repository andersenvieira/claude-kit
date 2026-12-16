#!/usr/bin/env python3
"""Aviso de risco do Claude Code.

Com `permissions.defaultMode: bypassPermissions` quase nada pede confirmação.
Este hook (PreToolUse, matcher Bash|PowerShell) compensa isso: olha o comando prestes a
rodar e, se bater num padrão arriscado, mostra um aviso curto ao usuário.

Avisa (systemMessage) nos padrões de risco e BLOQUEIA (permissionDecision "deny")
só os catastróficos listados em BLOQUEAR. Comando sem risco: sai calado.

Limite honesto: é um filtro por texto que pega o erro e o descuido. Não é proteção contra injeção nem contra
quem quer contornar (variável, alias, base64, nome montado em pedaços). O que está entre aspas ou num heredoc
(echo, grep, git commit -m) é texto e só avisa; o que roda de verdade (bash -c, ssh, $(...), | sh) continua valendo.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

# Registro dos bloqueios (um por linha, segredos mascarados). Para o teste: AVISO_RISCO_LOG=<arquivo>.
LOG = Path(os.environ.get("AVISO_RISCO_LOG") or (Path.home() / ".claude/state/aviso-risco-bloqueios.log"))
_SEGREDO = re.compile(r"(?i)(senha|password|passwd|token|secret|api[_-]?key)(\s*[=:]\s*|\s+)\S+|(?<=\s-p)\S+")


def registrar(motivo, comando):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        c = _SEGREDO.sub(r"\1=[oculto]", comando).replace("\n", " ")[:200]
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\t" + motivo + "\t" + c + "\n")
        os.chmod(LOG, 0o600)
    except Exception:
        pass  # o registro nunca pode travar a sessão


# Windows usa cp1252 por padrão: entrada/saída do hook sempre em UTF-8.
for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

# ------------------------------------------------------------- posição de comando
# Início da linha, depois de ; & | ( { crase, $(, then/do/else, de "-c"/"eval"/"ssh host" (o texto que vai rodar),
# opcionalmente com sudo/env/xargs... na frente. Evita bloquear a palavra solta em echo/grep/commit.
_PREFIXO = (r"(?:^|[;&|(\n{`]\s*|[\"']|\$\(\s*|\bthen\s+|\bdo\s+|\belse\s+|\b(?:if|elif|while|until)\s+"
            r"|(?<=\s)-\w*c\s+[\"']?"
            r"|\b(?:eval|exec)\s+[\"']?|\bssh\s+(?:-\S+\s+)*\S+\s+[\"']?)")
# Antes do nome do comando pode vir: "!" (nega o resultado), atribuições "X=1 Y='a b'" (no máximo 8, cada uma com
# "=" obrigatório: sem ambiguidade, não trava), "builtin" e a barra "\\rm" (ignora alias). Sem repetição aninhada.
_LEAD = r"(?:!\s*)?(?:[A-Za-z_]\w*=(?:\"[^\"]*\"|'[^']*'|\S*)\s+){0,8}(?:builtin\s+)?\\?"
_P = (_PREFIXO + _LEAD + r"(?:(?:sudo|doas|nohup|time|env|nice|ionice|xargs|command|builtin|exec|stdbuf|timeout)\b[^;&|\n]*?\s)?"
      r"(?:!\s*)?\\?(?:\S*/)?")
_RM = _P + r"rm\b(?=[^;&|]*(?:\s-\w*r|--recursive))(?=[^;&|]*(?:\s-\w*f|--force))[^;&|]*\s[\"']?"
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
    (r"\b(drop\s+table|drop\s+database|truncate)\b",
     "comando apaga tabela/banco inteiro no SQL — revise antes de rodar"),
    (r"\brm\b[^;&|]*(\s-\w*r\b|--recursive)",
     "rm recursivo — revise antes de rodar (flags separadas ou longas também)"),
    (r"\bgit\s+clean\b[^;&|]*-\w*f", "git clean apaga arquivos não versionados — revise"),
    (r"\bfind\b[^;&|]*-delete\b", "find -delete apaga arquivos — revise"),
    (r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(python3?|perl|ruby|node)\b", "executa script baixado direto no interpretador — revise"),
    (r"/etc/ssh/sshd_config", "mexe na configuração do SSH — faça backup antes e teste o acesso"),
    (r"\bsudo\b",
     "comando com privilégio elevado — revise antes de rodar: sudo"),
    (r"\b(ufw|iptables)\b(?!\s+(?:-\w+\s+)*(?:status|-L|-S|--list)\b)",
     "comando mexe no firewall — revise antes de rodar"),
    (r"\bsystemctl\s+(stop|disable|restart)\b",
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

# Catastróficos: bloqueados. Cobre rm com flags separadas/longas, sudo/bash -c, find -delete etc.
BLOQUEAR = [
    (_RM + r"(/|~|\$HOME|/home|/etc|/var|/usr|/opt)(/?\*?)[\"']?(?:\s|$|[)`;&|])", "rm recursivo em diretório de sistema/home"),
    (_PREFIXO + _LEAD + r"sudo\b[^;&|\n]*\b(dd|mkfs\w*|shred|wipefs|fdisk|parted)\b", "sudo com comando destrutivo de disco"),
    (_P + r"(?:mkfs(?:\.\w+|\w*)|wipefs|shred)\s", "formatação/apagamento de disco"),
    (_P + r"dd\s+[^|;&]*\bof=/dev/", "escrita bruta em dispositivo"),
    (r">\s*/dev/(sd|nvme|vd)\w+", "redirecionamento para disco"),
    (_P + r"find\b[^;&|]*\s/(\s|$)[^;&|]*-delete", "find -delete na raiz"),
    (_P + r"chmod\s+-R\s+[0-7]*7\s+/(\s|$)", "chmod -R aberto na raiz"),
    (_P + r"(php\s+)?artisan\s+(migrate:fresh|migrate:refresh|db:wipe)\b", "reinicializa o banco (regra: nunca sem pedido e backup)"),
]
# (_P, _RM e _PREFIXO ficam definidos antes de PADROES.)
BLOQUEAR_EXTRA = [
    # apagar dados
    (r"\b(?:mysql|mariadb|psql)\b[^|]*\bdrop\s+(?:database|schema)\b", "DROP DATABASE/SCHEMA"),
    (_P + r"mysqladmin\b[^;&|]*\bdrop\b", "mysqladmin drop"),
    (r"\b(?:mysql|mariadb|psql)\b[^|]*\btruncate\b", "TRUNCATE em banco (regra: nunca sem pedido e backup)"),
    (r"\b(?:mysql|mariadb|psql)\b[^|]*\bdelete\s+from\s+[\w.`\"]+\s*(?:;|\"|'|$)", "DELETE sem WHERE"),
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
    (_P + r"(?:\S*/)?init\.d/(?:ssh|sshd)\s+stop\b", "desligar o SSH"),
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
    (_P + r"rsync\b[^;&|\n]*\s--(?:delete[\w-]*|del)\b[^;&|\n]*\s[\"']?"
          r"(?:/var/www|/etc|/home|/root|/usr|/var/lib|/opt|/srv|/boot|/bin|/sbin|/lib)[^\s;&|]*[\"']?\s*(?:$|[;&|\n])",
     "rsync --delete com destino em diretório de sistema/dados"),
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
    (_P + r"(?:cat|less|more|head|tail|cp|scp|base64|xxd|strings|grep|egrep|fgrep|rg|awk|sed|cut|nl|tac|od)\b[^;&|]*" + _ENV, "ler .env pelo Bash (segredo)"),
]
BLOQUEAR += BLOQUEAR_EXTRA

# ---- Windows / PowerShell / CMD (não testado em Windows real: validado só pelo texto do comando) ----
# Posição de comando: início, depois de ; & | ( { e crase, de "-Command"/"-c"/"/c" (powershell, cmd, bash -c),
# depois de & (operador de chamada). Evita bloquear a palavra solta em echo/commit/grep.
_PW = (r"(?:^|[;&|(\n{`]\s*|\bthen\s+|\bdo\s+|-command\s+[\"']?|-c\s+[\"']?|/c\s+[\"']?|\bstart-process\s+"
       r"|\b(?:iex|invoke-expression)\s+\(?\s*[\"']?)"
       # atribuição "$null = cmd" / "[void]cmd": sem aspas depois (aspas aí seriam só texto atribuído)
       r"(?:(?:\$[\w:]+\s*=\s*|\[void\]\s*)(?:&\s*)?|(?:&\s*)?[\"']?)(?:\S*[/\\])?")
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
            r"|(?:^|[\s\\/\"'])\.env(?:\.(?!(?:example|sample|template|dist|defaults?)\b)\w+)*(?![\w.])"
            r"|(?:appdata|user\sdata|profiles)[^;&|\n]*(?:cookies|login\sdata|logins\.json|key4\.db|web\sdata|local\sstate))")
_LER_WIN = (r"(?:get-content|gc|type|cat|more|less|select-string|sls|copy-item|copy|cp|xcopy|robocopy|certutil"
            r"|get-item|get-itemproperty|move-item|mv|move|base64|strings)")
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
    (_PW + _LER_WIN + r"\b[^;&|\n]*" + _SEG_WIN, "ler chave/credencial/cookie pelo shell"),
]
BLOQUEAR += BLOQUEAR_WINDOWS

BLOQUEAR = [(re.compile(p, re.IGNORECASE | re.MULTILINE), m) for p, m in BLOQUEAR]

PADROES = [(re.compile(p, re.IGNORECASE), m) for p, m in PADROES]


# ---- o que é só texto (aspas, heredoc) não bloqueia ----
_EXECUTOR = re.compile(r"(?i)\b(?:(?:ba|z|da|k|c|fi)?sh|su|ssh|eval|exec|xargs|iex|invoke-expression|invoke-command"
                       r"|start-process|watch|parallel|pwsh|powershell(?:\.exe)?|cmd(?:\.exe)?)\b[^\"'\n]*$")
_PARA_SHELL = re.compile(r"(?i)^[^;&\n]*\|\s*(?:sudo\s+)?(?:(?:ba|z|da|k|c|fi)?sh|pwsh|powershell(?:\.exe)?|iex"
                         r"|invoke-expression|xargs)\b")
_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")
_HEREDOC_EXECUTA = re.compile(r"(?i)(?:^|[;&|\s(])(?:sudo\s+)?(?:(?:ba|z|da|k|c|fi)?sh|pwsh|powershell(?:\.exe)?|iex|source)\b")


def _fecha_aspas(cmd, i):
    """Índice da aspa que fecha a aberta em i, ou -1 (aspa sem par: trata como caractere comum)."""
    q = cmd[i]
    j = i + 1
    while j < len(cmd):
        c = cmd[j]
        if q == '"' and c == "\\" and j + 1 < len(cmd) and cmd[j + 1] in '"\\':
            j += 2
            continue
        if c == q:
            return j
        j += 1
    return -1


def trechos_de_texto(cmd):
    """(aspas, corpos): trechos (inicio, fim) que são só texto, entre aspas ou corpo de heredoc.
    Não conta como texto o que vai rodar de verdade: bash -c '...', ssh host '...', "$(...)" e `...`,
    aspas seguidas de | sh, e heredoc de bash/sh/PowerShell."""
    spans, corpos, pendentes = [], [], []
    i, n = 0, len(cmd)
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
                fim = cmd.find("\n", i)
                cabecalho = cmd[ini:fim if fim != -1 else n]
                pendentes.append((m.group(2), cmd.startswith("<<-", i), bool(_HEREDOC_EXECUTA.search(cabecalho))))
                i = m.end()
                continue
        if c in "'\"":
            j = _fecha_aspas(cmd, i)
            if j == -1:
                i += 1
                continue
            antes = cmd[:i]
            segmento = antes[max(antes.rfind(x) for x in ";&|\n") + 1:]
            conteudo = cmd[i + 1:j]
            roda = (bool(_EXECUTOR.search(segmento)) or "$(" in conteudo or "`" in conteudo
                    or bool(_PARA_SHELL.match(cmd[j + 1:])))
            if not roda:
                spans.append((i, j + 1))
            i = j + 1
            continue
        i += 1
    return spans, corpos


def sem_corpo_de_heredoc(cmd, corpos):
    """O comando com o corpo dos heredocs de texto trocado por espaços (mesmo tamanho)."""
    for a, b in corpos:
        cmd = cmd[:a] + " " * (b - a) + cmd[b:]
    return cmd


def casa_fora_do_texto(padrao, cmd, spans):
    """True se o padrão casa em algum ponto que NÃO está dentro de aspas de texto."""
    pos = 0
    while pos <= len(cmd):
        m = padrao.search(cmd, pos)
        if not m:
            return False
        if not any(a <= m.start() < b for a, b in spans):
            return True
        pos = m.start() + 1
    return False


# ---- escrita em ~/.claude/{settings*.json, hooks/, backups/}: só avisa ----
# Quem muda isso muda o que protege a máquina (hooks, permissões) ou o que desfaz uma instalação (backups).
_CLAUDE = (r"(?:(?:~|\$home|\$\{home\}|%userprofile%|%homepath%|\$env:userprofile|/home/[^/\s\"']+|/root"
           r"|[a-z]:[\\/]+users[\\/]+[^\\/\s\"']+)[\\/]+)?\.claude")
_KIT_ALVO = r"[\"']?" + _CLAUDE + r"[\\/]+(?:settings[\w.-]*\.json|hooks|backups)(?!\w)[^\s;&|\"']*"
# pasta atual dentro de ~/.claude ("cd ~/.claude && sed -i ... settings.json"): só vale se o comando cita .claude
_KIT_ALVO_CURTO = r"(?<![\w./\\~-])(?:settings[\w.-]*\.json|(?:hooks|backups)[\\/])[^\s;&|\"']*"
_FIM_ARG = r"[\"']?(?=\s*(?:$|[;&|)\n]))"  # o alvo é o último argumento (destino de cp/ln/install)


def _rx_escrita(alvo):
    alvo = "(?:" + alvo + ")"
    verbos_ps = (r"set-content|add-content|clear-content|out-file|tee-object|new-item|remove-item|move-item|rename-item"
                 r"|export-\w+|set-itemproperty|del|erase|ri|mi|rni|ren")
    return [re.compile(p, re.IGNORECASE) for p in (
        r">>?\|?\s*" + alvo,                                                                    # redirecionamento
        r"\bsed\b[^;&|\n]*\s(?:-[a-z]*i[\w.]*|--in-place\S*)(?=\s)[^;&|\n]*" + alvo,            # sed -i
        r"\bperl\b[^;&|\n]*\s-[a-z]*i[\w.]*(?=\s)[^;&|\n]*" + alvo,                             # perl -pi
        r"\bawk\b[^;&|\n]*\s-i\s+inplace\b[^;&|\n]*" + alvo,
        r"\b(?:tee|sponge)\b(?:\s+[^\s;&|<>\n]+)*?\s+(?!<)" + alvo,                             # tee (não a entrada "< arq")
        r"\b(?:mv|rm|unlink|truncate|shred)\b[^;&|\n]*" + alvo,                                 # mv/rm: origem também muda
        r"\b(?:cp|scp|rsync|install|ln|copy|xcopy|robocopy|copy-item|cpi)\b[^;&|\n]*\s" + alvo + _FIM_ARG,
        r"\b(?:" + verbos_ps + r")\b[^;&|\n]*" + alvo,
        r"(?:\bwriteall\w+|\bappendall\w+|\bopenwrite|::(?:copy|move|delete)\b)[^;&|\n]*" + alvo,         # [IO.File]::WriteAllText(..)
    )]


_ESCRITA_KIT = _rx_escrita(_KIT_ALVO)
_ESCRITA_KIT_CURTO = _rx_escrita(_KIT_ALVO + "|" + _KIT_ALVO_CURTO)
_LINGUAGEM = re.compile(r"\b(?:python[\d.]*|py|node|perl|ruby|php)(?:\.exe)?\b", re.IGNORECASE)
_GRAVA_EM_CODIGO = re.compile(r"json\.dump\b|\.write(?:_text|_bytes|lines)?\(|open\([^)]*[\"'][wax][+bt]*[\"']"
                              r"|shutil\.(?:copy\w*|move)|os\.(?:replace|rename|remove|unlink)|writefilesync|fs\.write",
                              re.IGNORECASE)
_AVISO_ESCRITA_KIT = ("mexe em settings, hooks ou backups do Claude (~/.claude): isso muda a proteção da máquina "
                      "— só com ok do dono e backup antes")


def escreve_no_kit(cmd):
    baixo = cmd.lower()
    if ".claude" not in baixo:
        return False
    if any(rx.search(cmd) for rx in _ESCRITA_KIT_CURTO):
        return True
    if _LINGUAGEM.search(cmd) and _GRAVA_EM_CODIGO.search(cmd):
        return re.search(_KIT_ALVO, cmd, re.IGNORECASE) is not None
    return False


def ler_entrada():
    try:
        return json.load(sys.stdin)
    except Exception:
        return {}


def avaliar(comando):
    if not comando:
        return None
    for padrao, mensagem in PADROES:
        if padrao.search(comando):
            return mensagem
    if escreve_no_kit(comando):
        return _AVISO_ESCRITA_KIT
    return None


FERRAMENTAS = ("bash", "powershell")


def comando_de(dados):
    entrada = dados.get("tool_input")
    if not isinstance(entrada, dict):
        return ""
    c = entrada.get("command")
    return c if isinstance(c, str) else ""


def decidir(dados):
    """None (sem risco) | ("deny", motivo) | ("warn", mensagem). Só olha as ferramentas Bash e PowerShell."""
    if not isinstance(dados, dict):
        return None
    ferramenta = dados.get("tool_name")
    if not isinstance(ferramenta, str) or ferramenta.strip().lower() not in FERRAMENTAS:
        return None
    comando = comando_de(dados)
    spans, corpos = trechos_de_texto(comando)
    visivel = sem_corpo_de_heredoc(comando, corpos)
    for padrao, motivo in BLOQUEAR:
        if casa_fora_do_texto(padrao, visivel, spans):
            registrar(motivo, comando)
            return ("deny", motivo)
    mensagem = avaliar(comando)
    return ("warn", mensagem) if mensagem else None


def main():
    r = decidir(ler_entrada())
    if r is None:
        return
    if r[0] == "deny":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
              "permissionDecision": "deny",
              "permissionDecisionReason": "Bloqueado pelo aviso-risco: " + r[1] + ". Peça ao usuário."}},
              ensure_ascii=False))
    else:
        print(json.dumps({"systemMessage": "⚠ " + r[1]}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        # o aviso nunca pode travar a sessão; o erro fica no log
        try:
            registrar("ERRO no hook: " + repr(erro), "")
        except Exception:
            pass
