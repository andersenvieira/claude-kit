"""Testes do perfil.py: coleta só leitura, lista de "nunca coletar", filtro [omitido], gravação só depois do ok,
--resumo, perfil-proposto.md e equivalentes de Windows (simulados: NÃO testado em Windows real).
Nenhum teste roda comando de verdade: o executor é sempre trocado por um falso (nada da máquina real entra)."""
import builtins
import io
import os
import re
import stat
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ajuda import KIT, casa_falsa, hash_arvore  # noqa: E402

sys.path.insert(0, str(KIT))
import perfil as pf  # noqa: E402

SS = """LISTEN 0 4096   127.0.0.1:631   0.0.0.0:*
LISTEN 0 128     0.0.0.0:22    0.0.0.0:*
LISTEN 0 511           *:8080        *:*
LISTEN 0 128        [::]:22       [::]:*
LISTEN 0 4096      [::1]:5432     [::]:*
LISTEN 0 4096 127.0.0.53%lo:53   0.0.0.0:*
LISTEN 0 4096 192.0.2.7:10050   0.0.0.0:*
"""
SYSTEMD = """  ssh.service    loaded active running OpenBSD Secure Shell server
  cron.service   loaded active running Regular background program processing daemon
  zabbix-agent.service loaded active running Zabbix Agent
  keyboard-setup.service loaded active running Set the console keyboard layout
"""
NETSTAT = """
Conexões ativas

  Proto  Endereço local         Endereço externo       Estado           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1100
  TCP    127.0.0.1:5432         0.0.0.0:0              LISTENING       4321
  TCP    [::]:445               [::]:0                 LISTENING       4
  TCP    192.0.2.9:49000        198.51.100.4:443       ESTABLISHED     777
  TCP    [::1]:8000             [::]:0                 LISTENING       9999
"""
SC = """
SERVICE_NAME: Dnscache
DISPLAY_NAME: Cliente DNS
        TYPE               : 30  WIN32
        STATE              : 4  RUNNING
                                (STOPPABLE, NOT_PAUSABLE, ACCEPTS_SHUTDOWN)

SERVICE_NAME: Spooler
DISPLAY_NAME: Spooler de impressao
        TYPE               : 110  WIN32_OWN_PROCESS
        STATE              : 1  STOPPED

SERVICE_NAME: Zabbix Agent
DISPLAY_NAME: Zabbix Agent
        STATE              : 4  RUNNING
"""
PS = "Dnscache\r\nZabbix Agent\r\nW32Time\r\n"
CRON = "# m h dom mon dow command\n\n0 3 * * * /usr/local/bin/backup.sh --senha=XYZ\n*/5 * * * * /bin/x\n"
SCHTASKS = '"\\Tarefa A","N/A","Pronto"\r\n"\\Tarefa B","16/12/2026","Pronto"\r\n'


def falso(respostas):
    """Executor falso: {primeiro-arg: saída}. Registra tudo que foi pedido; comando fora da lista devolve None."""
    chamadas = []

    def executar(args):
        chamadas.append(list(args))
        v = respostas.get(args[0])
        return v(args) if callable(v) else v

    executar.chamadas = chamadas
    return executar


LINUX = {"systemctl": SYSTEMD, "ss": SS, "docker": "web\ndb\n", "crontab": CRON}
WIN = {"powershell": PS, "netstat": NETSTAT, "docker": "web\n", "schtasks": SCHTASKS}


class TestFiltro(unittest.TestCase):
    def test_linha_sensivel_vira_omitido(self):
        for linha in ["a senha do banco é 123", "TOKEN=abc", "minha Key privada", "client_secret x", "Password: x",
                      "servidor 192.168.0.10 interno", "a chave pública do servidor", "credenciais do banco",
                      "pass=123", "--pass x", "pwd: x", "PWD=abc", "fale com fulano@example.com", "contato (11) 91234-5678",
                      "tel +55 11 91234-5678", "tel 11 91234-5678", "fone 3333-4444", "login 12345678901",
                      "cpf 123.456.789-01", "passphrase da chave", "Credential Manager", "e-mail do dono", "ligado em 10.0.0.1:22", "fe80::1ff:fe23:4567:890a escuta",
                      "2001:db8::8a2e:370:7334"]:
            texto, n = pf.filtrar(linha)
            self.assertEqual(texto.strip(), "[omitido]", linha)
            self.assertEqual(n, 1)

    def test_linha_normal_passa(self):
        for linha in ["- ssh, cron", "Data: 2026-12-16", "hora 12:30:45", "versao 4.0.1", "porta 8080/local",
                      "Windows 11 (build 22631)", "Ubuntu 24.04.1 LTS", "compass bypass passenger Passos",
                      "porta 10050/rede e 5432/local", "Debian GNU/Linux 12 (bookworm)", "tarefa 16/12/2026 03:00",
                      "python 3.12.4", "gerado em 2026-12-16 18:45"]:
            self.assertEqual(pf.filtrar(linha)[0], linha)

    def test_marcador_de_lista_fica(self):
        self.assertEqual(pf.filtrar("- senha do root")[0], "- [omitido]")

    def test_so_a_linha_e_omitida(self):
        texto, n = pf.filtrar("um\ndois token\ntres")
        self.assertEqual(texto, "um\n[omitido]\ntres")
        self.assertEqual(n, 1)

    def test_hostname_que_parece_ip(self):
        for h in ["192.168.0.5", "10.1.2.3", "ip-10-1-2-3", "2001:db8::1", "::1"]:
            self.assertTrue(pf.parece_ip(h), h)
        for h in ["servidor-zabbix", "pc-da-maria", "srv01"]:
            self.assertFalse(pf.parece_ip(h), h)


