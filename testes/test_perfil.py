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
                      "servidor 192.168.0.10 interno", "ligado em 10.0.0.1:22", "fe80::1ff:fe23:4567:890a escuta",
                      "2001:db8::8a2e:370:7334"]:
            texto, n = pf.filtrar(linha)
            self.assertEqual(texto.strip(), "[omitido]", linha)
            self.assertEqual(n, 1)

    def test_linha_normal_passa(self):
        for linha in ["- ssh, cron", "Data: 2026-12-16", "hora 12:30:45", "versao 4.0.1", "porta 8080/local"]:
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
        return pf.coletar(sistema=so, executar=falso(respostas), home=home, usuario=kw.pop("usuario", "maria"),
                          host=kw.pop("host", "pc-da-maria"), os_texto=kw.pop("os_texto", "Debian GNU/Linux 12"), **kw)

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
        self.assertEqual((d["usuario"], d["host"], d["sistema_txt"]), ("maria", "pc-da-maria", "Debian GNU/Linux 12"))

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
            d = pf.coletar(sistema="Windows", executar=ex, home=home, usuario="maria", host="PC-MARIA",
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
                           home=home, usuario="m", host="h", os_texto="Windows")
        self.assertEqual(d["servicos"], ["Dnscache", "Zabbix Agent"])

    def test_nunca_executa_fora_da_lista(self):
        for so, resp in (("Linux", LINUX), ("Windows", WIN)):
            with casa_falsa() as (home, _):
                ex = falso(resp)
                pf.coletar(sistema=so, executar=ex, home=home, usuario="m", host="h", os_texto="x")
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
        self.assertTrue(all("CLAUDE_CONFIG_DIR" in u for u in usos), usos)

    def test_crontab_nao_vaza_conteudo(self):
        with casa_falsa() as (home, _):
            d = self.ctx("Linux", LINUX, home)
            texto = pf.montar_perfil(d, "a", "b", "c", "2026-12-16")
        self.assertNotIn("backup.sh", texto)
        self.assertNotIn("XYZ", texto)
        self.assertIn("2", texto)


class TestTexto(unittest.TestCase):
    def dados(self, home):
        return pf.coletar(sistema="Linux", executar=falso(LINUX), home=home, usuario="maria", host="pc-da-maria",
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
                          usuario="maria", host="pc-da-maria", os_texto="Debian GNU/Linux 12", hoje="2026-12-16")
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
            self.assertIn("maria", t)  # operador proposto = usuário; aprovador proposto = operador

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
