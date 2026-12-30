"""`kit area`: pasta de teste por projeto em ~/testes. O risco é apagar fora dela (atalho, junção, montagem, nome) ou parar
no meio do `fechar` (arquivo somente leitura). HOME falso: nada toca o ~/testes real."""
import datetime
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from testes.ajuda import KIT, RAIZ, casa_falsa, rodar

sys.path.insert(0, str(KIT))
KIT_PY = KIT / "kit.py"
HOJE = datetime.date.today().strftime("%Y%m%d")


class Base(unittest.TestCase):
    def setUp(self):
        casa = casa_falsa()
        self.home, _ = casa.__enter__()
        self.addCleanup(casa.__exit__, None, None, None)
        self.home = self.home.resolve()
        self.testes = self.home / "testes"
        self.fora = self.home / "dev" / "meuapp"  # o que nunca pode sumir
        self.fora.mkdir(parents=True)
        (self.fora / "vale.txt").write_text("não apague", encoding="utf-8")

    def area(self, *args):
        return rodar(KIT_PY, "area", *args, home=self.home)

    def criada(self, projeto="meuapp", assunto="qa"):
        r = self.area("criar", projeto, assunto)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return Path(r.stdout.strip())

    def intacto(self):
        self.assertEqual((self.fora / "vale.txt").read_text(encoding="utf-8"), "não apague")


class TestCriarEListar(Base):
    def test_cria_e_imprime_so_o_caminho_com_barra_normal(self):
        r = self.area("criar", "meuapp", "qa")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), (self.testes / "meuapp" / f"{HOJE}-qa").as_posix())
        self.assertTrue((self.testes / "meuapp" / f"{HOJE}-qa").is_dir())

    def test_criar_de_novo_da_outra_pasta_e_nao_reaproveita_a_de_outra_sessao(self):
        primeira, segunda, terceira = self.criada(), self.criada(), self.criada()
        self.assertEqual([p.name for p in (primeira, segunda, terceira)], [f"{HOJE}-qa", f"{HOJE}-qa+2", f"{HOJE}-qa+3"])
        self.assertTrue(all(p.is_dir() for p in (primeira, segunda, terceira)))

    def test_nome_que_sai_da_area_e_recusado(self):
        ruins = ("..", ".", "a/b", "../x", "a\\b", "", ".oculto", "x.", "a b", "/etc", "~")
        for nome in ruins:
            for args in (("criar", nome, "qa"), ("criar", "meuapp", nome), ("fechar", nome, "qa"), ("fechar", "meuapp", nome)):
                with self.subTest(args=args):
                    r = self.area(*args)
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn("nome inválido", r.stderr)
        self.assertFalse(self.testes.exists(), "nada pode ter sido criado")
        for nome in ("con", "NUL", "com1.x"):  # dispositivo no Windows: não vira pasta lá
            with self.subTest(reservado=nome):
                self.assertEqual(self.area("criar", nome, "qa").returncode, 1)
        self.intacto()

    def test_uso_errado(self):
        for args in ((), ("apagar",), ("criar", "meuapp"), ("fechar", "meuapp"), ("listar", "x")):
            with self.subTest(args=args):
                r = self.area(*args)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("kit area criar", r.stderr)

    def test_listar_vazio_e_com_sobra_de_mais_de_7_dias(self):
        self.assertIn("Nenhuma área de teste aberta", self.area("listar").stdout)
        nova, velha = self.criada("meuapp", "nova"), self.criada("meuapp", "velha")
        (velha / "banco.sql").write_bytes(b"x" * 2_000_000)
        antes = time.time() - 9 * 86400
        os.utime(velha / "banco.sql", (antes, antes))
        os.utime(velha, (antes, antes))
        linhas = self.area("listar").stdout.splitlines()
        self.assertEqual(len(linhas), 2, linhas)
        self.assertIn(nova.name, linhas[0])
        self.assertNotIn("mais de 7 dias", linhas[0])
        self.assertIn(velha.name, linhas[1])
        self.assertIn("2 MB", linhas[1])
        self.assertIn("9 dia(s)  (mais de 7 dias)", linhas[1])


