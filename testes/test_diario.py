"""Diário por projeto (kit 4.1, módulo kit/kit_diario.py): gravação à prova de concorrência e de falha, giro em 256 KB,
impressão do git (muda com a segunda edição, não muda com o Falta) e nada de segredo. HOME e KIT_DIR falsos."""
import errno
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from testes.ajuda import KIT, casa_falsa, env_falso

sys.path.insert(0, str(KIT))
import kit_diario as d  # noqa: E402

GRAVADOR = """
import sys
sys.path.insert(0, {kit!r})
import kit_diario as d
for n in range(500):
    assert d.registrar("proj", "mudou", {sessao!r}, n=n, a=["app/x.php"], h="a1b2c3")
"""


class Base(unittest.TestCase):
    def setUp(self):
        self._cm = casa_falsa()
        self.home, self.claude = self._cm.__enter__()
        self.kitdir = self.home / "kit"
        self._env = mock.patch.dict(os.environ, {"KIT_DIR": str(self.kitdir), "HOME": str(self.home)})
        self._env.start()
        os.environ.pop("KIT_REGISTRO", None)

    def tearDown(self):
        self._env.stop()
        self._cm.__exit__(None, None, None)

    def arquivo(self, projeto="proj"):
        return self.kitdir / "diario" / f"{projeto}.jsonl"

    def linhas_validas(self, caminho):
        out = []
        for ln in Path(caminho).read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
        return out


