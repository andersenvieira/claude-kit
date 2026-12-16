"""Testes do coletar.py: coletor SEM IA, só leitura, que grava um resumo compacto em local/estado-maquina.md.
Nada roda comando de verdade: o executor é falso (ou o subprocess é trocado por bytes de fixture, inclusive cp850).
Windows: SIMULADO (não testado em Windows real)."""
import io
import json
import ntpath
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ajuda import KIT, casa_falsa, env_falso, hash_arvore  # noqa: E402

sys.path.insert(0, str(KIT))
import coletar as co  # noqa: E402
import perfil as pf  # noqa: E402

SS = "LISTEN 0 128 0.0.0.0:22 0.0.0.0:*\nLISTEN 0 4096 127.0.0.1:5432 0.0.0.0:*\nLISTEN 0 511 *:8080 *:*\n"
SYSTEMD = ("  ssh.service loaded active running OpenBSD Secure Shell server\n"
           "  cron.service loaded active running Regular background program processing daemon\n"
           "  nginx.service loaded active running A high performance web server\n")
CRON = "# m h dom mon dow command\n0 3 * * * /usr/local/bin/backup.sh --senha=XYZ\n*/5 * * * * /bin/x\n"
DF = """Filesystem     1024-blocks     Used Available Capacity Mounted on
udev               4000000        0   4000000       0% /dev
tmpfs               800000     1200    798800       1% /run
/dev/sda1         50000000 31500000  18500000      63% /
/dev/sda2         20000000  8200000  11800000      41% /home
/dev/sdb1         90000000 82000000   8000000      92% /var/www
tmpfs              4000000        0   4000000       0% /dev/shm
/dev/loop0             100      100         0     100% /snap/core/123
/dev/sdc1           1000000   500000    500000      50% /media/maria/PENDRIVE
/dev/sdd1           1000000   500000    500000      50% /mnt/senha-do-cofre
"""
SCHTASKS = '"\\Tarefa A","N/A","Pronto"\r\n"\\Tarefa B","16/12/2026","Pronto"\r\n"\\Tarefa C","N/A","Pronto"\r\n'
NETSTAT_CP850 = (
    "\r\nConexões ativas\r\n\r\n  Proto  Endereço local         Endereço externo       Estado           PID\r\n"
    "  TCP    0.0.0.0:135            0.0.0.0:0              OUVINDO         1100\r\n"
    "  TCP    127.0.0.1:5432         0.0.0.0:0              OUVINDO         4321\r\n"
    "  TCP    192.0.2.9:49000        198.51.100.4:443       ESTABELECIDO    777\r\n"
).encode("cp850") + b"  TCP    [::]:445   [::]:0   OUVINDO   4\r\n  lixo \xff\xfe sem sentido\r\n"
PS_SERVICOS = "Dnscache\r\nServiço de Impressão\r\nW32Time\r\n"
PS_DISCO = "C:\\|63\r\nD:\\|91\r\n"


def falso(respostas):
    """Executor falso: {primeiro-arg: saída ou função}. Registra tudo que foi pedido; fora da lista devolve None."""
    chamadas = []

    def executar(args):
        chamadas.append(list(args))
        v = respostas.get(args[0])
        return v(args) if callable(v) else v

    executar.chamadas = chamadas
    return executar


LINUX = {"systemctl": SYSTEMD, "ss": SS, "crontab": CRON, "df": DF,
         "git": "git version 2.43.0\n", "claude": "2.1.5 (Claude Code)\n"}
AGORA = "2026-12-16 18:45"


def estado(resp=None, so="Linux", **kw):
    return co.coletar_estado(sistema=so, executar=falso(LINUX if resp is None else resp), os_texto="Debian GNU/Linux 12",
                             python="3.12.4", **kw)