class TestParsers(unittest.TestCase):
    def test_portas_ss_sem_endereco_e_com_escopo(self):
        self.assertEqual(pf.portas_ss(SS), ["22/rede", "53/local", "631/local", "5432/local", "8080/rede", "10050/rede"])

    def test_portas_netstat_sem_pid_nem_endereco(self):
        r = pf.portas_netstat(NETSTAT)
        self.assertEqual(r, ["135/rede", "445/rede", "5432/local", "8000/local"])
        txt = " ".join(r)
        for ruim in ["1100", "4321", "9999", "192.0.2", "198.51"]:
            self.assertNotIn(ruim, txt)

    def test_servicos_systemd_so_o_nome(self):
        self.assertEqual(pf.servicos_systemd(SYSTEMD), ["cron", "keyboard-setup", "ssh", "zabbix-agent"])

    def test_servicos_windows(self):
        self.assertEqual(pf.servicos_powershell(PS), ["Dnscache", "W32Time", "Zabbix Agent"])
        self.assertEqual(pf.servicos_sc(SC), ["Dnscache", "Zabbix Agent"])

    def test_contagens(self):
        self.assertEqual(pf.contar_crontab(CRON), 2)
        self.assertEqual(pf.contar_schtasks(SCHTASKS), 2)

    def test_lixo_nao_quebra(self):
        for f in (pf.portas_ss, pf.portas_netstat, pf.servicos_systemd, pf.servicos_powershell, pf.servicos_sc,
                  pf.nomes_docker):
            self.assertIsInstance(f("\x00\xff lixo\n\n  \n"), list)
        self.assertEqual(pf.contar_crontab(""), 0)


class TestComandos(unittest.TestCase):
    def test_linux_usa_systemctl_ss_docker(self):
        c = pf.comandos("Linux")
        self.assertEqual(c["servicos"][0], "systemctl")
        self.assertIn("--state=running", c["servicos"])
        self.assertEqual(c["portas"], ["ss", "-ltnH"])
        self.assertEqual(c["containers"], ["docker", "ps", "--format", "{{.Names}}"])

    def test_windows_usa_powershell_netstat_docker(self):
        c = pf.comandos("Windows")
        self.assertEqual(c["servicos"][0], "powershell")
        self.assertIn("Running", " ".join(c["servicos"]))
        self.assertEqual(c["servicos_alt"][:2], ["sc", "query"])
        self.assertEqual(c["portas"], ["netstat", "-ano", "-p", "TCP"])
        self.assertEqual(c["containers"], ["docker", "ps", "--format", "{{.Names}}"])

    def test_nenhum_comando_le_segredo(self):
        proibidos = {"env", "printenv", "set", "cat", "type", "ps", "tasklist", "history", "wmic", "reg", "gc", "get-content"}
        for so in ("Linux", "Windows", "Darwin"):
            for nome, args in pf.comandos(so).items():
                self.assertNotIn(args[0].lower(), proibidos, (so, nome))
                self.assertNotIn(args[0].lower(), {"sudo", "su", "runas"})


