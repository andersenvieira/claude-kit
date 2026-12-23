"""Testes do preparador guiado (preparar.py, preparar.sh) usando apenas HOME falso."""
import base64
import contextlib
import io
import os
import shutil
import stat
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import preparar
from testes.ajuda import RAIZ, casa_falsa, env_falso, hash_arvore, rodar
from testes.test_pacote import SIMULA_WINDOWS

PREPARAR_PY = RAIZ / "preparar.py"
PREPARAR_SH = RAIZ / "preparar.sh"


def _chave_ssh_valida(comentario="chave-teste-1"):
    material = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + (b"K" * 32)
    b64 = base64.b64encode(material).decode("ascii")
    return f"ssh-ed25519 {b64}" + (f" {comentario}" if comentario else "")


class TestPrepararSimulacaoEPortabilidade(unittest.TestCase):
    def test_simulacao_padrao_nao_altera_home_falso(self):
        with casa_falsa() as (home, _):
            antes = hash_arvore(home)
            r = rodar(PREPARAR_PY, "--nao-interativo", home=home)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("SIMULAÇÃO", r.stdout)
            self.assertEqual(hash_arvore(home), antes)

    def test_simulacao_windows_sem_recursos_posix_e_sem_traceback(self):
        with casa_falsa() as (home, _):
            vazio = home / "bin-vazio"
            vazio.mkdir()
            args = [
                "--nao-interativo",
                "--modulos",
                "prerequisitos,claude,agy,remoto,tailscale,backup,contas",
            ]
            trecho = SIMULA_WINDOWS.replace(
                "sys.argv = [sys.argv[1]]",
                f"sys.argv = [sys.argv[1]] + {args!r}",
            )
            cmd = [sys.executable, "-X", "utf8", "-c", trecho, str(PREPARAR_PY)]
            r = subprocess.run(
                cmd,
                input="",
                capture_output=True,
                text=True,
                timeout=30,
                cwd=str(home),
                env=env_falso(home, PATH=str(vazio)),
                encoding="utf-8",
            )
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("Sistema: Windows", r.stdout)
            self.assertIn("irm https://claude.ai/install.ps1 | iex", r.stdout)
            self.assertIn("irm https://antigravity.google/cli/install.ps1 | iex", r.stdout)
            self.assertIn("[remoto] Windows detectado", r.stdout)
            self.assertIn("winget install --id Tailscale.Tailscale", r.stdout)

    def test_bloqueio_nao_interativo_sem_flags_de_confirmacao(self):
        with casa_falsa() as (home, _):
            antes = hash_arvore(home)
            r1 = rodar(PREPARAR_PY, "--aplicar", "--nao-interativo", "--modulos", "claude", home=home)
            self.assertEqual(r1.returncode, 2)
            self.assertIn("--aceitar-externos", r1.stdout)

            r2 = rodar(PREPARAR_PY, "--aplicar", "--nao-interativo", "--modulos", "remoto", home=home)
            self.assertEqual(r2.returncode, 2)
            self.assertIn("--aceitar-sudo", r2.stdout)

            r3 = rodar(
                PREPARAR_PY,
                "--aplicar",
                "--nao-interativo",
                "--aceitar-externos",
                "--modulos",
                "backup",
                home=home,
            )
            self.assertEqual(r3.returncode, 2)
            self.assertIn("--aceitar-sudo", r3.stdout)
            self.assertEqual(hash_arvore(home), antes)

    def test_redirect_nao_https_recusado(self):
        handler = preparar._SomenteHttpsRedirectHandler()
        req = preparar.urllib.request.Request("https://claude.ai/install.sh")
        with self.assertRaises(preparar.ErroPreparo):
            handler.redirect_request(req, None, 302, "Found", {}, "http://inseguro.local/x.sh")


