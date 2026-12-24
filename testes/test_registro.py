"""Hook registro (kit 4.1) e o evento `pedido` do projeto-citado: grava no diário o que mudou, em qual projeto
e em qual sessão, sem nunca atrapalhar a ferramenta. Nomes fictícios; HOME, diário e config falsos; git de verdade."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from testes.ajuda import HOOKS, KIT, casa_falsa, rodar

sys.path.insert(0, str(KIT))
import kit_diario  # noqa: E402

SESSAO = "11111111-2222-3333-4444-555555555555"
OUTRA = "99999999-8888-7777-6666-555555555555"
GIT = shutil.which("git")


def git(pasta, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.test", "-C", str(pasta), *args],
                   check=True, capture_output=True)


class Base(unittest.TestCase):
    def setUp(self):
        self._cm = casa_falsa()
        self.home, _ = self._cm.__enter__()
        self.dev, self.prod = self.home / "dev", self.home / "prod"
        self.dev.mkdir()
        self.prod.mkdir()
        self.fora = self.home / "fora"
        self.fora.mkdir()
        self.kitdir = self.home / "kit"
        self.cfg = self.home / "config.json"
        self.cfg.write_text(json.dumps({"dev": str(self.dev), "prod": str(self.prod), "nginx": []}))
        self.n = 0

    def tearDown(self):
        self._cm.__exit__(None, None, None)

    def projeto(self, nome="balcao", onde=None, repo=True):
        p = (onde or self.dev) / nome
        p.mkdir(parents=True)
        if repo and GIT:
            git(p, "init", "-q")
        return p

    def arquivo(self, pasta, nome="app.py", texto="x"):
        self.n += 1
        f = pasta / nome
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(texto)
        t = 1_800_000_000 + self.n  # data distinta, sem depender do relógio
        os.utime(f, (t, t))
        return f

    def hook(self, entrada, script="registro", cwd=None, **env):
        env.setdefault("KIT_CONFIG", self.cfg)
        env.setdefault("KIT_DIR", self.kitdir)
        texto = entrada if isinstance(entrada, str) else json.dumps(entrada)
        r = rodar(HOOKS / f"{script}.py", home=self.home, entrada=texto, cwd=cwd or self.fora, **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def depois(self, ferramenta, entrada, sessao=SESSAO, cwd=None, **env):
        return self.hook({"hook_event_name": "PostToolUse", "session_id": sessao, "cwd": str(cwd or self.fora),
                          "tool_name": ferramenta, "tool_input": entrada}, cwd=cwd, **env)

    def eventos(self, projeto="balcao"):
        os.environ["KIT_DIR"] = str(self.kitdir)
        try:
            return kit_diario.ler(projeto)
        finally:
            del os.environ["KIT_DIR"]

    def diario(self):
        return self.kitdir / "diario"


@unittest.skipUnless(GIT, "precisa do git")
class TestGravacao(Base):
    def test_grava_mesmo_com_a_pasta_da_sessao_fora_do_projeto(self):
        p = self.projeto()
        f = self.arquivo(p, "app/Envelope.php")
        r = self.depois("Write", {"file_path": str(f), "content": "x"})
        self.assertEqual(r.stdout, "")
        (ev,) = self.eventos()
        self.assertEqual((ev["e"], ev["s"], ev["n"], ev["a"]), ("mudou", SESSAO, 1, ["app/Envelope.php"]))
        self.assertEqual(len(ev["i"]), 8)

    def test_segunda_edicao_do_mesmo_arquivo_grava_de_novo_e_repetir_nao(self):
        p = self.projeto()
        f = self.arquivo(p)
        entrada = {"file_path": str(f), "old_string": "a", "new_string": "b"}
        self.depois("Edit", entrada)
        self.depois("Edit", entrada)  # nada mudou entre as duas chamadas
        self.assertEqual(len(self.eventos()), 1)
        self.arquivo(p, "app.py", "x mais comprido")
        self.depois("Edit", entrada)
        a, b = self.eventos()
        self.assertNotEqual(a["i"], b["i"])

    def test_notebook_usa_notebook_path(self):
        p = self.projeto()
        f = self.arquivo(p, "analise.ipynb")
        self.depois("NotebookEdit", {"notebook_path": str(f), "new_source": "x"})
        self.assertEqual(self.eventos()[0]["a"], ["analise.ipynb"])

    def test_bash_que_nao_muda_nada_nao_grava(self):
        p = self.projeto()
        self.depois("Bash", {"command": f"git -C {p} status"})
        self.depois("Bash", {"command": f"ls {p}"}, cwd=p)
        self.assertFalse(self.diario().exists(), "pasta limpa e sem registro anterior: nem cria o arquivo")
        f = self.arquivo(p, "novo.py")
        self.depois("Bash", {"command": f"touch {f}"})
        self.depois("Bash", {"command": f"cat {f}"})  # leitura: a impressão é a mesma
        self.depois("Bash", {"command": "git status"}, cwd=p)
        self.assertEqual(len(self.eventos()), 1)
        self.arquivo(p, "outro.py")
        self.depois("Bash", {"command": f"cp a {p}/outro.py"})
        self.assertEqual(self.eventos()[-1]["n"], 2)

    def test_bash_acha_o_projeto_pela_pasta_da_sessao(self):
        p = self.projeto()
        self.arquivo(p)
        self.depois("PowerShell", {"command": "Set-Content app.py x"}, cwd=p)
        self.assertEqual(len(self.eventos()), 1)

    def test_nome_de_projeto_dentro_do_nome_de_outro_nao_confunde(self):
        p, q = self.projeto("balcao"), self.projeto("balcao-novo")
        self.arquivo(q)
        self.depois("Bash", {"command": f"touch {q}/app.py"})
        self.assertEqual(self.eventos("balcao"), [])
        self.assertEqual(len(self.eventos("balcao-novo")), 1)
        self.assertTrue(p.exists())

    def test_tratamento_de_caminho_fora_de_qualquer_projeto(self):
        self.projeto()
        f = self.arquivo(self.fora, "solto.py")
        self.depois("Write", {"file_path": str(f)})
        self.depois("Edit", {"file_path": "relativo.py"})
        self.depois("Read", {"file_path": str(f)})
        self.assertFalse(self.diario().exists())

    def test_pasta_sem_git_grava_o_arquivo_do_editor_mas_nao_o_bash(self):
        p = self.projeto("simples", repo=False)
        f = self.arquivo(p, "docs/nota.md")
        self.depois("Bash", {"command": f"touch {f}"})
        self.assertFalse(self.diario().exists())
        self.depois("Edit", {"file_path": str(f)})
        (ev,) = self.eventos("simples")
        self.assertEqual((ev["e"], ev["a"]), ("mudou", ["docs/nota.md"]))
        self.assertNotIn("i", ev)

    def test_git_ausente_nao_trava_e_grava_o_editor(self):
        p = self.projeto()
        f = self.arquivo(p)
        vazio = self.home / "sem-git"
        vazio.mkdir()
        t = time.monotonic()
        self.depois("Edit", {"file_path": str(f)}, PATH=str(vazio))
        self.depois("Bash", {"command": f"touch {f}"}, PATH=str(vazio))
        self.assertLess(time.monotonic() - t, 3)
        (ev,) = self.eventos()
        self.assertEqual(ev["a"], ["app.py"])

    def test_git_lento_nao_trava(self):
        p = self.projeto()
        f = self.arquivo(p)
        lento = self.home / "lento"
        lento.mkdir()
        g = lento / "git"
        g.write_text("#!/bin/sh\nexec sleep 30\n")
        g.chmod(g.stat().st_mode | stat.S_IXUSR)
        t = time.monotonic()
        self.depois("Edit", {"file_path": str(f)}, PATH=f"{lento}{os.pathsep}{os.environ['PATH']}")
        self.assertLess(time.monotonic() - t, 4.5, "o hook tem 5 s no settings")
        self.assertEqual(self.eventos()[0]["a"], ["app.py"])

    def test_atualizar_o_falta_nao_conta_como_mudanca(self):
        p = self.projeto()
        self.arquivo(p, "docs/situacao.md")
        self.arquivo(p, "docs/frentes/a.md")
        self.depois("Edit", {"file_path": str(p / "docs/situacao.md")})
        self.assertFalse(self.diario().exists())


@unittest.skipUnless(GIT, "precisa do git")
class TestProducao(Base):
    def test_projeto_em_producao_nunca_e_registrado(self):
        p = self.projeto("balcao", onde=self.prod)
        f = self.arquivo(p)
        self.depois("Write", {"file_path": str(f)})
        self.depois("Bash", {"command": f"touch {f}"})
        self.depois("Bash", {"command": "touch app.py"}, cwd=p)
        self.assertFalse(self.diario().exists())

    def test_projeto_com_dev_e_producao_so_registra_o_dev(self):
        dev, prod = self.projeto("balcao"), self.projeto("balcao", onde=self.prod)
        self.depois("Write", {"file_path": str(self.arquivo(prod))})
        self.assertFalse(self.diario().exists())
        self.depois("Write", {"file_path": str(self.arquivo(dev))})
        self.assertEqual(len(self.eventos()), 1)

    def test_pasta_extra_dentro_da_producao_tambem_nao(self):
        p = self.projeto("balcao", onde=self.prod)
        self.cfg.write_text(json.dumps({"dev": str(self.dev), "prod": str(self.prod), "extras": [str(p)]}))
        self.depois("Write", {"file_path": str(self.arquivo(p))})
        self.assertFalse(self.diario().exists())


class TestEntradaInvalida(Base):
    def test_entrada_vazia_ou_invalida_sai_com_zero_sem_gravar(self):
        self.projeto()
        for entrada in ("", "   ", "isto não é json", "[]", "null", "42", "{}", '{"tool_name":"Edit"}',
                        '{"tool_name":"Edit","tool_input":"texto"}', '{"tool_name":"Bash","tool_input":{"command":7}}',
                        '{"hook_event_name":"PostToolUse","tool_name":"Write","tool_input":{"file_path":null}}',
                        '{"hook_event_name":"SessionEnd","session_id":7}', '{"hook_event_name":"StopFailure"}',
                        '{"tool_name":"Bash","tool_input":{"command":"x"},"cwd":5}', "\xff\xfe{"):
            r = self.hook(entrada)
            self.assertEqual((r.stdout, r.stderr), ("", ""), repr(entrada))
        self.assertFalse(self.diario().exists())

    def test_sem_configuracao_nem_pasta_de_projetos_sai_com_zero(self):
        r = rodar(HOOKS / "registro.py", home=self.home, cwd=self.fora, KIT_DIR=self.kitdir,
                  entrada=json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}))
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_desligado_nao_cria_arquivo_nenhum(self):
        if not GIT:
            self.skipTest("precisa do git")
        p = self.projeto()
        f = self.arquivo(p)
        self.depois("Write", {"file_path": str(f)}, KIT_REGISTRO="0")
        self.hook({"hook_event_name": "SessionEnd", "session_id": SESSAO, "reason": "other"}, KIT_REGISTRO="0")
        self.assertFalse(self.diario().exists())
        self.assertFalse(self.kitdir.exists())
        self.depois("Write", {"file_path": str(f)})  # ligado de novo: grava
        self.assertEqual(len(self.eventos()), 1)


@unittest.skipUnless(GIT, "precisa do git")
class TestParada(Base):
    def trabalho(self, sessao=SESSAO):
        p = self.projeto()
        self.depois("Write", {"file_path": str(self.arquivo(p))}, sessao=sessao)

    def fim(self, evento, sessao=SESSAO, **campos):
        return self.hook({"hook_event_name": evento, "session_id": sessao, **campos})

    def test_erro_de_api_grava_parou_com_o_motivo(self):
        self.trabalho()
        self.fim("StopFailure", error="rate_limit", error_details="429")
        ev = self.eventos()[-1]
        self.assertEqual((ev["e"], ev["m"], ev["s"]), ("parou", "rate_limit", SESSAO))

    def test_fim_da_sessao_com_trabalho_aberto_grava_parou(self):
        self.trabalho()
        self.fim("SessionEnd", reason="prompt_input_exit")
        ev = self.eventos()[-1]
        self.assertEqual((ev["e"], ev["m"]), ("parou", "prompt_input_exit"))
        self.fim("SessionEnd", reason="other")  # já parou: não repete
        self.assertEqual([e["e"] for e in self.eventos()], ["mudou", "parou"])

    def test_sem_motivo_grava_parou_sem_motivo(self):
        self.trabalho()
        self.fim("StopFailure")
        ev = self.eventos()[-1]
        self.assertEqual(ev["e"], "parou")
        self.assertNotIn("m", ev)

    def test_sem_trabalho_aberto_ou_de_outra_sessao_nao_grava(self):
        self.trabalho(sessao=OUTRA)
        self.fim("SessionEnd", reason="other")
        self.assertEqual([e["e"] for e in self.eventos()], ["mudou"])
        self.fim("SessionEnd", sessao="sem-diario-nenhum", reason="other")
        self.assertEqual(len(self.eventos()), 1)

    def test_fechou_nao_e_trabalho_aberto(self):
        self.projeto()
        os.environ["KIT_DIR"] = str(self.kitdir)
        try:
            kit_diario.registrar("balcao", "mudou", SESSAO, n=1)
            kit_diario.registrar("balcao", "fechou", SESSAO)
        finally:
            del os.environ["KIT_DIR"]
        self.fim("SessionEnd", reason="other")
        self.assertEqual([e["e"] for e in self.eventos()], ["mudou", "fechou"])

    def test_atravessa_varios_projetos_da_mesma_sessao(self):
        for nome in ("balcao", "vitrine"):
            p = self.projeto(nome)
            self.depois("Write", {"file_path": str(self.arquivo(p))})
        self.fim("StopFailure", error="server_error")
        self.assertEqual([self.eventos(n)[-1]["e"] for n in ("balcao", "vitrine")], ["parou", "parou"])


@unittest.skipUnless(GIT, "precisa do git")
class TestPedido(Base):
    def citar(self, fala, sessao=SESSAO, cwd=None, **env):
        r = self.hook({"hook_event_name": "UserPromptSubmit", "session_id": sessao, "prompt": fala,
                    "cwd": str(cwd or self.fora)},
                      script="projeto-citado", cwd=cwd, **env)
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout else ""

    def test_pedido_sem_texto_e_o_padrao(self):
        p = self.projeto("balcao")
        self.arquivo(p)
        self.citar("ajuste o balcao para mostrar o saldo")
        (ev,) = self.eventos()
        self.assertEqual((ev["e"], ev["s"], ev["n"] if "n" in ev else None), ("pedido", SESSAO, None))
        self.assertNotIn("t", ev)
        self.assertEqual(len(ev["i"]), 8)

    def test_pedido_com_texto_so_quando_a_configuracao_manda(self):
        self.projeto("balcao")
        self.cfg.write_text(json.dumps({"dev": str(self.dev), "nginx": [], "diario_pedido_texto": True}))
        self.citar("ajuste o balcao para mostrar o saldo " + "e depois conferir o total " * 20)
        t = self.eventos()[0]["t"]
        self.assertTrue(t.startswith("ajuste o balcao") and len(t) <= 160, t)

    def test_pedido_com_segredo_vai_omitido(self):
        self.projeto("balcao")
        self.cfg.write_text(json.dumps({"dev": str(self.dev), "nginx": [], "diario_pedido_texto": True}))
        self.citar("no balcao use password=Zx81qwerty55 na conexão")
        self.assertEqual(self.eventos()[0]["t"], "[omitido]")

    def test_nao_grava_sem_projeto_citado_nem_em_producao_nem_em_texto_alheio(self):
        self.projeto("balcao")
        self.projeto("vitrine", onde=self.prod, repo=False)
        self.citar("bom dia")
        self.citar("olhe a vitrine")
        self.citar("Another Claude session sent a message while you were working: balcao")
        self.assertFalse(self.diario().exists())

    def test_desligado_nao_cria_arquivo(self):
        self.projeto("balcao")
        ctx = self.citar("ajuste o balcao", KIT_REGISTRO="0")
        self.assertIn("balcao", ctx, "a linha do projeto continua saindo")
        self.assertFalse(self.kitdir.exists())

    def test_sessao_em_a_cita_b_acrescenta_a_linha_de_assunto(self):
        a, b = self.projeto("balcao"), self.projeto("vitrine")
        ctx = self.citar("e a vitrine, como está?", cwd=a)
        self.assertIn("assunto de vitrine: anote com `kit anotar vitrine`; troque só se o dono pedir", ctx)
        self.assertEqual(len(self.eventos("vitrine")), 1)
        self.assertNotIn("assunto de", self.citar("ajuste o balcao", cwd=a))
        self.assertNotIn("assunto de", self.citar("e a vitrine?", cwd=b))

    def test_sessao_fora_do_projeto_usa_o_que_o_diario_diz(self):
        a, b = self.projeto("balcao"), self.projeto("vitrine")
        self.assertNotIn("assunto de", self.citar("e a vitrine?"))
        self.depois("Write", {"file_path": str(self.arquivo(a))})  # a sessão passa a mexer no balcao
        self.assertIn("assunto de vitrine", self.citar("e a vitrine?"))
        self.assertNotIn("assunto de", self.citar("e a vitrine?", sessao=OUTRA))
        self.assertTrue(b.exists())

    def test_pedido_nunca_derruba_o_hook_com_diario_sem_permissao(self):
        self.projeto("balcao")
        self.kitdir.mkdir()
        self.kitdir.chmod(0o500)
        try:
            self.assertIn("balcao", self.citar("ajuste o balcao"))
        finally:
            self.kitdir.chmod(0o700)


@unittest.skipUnless(GIT, "precisa do git")
class TestTempo(Base):
    """Não é o teste de 80 ms (depende da máquina): só garante que 40 projetos não passam de 1 s por chamada."""

    def test_quarenta_projetos(self):
        for j in range(40):
            self.projeto(f"proj{j:02d}")
        p = self.dev / "proj39"
        f = self.arquivo(p)
        t = time.monotonic()
        self.depois("Edit", {"file_path": str(f)})
        self.depois("Bash", {"command": f"cat {f}"})
        self.assertLess(time.monotonic() - t, 2)
        self.assertEqual(len(self.eventos("proj39")), 1)


if __name__ == "__main__":
    unittest.main()