class TestColeta(unittest.TestCase):
    def ctx(self, so, respostas, home, **kw):
        return pf.coletar(sistema=so, executar=falso(respostas), home=home, host=kw.pop("host", "pc-da-maria"), os_texto=kw.pop("os_texto", "Debian GNU/Linux 12"), **kw)

    def test_linux_completo(self):
        with casa_falsa() as (home, _):
            (home / "dev" / "app-um" / ".git").mkdir(parents=True)
            (home / "dev" / "sem-git").mkdir()
            (home / "dev" / "arquivo.txt").write_text("x")
            d = self.ctx("Linux", LINUX, home)
        self.assertEqual(d["servicos"], ["cron", "keyboard-setup", "ssh", "zabbix-agent"])
        self.assertIn("22/rede", d["portas"])
        self.assertEqual(d["containers"], ["db", "web"])
        self.assertEqual(d["agendamentos"], 2)
        self.assertEqual(d["projetos"], ["app-um"])
        self.assertEqual((d["host"], d["sistema_txt"]), ("pc-da-maria", "Debian GNU/Linux 12"))
        self.assertNotIn("usuario", d)

    def test_hostname_ip_fica_oculto(self):
        with casa_falsa() as (home, _):
            d = self.ctx("Linux", LINUX, home, host="203.0.113.9")
        self.assertEqual(d["host"], "(oculto: é um IP)")

    def test_linux_sem_systemd_degrada(self):
        with casa_falsa() as (home, _):
            d = self.ctx("Linux", {"ss": SS}, home)  # systemctl devolve None (nao existe/nao roda)
        self.assertIsNone(d["servicos"])
        self.assertIn("22/rede", d["portas"])
        txt = pf.montar_perfil(d, "a", "b", "c", "2026-12-16")
        self.assertIn("não coletado", txt)

    def test_docker_sem_permissao_degrada(self):
        with casa_falsa() as (home, _):
            d = self.ctx("Linux", {"systemctl": SYSTEMD, "ss": SS, "docker": None}, home)
        self.assertIsNone(d["containers"])

    def test_windows_simulado(self):
        with casa_falsa() as (home, _):
            ex = falso(WIN)
            d = pf.coletar(sistema="Windows", executar=ex, home=home, host="PC-MARIA",
                           os_texto="Windows-11-10.0.22631")
        self.assertEqual(d["servicos"], ["Dnscache", "W32Time", "Zabbix Agent"])
        self.assertEqual(d["portas"], ["135/rede", "445/rede", "5432/local", "8000/local"])
        self.assertEqual(d["containers"], ["web"])
        self.assertEqual(d["agendamentos"], 2)
        pedidos = [c[0] for c in ex.chamadas]
        self.assertEqual(sorted(set(pedidos)), ["docker", "netstat", "powershell", "schtasks"])
        self.assertNotIn("systemctl", pedidos)
        self.assertNotIn("ss", pedidos)

    def test_windows_powershell_falha_usa_sc(self):
        with casa_falsa() as (home, _):
            d = pf.coletar(sistema="Windows", executar=falso({"powershell": None, "sc": SC, "netstat": NETSTAT}),
                           home=home, host="h", os_texto="Windows")
        self.assertEqual(d["servicos"], ["Dnscache", "Zabbix Agent"])

    def test_nunca_executa_fora_da_lista(self):
        for so, resp in (("Linux", LINUX), ("Windows", WIN)):
            with casa_falsa() as (home, _):
                ex = falso(resp)
                pf.coletar(sistema=so, executar=ex, home=home, host="h", os_texto="x")
            permitidos = {tuple(v) for v in pf.comandos(so).values()}
            for c in ex.chamadas:
                self.assertIn(tuple(c), permitidos, c)

    def test_nao_abre_arquivo_sensivel(self):
        """HOME falso com .env, ~/.ssh, histórico, crontab e conf do Zabbix: nada disso é aberto nem aparece."""
        with casa_falsa() as (home, claude):
            for rel, conteudo in {".env": "DB_PASSWORD=ZZ9", ".ssh/id_rsa": "CHAVE-ZZ9", ".bash_history": "mysql -pZZ9",
                                  ".claude/.credentials.json": "ZZ9", "dev/app/.env": "ZZ9", "dev/app/.git/HEAD": "ref",
                                  ".claude/settings.json": '{"env": {"X": "ZZ9"}}'}.items():
                p = home / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(conteudo)
            abertos = []
            real_open = builtins.open

            def espia(f, *a, **k):
                abertos.append(str(f))
                return real_open(f, *a, **k)

            with mock.patch.object(builtins, "open", espia), mock.patch.dict(os.environ, {"SEGREDO_ZZ9": "ZZ9"}):
                d = self.ctx("Linux", LINUX, home)
                texto = pf.montar_perfil(d, "a", "b", "c", "2026-12-16")
            self.assertEqual([a for a in abertos if "kit-teste" in a], [], abertos)
            self.assertNotIn("ZZ9", texto)
            self.assertNotIn("DB_PASSWORD", texto)

    def test_codigo_nao_le_ambiente_nem_processos(self):
        fonte = (KIT / "perfil.py").read_text(encoding="utf-8")
        for ruim in ["environ.items", "dict(os.environ", "os.environ.copy", "printenv", "\"env\"", "/proc", "bash_history",
                     ".ssh", ".credentials", "zabbix_server.conf", "psutil", "tasklist", "wmic"]:
            self.assertNotIn(ruim, fonte, ruim)
        usos = re.findall(r"os\.environ[^\n]*", fonte)
        # so CLAUDE_CONFIG_DIR e, para achar o programa a rodar, PATH/SystemRoot/windir (nunca o ambiente inteiro)
        self.assertTrue(all("CLAUDE_CONFIG_DIR" in u or '("PATH", "SystemRoot", "windir")' in u for u in usos), usos)

    def test_crontab_nao_vaza_conteudo(self):
        with casa_falsa() as (home, _):
            d = self.ctx("Linux", LINUX, home)
            texto = pf.montar_perfil(d, "a", "b", "c", "2026-12-16")
        self.assertNotIn("backup.sh", texto)
        self.assertNotIn("XYZ", texto)
        self.assertIn("2", texto)