class TestFechar(Base):
    def test_duas_sessoes_com_o_mesmo_assunto_cada_uma_fecha_so_a_sua(self):
        minha, dela = self.criada(), self.criada()
        (dela / "trabalho.txt").write_text("de outra sessão", encoding="utf-8")
        r = self.area("fechar", "meuapp", "qa")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        for nome in (minha.name, dela.name, "nome da pasta"):
            self.assertIn(nome, r.stderr)
        self.assertTrue(minha.is_dir() and dela.is_dir(), "na dúvida, nada é apagado")
        r = self.area("fechar", "meuapp", minha.name)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(minha.exists())
        self.assertTrue((dela / "trabalho.txt").is_file())
        self.assertEqual(self.area("fechar", "meuapp", dela.name).returncode, 0)

    def test_fecha_pelo_assunto_quando_ha_uma_so_e_so_ela(self):
        hoje = self.criada()
        outra = self.testes / "meuapp" / f"{HOJE}-outro-qa"
        outra.mkdir()
        r = self.area("fechar", "meuapp", "qa")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(hoje.exists())
        self.assertTrue(outra.is_dir())
        self.assertEqual(self.area("fechar", "meuapp", "outro-qa").returncode, 0)
        self.assertFalse((self.testes / "meuapp").exists(), "projeto sem nada aberto sai")
        self.assertTrue(self.testes.is_dir())

    def test_nome_de_pasta_que_nao_existe_ou_sai_da_area_e_recusado(self):
        area = self.criada()
        for nome in (f"{HOJE}-qa+9", f"{HOJE}-..+2", f"{HOJE}-a/b+2", "qa+2"):
            with self.subTest(nome):
                self.assertEqual(self.area("fechar", "meuapp", nome).returncode, 1)
        self.assertTrue(area.is_dir())
        self.intacto()

    def test_nada_aberto(self):
        for projeto in ("meuapp", "nunca-existiu"):
            r = self.area("fechar", projeto, "qa")
            self.assertEqual(r.returncode, 1)
            self.assertIn("nada aberto", r.stderr)

    def test_somente_leitura_como_o_git_nao_para_no_meio(self):
        objetos = self.criada() / "copia" / ".git" / "objects" / "ab"
        objetos.mkdir(parents=True)
        (objetos / "cdef").write_bytes(b"blob")
        os.chmod(objetos / "cdef", 0o444)
        os.chmod(objetos, 0o555)
        self.addCleanup(lambda: objetos.exists() and os.chmod(objetos, 0o755))
        r = self.area("fechar", "meuapp", "qa")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.testes / "meuapp").exists())

    @unittest.skipIf(os.name == "nt", "criar link simbólico no Windows pede privilégio")
    def test_atalho_dentro_da_area_sai_sem_apagar_o_destino(self):
        area = self.criada()
        (area / "pasta").symlink_to(self.fora, target_is_directory=True)
        (area / "arquivo").symlink_to(self.fora / "vale.txt")
        (area / "quebrado").symlink_to(self.home / "nao-existe")
        modo = stat.S_IMODE(os.stat(self.fora / "vale.txt").st_mode)
        r = self.area("fechar", "meuapp", "qa")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(area.exists())
        self.intacto()
        self.assertEqual(stat.S_IMODE(os.stat(self.fora / "vale.txt").st_mode), modo, "nem a permissão do destino muda")

    @unittest.skipIf(os.name == "nt", "criar link simbólico no Windows pede privilégio")
    def test_testes_ou_projeto_como_atalho_nao_e_mexido(self):
        destino = self.home / "outro-lugar"
        alvo = destino / "meuapp" / f"{HOJE}-qa"
        alvo.mkdir(parents=True)
        (alvo / "fica.txt").write_text("x", encoding="utf-8")
        for caso in ("testes", "projeto"):
            link = self.testes if caso == "testes" else self.testes / "meuapp"
            link.parent.mkdir(exist_ok=True)
            link.symlink_to(destino if caso == "testes" else destino / "meuapp", target_is_directory=True)
            for args in (("criar", "meuapp", "qa"), ("criar", "meuapp", "novo"), ("fechar", "meuapp", "qa")):
                with self.subTest(caso=caso, args=args):
                    r = self.area(*args)
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn("atalho", r.stderr)
            listagem = self.area("listar")
            self.assertNotIn(f"{HOJE}-qa", listagem.stdout, "listar não segue atalho")
            link.unlink()
        self.assertTrue((alvo / "fica.txt").is_file())
        self.assertFalse((destino / "meuapp" / f"{HOJE}-novo").exists())

    @unittest.skipIf(os.name == "nt", "criar link simbólico no Windows pede privilégio")
    def test_area_que_e_atalho_fica_e_o_comando_avisa(self):
        (self.testes / "meuapp").mkdir(parents=True)
        link = self.testes / "meuapp" / f"{HOJE}-qa"
        link.symlink_to(self.fora, target_is_directory=True)
        for args in (("fechar", "meuapp", "qa"), ("criar", "meuapp", "qa")):
            r = self.area(*args)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("atalho", r.stderr)
        self.assertTrue(link.is_symlink())
        self.intacto()