class TestParsers(unittest.TestCase):
    def test_df_linux_so_discos_de_verdade_e_so_ponto_e_percentual(self):
        self.assertEqual(co.disco_linux(DF), {"/": 63, "/home": 41, "/var/www": 92})

    def test_df_ponto_de_montagem_com_cara_de_segredo_ou_de_usuario_e_omitido_ou_ignorado(self):
        d = co.disco_linux(DF + "/dev/sde1 1000 500 500 50% /srv/token-x\n")
        self.assertNotIn("/srv/token-x", d)
        self.assertNotIn("/media/maria/PENDRIVE", d)
        self.assertNotIn("/mnt/senha-do-cofre", d)

    def test_df_home_de_usuario_montado_a_parte_nao_aparece(self):
        d = co.disco_linux(DF + "/dev/sdf1 1000 500 500 50% /home/maria\n/dev/sdg1 1000 500 500 50% /home/.ecryptfs/maria/.Private\n")
        self.assertEqual(sorted(d), ["/", "/home", "/var/www"])

    def test_df_lixo_nao_quebra(self):
        for lixo in (None, "", "df: erro\n", "a b c\n", "x 1 2 3 abc% /\n"):
            self.assertEqual(co.disco_linux(lixo), {})

    def test_disco_windows_so_letra_e_percentual(self):
        self.assertEqual(co.disco_windows(PS_DISCO), {"C:": 63, "D:": 91})
        self.assertEqual(co.disco_windows("lixo\r\nC:\\|abc\r\n"), {})

    def test_versao_de_texto_livre(self):
        self.assertEqual(co.versao_de("git version 2.43.0\n"), "2.43.0")
        self.assertEqual(co.versao_de("2.1.5 (Claude Code)"), "2.1.5")
        self.assertEqual(co.versao_de("git version 2.45.1.windows.1"), "2.45.1")
        for x in (None, "", "sem numero", "x" * 5000):
            self.assertIsNone(co.versao_de(x))


class TestColeta(unittest.TestCase):
    def test_linux_completo(self):
        d = estado()
        self.assertEqual(d["servicos"], ["cron", "nginx", "ssh"])
        self.assertEqual(d["portas"], ["22/rede", "5432/local", "8080/rede"])
        self.assertEqual(d["agendamentos"], 2)
        self.assertEqual(d["disco"], {"/": 63, "/home": 41, "/var/www": 92})
        self.assertEqual(d["versoes"], {"python": "3.12.4", "git": "2.43.0", "claude": "2.1.5"})

    def test_falha_calada_por_fonte(self):
        d = estado({"ss": SS})  # só as portas respondem
        self.assertIsNone(d["servicos"])
        self.assertIsNone(d["agendamentos"])
        self.assertIsNone(d["disco"])
        self.assertEqual(d["versoes"], {"python": "3.12.4"})
        self.assertEqual(d["portas"], ["22/rede", "5432/local", "8080/rede"])

    def test_executor_que_levanta_excecao_nao_derruba_a_coleta(self):
        def explode(args):
            if args[0] == "ss":
                raise RuntimeError("boom")
            return SYSTEMD if args[0] == "systemctl" else None
        d = co.coletar_estado(sistema="Linux", executar=explode, os_texto="x", python="3.12.4")
        self.assertIsNone(d["portas"])
        self.assertEqual(d["servicos"], ["cron", "nginx", "ssh"])

    def test_so_executa_comandos_de_leitura_da_lista(self):
        for so, resp in (("Linux", LINUX), ("Windows", {})):
            ex = falso(resp)
            co.coletar_estado(sistema=so, executar=ex, os_texto="x", python="3.12.4")
            permitidos = {tuple(v) for v in co.comandos_estado(so).values()}
            for c in ex.chamadas:
                self.assertIn(tuple(c), permitidos, c)
        for so in ("Linux", "Windows"):
            for nome, args in co.comandos_estado(so).items():
                junto = " ".join(args).lower()
                for ruim in ("sudo", "-e ", "/create", "/delete", "enable", "disable", "restart", "stop-", "set-", "remove-",
                             "new-", "cim", "wmi", "win32_", "wmic", "tasklist", "printenv"):
                    self.assertNotIn(ruim, junto, (so, nome, ruim))
        self.assertEqual(co.comandos_estado("Linux")["agendamentos"], ["crontab", "-l"])

    def test_windows_com_saida_nativa_em_cp850_e_powershell_em_utf8(self):
        """Pipeline de verdade (decodificação), subprocess trocado por bytes: netstat em cp850 com byte inválido."""
        def run(args, **kw):
            prog = ntpath.basename(args[0]).lower()
            if prog.startswith("netstat"):
                return mock.Mock(returncode=0, stdout=NETSTAT_CP850)
            if prog.startswith("schtasks"):
                return mock.Mock(returncode=0, stdout=SCHTASKS.encode("cp850"))
            if prog.startswith("powershell"):
                if "DriveInfo" in args[-1]:
                    return mock.Mock(returncode=0, stdout=b"\xef\xbb\xbf" + PS_DISCO.encode("utf-8"))
                return mock.Mock(returncode=0, stdout=b"\xef\xbb\xbf" + PS_SERVICOS.encode("utf-8"))
            return mock.Mock(returncode=1, stdout=b"")

        with mock.patch.object(pf.subprocess, "run", side_effect=run), mock.patch.object(co.shutil, "which", return_value=None), \
                mock.patch.object(pf, "_oem", return_value="cp850"):
            d = co.coletar_estado(sistema="Windows", executar=co.executar_de(sistema="Windows"), os_texto="Windows 11 (build 22631)",
                                  python="3.12.4")
        self.assertEqual(d["servicos"], ["Dnscache", "Serviço de Impressão", "W32Time"])
        self.assertEqual(d["portas"], ["135/rede", "445/rede", "5432/local"])
        self.assertEqual(d["agendamentos"], 3)
        self.assertEqual(d["disco"], {"C:": 63, "D:": 91})
        self.assertEqual(d["versoes"], {"python": "3.12.4"})

    def test_windows_sem_powershell_cai_no_sc(self):
        sc = "SERVICE_NAME: Spooler\r\n        STATE              : 4  RUNNING\r\nSERVICE_NAME: Parado\r\n        STATE              : 1  STOPPED\r\n"
        with mock.patch.object(co, "_unidades_windows", return_value=[]):
            d = co.coletar_estado(sistema="Windows", executar=falso({"sc": sc}), os_texto="x", python="3.12.4")
        self.assertEqual(d["servicos"], ["Spooler"])
        self.assertIsNone(d["disco"])  # sem .NET/PowerShell nem unidade fixa achada: "não coletado"

    def test_disco_no_windows_cai_no_shutil_quando_o_powershell_falha(self):
        usage = mock.Mock(total=100, used=70, free=30)
        with mock.patch.object(co.shutil, "disk_usage", return_value=usage), \
                mock.patch.object(co, "_unidades_windows", return_value=["C:\\"]):
            d = co.coletar_estado(sistema="Windows", executar=falso({}), os_texto="x", python="3.12.4")
        self.assertEqual(d["disco"], {"C:": 70})