class TestTexto(unittest.TestCase):
    def dados(self, home):
        return pf.coletar(sistema="Linux", executar=falso(LINUX), home=home, host="pc-da-maria",
                          os_texto="Debian GNU/Linux 12")

    def test_perfil_tem_as_secoes_e_o_filtro_por_item(self):
        with casa_falsa() as (home, _):
            t = pf.montar_perfil(self.dados(home), "pc", "Maria", "João", "2026-12-16")
        for s in ["Apelido: pc", "Opera: Maria", "Aprova: João", "Debian GNU/Linux 12", "zabbix-agent", "22/rede",
                  "2026-12-16"]:
            self.assertIn(s, t)
        self.assertIn("[omitido]", t)            # "keyboard-setup" casa com "key": só esse item some
        self.assertIn("ssh", t)
        self.assertNotIn("keyboard", t)
        self.assertNotRegex(t, r"\b\d{1,3}(\.\d{1,3}){3}\b")

    def test_maquina_curta_com_ponteiro_entre_crases(self):
        m = pf.montar_maquina("pc", "Maria", "João")
        self.assertLessEqual(len(m.strip().splitlines()), 8)
        self.assertLessEqual(len(m), 800)
        self.assertIn("`~/.claude/local/perfil.md`", m)
        self.assertNotIn("@", m)
        self.assertIn("João", m)

    def test_nome_invalido_e_limpo(self):
        self.assertEqual(pf.limpar_nome("  Maria  Silva\n"), "Maria Silva")
        self.assertEqual(pf.limpar_nome("x" * 200), "x" * 60)
        self.assertIsNone(pf.limpar_nome(""))
        self.assertIsNone(pf.limpar_nome("a\x00b"))
        self.assertEqual(pf.limpar_nome("a@b"), None)
        self.assertEqual(pf.limpar_nome("maquina senha 123"), None)  # passa pelo filtro


NETSTAT_CP850 = (
    "\r\nConexões ativas\r\n\r\n  Proto  Endereço local         Endereço externo       Estado           PID\r\n"
    "  TCP    0.0.0.0:135            0.0.0.0:0              OUVINDO         1100\r\n"
    "  TCP    127.0.0.1:5432         0.0.0.0:0              OUVINDO         4321\r\n"
    "  TCP    192.0.2.9:49000        198.51.100.4:443       ESTABELECIDO    777\r\n"
).encode("cp850") + b"  TCP    [::]:445   [::]:0   OUVINDO   4\r\n  lixo \xff\xfe sem sentido\r\n"
SC_CP850 = ("SERVICE_NAME: Spooler\r\nDISPLAY_NAME: Spooler de impressão\r\n        STATE              : 4  RUNNING\r\n"
            "SERVICE_NAME: Serviço-X\r\n        STATE              : 4  RUNNING\r\n").encode("cp850")


class _Saida:
    def __init__(self, stdout, returncode=0):
        self.stdout, self.returncode = stdout, returncode