class TestApagarNoWindowsEFalhas(unittest.TestCase):
    """O que só o Windows faz (somente leitura barra o apagar; junção não é link simbólico) e o que não dá para apagar."""

    def setUp(self):
        import kit_area
        self.ka = kit_area
        pasta = tempfile.TemporaryDirectory(prefix="kit-teste-area-")
        self.addCleanup(pasta.cleanup)
        self.raiz = Path(pasta.name).resolve() / "area"
        (self.raiz / "sub").mkdir(parents=True)
        for nome in ("sub/a", "sub/b", "c"):
            (self.raiz / nome).write_text(nome, encoding="utf-8")

    def test_somente_leitura_do_windows_libera_e_apaga(self):
        os.chmod(self.raiz / "sub" / "a", 0o444)
        real = os.unlink

        def como_no_windows(caminho, *a, **kw):
            if not os.stat(caminho, dir_fd=kw.get("dir_fd"), follow_symlinks=False).st_mode & stat.S_IWUSR:
                raise PermissionError(13, "Acesso negado", str(caminho))
            return real(caminho, *a, **kw)

        falhas = []
        with mock.patch.object(os, "unlink", como_no_windows):
            self.ka.apagar(str(self.raiz), falhas)
        self.assertEqual(falhas, [])
        self.assertFalse(self.raiz.exists())

    def test_juncao_do_windows_conta_como_atalho_e_nao_e_percorrida(self):
        real = os.lstat
        juncao = str(self.raiz / "sub")

        def lstat(caminho, *a, **kw):
            st = real(caminho, *a, **kw)
            if str(caminho) != juncao:
                return st
            return mock.Mock(st_mode=st.st_mode, st_dev=st.st_dev, st_size=0, st_mtime=st.st_mtime,
                             st_file_attributes=0x400)

        falhas = []
        with mock.patch.object(os, "lstat", lstat):
            self.assertTrue(self.ka.eh_atalho(juncao))
            self.ka.apagar(str(self.raiz), falhas)
        self.assertEqual(sorted(p.name for p in (self.raiz / "sub").iterdir()), ["a", "b"], "nada de dentro da junção sai")
        self.assertFalse((self.raiz / "c").exists())
        self.assertEqual([f[0] for f in falhas], [juncao])

    def test_ponto_de_montagem_fica_inteiro(self):
        montado = str(self.raiz / "sub")
        falhas = []
        with mock.patch.object(os.path, "ismount", lambda p: str(p) == montado):
            self.ka.apagar(str(self.raiz), falhas)
        self.assertTrue((self.raiz / "sub" / "a").is_file())
        self.assertFalse((self.raiz / "c").exists())
        self.assertIn("montagem", falhas[0][1])

    def test_o_que_nao_sai_e_relatado_e_o_resto_e_apagado(self):
        real = os.unlink

        def preso(caminho, *a, **kw):
            if str(caminho).endswith("a"):
                raise OSError(16, "em uso", str(caminho))
            return real(caminho, *a, **kw)

        falhas = []
        with mock.patch.object(os, "unlink", preso):
            self.ka.apagar(str(self.raiz), falhas)
        self.assertEqual([(Path(c).name, m) for c, m in falhas], [("a", "em uso")])
        self.assertEqual([p.relative_to(self.raiz).as_posix() for p in sorted(self.raiz.rglob("*"))], ["sub", "sub/a"])


    def test_dois_fechar_ao_mesmo_tempo_o_que_ja_saiu_nao_e_erro(self):
        real = os.unlink

        def outro_apagou_antes(caminho, *a, **kw):
            real(caminho, *a, **kw)
            return real(caminho, *a, **kw)

        falhas = []
        with mock.patch.object(os, "unlink", outro_apagou_antes):
            self.ka.apagar(str(self.raiz), falhas)
        self.assertEqual(falhas, [])
        self.assertFalse(self.raiz.exists())
        self.ka.apagar(str(self.raiz), falhas)
        self.assertEqual(falhas, [], "a área inteira já tinha saído")

    @unittest.skipIf(os.name == "nt", "criar link simbólico no Windows pede privilégio")
    def test_subpasta_trocada_por_link_no_meio_nao_apaga_o_destino(self):
        fora = self.raiz.parent / "fora"
        fora.mkdir()
        (fora / "precioso").write_text("x", encoding="utf-8")
        sub, real, trocas = str(self.raiz / "sub"), os.scandir, []

        def troca_antes_de_ler(caminho=".", *a, **kw):
            if not trocas and str(caminho) == sub:
                trocas.append(1)
                os.rename(sub, str(self.raiz.parent / "guardada"))
                os.symlink(str(fora), sub)
            return real(caminho, *a, **kw)

        with mock.patch.object(os, "scandir", troca_antes_de_ler):
            self.ka.apagar(str(self.raiz), [])
        self.assertEqual(trocas, [1])
        self.assertTrue((fora / "precioso").is_file())


class TestTimeSabeDaArea(unittest.TestCase):
    def test_nucleo_manda_usar_a_area_e_mostrar_a_sobra(self):
        linhas = [l for l in (RAIZ / "nucleo/CLAUDE.md").read_text(encoding="utf-8").splitlines() if "kit area" in l]
        self.assertEqual(len(linhas), 1, linhas)
        for termo in ("banco de teste", "navegador", "/tmp", "feche", "7 dias", "dono"):
            self.assertIn(termo, linhas[0])

    def test_agente_com_bash_que_testa_sabe_criar_e_fechar(self):
        for agente in ("dev", "devops", "qa", "revisor-seg", "investigador", "fiscal"):
            with self.subTest(agente):
                t = (RAIZ / "agents" / f"{agente}.md").read_text(encoding="utf-8")
                for termo in ("kit.py area criar", "area fechar", "/tmp"):
                    self.assertIn(termo, t)


if __name__ == "__main__":
    unittest.main()