class TestTexto(unittest.TestCase):
    def test_formato_basico_sem_ip_nem_usuario(self):
        t = co.montar_estado(estado(), None, AGORA)
        for s in ("# Estado da máquina", AGORA, "Debian GNU/Linux 12", "python 3.12.4", "git 2.43.0", "claude 2.1.5",
                  "/ 63%", "/var/www 92%", "Tarefas agendadas: 2", "22/rede", "ssh", "nginx"):
            self.assertIn(s, t)
        self.assertNotRegex(t, r"\b\d{1,3}(\.\d{1,3}){3}\b")
        self.assertNotIn("backup.sh", t)
        self.assertNotIn("XYZ", t)
        self.assertNotIn("Usuário", t)

    def test_no_maximo_40_linhas_mesmo_com_muita_coisa(self):
        d = estado()
        d["servicos"] = [f"servico-{i:03d}" for i in range(300)]
        d["portas"] = [f"{1000 + i}/rede" for i in range(250)]
        d["disco"] = {f"/dados/disco{i}": 10 + i for i in range(30)}
        antes = json.loads(json.dumps(d))
        antes["servicos"] = [f"outro-{i:03d}" for i in range(300)]
        antes["portas"] = [f"{3000 + i}/local" for i in range(250)]
        antes["disco"] = {f"/dados/disco{i}": 80 - i for i in range(30)}
        antes["agendamentos"] = 9
        antes["versoes"] = {"python": "3.9.1", "git": "2.1.0"}
        for anterior in (None, antes):
            t = co.montar_estado(d, anterior, AGORA)
            self.assertLessEqual(len(t.rstrip("\n").splitlines()), 40, len(t.splitlines()))
            self.assertLessEqual(max(len(l) for l in t.splitlines()), 200)
            self.assertIn("servico-000", t)
            self.assertIn("(+", t)  # avisa que cortou

    def test_nome_sensivel_de_servico_vira_omitido(self):
        d = estado()
        d["servicos"] = ["ssh", "vault-token-agent", "keyboard-setup"]
        t = co.montar_estado(d, None, AGORA)
        self.assertNotIn("vault-token", t)
        self.assertIn("ssh", t)
        self.assertIn("[omitido]", t)

    def test_fonte_nao_coletada_aparece_como_tal(self):
        t = co.montar_estado(estado({"ss": SS}), None, AGORA)
        self.assertIn("Serviços em execução: não coletado", t)
        self.assertIn("Tarefas agendadas: não coletado", t)
        self.assertIn("Disco: não coletado", t)

    def test_cpf_ou_email_que_vazar_para_o_nome_nao_sai(self):
        d = estado()
        d["servicos"] = ["12345678901", "fulano@exemplo.com", "ssh"]
        t = co.montar_estado(d, None, AGORA)
        self.assertNotIn("12345678901", t)
        self.assertNotIn("fulano@", t)