class TestWindowsSemWmiECodificacao(unittest.TestCase):
    """Windows: nada de CIM/WMI (quebrado em algumas maquinas), saida nativa em OEM (cp850), PowerShell em UTF-8."""

    def test_decodificar_cp850_com_acento_e_byte_invalido(self):
        txt = pf.decodificar(NETSTAT_CP850, "cp850")
        self.assertIn("Endereço local", txt)
        self.assertIn("Conexões ativas", txt)
        self.assertEqual(pf.portas_netstat(txt), ["135/rede", "445/rede", "5432/local"])
        # lido como UTF-8 viraria lixo: a escolha da codificacao importa
        self.assertNotIn("Endereço local", pf.decodificar(NETSTAT_CP850, "utf-8"))

    def test_servico_modelo_com_instancia_nao_grava_a_instancia(self):
        t = ("  getty@tty1.service loaded active running Getty\n  user@1000.service loaded active running User\n"
             "  syncthing@fulano.service loaded active running Sync\n  ssh.service loaded active running SSH\n")
        self.assertEqual(pf.servicos_systemd(t), ["getty@*", "ssh", "syncthing@*", "user@*"])

    def test_decodificar_nunca_levanta(self):
        for cod in ("cp850", "utf-8", "utf-8-sig", "codec-que-nao-existe", None, ""):
            for dados in (b"", b"\xff\xfe\x00\x81", "texto".encode("utf-8")):
                self.assertIsInstance(pf.decodificar(dados, cod), str)

    def test_powershell_utf8_com_ou_sem_bom(self):
        for dados in ("Serviço de Impressão\r\n".encode("utf-8"), b"\xef\xbb\xbf" + "Serviço de Impressão\r\n".encode("utf-8")):
            self.assertEqual(pf.decodificar(dados, "utf-8-sig").strip(), "Serviço de Impressão")

    def test_codificacao_por_comando_no_windows(self):
        for prog in ("netstat", "sc", "schtasks", "nltest", "hostname"):
            self.assertNotEqual(pf.codificacao_de(prog, "Windows"), "utf-8", prog)
            self.assertNotEqual(pf.codificacao_de(prog, "Windows"), "utf-8-sig", prog)
        self.assertEqual(pf.codificacao_de("powershell", "Windows"), "utf-8-sig")
        self.assertEqual(pf.codificacao_de("netstat", "Linux"), "utf-8")
        self.assertEqual(pf.codificacao_de("systemctl", "Linux"), "utf-8")

    def test_executar_decodifica_netstat_como_oem_no_windows(self):
        with mock.patch.object(pf.subprocess, "run", return_value=_Saida(NETSTAT_CP850)), \
                mock.patch.object(pf, "_oem", return_value="cp850"):
            txt = pf._executar(["netstat", "-ano", "-p", "TCP"], sistema="Windows")
        self.assertIn("Endereço local", txt)
        with mock.patch.object(pf.subprocess, "run", return_value=_Saida(SC_CP850)), mock.patch.object(pf, "_oem", return_value="cp850"):
            self.assertEqual(pf.servicos_sc(pf._executar(["sc", "query"], sistema="Windows")), ["Serviço-X", "Spooler"])

    def test_executar_powershell_tira_bom(self):
        dados = b"\xef\xbb\xbf" + "Spooler\r\nServiço\r\n".encode("utf-8")
        with mock.patch.object(pf.subprocess, "run", return_value=_Saida(dados)):
            txt = pf._executar(["powershell", "-NoProfile", "-Command", "x"], sistema="Windows")
        self.assertEqual(pf.servicos_powershell(txt), ["Serviço", "Spooler"])

    def test_executar_erro_ou_codigo_diferente_de_zero_devolve_none(self):
        with mock.patch.object(pf.subprocess, "run", return_value=_Saida(b"x", 1)):
            self.assertIsNone(pf._executar(["netstat"], sistema="Windows"))
        with mock.patch.object(pf.subprocess, "run", side_effect=FileNotFoundError("nada")):
            self.assertIsNone(pf._executar(["netstat"], sistema="Windows"))

    def test_powershell_forca_saida_utf8(self):
        c = pf.comandos("Windows")
        for nome, args in c.items():
            if args[0] == "powershell":
                cmd = args[-1]
                self.assertTrue(cmd.startswith("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"), nome)

    def test_nenhum_comando_do_windows_usa_cim_wmi(self):
        for nome, args in pf.comandos("Windows").items():
            junto = " ".join(args).lower()
            for ruim in ("cim", "wmi", "win32_", "wmic"):
                self.assertNotIn(ruim, junto, (nome, ruim))

    def test_fonte_sem_cim_wmi_nem_platform(self):
        fonte = (KIT / "perfil.py").read_text(encoding="utf-8")
        for ruim in ("Get-Cim", "Get-Wmi", "Win32_", "wmic", "platform.platform", "platform.system", "platform.uname",
                     "platform.release", "win32_ver", "import platform", "getpass"):
            self.assertNotIn(ruim, fonte, ruim)

    def test_sistema_atual_nao_chama_platform(self):
        boom = mock.Mock(side_effect=AssertionError("chamou platform"))
        with mock.patch("platform.system", boom), mock.patch("platform.platform", boom), \
                mock.patch("platform.uname", boom), mock.patch("platform.win32_ver", boom):
            with mock.patch.object(pf.os, "name", "nt"):
                self.assertEqual(pf.sistema_atual(), "Windows")
            self.assertIn(pf.sistema_atual(), ("Linux", "Darwin") if os.name != "nt" else ("Windows",))

    def test_texto_do_windows_vem_de_getwindowsversion(self):
        v = mock.Mock(major=10, minor=0, build=22631)
        with mock.patch.object(sys, "getwindowsversion", create=True, return_value=v), \
                mock.patch("platform.platform", side_effect=AssertionError("WMI")):
            self.assertEqual(pf._os_texto("Windows"), "Windows 11 (build 22631)")
        v = mock.Mock(major=10, minor=0, build=19045)
        with mock.patch.object(sys, "getwindowsversion", create=True, return_value=v):
            self.assertEqual(pf._os_texto("Windows"), "Windows 10 (build 19045)")
        with mock.patch.object(sys, "getwindowsversion", create=True, side_effect=OSError):
            self.assertEqual(pf._os_texto("Windows"), "Windows")

    def test_dominio_so_sim_ou_nao_e_sem_nome(self):
        self.assertTrue(pf.dominio_sim_nao("sim\r\n"))
        self.assertFalse(pf.dominio_sim_nao("nao\r\n"))
        self.assertIsNone(pf.dominio_sim_nao("corp.exemplo.interno"))
        self.assertIsNone(pf.dominio_sim_nao(None))
        resp = dict(WIN, powershell=lambda a: "sim\r\n" if "DomainName" in a[-1] else PS)
        with casa_falsa() as (home, _):
            d = pf.coletar(sistema="Windows", executar=falso(resp), home=home, host="PC-MARIA.corp.exemplo.interno",
                           os_texto="Windows 11 (build 22631)")
            txt = pf.montar_perfil(d, "pc", "o dono", "o dono", "2026-12-16")
        self.assertIn("Domínio do Windows: sim", txt)
        self.assertNotIn("corp.exemplo", txt)
        self.assertIn("Nome na rede: PC-MARIA\n", txt)

    def test_linux_nao_pergunta_dominio(self):
        with casa_falsa() as (home, _):
            ex = falso(LINUX)
            d = pf.coletar(sistema="Linux", executar=ex, home=home, host="pc", os_texto="x")
            txt = pf.montar_perfil(d, "a", "b", "c", "2026-12-16")
        self.assertNotIn("Domínio", txt)
        self.assertEqual({c[0] for c in ex.chamadas}, {"systemctl", "ss", "docker", "crontab"})