class TestPrepararRemotoESeguranca(unittest.TestCase):
    def test_validacao_usuario_remoto_e_dono(self):
        self.assertEqual(preparar.validar_usuario("remoto"), "remoto")
        self.assertEqual(preparar.validar_usuario("operador_1"), "operador_1")
        for ruim in ("root", "sudo", "admin", "wheel", "a", "UserMaiusculo", "remoto;id", "remoto nome", "-remoto"):
            with self.subTest(usuario=ruim):
                with self.assertRaises(preparar.ErroPreparo):
                    preparar.validar_usuario(ruim)

        with self.assertRaises(preparar.ErroPreparo):
            preparar.gerar_wrapper_remoto("remoto", "remoto")
        with self.assertRaises(preparar.ErroPreparo):
            preparar.gerar_sudoers_remoto("remoto", "root")
        for caminho_ruim in ("agy", "bin/agy", "/usr/../bin/agy", "/tmp/agy;id"):
            with self.assertRaises(preparar.ErroPreparo):
                preparar.gerar_wrapper_remoto("remoto", "dono_maq", caminho_agy=caminho_ruim)

    def test_validacao_estrita_chave_ssh_e_arquivo(self):
        chave_ok = _chave_ssh_valida()
        self.assertEqual(preparar.validar_chave_ssh(chave_ok), chave_ok)

        invalidas = [
            "",
            f"{chave_ok}\nssh-ed25519 AAAA",
            f"{chave_ok}\r",
            'command="/bin/sh" ' + chave_ok,
            "ssh-ed25519 nao_e_base64!!! ok",
            "ssh-ed25519 " + base64.b64encode(b"curta").decode("ascii"),
            f"{chave_ok} comentario;id",
            f"{chave_ok} " + ("a" * 4100),
        ]
        for ruim in invalidas:
            with self.subTest(chave=ruim[:30]):
                with self.assertRaises(preparar.ErroPreparo):
                    preparar.validar_chave_ssh(ruim)

        with casa_falsa() as (home, _):
            arq_ok = home / "chave.pub"
            arq_ok.write_text(chave_ok + "\n", encoding="utf-8")
            self.assertEqual(preparar.ler_chave_ssh_arquivo(arq_ok), chave_ok)

            arq_link = home / "link.pub"
            try:
                arq_link.symlink_to(arq_ok)
            except OSError:
                self.skipTest("symlink indisponível")
            with self.assertRaises(preparar.ErroPreparo):
                preparar.ler_chave_ssh_arquivo(arq_link)

            arq_grande = home / "grande.pub"
            arq_grande.write_text("A" * 5000, encoding="utf-8")
            with self.assertRaises(preparar.ErroPreparo):
                preparar.ler_chave_ssh_arquivo(arq_grande)

    def test_wrapper_e_sudoers_sem_nopasswd_all_e_sem_home(self):
        wrapper = preparar.gerar_wrapper_remoto("remoto", "dono_maq", caminho_agy="/usr/local/bin/agy")
        self.assertIn("#!/bin/sh", wrapper)
        self.assertIn('AGY_BIN="/usr/local/bin/agy"', wrapper)
        self.assertIn('-p "${PROMPT}" --output-format text', wrapper)
        self.assertNotIn("eval ", wrapper)
        self.assertNotIn("sh -c", wrapper)
        self.assertNotIn("command -v", wrapper)
        self.assertNotIn("${HOME}", wrapper)

        sudoers = preparar.gerar_sudoers_remoto("remoto", "dono_maq")
        self.assertIn("remoto ALL=(dono_maq) NOPASSWD: /usr/local/sbin/remoto-agy", sudoers)
        self.assertNotIn("NOPASSWD: ALL", sudoers)
        self.assertNotIn("ALL=(ALL)", sudoers)

        for ruim in (
            "remoto ALL=(ALL) NOPASSWD: ALL\n",
            "remoto ALL=(dono_maq) NOPASSWD: /bin/bash\n",
            "remoto ALL=(dono_maq) NOPASSWD: /usr/local/sbin/remoto-agy\noutro ALL=(dono_maq) ALL\n",
            "#includedir /tmp/etc\nremoto ALL=(dono_maq) NOPASSWD: /usr/local/sbin/remoto-agy\n",
        ):
            with self.assertRaises(preparar.ErroPreparo):
                preparar.validar_sudoers_texto(ruim, "remoto", "dono_maq")

    def test_aplicar_remoto_visudo_sucesso_precheck_e_rollback(self):
        with casa_falsa() as (home, _):
            chave = _chave_ssh_valida()
            changelog = home / "docs" / "CHANGELOG_INFRA.md"
            chamadas = []

            def exec_ok(cmd, entrada=None, timeout=120):
                chamadas.append(list(cmd))
                if cmd[:2] == ["id", "-u"]:
                    return SimpleNamespace(returncode=1, stdout="", stderr="no such user")
                if cmd[:3] == ["sudo", "test", "-L"] or cmd[:3] == ["sudo", "test", "-e"]:
                    return SimpleNamespace(returncode=1, stdout="", stderr="")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            res = preparar.aplicar_remoto_linux(
                "remoto",
                "dono_maq",
                chave,
                aplicar=True,
                executor=exec_ok,
                caminho_changelog=changelog,
                caminho_agy="/usr/local/bin/agy",
            )
            self.assertTrue(res["aplicado"])
            visudos = [c for c in chamadas if len(c) >= 3 and c[1] == "visudo" and c[2] == "-cf"]
            self.assertEqual(len(visudos), 2)
            idx_pre = chamadas.index(visudos[0])
            idx_add = next(i for i, c in enumerate(chamadas) if "adduser" in c)
            self.assertLess(idx_pre, idx_add, "visudo pré-validação deve ocorrer antes de adduser")
            self.assertTrue(changelog.is_file())
            txt_log = changelog.read_text(encoding="utf-8")
            self.assertIn("sudo rm -f /etc/sudoers.d/remoto /usr/local/sbin/remoto-agy", txt_log)

            # Falha na pós-validação visudo -cf deve desfazer arquivos + conta criada
            chamadas_falha = []

            def exec_falha_pos(cmd, entrada=None, timeout=120):
                chamadas_falha.append(list(cmd))
                if cmd[:2] == ["id", "-u"]:
                    return SimpleNamespace(returncode=1, stdout="", stderr="no such user")
                if cmd[:3] == ["sudo", "test", "-L"] or cmd[:3] == ["sudo", "test", "-e"]:
                    return SimpleNamespace(returncode=1, stdout="", stderr="")
                if cmd == ["sudo", "visudo", "-cf", "/etc/sudoers.d/remoto"]:
                    return SimpleNamespace(returncode=1, stdout="", stderr="syntax error")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            changelog_falha = home / "docs" / "CHANGELOG_FALHA.md"
            with self.assertRaises(preparar.ErroPreparo):
                preparar.aplicar_remoto_linux(
                    "remoto",
                    "dono_maq",
                    chave,
                    aplicar=True,
                    executor=exec_falha_pos,
                    caminho_changelog=changelog_falha,
                    caminho_agy="/usr/local/bin/agy",
                )
            self.assertIn(["sudo", "rm", "-f", "/etc/sudoers.d/remoto"], chamadas_falha)
            self.assertIn(["sudo", "rm", "-f", "/usr/local/sbin/remoto-agy"], chamadas_falha)
            self.assertIn(["sudo", "userdel", "-r", "remoto"], chamadas_falha)
            self.assertFalse(changelog_falha.exists())

    def test_aplicar_remoto_bloqueia_conta_privilegiada_e_symlink(self):
        with casa_falsa() as (home, _):
            chave = _chave_ssh_valida()
            changelog = home / "docs" / "CHANGELOG_BLOQ.md"

            def exec_uid_baixo(cmd, entrada=None, timeout=120):
                if cmd[:2] == ["id", "-u"]:
                    return SimpleNamespace(returncode=0, stdout="110\n", stderr="")
                return SimpleNamespace(returncode=1, stdout="", stderr="")

            with self.assertRaises(preparar.ErroPreparo):
                preparar.aplicar_remoto_linux(
                    "operador_sys",
                    "dono_maq",
                    chave,
                    aplicar=True,
                    executor=exec_uid_baixo,
                    caminho_changelog=changelog,
                    caminho_agy="/usr/local/bin/agy",
                )

            def exec_grupo_docker(cmd, entrada=None, timeout=120):
                if cmd[:2] == ["id", "-u"]:
                    return SimpleNamespace(returncode=0, stdout="1005\n", stderr="")
                if cmd[:2] == ["id", "-Gn"]:
                    return SimpleNamespace(returncode=0, stdout="operador_x docker\n", stderr="")
                return SimpleNamespace(returncode=1, stdout="", stderr="")

            with self.assertRaises(preparar.ErroPreparo):
                preparar.aplicar_remoto_linux(
                    "operador_x",
                    "dono_maq",
                    chave,
                    aplicar=True,
                    executor=exec_grupo_docker,
                    caminho_changelog=changelog,
                    caminho_agy="/usr/local/bin/agy",
                )

            def exec_symlink(cmd, entrada=None, timeout=120):
                if cmd[:2] == ["id", "-u"]:
                    return SimpleNamespace(returncode=0, stdout="1005\n", stderr="")
                if cmd[:2] == ["id", "-Gn"]:
                    return SimpleNamespace(returncode=0, stdout="operador_x users\n", stderr="")
                if cmd[:3] == ["sudo", "test", "-L"] and cmd[3].endswith("/.ssh"):
                    return SimpleNamespace(returncode=0, stdout="", stderr="")
                return SimpleNamespace(returncode=1, stdout="", stderr="")

            with self.assertRaises(preparar.ErroPreparo):
                preparar.aplicar_remoto_linux(
                    "operador_x",
                    "dono_maq",
                    chave,
                    aplicar=True,
                    executor=exec_symlink,
                    caminho_changelog=changelog,
                    caminho_agy="/usr/local/bin/agy",
                )