class TestMudancas(unittest.TestCase):
    def base(self):
        return estado()

    def test_primeira_coleta_diz_que_nao_ha_comparacao(self):
        t = co.montar_estado(self.base(), None, AGORA)
        self.assertIn("primeira coleta", t.lower())

    def test_sem_mudanca(self):
        a = json.loads(json.dumps(self.base()))
        a["quando"] = "2026-12-15 18:45"
        t = co.montar_estado(self.base(), a, AGORA)
        self.assertIn("Sem mudança desde 2026-12-15 18:45", t)

    def test_servico_porta_tarefa_versao_e_disco(self):
        antes = json.loads(json.dumps(self.base()))
        antes["quando"] = "2026-12-15 18:45"
        antes["servicos"] = ["cron", "ssh", "velho"]
        antes["portas"] = ["22/rede", "9999/rede"]
        antes["agendamentos"] = 1
        antes["versoes"]["git"] = "2.40.0"
        antes["disco"] = {"/": 50, "/home": 40, "/var/www": 85}
        ms = co.mudancas(antes, self.base())
        junto = "\n".join(ms)
        self.assertIn("iniciado", junto)
        self.assertIn("nginx", junto)
        self.assertIn("parado", junto)
        self.assertIn("velho", junto)
        self.assertIn("9999/rede", junto)
        self.assertIn("5432/local", junto)
        self.assertIn("1 -> 2", junto)
        self.assertIn("git 2.40.0 -> 2.43.0", junto)
        self.assertIn("/: 50% -> 63%", junto)            # 13 pontos
        self.assertIn("/var/www: 85% -> 92%", junto)     # cruzou 90%
        self.assertNotIn("/home", junto)                 # 40 -> 41: ruído, não conta

    def test_porta_efemera_nao_conta_como_mudanca(self):
        base = {"sistema": "Linux", "portas": ["22/rede", "40000/local", "32767/rede"]}
        for so, efemeras, normais in (("Linux", ["32768/local", "45000/rede", "60999/local"], ["32767/rede"]),
                                      ("Windows", ["49152/rede", "50000/local", "65535/rede"], ["49151/rede", "32768/rede"])):
            antes = {"portas": ["22/rede"]}
            depois = {"sistema": so, "portas": ["22/rede"] + efemeras}
            self.assertEqual(co.mudancas(antes, depois), [], so)
            self.assertEqual(co.mudancas({"portas": ["22/rede"] + efemeras}, {"sistema": so, "portas": ["22/rede"]}), [], so)
            for n in normais:
                ms = co.mudancas(antes, {"sistema": so, "portas": ["22/rede", n]})
                self.assertEqual(len(ms), 1, (so, n))
                self.assertIn(n, ms[0])
        # porta de servico de verdade continua sendo mudanca
        ms = co.mudancas({"portas": ["22/rede"]}, {"sistema": "Linux", "portas": ["22/rede", "5432/local", "50000/rede"]})
        self.assertEqual(len(ms), 1)
        self.assertIn("5432/local", ms[0])
        self.assertNotIn("50000", ms[0])

    def test_porta_efemera_continua_aparecendo_na_lista_do_resumo(self):
        d = estado({**LINUX, "ss": SS + "LISTEN 0 128 0.0.0.0:40000 0.0.0.0:*\n"})
        self.assertIn("40000/rede", d["portas"])

    def test_disco_limiares(self):
        def mud(a, b):
            x, y = self.base(), self.base()
            x["disco"], y["disco"] = {"/": a}, {"/": b}
            return co.mudancas(x, y)
        self.assertEqual(mud(60, 64), [])            # 4 pontos
        self.assertEqual(len(mud(60, 65)), 1)        # 5 pontos
        self.assertEqual(len(mud(78, 81)), 1)        # cruzou 80
        self.assertEqual(len(mud(89, 91)), 1)        # cruzou 90
        self.assertEqual(mud(81, 83), [])            # dentro da faixa, 2 pontos
        self.assertEqual(len(mud(70, 60)), 1)        # caiu 10

    def test_nome_filtrado_nao_vira_mudanca_falsa_a_cada_coleta(self):
        """O retrato guarda o nome ja filtrado; a comparacao tem de filtrar os dois lados do mesmo jeito."""
        com_filtro = dict(LINUX, systemctl=SYSTEMD + "  keyboard-setup.service loaded active running Teclado\n")
        d = estado(com_filtro)
        d["disco"] = {"/srv/token-x": 50, "/": 63}
        with tempfile.TemporaryDirectory() as t:
            arq = Path(t) / "r.json"
            arq.write_text(json.dumps(co.retrato_de(d, "2026-12-15 18:45")), encoding="utf-8")
            antes = co.ler_retrato(arq)
        self.assertEqual(co.mudancas(antes, d), [])

    def test_fonte_que_falhou_agora_nao_gera_mudanca_falsa(self):
        antes = self.base()
        agora = estado({"ss": SS})
        self.assertFalse([m for m in co.mudancas(antes, agora) if "serviço" in m or "tarefas" in m or "disco" in m])

    def test_so_mudancas_no_texto_quando_ha_anterior(self):
        antes = json.loads(json.dumps(self.base()))
        antes["quando"] = "2026-12-15 18:45"
        antes["servicos"] = ["cron", "ssh"]
        t = co.montar_estado(self.base(), antes, AGORA)
        self.assertIn("Mudou desde 2026-12-15 18:45", t)
        self.assertIn("nginx", t)