class TestSemNomeDeUsuarioNemDominio(unittest.TestCase):
    CPF = "12345678901"

    def test_login_do_sistema_nunca_entra_na_saida_nem_nos_arquivos(self):
        with casa_falsa() as (home, claude):
            env = {"USERNAME": self.CPF, "USER": self.CPF, "LOGNAME": self.CPF, "USERDOMAIN": "EMPRESA-CORP",
                   "COMPUTERNAME": "PC-X", "HOME": str(home), "USERPROFILE": str(home), "CLAUDE_CONFIG_DIR": str(claude)}
            buf = io.StringIO()
            with mock.patch.dict(os.environ, env), redirect_stdout(buf):
                cod = pf.main(["--gravar"], executar=falso(LINUX), tty=False, sistema="Linux",
                              host="pc-da-maria.empresa-corp.local", os_texto="Debian GNU/Linux 12", hoje="2026-12-16")
            self.assertEqual(cod, 0)
            tudo = buf.getvalue() + (claude / "local" / "perfil.md").read_text(encoding="utf-8") + \
                (claude / "rules" / "maquina.md").read_text(encoding="utf-8")
            for ruim in (self.CPF, "EMPRESA-CORP", "empresa-corp", "Usuário:", "corp.local"):
                self.assertNotIn(ruim, tudo, ruim)
            self.assertIn("Opera: o dono", tudo)
            self.assertIn("Nome na rede: pc-da-maria\n", tudo)
            self.assertIn("Apelido: pc-da-maria", tudo)

    def test_host_que_parece_login_numerico_nao_vira_apelido(self):
        with casa_falsa() as (home, claude):
            d = pf.coletar(sistema="Linux", executar=falso(LINUX), home=home, host=self.CPF, os_texto="x")
            txt = pf.montar_perfil(d, "esta-maquina", "o dono", "o dono", "2026-12-16")
        self.assertNotIn(self.CPF, txt)

    def test_perfil_pede_estado_da_maquina_antes_de_explorar(self):
        m = pf.montar_maquina("pc", "Maria", "João")
        self.assertIn("local/estado-maquina.md", m)
        self.assertLessEqual(len(m.strip().splitlines()), 8)
        self.assertLessEqual(len(m), 800)
        self.assertIn("antes de explorar", m)


class TestResumo(unittest.TestCase):
    def test_resumo_traz_regras_memoria_e_projetos_pelo_titulo(self):
        with casa_falsa() as (home, claude):
            (claude / "CLAUDE.md").write_text(
                "# Como trabalhar\nx\n\n## Regras desta máquina\n- Produção fica em /srv/app.\n- O ok final é da Maria.\n"
                "- A senha do cofre é segredo.\n\n## Outra coisa\n- nao entra\n", encoding="utf-8")
            (claude / "memory").mkdir()
            (claude / "memory" / "MEMORY.md").write_text(
                "> **Conduta**\n> - [Idioma](idioma.md) — texto longo que nao entra\n> - [Perfil: A](perfil.md)\n"
                "- [Sem prefixo](x.md)\n", encoding="utf-8")
            (home / "dev" / "app").mkdir(parents=True)
            (home / "dev" / "app" / "docs").mkdir()
            (home / "dev" / "app" / "docs" / "situacao.md").write_text("x")
            (home / "dev" / "outro").mkdir()
            r = pf.resumo_extra(claude, home)
        self.assertIn("Produção fica em /srv/app.", r)
        self.assertIn("O ok final é da Maria.", r)
        self.assertNotIn("nao entra", r)
        self.assertNotIn("A senha do cofre", r)          # filtro vale também para as regras copiadas
        self.assertIn("[omitido]", r)
        for t in ["Idioma", "Perfil: A", "Sem prefixo"]:
            self.assertIn(t, r)
        self.assertNotIn("texto longo", r)
        self.assertIn("app", r)
        self.assertNotIn("outro", r)

    def test_resumo_sem_arquivos_nao_quebra(self):
        with casa_falsa() as (home, claude):
            self.assertIsInstance(pf.resumo_extra(claude, home), str)

    def test_secao_achada_pelo_titulo_em_qualquer_posicao(self):
        t = "## A\nx\n## Regras desta máquina\nl1\nl2\n## B\ny\n"
        self.assertEqual(pf.secao(t, "Regras desta máquina"), ["l1", "l2"])
        self.assertEqual(pf.secao("sem nada", "Regras desta máquina"), [])