class TestPrepararKitGeminiEContas(unittest.TestCase):
    def test_aplicar_kit_e_espelho_gemini_em_home_falso(self):
        with casa_falsa() as (home, claude):
            r = rodar(PREPARAR_PY, "--aplicar", "--nao-interativo", "--modulos", "kit,gemini", home=home)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            versao_esperada = (RAIZ / "VERSAO").read_text(encoding="utf-8").strip()
            self.assertEqual((claude / "kit-versao").read_text(encoding="utf-8").strip(), versao_esperada)

            espelho = home / ".gemini" / "config" / "rules" / preparar.NOME_REGRA_GEMINI
            self.assertTrue(espelho.is_file())
            self.assertIn("CLAUDE.md", espelho.read_text(encoding="utf-8"))

            espelho.write_text("# modificado pelo dono\n", encoding="utf-8")
            r2 = rodar(PREPARAR_PY, "--aplicar", "--nao-interativo", "--modulos", "gemini", home=home)
            self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
            baks = list(espelho.parent.glob(preparar.NOME_REGRA_GEMINI + ".bak-*"))
            self.assertEqual(len(baks), 1)
            self.assertIn("# modificado pelo dono", baks[0].read_text(encoding="utf-8"))

            link_espelho = home / "gem-link" / "config" / "rules"
            link_espelho.parent.mkdir(parents=True, exist_ok=True)
            try:
                link_espelho.symlink_to(home)
            except OSError:
                self.skipTest("symlink indisponível")
            with self.assertRaises(preparar.ErroPreparo):
                preparar.preparar_espelho_gemini(home / "gem-link", claude, aplicar=True)

    def test_checar_contas_oculta_segredos_e_nao_usa_show_token(self):
        token_fake = "ghp_" + "X" * 24
        email_fake = "conta" + "@exemplo" + ".local"
        ip_fake = "10." + "20.30.40"
        chamadas = []

        def exec_contas(cmd, entrada=None, timeout=120):
            chamadas.append(list(cmd))
            if cmd[:3] == ["gh", "auth", "status"]:
                return SimpleNamespace(
                    returncode=0,
                    stdout=f"github.com\n  Logged in account dev\n  Token: {token_fake}\n  mail {email_fake}\n",
                    stderr=f"Host {ip_fake}\n",
                )
            if cmd[:2] == ["rclone", "listremotes"]:
                return SimpleNamespace(
                    returncode=0,
                    stdout="gdrive-empresa:\nsecret-cofre:\nsenha=abc123\n",
                    stderr="",
                )
            return SimpleNamespace(returncode=1, stdout="", stderr="")

        rel = preparar.checar_contas(executor=exec_contas, sistema="Linux")
        for cmd in chamadas:
            self.assertNotIn("--show-token", cmd)
        self.assertNotIn(token_fake, rel["gh"])
        self.assertNotIn(email_fake, rel["gh"])
        self.assertNotIn(ip_fake, rel["gh"])
        self.assertIn("[omitido]", rel["gh"])
        self.assertIn("Logged in account dev", rel["gh"])
        self.assertIn("gdrive-empresa:", rel["rclone"])
        self.assertNotIn("abc123", rel["rclone"])