def rodar_main(argv, claude, home, resp=None, so="Linux", agora=AGORA):
    buf = io.StringIO()
    env = {"HOME": str(home), "USERPROFILE": str(home), "CLAUDE_CONFIG_DIR": str(claude)}
    with mock.patch.dict(os.environ, env), redirect_stdout(buf):
        cod = co.main(argv, executar=falso(LINUX if resp is None else resp), sistema=so, agora=agora,
                      os_texto="Debian GNU/Linux 12", python="3.12.4")
    return cod, buf.getvalue()


class TestMain(unittest.TestCase):
    def test_sem_atualizar_so_mostra_e_nao_escreve_nada(self):
        with casa_falsa() as (home, claude):
            antes = hash_arvore(home)
            cod, saida = rodar_main([], claude, home)
            self.assertEqual(cod, 0)
            self.assertIn("# Estado da máquina", saida)
            self.assertEqual(hash_arvore(home), antes)

    def test_atualizar_grava_resumo_e_retrato_com_modo_600(self):
        with casa_falsa() as (home, claude):
            cod, saida = rodar_main(["--atualizar"], claude, home)
            self.assertEqual(cod, 0)
            md, js = claude / "local" / "estado-maquina.md", claude / "local" / "estado-maquina.json"
            self.assertTrue(md.is_file() and js.is_file())
            self.assertIn("nginx", md.read_text(encoding="utf-8"))
            self.assertEqual(json.loads(js.read_text(encoding="utf-8"))["servicos"], ["cron", "nginx", "ssh"])
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(md.stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(js.stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE((claude / "local").stat().st_mode), 0o700)
            self.assertIn("estado-maquina.md", saida)

    def test_duas_coletas_iguais_com_nome_filtrado_dizem_sem_mudanca(self):
        resp = dict(LINUX, systemctl=SYSTEMD + "  keyboard-setup.service loaded active running Teclado\n")
        with casa_falsa() as (home, claude):
            rodar_main(["--atualizar"], claude, home, resp=resp, agora="2026-12-15 18:45")
            rodar_main(["--atualizar"], claude, home, resp=resp, agora=AGORA)
            t = (claude / "local" / "estado-maquina.md").read_text(encoding="utf-8")
            self.assertIn("Sem mudança desde 2026-12-15 18:45", t)

    def test_segunda_coleta_mostra_so_o_que_mudou(self):
        with casa_falsa() as (home, claude):
            rodar_main(["--atualizar"], claude, home, agora="2026-12-15 18:45")
            novo = dict(LINUX, systemctl=SYSTEMD + "  redis.service loaded active running Redis\n")
            rodar_main(["--atualizar"], claude, home, resp=novo, agora=AGORA)
            t = (claude / "local" / "estado-maquina.md").read_text(encoding="utf-8")
            self.assertIn("Mudou desde 2026-12-15 18:45", t)
            self.assertIn("redis", t)
            self.assertLessEqual(len(t.splitlines()), 40)
            rodar_main(["--atualizar"], claude, home, resp=novo, agora="2026-12-17 18:45")
            t = (claude / "local" / "estado-maquina.md").read_text(encoding="utf-8")
            self.assertIn("Sem mudança desde 2026-12-16 18:45", t)

    def test_nao_toca_nada_fora_de_local(self):
        with casa_falsa() as (home, claude):
            (claude / "CLAUDE.md").write_text("x", encoding="utf-8")
            (claude / "settings.json").write_text("{}", encoding="utf-8")
            (claude / "rules").mkdir()
            (claude / "rules" / "maquina.md").write_text("regra", encoding="utf-8")
            (claude / "memory").mkdir()
            antes = {n: hash_arvore(claude / n) for n in ("CLAUDE.md", "settings.json", "rules", "memory")}
            rodar_main(["--atualizar"], claude, home)
            self.assertEqual(antes, {n: hash_arvore(claude / n) for n in antes})

    @unittest.skipIf(os.name == "nt", "link simbólico exige permissão no Windows")
    def test_nao_escreve_atraves_de_link(self):
        with casa_falsa() as (home, claude):
            fora = home / "fora"
            fora.mkdir()
            os.symlink(fora, claude / "local")
            cod, saida = rodar_main(["--atualizar"], claude, home)
            self.assertNotEqual(cod, 0)
            self.assertEqual(list(fora.iterdir()), [])
            fora2 = home / "fora2.md"
            fora2.write_text("meu\n", encoding="utf-8")
            (claude / "local").unlink()
            (claude / "local").mkdir()
            os.symlink(fora2, claude / "local" / "estado-maquina.md")
            cod, _ = rodar_main(["--atualizar"], claude, home)
            self.assertNotEqual(cod, 0)
            self.assertEqual(fora2.read_text(encoding="utf-8"), "meu\n")

    def test_retrato_anterior_corrompido_ou_malicioso_e_ignorado(self):
        with casa_falsa() as (home, claude):
            (claude / "local").mkdir()
            for lixo in ("não é json", "[]", '{"servicos": "x"}', '{"servicos": [1, {"a": 2}], "disco": [1]}', "{" * 5000):
                (claude / "local" / "estado-maquina.json").write_text(lixo, encoding="utf-8")
                cod, saida = rodar_main(["--atualizar"], claude, home)
                self.assertEqual(cod, 0, lixo[:30])
                self.assertIn("# Estado da máquina", (claude / "local" / "estado-maquina.md").read_text(encoding="utf-8"))

    def test_tudo_falhando_ainda_grava_um_estado_valido(self):
        with casa_falsa() as (home, claude):
            cod, _ = rodar_main(["--atualizar"], claude, home, resp={})
            self.assertEqual(cod, 0)
            t = (claude / "local" / "estado-maquina.md").read_text(encoding="utf-8")
            self.assertIn("não coletado", t)

    def test_nenhum_agendamento_e_instalado(self):
        with casa_falsa() as (home, claude):
            ex = falso(LINUX)
            buf = io.StringIO()
            with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home), "CLAUDE_CONFIG_DIR": str(claude)}), \
                    redirect_stdout(buf):
                co.main(["--atualizar"], executar=ex, sistema="Linux", agora=AGORA, os_texto="x", python="3.12.4")
            for c in ex.chamadas:
                if c[0] == "crontab":
                    self.assertEqual(c, ["crontab", "-l"])