def rodar_main(argv, claude_home, respostas=LINUX, entradas=(), tty=False, so="Linux"):
    """Roda perfil.main dentro do HOME falso com executor falso. Devolve (código, saída)."""
    home, claude = claude_home
    it = iter(entradas)
    buf = io.StringIO()
    with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home), "CLAUDE_CONFIG_DIR": str(claude)}):
        with redirect_stdout(buf):
            cod = pf.main(argv, executar=falso(respostas), ler=lambda p="": next(it), tty=tty, sistema=so,
                          host="pc-da-maria", os_texto="Debian GNU/Linux 12", hoje="2026-12-16")
    return cod, buf.getvalue()


class TestFluxo(unittest.TestCase):
    def test_sem_gravar_mostra_e_nao_grava(self):
        with casa_falsa() as (home, claude):
            antes = hash_arvore(home)
            cod, saida = rodar_main([], (home, claude))
            self.assertEqual(cod, 0)
            self.assertEqual(hash_arvore(home), antes)          # nada criado, nem pasta local/
            self.assertIn("Nada foi gravado", saida)
            self.assertIn("--gravar", saida)
            self.assertIn("zabbix-agent", saida)

    def test_interativo_pergunta_3_coisas_e_so_grava_com_ok(self):
        with casa_falsa() as (home, claude):
            cod, saida = rodar_main([], (home, claude), entradas=["servidor-a", "Maria", "João", "n"], tty=True)
            self.assertFalse((claude / "local").exists())
            self.assertFalse((claude / "rules").exists())
            self.assertIn("Nada foi gravado", saida)
            cod, saida = rodar_main([], (home, claude), entradas=["servidor-a", "Maria", "João", "s"], tty=True)
            self.assertTrue((claude / "local" / "perfil.md").exists())
            self.assertTrue((claude / "rules" / "maquina.md").exists())
            self.assertIn("João", (claude / "rules" / "maquina.md").read_text(encoding="utf-8"))

    def test_resposta_vazia_usa_a_proposta(self):
        with casa_falsa() as (home, claude):
            rodar_main([], (home, claude), entradas=["", "", "", "s"], tty=True)
            t = (claude / "rules" / "maquina.md").read_text(encoding="utf-8")
            self.assertIn("Opera: o dono. Aprova: o dono.", t)  # sem nome de usuário do sistema como padrão

    def test_gravar_explicito_e_o_ok(self):
        with casa_falsa() as (home, claude):
            cod, _ = rodar_main(["--apelido", "pc", "--operador", "Maria", "--aprovador", "João", "--gravar"], (home, claude))
            self.assertEqual(cod, 0)
            self.assertIn("Aprova: João", (claude / "local" / "perfil.md").read_text(encoding="utf-8"))

    @unittest.skipIf(os.name == "nt", "chmod 600/700 vale pouco no Windows")
    def test_permissoes_600_e_700(self):
        with casa_falsa() as (home, claude):
            rodar_main(["--gravar"], (home, claude))
            self.assertEqual(stat.S_IMODE((claude / "local").stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((claude / "local" / "perfil.md").stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((claude / "rules" / "maquina.md").stat().st_mode), 0o600)

    def test_perfil_existente_nao_e_sobrescrito_vira_proposto_com_diff(self):
        with casa_falsa() as (home, claude):
            (claude / "local").mkdir()
            (claude / "local" / "perfil.md").write_text("# meu perfil antigo\n", encoding="utf-8")
            (claude / "rules").mkdir()
            (claude / "rules" / "maquina.md").write_text("regra minha\n", encoding="utf-8")
            cod, saida = rodar_main(["--gravar"], (home, claude))
            self.assertEqual((claude / "local" / "perfil.md").read_text(encoding="utf-8"), "# meu perfil antigo\n")
            self.assertEqual((claude / "rules" / "maquina.md").read_text(encoding="utf-8"), "regra minha\n")
            self.assertTrue((claude / "local" / "perfil-proposto.md").exists())
            self.assertTrue((claude / "local" / "maquina-proposto.md").exists())
            self.assertFalse((claude / "rules" / "maquina-proposto.md").exists())  # rules/ carrega sozinho: nada proposto lá
            self.assertIn("-# meu perfil antigo", saida)   # diff
            self.assertIn("+# Perfil", saida)

    def test_substituir_guarda_copia_e_troca(self):
        with casa_falsa() as (home, claude):
            (claude / "local").mkdir()
            (claude / "local" / "perfil.md").write_text("antigo\n", encoding="utf-8")
            rodar_main(["--gravar", "--substituir"], (home, claude))
            self.assertIn("# Perfil", (claude / "local" / "perfil.md").read_text(encoding="utf-8"))
            copias = [p for p in (claude / "local").iterdir() if ".bak-" in p.name]
            self.assertEqual(len(copias), 1)
            self.assertEqual(copias[0].read_text(encoding="utf-8"), "antigo\n")

    def test_resumo_grava_perfil_com_extras(self):
        with casa_falsa() as (home, claude):
            (claude / "CLAUDE.md").write_text("## Regras desta máquina\n- Regra X da casa.\n", encoding="utf-8")
            rodar_main(["--resumo", "--gravar"], (home, claude))
            t = (claude / "local" / "perfil.md").read_text(encoding="utf-8")
            self.assertIn("Regra X da casa.", t)
            # o CLAUDE.md continua como estava (mover as linhas é passo separado)
            self.assertIn("Regra X da casa.", (claude / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_nao_escreve_atraves_de_link(self):
        with casa_falsa() as (home, claude):
            alvo = home / "fora"
            alvo.mkdir()
            os.symlink(alvo, claude / "local")
            cod, saida = rodar_main(["--gravar"], (home, claude))
            self.assertNotEqual(cod, 0)
            self.assertEqual(list(alvo.iterdir()), [])

    def test_nome_com_segredo_e_recusado(self):
        with casa_falsa() as (home, claude):
            cod, saida = rodar_main(["--apelido", "pc senha 123", "--gravar"], (home, claude))
            self.assertNotEqual(cod, 0)
            self.assertFalse((claude / "local").exists())

    def test_nao_toca_nada_fora_de_local_e_rules(self):
        with casa_falsa() as (home, claude):
            (claude / "CLAUDE.md").write_text("x", encoding="utf-8")
            (claude / "settings.json").write_text("{}", encoding="utf-8")
            (claude / "hooks").mkdir()
            (claude / "hooks" / "a.py").write_text("y", encoding="utf-8")
            antes = {n: hash_arvore(claude / n) for n in ["CLAUDE.md", "settings.json", "hooks"]}
            rodar_main(["--gravar"], (home, claude))
            depois = {n: hash_arvore(claude / n) for n in antes}
            self.assertEqual(antes, depois)


if __name__ == "__main__":
    unittest.main()


class TestNomeNaSessaoRemota(unittest.TestCase):
    """beta.5: o perfil guarda o apelido e MOSTRA o comando `claude remote-control --name <apelido>`.
    O kit nunca roda esse comando nem cria hook de título: quem renomeia é o dono, no terminal dele."""

    def test_comando_usa_o_apelido_entre_aspas_duplas(self):
        self.assertEqual(pf.comando_remoto("pc-da-maria"), 'claude remote-control --name "pc-da-maria"')
        self.assertEqual(pf.comando_remoto("PC da Maria (sala 2)"), 'claude remote-control --name "PC da Maria (sala 2)"')

    def test_perfil_grava_o_comando_com_o_apelido(self):
        with casa_falsa() as (home, claude):
            rodar_main(["--apelido", "servidor-a", "--operador", "Maria", "--aprovador", "João", "--gravar"],
                       (home, claude))
            t = (claude / "local" / "perfil.md").read_text(encoding="utf-8")
            self.assertIn('claude remote-control --name "servidor-a"', t)
            self.assertIn("Windows", t)
            self.assertIn("Linux", t)
            m = (claude / "rules" / "maquina.md").read_text(encoding="utf-8")
            self.assertNotIn("remote-control", m)               # regra da máquina continua curta
            self.assertLessEqual(len(m.strip().splitlines()), 8)

    def test_proposta_mostra_o_comando_mesmo_sem_gravar(self):
        with casa_falsa() as (home, claude):
            cod, saida = rodar_main(["--apelido", "servidor-a"], (home, claude))
            self.assertIn('claude remote-control --name "servidor-a"', saida)
            self.assertIn("Nada foi gravado", saida)
            self.assertFalse((claude / "local").exists())

    def test_no_windows_o_comando_e_o_mesmo(self):
        with casa_falsa() as (home, claude):
            _, saida = rodar_main(["--apelido", "notebook-ana"], (home, claude), respostas=WIN, so="Windows")
            self.assertIn('claude remote-control --name "notebook-ana"', saida)

    def test_o_kit_nunca_roda_o_claude_nem_renomeia(self):
        with casa_falsa() as (home, claude):
            executor = falso(LINUX)
            buf = io.StringIO()
            with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home),
                                              "CLAUDE_CONFIG_DIR": str(claude)}), redirect_stdout(buf):
                pf.main(["--apelido", "pc", "--gravar"], executar=executor, tty=False, sistema="Linux",
                        host="pc-da-maria", os_texto="Debian GNU/Linux 12", hoje="2026-12-16")
            self.assertNotIn("claude", [c[0] for c in executor.chamadas])
            self.assertFalse(any("remote-control" in " ".join(c) for c in executor.chamadas))

    def test_nenhum_hook_do_pacote_mexe_em_titulo_ou_remote_control(self):
        from ajuda import HOOKS
        for h in sorted(HOOKS.glob("*.py")):
            t = h.read_text(encoding="utf-8")
            if h.name != "aviso-risco.py":  # esse só AVISA antes de parar o serviço da sessão remota
                self.assertNotIn("remote-control", t, h.name)
            self.assertNotIn("set_session_title", t, h.name)
            self.assertNotIn("custom-title", t, h.name)

    def test_skill_kit_perfil_manda_mostrar_o_comando_e_nao_rodar(self):
        from ajuda import RAIZ
        t = (RAIZ / "skills" / "kit-perfil" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("claude remote-control --name", t)
        self.assertIn("Windows", t)
        self.assertIn("Linux", t)
        self.assertRegex(t, r"(?i)não rode|nunca rode|não execute")