class TestPrepararBeta7MenuELogins(unittest.TestCase):
    def test_verificar_binario_saude_detecta_pclmul_e_sucesso(self):
        def exec_ok(cmd, entrada=None, timeout=120):
            return SimpleNamespace(returncode=0, stdout="1.6.1\n", stderr="")

        ok = preparar.verificar_binario_saude("agy", "/usr/local/bin/agy", executor=exec_ok)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["versao"], "1.6.1")

        def exec_pclmul(cmd, entrada=None, timeout=120):
            return SimpleNamespace(
                returncode=132,
                stdout="",
                stderr="FATAL ERROR: This binary was compiled with pclmul enabled (go/sigill-fail-fast)\n",
            )

        falha = preparar.verificar_binario_saude("agy", "/usr/local/bin/agy", executor=exec_pclmul)
        self.assertFalse(falha["ok"])
        self.assertIn("pclmul", falha["diagnostico"])
        self.assertIn("x86-64-v3", falha["diagnostico"])

    def test_resolver_binario_local_fora_do_path_e_recusa_symlink(self):
        with casa_falsa() as (home, _):
            local_bin = home / ".local" / "bin"
            local_bin.mkdir(parents=True)
            bin_claude = local_bin / "claude"
            bin_claude.write_text("#!/bin/sh\necho claude\n", encoding="utf-8")
            os.chmod(bin_claude, 0o755)

            vazio = home / "vazio"
            vazio.mkdir()
            with mock.patch.dict(os.environ, {"PATH": str(vazio)}):
                achado, fora = preparar._resolver_binario_local("claude", sistema="Linux", home=home)
                self.assertEqual(achado, str(bin_claude))
                self.assertTrue(fora)

                bin_link = local_bin / "agy"
                try:
                    bin_link.symlink_to(bin_claude)
                except OSError:
                    self.skipTest("symlink indisponível")
                rec_agy, _ = preparar._resolver_binario_local("agy", sistema="Linux", home=home)
                self.assertIsNone(rec_agy)

    def test_garantir_path_local_bin_simulacao_aplicacao_idempotencia_e_symlink(self):
        with casa_falsa() as (home, _):
            bashrc = home / ".bashrc"
            bashrc.write_text("# inicial\nexport LANG=pt_BR.UTF-8\n", encoding="utf-8")
            os.chmod(bashrc, 0o600)
            vazio = home / "vazio"
            vazio.mkdir()

            with mock.patch.dict(os.environ, {"PATH": str(vazio)}):
                antes = hash_arvore(home)
                sim = preparar.garantir_path_local_bin(aplicar=False, sistema="Linux", home=home)
                self.assertFalse(sim["aplicado"])
                self.assertIn(str(bashrc), sim["arquivos"])
                self.assertEqual(hash_arvore(home), antes)

                ap1 = preparar.garantir_path_local_bin(aplicar=True, sistema="Linux", home=home)
                self.assertTrue(ap1["aplicado"])
                self.assertEqual(len(ap1["backups"]), 1)
                bak_arq = home / (".bashrc.bak-" + ap1["backups"][0].split(".bak-")[1])
                self.assertTrue(bak_arq.is_file())
                self.assertEqual(stat.S_IMODE(bak_arq.stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(bashrc.stat().st_mode), 0o600)
                txt = bashrc.read_text(encoding="utf-8")
                self.assertIn(preparar.LINHA_PATH_LOCAL_BIN, txt)
                self.assertTrue(preparar._path_local_bin_ativo(home=home))

                ap2 = preparar.garantir_path_local_bin(aplicar=True, sistema="Linux", home=home)
                self.assertFalse(ap2["aplicado"])
                self.assertEqual(bashrc.read_text(encoding="utf-8").count(preparar.LINHA_PATH_LOCAL_BIN), 1)

            link_home = home / "link-bashrc"
            link_home.mkdir()
            alvo_real = home / "real.txt"
            alvo_real.write_text("x", encoding="utf-8")
            try:
                (link_home / ".bashrc").symlink_to(alvo_real)
            except OSError:
                self.skipTest("symlink indisponível")
            with self.assertRaises(preparar.ErroPreparo):
                preparar.garantir_path_local_bin(aplicar=True, sistema="Linux", home=link_home)

    def test_instalar_atalho_curto_e_anti_symlink(self):
        with casa_falsa() as (home, _):
            antes = hash_arvore(home)
            sim = preparar.instalar_atalho_curto(aplicar=False, sistema="Linux", home=home, repo=RAIZ)
            self.assertFalse(sim["aplicado"])
            self.assertEqual(hash_arvore(home), antes)

            res = preparar.instalar_atalho_curto(aplicar=True, sistema="Linux", home=home, repo=RAIZ)
            self.assertTrue(res["aplicado"])
            atalho = home / ".local" / "bin" / "kit-preparar"
            self.assertTrue(atalho.is_file())
            self.assertEqual(stat.S_IMODE(atalho.stat().st_mode), 0o755)
            self.assertIn("preparar.py", atalho.read_text(encoding="utf-8"))

            home_link = home / "home-link"
            (home_link / ".local").mkdir(parents=True)
            try:
                (home_link / ".local" / "bin").symlink_to(home)
            except OSError:
                self.skipTest("symlink indisponível")
            with self.assertRaises(preparar.ErroPreparo):
                preparar.instalar_atalho_curto(aplicar=True, sistema="Linux", home=home_link, repo=RAIZ)

            repo_exclam = home / "repo!exclam"
            repo_exclam.mkdir()
            (repo_exclam / "preparar.py").write_text("# test\n", encoding="utf-8")
            with self.assertRaises(preparar.ErroPreparo):
                preparar.instalar_atalho_curto(aplicar=False, sistema="Windows", home=home, repo=repo_exclam)

    def test_executar_modulo_backup_imprime_resumo_pos_instalacao(self):
        def fake_resolver(nome, sistema=None):
            return None if nome in ("rclone", "rsync") else f"/usr/bin/{nome}"

        def exec_apt(cmd, entrada=None, timeout=120):
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        buf = io.StringIO()
        with mock.patch.object(preparar._perfil, "resolver_programa", side_effect=fake_resolver):
            with contextlib.redirect_stdout(buf):
                res = preparar.executar_modulo_backup(aplicar=True, sistema="Linux", executor=exec_apt)
        self.assertTrue(res["aplicado"])
        self.assertIn("[backup] Instalado/conferido: rclone", buf.getvalue())

    def test_assistente_logins_ssh_guiado_pula_agy_pclmul_e_nao_vaza_segredos(self):
        with casa_falsa() as (home, claude):
            local_bin = home / ".local" / "bin"
            local_bin.mkdir(parents=True)
            for nome in ("claude", "agy"):
                arq = local_bin / nome
                arq.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
                os.chmod(arq, 0o755)

            segredo = "ghp_" + "SecretToken987654321"
            (claude / ".credentials.json").write_text(f'{{"token":"{segredo}"}}\n', encoding="utf-8")
            gemini = home / ".gemini"

            def fake_resolver(nome, sistema=None):
                if nome == "tailscale":
                    return "/usr/bin/tailscale"
                if nome == "sudo":
                    return "/usr/bin/sudo"
                return None

            def exec_status(cmd, entrada=None, timeout=120):
                prog = os.path.basename(cmd[0])
                if prog == "agy" and cmd[1:] == ["--version"]:
                    return SimpleNamespace(returncode=132, stdout="", stderr="pclmul missing")
                if prog == "claude" and cmd[1:] == ["--version"]:
                    return SimpleNamespace(returncode=0, stdout="2.1.352\n", stderr="")
                if prog == "tailscale" and cmd[1:] == ["--version"]:
                    return SimpleNamespace(returncode=0, stdout="1.106.6\n", stderr="")
                if prog == "tailscale" and cmd[1:] == ["status"]:
                    return SimpleNamespace(returncode=1, stdout="Logged out.\n", stderr="")
                return SimpleNamespace(returncode=1, stdout="", stderr="")

            rodados = []

            def exec_interativo(cmd):
                rodados.append(list(cmd))
                return SimpleNamespace(returncode=0)

            respostas = iter(["", "s"])  # ENTER para claude; agy pulado por pclmul; 's' para sudo tailscale up
            buf = io.StringIO()
            with mock.patch.object(preparar._perfil, "resolver_programa", side_effect=fake_resolver):
                with contextlib.redirect_stdout(buf):
                    res = preparar.assistente_logins_ssh(
                        claude,
                        gemini,
                        sistema="Linux",
                        executor_interativo=exec_interativo,
                        executor_status=exec_status,
                        entrada_fn=lambda _: next(respostas, "q"),
                        home=home,
                    )
            self.assertFalse(res["interrompido"])
            self.assertIn([str(local_bin / "claude")], rodados)
            self.assertIn(["sudo", "/usr/bin/tailscale", "up"], rodados)
            self.assertFalse(any("agy" in os.path.basename(c[0]) for c in rodados))
            saida = buf.getvalue()
            self.assertIn("pclmul", saida)
            self.assertNotIn(segredo, saida)

    def test_menu_interativo_fallback_diagnostico_simulacao_e_sair_nao_altera_home(self):
        with casa_falsa() as (home, claude):
            antes = hash_arvore(home)
            args = SimpleNamespace(
                destino_claude=str(claude),
                destino_gemini=str(home / ".gemini"),
                modulos=None,
                nao_interativo=False,
                aplicar=False,
                canal="v4",
                usuario_remoto="remoto",
                usuario_dono=None,
                caminho_agy=None,
                chave_remota_arquivo=None,
                arquivo_changelog=None,
                forcar=False,
                aceitar_externos=False,
                aceitar_sudo=False,
            )
            entradas = iter(["4", "", "6", "", "0"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = preparar.menu_interativo(
                    args,
                    destino_claude=claude,
                    destino_gemini=home / ".gemini",
                    entrada_fn=lambda _: next(entradas, "0"),
                    home=home,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(hash_arvore(home), antes)
            saida = buf.getvalue()
            self.assertIn("Preparador Kit v4 — Menu Principal", saida)
            self.assertIn("Pré-requisitos e estado atual", saida)
            self.assertIn("Simulação concluída", saida)

    def test_assistente_logins_agy_saudavel_e_limpeza_trace_tailscale(self):
        limpa = preparar._limpar_saida_instalador("+ sudo apt-get update\n++ echo x\nInstallation complete!\n", "tailscale")
        self.assertEqual(limpa, ["Installation complete!"])
        so_trace = preparar._limpar_saida_instalador("+ cmd1\n+ cmd2\n", "tailscale")
        self.assertEqual(so_trace, ["+ cmd1", "+ cmd2"])

        with casa_falsa() as (home, claude):
            local_bin = home / ".local" / "bin"
            local_bin.mkdir(parents=True)
            agy_bin = local_bin / "agy"
            agy_bin.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            os.chmod(agy_bin, 0o755)
            rodados = []

            def exec_status(cmd, entrada=None, timeout=120):
                if cmd[1:] == ["--version"]:
                    return SimpleNamespace(returncode=0, stdout="1.6.1\n", stderr="")
                return SimpleNamespace(returncode=1, stdout="", stderr="")

            with mock.patch.object(preparar._perfil, "resolver_programa", return_value=None):
                res = preparar.assistente_logins_ssh(
                    claude,
                    home / ".gemini",
                    sistema="Linux",
                    executor_interativo=lambda cmd: rodados.append(list(cmd)) or SimpleNamespace(returncode=0),
                    executor_status=exec_status,
                    entrada_fn=lambda _: "",
                    home=home,
                )
            self.assertFalse(res["interrompido"])
            self.assertEqual(rodados, [[str(agy_bin), "login", "--no-browser"]])

    def test_erros_download_utf8_powershell_e_smoke_agy(self):
        with casa_falsa() as (home, _):
            arq = home / "bin.sh"

            class _RespBin:
                def __init__(self, url, dados):
                    self._url = url
                    self._dados = dados

                def geturl(self):
                    return self._url

                def read(self, n=-1):
                    return self._dados

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            opener_fake = SimpleNamespace(open=lambda req, timeout=60: _RespBin("https://claude.ai/install.sh", b"\xff\xfe\xfa"))
            with mock.patch.object(preparar._perfil, "resolver_programa", return_value=None):
                with mock.patch.object(preparar.urllib.request, "build_opener", return_value=opener_fake):
                    with self.assertRaises(preparar.ErroPreparo):
                        preparar._baixar_script_https("https://claude.ai/install.sh", arq)

            with mock.patch.object(preparar._perfil, "resolver_programa", return_value=None):
                with self.assertRaises(preparar.ErroPreparo) as ctx_ps:
                    preparar.executar_instalador_oficial(
                        "claude",
                        preparar.URLS_OFICIAIS["claude_posix"],
                        preparar.URLS_OFICIAIS["claude_windows"],
                        aplicar=True,
                        sistema="Windows",
                        executor=lambda cmd, entrada=None, timeout=120: SimpleNamespace(returncode=0, stdout="", stderr=""),
                    )
                self.assertIn("PowerShell", str(ctx_ps.exception))

            with mock.patch.object(preparar._perfil, "resolver_programa", side_effect=lambda n, sistema=None: "/bin/bash" if n == "bash" else None):
                with mock.patch.object(preparar, "_baixar_script_https", return_value=arq):
                    with self.assertRaises(preparar.ErroPreparo) as ctx_agy:
                        preparar.executar_instalador_oficial(
                            "agy",
                            preparar.URLS_OFICIAIS["agy_posix"],
                            preparar.URLS_OFICIAIS["agy_windows"],
                            aplicar=True,
                            sistema="Linux",
                            executor=lambda cmd, entrada=None, timeout=120: SimpleNamespace(returncode=0, stdout="ok\n", stderr=""),
                            verificador=lambda n, c: {"ok": False, "versao": None, "diagnostico": "pclmul ausente"},
                            home=home,
                        )
                    self.assertIn("pclmul", str(ctx_agy.exception))


class TestPrepararShell(unittest.TestCase):
    def test_preparar_sh_sintaxe_e_simulacao_em_home_falso(self):
        if not shutil.which("bash"):
            self.skipTest("sem bash")
        syn = subprocess.run(["bash", "-n", str(PREPARAR_SH)], capture_output=True, text=True)
        self.assertEqual(syn.returncode, 0, syn.stderr)

        with casa_falsa() as (home, _):
            antes = hash_arvore(home)
            sim = subprocess.run(
                ["bash", str(PREPARAR_SH), "--nao-interativo"],
                capture_output=True,
                text=True,
                env=env_falso(home),
                encoding="utf-8",
            )
            self.assertEqual(sim.returncode, 0, sim.stderr + sim.stdout)
            self.assertIn("SIMULAÇÃO", sim.stdout)
            self.assertEqual(hash_arvore(home), antes)

            avulso = home / "avulso"
            avulso.mkdir()
            shutil.copy2(PREPARAR_SH, avulso / "preparar.sh")
            neg = subprocess.run(
                ["bash", str(avulso / "preparar.sh")],
                capture_output=True,
                text=True,
                env=env_falso(home),
                encoding="utf-8",
            )
            self.assertNotEqual(neg.returncode, 0)
            self.assertIn("KIT_REPO_URL", neg.stderr)

            neg_espaco = subprocess.run(
                ["bash", str(avulso / "preparar.sh")],
                capture_output=True,
                text=True,
                env=env_falso(home, KIT_REPO_URL="https://exemplo.invalid/a b"),
                encoding="utf-8",
            )
            self.assertNotEqual(neg_espaco.returncode, 0)


if __name__ == "__main__":
    unittest.main()