class TestComoProcesso(unittest.TestCase):
    """O script de verdade, HOME falso e PATH vazio: nenhum comando do sistema roda; tudo degrada sem erro."""

    def rodar(self, home, *args):
        vazio = home / "bin-vazio"
        vazio.mkdir(exist_ok=True)
        return subprocess.run([sys.executable, "-X", "utf8", str(KIT / "coletar.py"), *args], capture_output=True, text=True,
                              encoding="utf-8", timeout=30, cwd=str(home), env=env_falso(home, PATH=str(vazio)))

    def test_path_vazio_nao_quebra_e_grava(self):
        with casa_falsa() as (home, claude):
            r = self.rodar(home, "--atualizar")
            self.assertEqual(r.returncode, 0, r.stderr[-400:])
            self.assertNotIn("Traceback", r.stderr)
            t = (claude / "local" / "estado-maquina.md").read_text(encoding="utf-8")
            self.assertIn("não coletado", t)
            self.assertIn("python", t)

    def test_sem_argumentos_nao_grava(self):
        with casa_falsa() as (home, claude):
            antes = hash_arvore(claude)
            r = self.rodar(home)
            self.assertEqual(r.returncode, 0, r.stderr[-400:])
            self.assertEqual(hash_arvore(claude), antes)

    def test_login_e_dominio_do_ambiente_nao_vazam(self):
        with casa_falsa() as (home, claude):
            vazio = home / "bin-vazio"
            vazio.mkdir()
            env = env_falso(home, PATH=str(vazio), USERNAME="12345678901", USER="12345678901", USERDOMAIN="EMPRESA-CORP")
            r = subprocess.run([sys.executable, "-X", "utf8", str(KIT / "coletar.py"), "--atualizar"], capture_output=True,
                               text=True, encoding="utf-8", timeout=30, cwd=str(home), env=env)
            tudo = r.stdout + (claude / "local" / "estado-maquina.md").read_text(encoding="utf-8") + \
                (claude / "local" / "estado-maquina.json").read_text(encoding="utf-8")
            for ruim in ("12345678901", "EMPRESA-CORP"):
                self.assertNotIn(ruim, tudo)