class TestGravacao(Base):
    def test_linha_tem_hora_sessao_evento_e_campos(self):
        self.assertTrue(d.registrar("proj", "pedido", "sessao-1", t="colocar o saldo na tela"))
        (ev,) = d.ler("proj")
        self.assertEqual((ev["s"], ev["e"], ev["t"]), ("sessao-1", "pedido", "colocar o saldo na tela"))
        self.assertRegex(ev["q"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")

    def test_dois_processos_500_linhas_cada_dao_1000_linhas_validas(self):
        env = env_falso(self.home, KIT_DIR=self.kitdir)
        procs = [subprocess.Popen([sys.executable, "-c", GRAVADOR.format(kit=str(KIT), sessao=s)], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for s in ("sessao-a", "sessao-b")]
        for p in procs:
            _, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err)
        linhas = self.arquivo().read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(linhas), 1000)
        eventos = [json.loads(l) for l in linhas]
        for s in ("sessao-a", "sessao-b"):
            self.assertEqual(sorted(e["n"] for e in eventos if e["s"] == s), list(range(500)))
        self.assertEqual(len(d.ler("proj")), 1000)

    def test_linha_quebrada_e_ignorada_e_o_evento_seguinte_sobrevive(self):
        d.registrar("proj", "pedido", "s1", t="um")
        with open(self.arquivo(), "ab") as f:  # processo morto no meio da escrita: sem quebra de linha no fim
            f.write(b'{"q":"2026-12-23T14:00:00","s":"s1","e":"mud')
        self.assertEqual([e["e"] for e in d.ler("proj")], ["pedido"])
        d.registrar("proj", "parou", "s1", m="rate_limit")
        self.assertEqual([e["e"] for e in d.ler("proj")], ["pedido", "parou"])
        with open(self.arquivo(), "ab") as f:
            f.write(b"\n[1, 2]\n\"solto\"\n{\"sem\":\"hora\"}\n\xff\xfe\n")
        self.assertEqual([e["e"] for e in d.ler("proj")], ["pedido", "parou"])

    def test_sem_arquivo_ler_devolve_vazio(self):
        self.assertEqual(d.ler("nada"), [])

    def test_arquivo_600_e_pasta_700_mesmo_com_arquivo_antigo_aberto(self):
        self.arquivo().parent.mkdir(parents=True)
        self.arquivo().write_text("", encoding="utf-8")
        os.chmod(self.arquivo(), 0o644)
        d.registrar("proj", "pedido", t="x")
        self.assertEqual(self.arquivo().stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.arquivo().parent.stat().st_mode & 0o777, 0o700)

    def test_gira_em_256kb_com_uma_geracao(self):
        i = 0
        while not self.arquivo().with_name("proj.jsonl.1").exists():
            d.registrar("proj", "mudou", "s1", n=i, a=["x" * 100])
            i += 1
            self.assertLess(i, 5000)
        antigo = self.arquivo().with_name("proj.jsonl.1")
        self.assertGreaterEqual(antigo.stat().st_size, d.LIMITE_BYTES)
        self.assertEqual(antigo.stat().st_mode & 0o777, 0o600)
        d.registrar("proj", "mudou", n=-1)
        self.assertLess(self.arquivo().stat().st_size, d.LIMITE_BYTES)
        ns = [e["n"] for e in d.ler("proj")]
        self.assertEqual(ns[-1], -1)
        self.assertEqual(ns[:-1], list(range(i)))  # a geração antiga e a nova, em ordem, nada perdido
        self.assertEqual([p.name for p in self.arquivo().parent.iterdir() if p.name != "proj.jsonl"],
                         ["proj.jsonl.1"])

    def test_nome_do_projeto_nao_sai_da_pasta_do_diario(self):
        d.registrar("../../fora", "pedido", t="x")
        d.registrar("a/b", "pedido", t="x")
        self.assertFalse((self.home / "fora.jsonl").exists())
        for p in self.kitdir.rglob("*"):
            self.assertTrue(p == self.kitdir / "diario" or (self.kitdir / "diario") in p.parents, p)
        self.assertEqual(len(d.ler("../../fora")), 1)

    def test_campos_reservados_e_sessao_invalida(self):
        d.registrar("proj", "pedido", "bad id/../", q="x", s="y", e="z", t="ok")
        (ev,) = d.ler("proj")
        self.assertEqual(ev["e"], "pedido")
        self.assertNotIn("s", ev)
        self.assertRegex(ev["q"], r"^\d{4}")

    def test_projeto_ou_evento_vazio_nao_grava(self):
        self.assertFalse(d.registrar("", "pedido"))
        self.assertFalse(d.registrar("proj", ""))
        self.assertFalse(d.registrar(None, "pedido"))
        self.assertFalse(self.kitdir.exists())


class TestFalhas(Base):
    def test_registro_desligado_nao_cria_nada(self):
        with mock.patch.dict(os.environ, {"KIT_REGISTRO": "0"}):
            self.assertFalse(d.registrar("proj", "pedido", t="x"))
        self.assertFalse(self.kitdir.exists())
        with mock.patch.dict(os.environ, {"KIT_REGISTRO": "1"}):
            self.assertTrue(d.registrar("proj", "pedido", t="x"))

    def test_disco_cheio_nao_derruba_quem_chamou(self):
        d.registrar("proj", "pedido", t="antes")
        with mock.patch("os.write", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            self.assertFalse(d.registrar("proj", "mudou", n=1))
        self.assertEqual([e["e"] for e in d.ler("proj")], ["pedido"])

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "root ignora permissão")
    def test_pasta_sem_permissao_nao_derruba_quem_chamou(self):
        self.kitdir.mkdir()
        os.chmod(self.kitdir, 0o500)
        try:
            self.assertFalse(d.registrar("proj", "pedido", t="x"))
        finally:
            os.chmod(self.kitdir, 0o700)
        self.assertTrue(d.registrar("proj", "pedido", t="x"))  # liberou a permissão: volta a gravar sozinho

    def test_pasta_do_kit_que_e_arquivo_nao_derruba_quem_chamou(self):
        self.kitdir.write_text("sou um arquivo", encoding="utf-8")
        self.assertFalse(d.registrar("proj", "pedido", t="x"))

    def test_erro_qualquer_na_gravacao_vira_falso(self):
        with mock.patch("os.open", side_effect=RuntimeError("inesperado")):
            self.assertFalse(d.registrar("proj", "pedido", t="x"))

    def test_link_simbolico_no_lugar_do_arquivo_e_recusado(self):
        (self.kitdir / "diario").mkdir(parents=True)
        alvo = self.home / "alvo.txt"
        alvo.write_text("intacto", encoding="utf-8")
        os.symlink(alvo, self.arquivo())
        self.assertFalse(d.registrar("proj", "pedido", t="x"))
        self.assertEqual(alvo.read_text(encoding="utf-8"), "intacto")


class TestSegredo(Base):
    # Sequências montadas aqui só para o teste: não são credenciais.
    SEGREDOS = ["a senha do banco é hunter2xyz", "token=" + "a1b2c3d4" * 3, "use AKIA" + "ABCDEFGHIJKLMNOP",
                "ghp_" + "Z9y8X7w6" * 3, "Bearer abc123", "postgres://app:" + "pw1234" + "@db.exemplo.test",
                "chave " + "ab12" * 12]

    def test_pedido_com_cara_de_segredo_vira_omitido(self):
        for fala in self.SEGREDOS:
            d.registrar("proj", "pedido", "s1", t=fala)
        eventos = d.ler("proj")
        self.assertEqual([e["t"] for e in eventos], ["[omitido]"] * len(self.SEGREDOS))
        bruto = self.arquivo().read_text(encoding="utf-8")
        for pedaco in ("hunter2xyz", "a1b2c3d4", "ABCDEFGHIJKLMNOP", "Z9y8X7w6", "abc123", "pw1234", "ab12ab12"):
            self.assertNotIn(pedaco, bruto)

    def test_motivo_e_lista_de_arquivos_tambem_passam_pelo_filtro(self):
        d.registrar("proj", "parou", m="falhou com token=" + "f" * 30, a=["ok.php", "senha-do-banco.txt"])
        (ev,) = d.ler("proj")
        self.assertEqual(ev["m"], "[omitido]")
        self.assertEqual(ev["a"], ["ok.php", "[omitido]"])

    def test_pedido_normal_fica_inteiro_ate_160_caracteres(self):
        fala = "colocar o saldo do envelope na tela Hoje"
        self.assertEqual(d.trecho(fala), fala)
        longo = "palavra " * 60
        t = d.trecho(longo)
        self.assertLessEqual(len(t), 160)
        self.assertTrue(t.endswith("…"))
        self.assertNotIn("\n", d.trecho("linha um\n\nlinha dois"))

    def test_so_a_parte_gravada_conta_para_o_limite(self):
        d.registrar("proj", "pedido", t="x " * 500)
        (ev,) = d.ler("proj")
        self.assertLessEqual(len(ev["t"]), 160)


class TestGiroSimultaneo(Base):
    def test_300_rodadas_com_4_escritores_nao_perdem_evento(self):
        with mock.patch.object(d, "LIMITE_BYTES", 3000):
            perdas = []
            for rodada in range(300):
                proj = f"p{rodada}"
                i = 0
                while not self.arquivo(proj).exists() or self.arquivo(proj).stat().st_size < 2850:
                    self.assertTrue(d.registrar(proj, "mudou", "s0", n=i))
                    i += 1
                    self.assertLess(i, 200)
                barreira = threading.Barrier(4)

                def escreve(k):
                    barreira.wait()
                    for j in range(3):
                        d.registrar(proj, "mudou", f"s{k + 1}", n=1000 + k * 10 + j)

                fios = [threading.Thread(target=escreve, args=(k,)) for k in range(4)]
                for f in fios:
                    f.start()
                for f in fios:
                    f.join()
                esperados = i + 12
                achados = len(d.ler(proj))
                if achados != esperados:
                    perdas.append((rodada, esperados, achados))
            self.assertEqual(perdas, [])

    def test_trava_velha_de_processo_morto_nao_impede_o_giro(self):
        with mock.patch.object(d, "LIMITE_BYTES", 1000):
            for i in range(30):
                d.registrar("proj", "mudou", "s1", n=i)
            trava = self.kitdir / "diario" / "proj.jsonl.trava"
            trava.write_text("", encoding="utf-8")
            velho = time.time() - 3600
            os.utime(trava, (velho, velho))
            for i in range(30, 60):
                d.registrar("proj", "mudou", "s1", n=i)
            self.assertTrue(self.arquivo().with_name("proj.jsonl.1").exists())
            self.assertFalse(trava.exists())

    def test_trava_recente_nao_trava_quem_chama(self):
        with mock.patch.object(d, "LIMITE_BYTES", 1000):
            for i in range(30):
                d.registrar("proj", "mudou", "s1", n=i)
            (self.kitdir / "diario" / "proj.jsonl.trava").write_text("", encoding="utf-8")
            t = time.monotonic()
            self.assertTrue(d.registrar("proj", "mudou", "s1", n=99))
            self.assertLess(time.monotonic() - t, 0.5)
            self.assertEqual(d.ler("proj")[-1]["n"], 99)

    def test_ponto_um_que_virou_pasta_nao_deixa_o_arquivo_crescer_sem_limite(self):
        with mock.patch.object(d, "LIMITE_BYTES", 1000):
            self.arquivo().parent.mkdir(parents=True, exist_ok=True)
            self.arquivo().with_name("proj.jsonl.1").mkdir()
            for i in range(300):
                d.registrar("proj", "mudou", "s1", n=i, a=["x" * 50])
            self.assertLess(self.arquivo().stat().st_size, 2 * 1000 + 400)


class TestCamposEstranhos(Base):
    def test_campo_com_nome_de_parametro_nao_levanta(self):
        self.assertTrue(d.registrar("proj", "mudou", "s1", projeto="x", evento="y", sessao="z", n=1))
        (ev,) = d.ler("proj")
        self.assertEqual((ev["e"], ev["s"], ev["n"]), ("mudou", "s1", 1))

    def test_nan_infinito_e_inteiro_gigante_nao_levantam_nem_estragam_o_arquivo(self):
        ok = d.registrar("proj", "mudou", "s1", a=float("nan"), b=float("inf"), c=10 ** 5000, e2=-(10 ** 400), n=3)
        self.assertTrue(ok)
        linha = self.arquivo().read_text(encoding="utf-8").splitlines()[0]

        def recusa(x):
            raise ValueError(x)

        ev = json.loads(linha, parse_constant=recusa)  # JSON estrito: sem NaN nem Infinity
        self.assertEqual(ev["n"], 3)
        for k in ("a", "b", "c", "e2"):
            self.assertNotIn(k, ev)
        self.assertLess(len(linha), 300)

    def test_inteiro_comum_e_decimal_ficam(self):
        d.registrar("proj", "mudou", "s1", n=2 ** 40, x=1.5)
        (ev,) = d.ler("proj")
        self.assertEqual((ev["n"], ev["x"]), (2 ** 40, 1.5))


class TestSegredoAmplo(Base):
    # Montados só para o teste; nenhum é credencial.
    SEGREDOS = [
        "db_password=hunter2", "DB_PASSWORD: abc", "usuario_pwd=abc", "pass=abc123", "mysql_pass: x1",
        "api_key=abc", "secret_key = abc", "access_token_value", "client_secret", "aws_secret_access_key",
        "credencial do banco", "as credenciais do site", "credentials.json", "key=abc123",
        "Authorization: Basic dXNlcjpzZW5oYQ==", "Authorization: Basic YWJjZGVmZ2g",
        "bot 123456789:" + "AAH" + "x9Z_" * 8 + "ab", "chave aws wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "EXAMPLEKEY",
        "AKIA" + "ABCDEFGHIJKLMNOP", "ghp_" + "Z9y8X7w6" * 3,
    ]
    COMUNS = [
        "compass: norte", "ajustar o compasso do botao", "keyboard=on", "monkey=sim", "o passe de ontem",
        "passou no teste", "pass the test", "passageiro", "passport", "keystone", "hockey: gol",
        "Ajustar a tela Hoje", "colocar o saldo do envelope na tela", "app/Http/Controllers/Admin/UserController.php",
        "resources/views/admin/users/partials/table-rows.blade.php", "docs/frentes/envelope.md",
        "src/components/Envelope/EnvelopeList/EnvelopeListItem", "foo(bar='x')", "a basic setup",
        "basic configuration of the page", "Authorization header", "123:456", "12:30 reuniao",
        "pwd do projeto", "use pass para ignorar", "token_count",
    ]

    def test_cada_segredo_vira_omitido_no_texto_no_motivo_e_no_nome_de_arquivo(self):
        for fala in self.SEGREDOS:
            self.assertEqual(d.trecho(fala), d.OMITIDO, fala)
        d.registrar("proj", "mudou", "s1", a=["ok.php", "db_password=x"], m="falhou: api_key=abc")
        (ev,) = d.ler("proj")
        self.assertEqual((ev["a"], ev["m"]), (["ok.php", "[omitido]"], "[omitido]"))

    def test_texto_comum_e_nome_de_arquivo_nao_viram_omitido(self):
        for fala in self.COMUNS:
            if fala in ("token_count",):
                continue  # `_` separa: token_count tem a palavra token (aceito: o diário prefere omitir)
            self.assertEqual(d.trecho(fala), fala, fala)

    def test_codigo_comum_com_key_em_blade_js_e_python_fica_so_no_diario_amplo(self):
        # a regra geral (compartilhada com o reinjetar_estado) não cobre `key=` solto; o diário sim
        k = d._ctx()
        for codigo in ("<li :key=\"item.id\">", "dict(key=1)", "items.map(x => <li key={x.id}/>)", "key=valor"):
            self.assertFalse(k.linha_com_segredo(codigo), codigo)
        self.assertEqual(d.trecho("key=valor"), d.OMITIDO)

    def test_regra_geral_cobre_o_resto_dos_segredos(self):
        k = d._ctx()
        for fala in self.SEGREDOS:
            if fala.startswith("key="):
                continue
            self.assertTrue(k.linha_com_segredo(fala), fala)
        for fala in self.COMUNS:
            if fala == "token_count":
                continue
            self.assertFalse(k.linha_com_segredo(fala), fala)


def git(pasta, *args, home):
    return subprocess.run(["git", "-C", str(pasta), "-c", "user.name=t", "-c", "user.email=t@t.test", *args],
                          capture_output=True, text=True, env=env_falso(home), timeout=20)


class TestImpressao(Base):
    def setUp(self):
        super().setUp()
        self.repo = self.home / "proj"
        self.repo.mkdir()
        if git(self.repo, "init", "-q", home=self.home).returncode != 0:
            self.skipTest("sem git")
        for rel, txt in (("app/a.py", "um\n"), ("docs/situacao.md", "s\n"), ("docs/frentes/x.md", "f\n"),
                         ("docs/historico.md", "h\n"), ("docs/outro.md", "o\n")):
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text(txt, encoding="utf-8")
        git(self.repo, "add", "-A", home=self.home)
        git(self.repo, "commit", "-q", "-m", "inicio", home=self.home)

    def edita(self, rel, texto, segundos):
        arq = self.repo / rel
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text(texto, encoding="utf-8")
        os.utime(arq, (segundos, segundos))

    def test_segunda_edicao_do_mesmo_arquivo_muda_a_impressao(self):
        self.edita("app/a.py", "dois\n", 1_800_000_000)
        antes = d.impressao(self.repo)
        self.assertEqual(antes["n"], 1)
        self.assertEqual(antes["a"], ["app/a.py"])
        self.assertEqual(git(self.repo, "status", "--porcelain", home=self.home).stdout, " M app/a.py\n")
        self.edita("app/a.py", "tres\n", 1_800_000_050)  # mesmo status, mesmo tamanho, outra hora
        depois = d.impressao(self.repo)
        self.assertNotEqual(antes["i"], depois["i"])
        self.edita("app/a.py", "tres\n", 1_800_000_050)
        self.assertEqual(d.impressao(self.repo)["i"], depois["i"])
        self.edita("app/a.py", "tres e mais\n", 1_800_000_050)  # mesma hora, outro tamanho
        self.assertNotEqual(d.impressao(self.repo)["i"], depois["i"])

    def test_editar_o_falta_nao_muda_a_impressao(self):
        self.edita("app/a.py", "dois\n", 1_800_000_000)
        antes = d.impressao(self.repo)
        self.edita("docs/situacao.md", "novo\n", 1_800_000_100)
        self.edita("docs/frentes/x.md", "novo falta\n", 1_800_000_100)
        self.edita("docs/historico.md", "nova linha\n", 1_800_000_100)
        (self.repo / "docs/frentes/nova.md").write_text("frente nova\n", encoding="utf-8")
        self.assertEqual(d.impressao(self.repo), antes)
        self.edita("docs/outro.md", "outro doc\n", 1_800_000_100)  # outro documento conta como mudança
        self.assertNotEqual(d.impressao(self.repo)["i"], antes["i"])

    def test_arquivo_novo_e_apagado_mudam_e_limite_de_5_nomes(self):
        limpo = d.impressao(self.repo)
        self.assertEqual((limpo["n"], limpo["a"]), (0, []))
        for i in range(8):
            self.edita(f"novo/f{i}.py", "x\n", 1_800_000_000 + i)
        r = d.impressao(self.repo)
        self.assertEqual(r["n"], 8)
        self.assertEqual(r["a"], [f"novo/f{i}.py" for i in (7, 6, 5, 4, 3)])  # os mais recentes primeiro
        (self.repo / "app/a.py").unlink()
        self.assertNotEqual(d.impressao(self.repo)["i"], r["i"])

    def test_pasta_dentro_de_um_repositorio_conta_so_o_que_e_dela(self):
        for rel in ("apps/a/main.py", "apps/b/main.py", "apps/a/docs/situacao.md"):
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text("x\n", encoding="utf-8")
        git(self.repo, "add", "-A", home=self.home)
        git(self.repo, "commit", "-q", "-m", "dois", home=self.home)
        a = self.repo / "apps/a"
        limpo = d.impressao(a)
        self.assertEqual((limpo["n"], limpo["a"]), (0, []))
        self.edita("apps/b/main.py", "mudou\n", 1_800_000_000)
        self.edita("app/a.py", "mudou\n", 1_800_000_000)
        self.assertEqual(d.impressao(a), limpo, "mudança em outra pasta do repositório não é deste projeto")
        self.edita("apps/a/main.py", "mudou\n", 1_800_000_010)
        self.edita("apps/a/docs/situacao.md", "novo\n", 1_800_000_020)
        r = d.impressao(a)
        self.assertEqual((r["n"], r["a"]), (1, ["main.py"]))
        self.edita("apps/a/main.py", "mudou de novo\n", 1_800_000_030)
        self.assertNotEqual(d.impressao(a)["i"], r["i"])
        (a / "novo").mkdir()
        self.edita("apps/a/novo/x.py", "x\n", 1_800_000_040)
        self.assertEqual(d.impressao(a)["n"], 2)
        self.assertEqual(d.impressao(self.repo)["n"], 5)  # na raiz, docs/situacao.md de apps/a conta

    def test_nome_com_espaco_e_renomeado(self):
        self.edita("com espaço.py", "x\n", 1_800_000_000)
        git(self.repo, "mv", "app/a.py", "app/b.py", home=self.home)
        r = d.impressao(self.repo)
        self.assertEqual(r["n"], 2, r)
        self.assertIn("com espaço.py", r["a"])

    def test_sem_git_pasta_sem_repositorio_limite_e_lentidao_dao_none(self):
        self.assertIsNone(d.impressao(self.home / "nao-existe"))
        sem = self.home / "sem-git"
        sem.mkdir()
        self.assertIsNone(d.impressao(sem))
        for i in range(5):
            self.edita(f"m/f{i}.py", "x\n", 1_800_000_000)
        self.assertIsNone(d.impressao(self.repo, limite=3))
        with mock.patch("subprocess.Popen", side_effect=FileNotFoundError("git")):
            self.assertIsNone(d.impressao(self.repo))
        with mock.patch.object(d, "_rodar_git", side_effect=d.GitLento()):
            self.assertIsNone(d.impressao(self.repo))

    def test_nao_trava_com_a_trava_do_git_ocupada(self):
        (self.repo / ".git" / "index.lock").write_text("", encoding="utf-8")
        self.edita("app/a.py", "dois\n", 1_800_000_000)
        t = time.monotonic()
        r = d.impressao(self.repo)
        self.assertLess(time.monotonic() - t, 3)
        self.assertEqual(r["n"], 1)


if __name__ == "__main__":
    unittest.main()