class TestProgramaPorCaminhoSeguro(unittest.TestCase):
    """Rodada 3: no Windows os programas do sistema vao por caminho completo e git/claude nunca saem da pasta atual."""

    ENV = {"SystemRoot": "C:\\Windows"}

    def test_programas_do_sistema_vao_pelo_caminho_completo_no_windows(self):
        esperado = {"netstat": "C:\\Windows\\System32\\netstat.exe", "sc": "C:\\Windows\\System32\\sc.exe",
                    "schtasks": "C:\\Windows\\System32\\schtasks.exe",
                    "powershell": "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"}
        for nome, caminho in esperado.items():
            self.assertEqual(pf.resolver_programa(nome, "Windows", env=self.ENV), caminho, nome)

    def test_systemroot_vem_do_ambiente_e_tem_valor_padrao(self):
        self.assertEqual(pf.resolver_programa("netstat", "Windows", env={"SystemRoot": "D:\\WIN"}),
                         "D:\\WIN\\System32\\netstat.exe")
        self.assertEqual(pf.resolver_programa("netstat", "Windows", env={}), "C:\\Windows\\System32\\netstat.exe")

    def plantar(self, pasta, nomes):
        for n in nomes:
            (Path(pasta) / n).write_text("@echo plantado\n", encoding="utf-8")

    def test_git_e_claude_nunca_resolvem_na_pasta_atual(self):
        with tempfile.TemporaryDirectory() as d:
            self.plantar(d, ["git.bat", "git.cmd", "git.exe", "claude.cmd", "netstat.cmd", "netstat.bat"])
            for path in ("", ".", os.pathsep + ".", os.pathsep.join(["", ".", "relativa"]), d, os.pathsep.join([".", d])):
                env = dict(self.ENV, PATH=path)
                for nome in ("git", "claude"):
                    self.assertIsNone(pf.resolver_programa(nome, "Windows", env=env, cwd=d), (nome, path))
                    self.assertIsNone(pf.resolver_programa(nome, "Linux", env=env, cwd=d), (nome, path))
                self.assertEqual(pf.resolver_programa("netstat", "Windows", env=env, cwd=d),
                                 "C:\\Windows\\System32\\netstat.exe")

    def test_git_acha_no_path_absoluto_que_nao_e_a_pasta_atual(self):
        with tempfile.TemporaryDirectory() as atual, tempfile.TemporaryDirectory() as bom:
            self.plantar(atual, ["git.bat"])
            self.plantar(bom, ["git.exe"])
            env = dict(self.ENV, PATH=os.pathsep.join([".", atual, bom]))
            self.assertEqual(pf.resolver_programa("git", "Windows", env=env, cwd=atual), os.path.join(bom, "git.exe"))

    def test_nome_com_pasta_ou_estranho_e_recusado(self):
        for nome in ("..\\git", "./git", "/bin/sh", "a b", "", "git;calc"):
            self.assertIsNone(pf.resolver_programa(nome, "Windows", env=self.ENV), nome)

    def test_executar_usa_o_caminho_completo_e_ignora_bat_plantado_na_pasta_atual(self):
        chamadas = []

        def run(args, **kw):
            chamadas.append(list(args))
            return mock.Mock(returncode=0, stdout=b"ok")

        with tempfile.TemporaryDirectory() as d:
            self.plantar(d, ["netstat.cmd", "netstat.bat", "sc.bat", "schtasks.cmd", "powershell.bat", "git.bat"])
            antes = os.getcwd()
            os.chdir(d)
            try:
                with mock.patch.dict(os.environ, {"SystemRoot": "C:\\Windows", "PATH": os.pathsep.join(["", "."])}), \
                        mock.patch.object(pf.subprocess, "run", side_effect=run), mock.patch.object(pf, "_oem", return_value="cp850"):
                    ex = co.executar_de(sistema="Windows")
                    for args in (["netstat", "-ano", "-p", "TCP"], ["sc", "query"], ["schtasks", "/query"],
                                 ["powershell", "-NoProfile", "-Command", "x"]):
                        self.assertEqual(ex(args), "ok")
                    self.assertIsNone(ex(["git", "--version"]))  # nao resolve na pasta atual: nem chega a rodar
            finally:
                os.chdir(antes)
        self.assertEqual(len(chamadas), 4)
        for c in chamadas:
            self.assertTrue(c[0].startswith("C:\\Windows\\System32\\"), c)
            self.assertTrue(c[0].lower().endswith(".exe"), c)

    def test_fonte_nao_usa_shutil_which_na_resolucao(self):
        for nome in ("coletar.py", "perfil.py"):
            texto = (KIT / nome).read_text(encoding="utf-8")
            codigo = "\n".join(l for l in texto.splitlines() if not l.lstrip().startswith("#"))
            self.assertNotIn("shutil.which(", codigo, nome)


class TestFonte(unittest.TestCase):
    def test_sem_cim_wmi_platform_shell_nem_escrita_de_agendamento(self):
        fonte = (KIT / "coletar.py").read_text(encoding="utf-8")
        for ruim in ("Get-Cim", "Get-Wmi", "Win32_", "wmic", "platform.", "import platform", "getpass", "shell=True",
                     "crontab -e", "crontab -", "/create", "systemctl enable", "os.system(", "/proc/", "printenv",
                     "environ.items", "tasklist"):
            if ruim == "crontab -":
                self.assertNotRegex(fonte, r"crontab[\"', ]+-(?!l\b)", ruim)
            else:
                self.assertNotIn(ruim, fonte, ruim)
        usos = re.findall(r"os\.environ[^\n]*", fonte)
        self.assertTrue(all("CLAUDE_CONFIG_DIR" in u for u in usos), usos)


if __name__ == "__main__":
    unittest.main()
