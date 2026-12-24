"""Apelidos e leitura dos projetos (kit 4.1): o apelido único decide, versões e cópias não se confundem,
seção repetida é lida e gravada na mesma, `kit apelido` e o endereço do repositório que nunca aparece.
Nomes fictícios; tudo em pasta temporária (nada toca o ~/.claude nem os projetos reais)."""
import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path

from testes.ajuda import KIT, casa_falsa
from testes.test_kit import frente, kit, projeto, situacao

sys.path.insert(0, str(KIT))
import kit_projetos  # noqa: E402
import kit_situacao  # noqa: E402


def cria(dev, nome, apelidos="", extra_git=None, git_arquivo=False, frentes=""):
    """Projeto com docs/situacao.md e apelidos. extra_git: texto do .git/config; git_arquivo: .git vira arquivo."""
    p = dev / nome
    (p / "docs").mkdir(parents=True)
    (p / "docs/situacao.md").write_text(
        f"---\nprojeto: {nome}\napelidos: {apelidos}\nstatus: em andamento\natualizado: 2026-12-16\nresumo: r\n---\n"
        f"## Frentes\n{frentes}\n## Documentos\n## Decisões gerais\n", encoding="utf-8")
    if git_arquivo:
        (p / ".git").write_text("gitdir: /algum/lugar/.git/worktrees/x\n", encoding="utf-8")
    elif extra_git is not None:
        (p / ".git").mkdir()
        (p / ".git/config").write_text(extra_git, encoding="utf-8")
    return p


def cfg_de(dev):
    return {"dev": str(dev), "prod": "", "extras": [], "nginx": []}


def nomes(achados):
    return sorted(p["nome"] for p, _ in achados)


class TestCitados(unittest.TestCase):
    def citar(self, dev, texto):
        return kit_projetos.citados(texto, kit_projetos.projetos(cfg_de(dev)))

    def test_apelido_unico_decide_e_nao_manda_perguntar(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "balcao", "chamados, praca")
            cria(dev, "pombal", "praca")
            achados, ambiguos = self.citar(dev, "os chamados da praca travaram")
            self.assertEqual(nomes(achados), ["balcao"])
            self.assertEqual(ambiguos, {})

    def test_apelido_repetido_sozinho_continua_ambiguo_com_todos_os_candidatos(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "balcao", "chamados, praca")
            cria(dev, "pombal", "praca")
            achados, ambiguos = self.citar(dev, "e a praca?")
            self.assertEqual(achados, [])
            self.assertEqual({a: sorted(n) for a, n in ambiguos.items()}, {"praca": ["balcao", "pombal"]})

    def test_apelido_unico_de_outro_projeto_nao_resolve_o_ambiguo(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "balcao", "praca")
            cria(dev, "pombal", "praca")
            cria(dev, "carteira", "bolso")
            achados, ambiguos = self.citar(dev, "o bolso e a praca")
            self.assertEqual(nomes(achados), ["carteira"])
            self.assertEqual({a: sorted(n) for a, n in ambiguos.items()}, {"praca": ["balcao", "pombal"]})

    def test_versoes_com_a_mesma_chave_perguntam_qual(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "meuapp", "")
            cria(dev, "meuappv2", "meu app")
            achados, ambiguos = self.citar(dev, "ajusta o meuapp")
            self.assertEqual(achados, [])
            self.assertEqual({a: sorted(n) for a, n in ambiguos.items()}, {"meuapp": ["meuapp", "meuappv2"]})
            achados, ambiguos = self.citar(dev, "ajusta o meuappv2")
            self.assertEqual(nomes(achados), ["meuappv2"])
            self.assertEqual(ambiguos, {})

    def test_nome_de_pasta_e_o_da_versao_citados_juntos_devolve_os_dois(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "buscaprod", "busca prod, buscaprod")
            cria(dev, "buscaprodv2", "busca prod, buscaprod")
            for fala in ("buscaprodv2 e buscaprod", "o buscaprod e o buscaprodv2"):
                achados, ambiguos = self.citar(dev, fala)
                self.assertEqual(nomes(achados), ["buscaprod", "buscaprodv2"], fala)
                self.assertEqual(ambiguos, {}, fala)
            achados, ambiguos = self.citar(dev, "ajusta o buscaprod")
            self.assertEqual(achados, [])
            self.assertEqual({a: sorted(n) for a, n in ambiguos.items()},
                             {"buscaprod": ["buscaprod", "buscaprodv2"]})

    def test_copia_de_trabalho_nao_herda_apelido(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "quadro", "clube", extra_git="")
            cria(dev, "quadro-sinal", "clube", git_arquivo=True)
            achados, ambiguos = self.citar(dev, "abre o clube")
            self.assertEqual(nomes(achados), ["quadro"])
            self.assertEqual(ambiguos, {})
            achados, _ = self.citar(dev, "na quadro-sinal")
            self.assertIn("quadro-sinal", nomes(achados))

    def test_copia_de_trabalho_nao_perde_o_nome_nem_o_marcador(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "quadro", "clube", extra_git="")
            cria(dev, "quadro-sinal", "clube", git_arquivo=True)
            por_nome = {p["nome"]: p for p in kit_projetos.projetos(cfg_de(dev))}
            self.assertTrue(por_nome["quadro-sinal"]["copia"])
            self.assertFalse(por_nome["quadro"]["copia"])
            self.assertIn("quadro sinal", por_nome["quadro-sinal"]["apelidos"])


class TestMesmoRepositorio(unittest.TestCase):
    URL = "https://usuario:segredo123@git.exemplo.test/org/produto.git"

    def projetos(self, dev):
        return {p["nome"]: p for p in kit_projetos.projetos(cfg_de(dev))}

    def test_clone_do_mesmo_endereco_aparece_na_linha_sem_o_endereco(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "produto", "", extra_git=f'[remote "origin"]\n\turl = {self.URL}\n')
            cria(dev, "produto-central", "", extra_git='[remote "origin"]\n\turl = git@git.exemplo.test:org/produto\n')
            cria(dev, "outro", "", extra_git='[remote "origin"]\n\turl = https://git.exemplo.test/org/outro.git\n')
            ps = self.projetos(dev)
            self.assertIn("mesmo repositório: produto-central", kit_projetos.linha(ps["produto"]))
            self.assertIn("mesmo repositório: produto", kit_projetos.linha(ps["produto-central"]))
            self.assertNotIn("mesmo repositório", kit_projetos.linha(ps["outro"]))
            for p in ps.values():
                saida = kit_projetos.linha(p)
                for pedaco in ("segredo123", "git.exemplo.test", "org/produto", "usuario"):
                    self.assertNotIn(pedaco, saida)
                for valor in p.values():  # nada que o chamador possa imprimir guarda o endereço
                    self.assertNotIn("segredo123", repr(valor))

    def test_comando_onde_nao_imprime_o_endereco(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "produto", "", extra_git=f'[remote "origin"]\n\turl = {self.URL}\n')
            cria(dev, "produto-central", "", extra_git=f'[remote "origin"]\n\turl = {self.URL}\n')
            r = kit(home, "onde", "produto-central")
            self.assertIn("mesmo repositório: produto", r.stdout)
            self.assertNotIn("segredo123", r.stdout + r.stderr)
            self.assertNotIn("git.exemplo.test", r.stdout + r.stderr)

    def test_sem_git_ou_config_ilegivel_nao_quebra(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "a", "")
            cria(dev, "b", "", extra_git="\x00lixo [remote\n")
            ps = self.projetos(dev)
            self.assertNotIn("mesmo repositório", kit_projetos.linha(ps["a"]))
            self.assertNotIn("mesmo repositório", kit_projetos.linha(ps["b"]))


class TestSecaoRepetida(unittest.TestCase):
    TEXTO = ("---\nfrente: x\napelidos: \nstatus: em andamento\natualizado: 2026-12-16\nresumo: r\n---\n"
             "## Objetivo\nx\n## Feito\n## Falta\n## Decisões\n## Em aberto\n## Falta (migrado)\n## Falta\n- velho\n")

    def test_leitura_usa_a_primeira_como_a_gravacao(self):
        with casa_falsa() as (home, _):
            arq = home / "x.md"
            arq.write_text(self.TEXTO.replace("## Falta (migrado)\n", ""), encoding="utf-8")
            info = kit_situacao.ler(arq)
            # a primeira seção "Falta" é a vazia (antes de Decisões); a repetida, com "- velho", fica de fora
            self.assertIsNone(kit_situacao.secao(info, "Falta"))
            self.assertEqual(kit_situacao.linhas_da_secao(info, "Falta"), [])

    def test_gravacao_cai_na_mesma_seccao_que_a_leitura(self):
        sys.path.insert(0, str(KIT))
        import kit as kit_py
        with casa_falsa() as (home, _):
            arq = home / "x.md"
            arq.write_text(self.TEXTO.replace("## Falta (migrado)\n", ""), encoding="utf-8")
            kit_py._acrescenta_na_secao(arq, "Falta", "- novo")
            info = kit_situacao.ler(arq)
            self.assertEqual(kit_situacao.linhas_da_secao(info, "Falta"), ["- novo"])


def ler_apelidos(base):
    info = kit_situacao.ler(Path(base) / "docs/situacao.md")
    return kit_situacao.lista(info["campos"].get("apelidos"))


class TestComandoApelido(unittest.TestCase):
    def monta(self, home):
        dev = home / "dev"
        dev.mkdir()
        a = projeto(dev, "primeiro")
        b = projeto(dev, "beta")
        return a, b

    def test_grava_no_campo_apelidos_e_nao_duplica(self):
        with casa_falsa() as (home, _):
            a, _b = self.monta(home)
            r = kit(home, "apelido", "primeiro", "Meu Atalho")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(ler_apelidos(a), ["Meu Atalho"])
            r = kit(home, "apelido", "primeiro", "meu atalho")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("já", r.stdout)
            r = kit(home, "apelido", "primeiro", "outro")
            self.assertEqual(ler_apelidos(a), ["Meu Atalho", "outro"])
            self.assertEqual(kit_situacao.validar(kit_situacao.ler(a / "docs/situacao.md"), "projeto", "primeiro"), [])

    def test_recusa_curta_e_generica(self):
        with casa_falsa() as (home, _):
            a, _b = self.monta(home)
            for palavra in ("ab", "x", "  ", "ponto", "Card", "fila", "home", "v2", "central", "API", "Cêntral",
                            "uma,duas", "linha\nnova"):
                r = kit(home, "apelido", "primeiro", palavra)
                self.assertEqual(r.returncode, 1, f"{palavra!r}: {r.stdout}{r.stderr}")
            self.assertEqual(ler_apelidos(a), [])

    def test_expressao_com_palavra_generica_vale(self):
        with casa_falsa() as (home, _):
            a, _b = self.monta(home)
            r = kit(home, "apelido", "primeiro", "central do bairro")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(ler_apelidos(a), ["central do bairro"])

    def test_apelido_de_outro_projeto_grava_e_avisa(self):
        with casa_falsa() as (home, _):
            a, b = self.monta(home)
            kit(home, "apelido", "primeiro", "compartilhado")
            r = kit(home, "apelido", "beta", "compartilhado")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("agora serve para dois, vou perguntar", r.stdout)
            self.assertEqual(ler_apelidos(b), ["compartilhado"])

    def test_projeto_inexistente_ambiguo_ou_sem_situacao(self):
        with casa_falsa() as (home, _):
            a, _b = self.monta(home)
            (home / "dev/seminfo").mkdir()
            self.assertEqual(kit(home, "apelido", "naoexiste", "algo").returncode, 1)
            self.assertEqual(kit(home, "apelido", "seminfo", "algo").returncode, 1)
            self.assertEqual(kit(home, "apelido", "primeiro").returncode, 2)
            self.assertEqual(kit(home, "apelido").returncode, 2)

    def test_so_producao_nao_grava(self):
        with casa_falsa() as (home, _):
            self.monta(home)
            prod = home / "www"
            projeto(prod, "soprod")
            cfg = home / "cfg.json"
            import json
            cfg.write_text(json.dumps({"dev": str(home / "dev"), "prod": str(prod), "nginx": []}), encoding="utf-8")
            from testes.ajuda import rodar
            from testes.test_kit import KIT_PY
            antes = (prod / "soprod/docs/situacao.md").read_text(encoding="utf-8")
            r = rodar(KIT_PY, "apelido", "soprod", "algum", home=home, KIT_CONFIG=cfg)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertEqual((prod / "soprod/docs/situacao.md").read_text(encoding="utf-8"), antes)

    def test_copia_de_trabalho_nao_grava_apelido(self):
        with casa_falsa() as (home, _):
            self.monta(home)
            (home / "dev/beta/.git").write_text("gitdir: /x/.git/worktrees/b\n", encoding="utf-8")
            r = kit(home, "apelido", "beta", "novidade")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("cópia de trabalho", r.stdout)
            self.assertEqual(ler_apelidos(home / "dev/beta"), [])

    def test_cabecalho_sem_a_linha_apelidos(self):
        with casa_falsa() as (home, _):
            a, _b = self.monta(home)
            arq = a / "docs/situacao.md"
            arq.write_text(arq.read_text(encoding="utf-8").replace("apelidos: \n", ""), encoding="utf-8")
            r = kit(home, "apelido", "primeiro", "novidade")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(ler_apelidos(a), ["novidade"])


class TestOndePeloNomeExato(unittest.TestCase):
    def test_pasta_com_nome_generico_se_acha_pelo_nome_inteiro(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            for n in ("ponto", "fila", "card", "home", "central", "v2"):
                cria(dev, n, "")
            cria(dev, "outro", "")
            for n in ("ponto", "fila", "card", "home", "central", "v2"):
                r = kit(home, "onde", n)
                self.assertEqual(r.returncode, 0, f"{n}: {r.stdout}{r.stderr}")
                self.assertIn(f"[kit] {n} ", r.stdout)
            r = kit(home, "onde", "Central")
            self.assertEqual(r.returncode, 0, r.stdout)

    def test_palavra_generica_no_meio_de_frase_continua_sem_casar(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "central", "")
            r = kit(home, "onde", "abre a central de ajuda")
            self.assertEqual(r.returncode, 1, r.stdout)
            achados, _ = kit_projetos.citados("abre a central de ajuda", kit_projetos.projetos(cfg_de(dev)))
            self.assertEqual(achados, [])


class TestApelidoPreservaOArquivo(unittest.TestCase):
    """`kit apelido` mexe só na linha `apelidos:`: o resto do arquivo fica byte a byte como estava."""

    def monta(self, home, conteudo):
        dev = home / "dev"
        dev.mkdir()
        p = dev / "primeiro"
        (p / "docs").mkdir(parents=True)
        arq = p / "docs/situacao.md"
        arq.write_bytes(conteudo)
        return p, arq

    CAB = "---\nprojeto: primeiro\napelidos: a1,  b2 ,c3\nstatus: em andamento\natualizado: 2026-12-16\nresumo: r\n---\n## Frentes\n"

    def test_duas_linhas_apelidos_leitura_e_gravacao_usam_a_primeira(self):
        with casa_falsa() as (home, _):
            txt = self.CAB.replace("status:", "apelidos: segundo\nstatus:")
            p, arq = self.monta(home, txt.encode())
            self.assertEqual(ler_apelidos(p), ["a1", "b2", "c3"])
            r = kit(home, "apelido", "primeiro", "novidade")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(ler_apelidos(p), ["a1", "b2", "c3", "novidade"])
            self.assertEqual(arq.read_text(encoding="utf-8"), txt.replace("c3\n", "c3, novidade\n"))

    def test_espacamento_dos_outros_apelidos_fica(self):
        with casa_falsa() as (home, _):
            p, arq = self.monta(home, self.CAB.encode())
            kit(home, "apelido", "primeiro", "novidade")
            self.assertIn("apelidos: a1,  b2 ,c3, novidade\n", arq.read_text(encoding="utf-8"))

    def test_crlf_fica_e_apelido_e_lido(self):
        with casa_falsa() as (home, _):
            bruto = self.CAB.replace("\n", "\r\n").encode()
            p, arq = self.monta(home, bruto)
            self.assertEqual(ler_apelidos(p), ["a1", "b2", "c3"])
            r = kit(home, "apelido", "primeiro", "novidade")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(arq.read_bytes(), bruto.replace(b"c3\r\n", b"c3, novidade\r\n"))

    def test_crlf_sem_a_linha_apelidos_insere_com_crlf(self):
        with casa_falsa() as (home, _):
            bruto = self.CAB.replace("apelidos: a1,  b2 ,c3\n", "").replace("\n", "\r\n").encode()
            p, arq = self.monta(home, bruto)
            r = kit(home, "apelido", "primeiro", "novidade")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(arq.read_bytes(), bruto.replace(b"projeto: primeiro\r\n",
                                                             b"projeto: primeiro\r\napelidos: novidade\r\n"))

    def test_sem_quebra_final_continua_sem(self):
        with casa_falsa() as (home, _):
            bruto = (self.CAB + "ultima linha").encode()
            p, arq = self.monta(home, bruto)
            kit(home, "apelido", "primeiro", "novidade")
            self.assertEqual(arq.read_bytes(), bruto.replace(b"c3\n", b"c3, novidade\n"))

    def test_permissao_do_arquivo_fica(self):
        with casa_falsa() as (home, _):
            p, arq = self.monta(home, self.CAB.encode())
            os.chmod(arq, 0o640)
            kit(home, "apelido", "primeiro", "novidade")
            self.assertEqual(stat.S_IMODE(arq.stat().st_mode), 0o640)

    def test_link_simbolico_grava_no_destino(self):
        with casa_falsa() as (home, _):
            p, arq = self.monta(home, b"")
            arq.unlink()
            destino = home / "guardado.md"
            destino.write_bytes(self.CAB.encode())
            arq.symlink_to(destino)
            r = kit(home, "apelido", "primeiro", "novidade")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(arq.is_symlink())
            self.assertIn("c3, novidade", destino.read_text(encoding="utf-8"))

    def test_arquivo_que_nao_e_utf8_da_erro_curto_e_nao_altera(self):
        with casa_falsa() as (home, _):
            bruto = self.CAB.encode() + b"caf\xe9 em latin-1\n"
            p, arq = self.monta(home, bruto)
            r = kit(home, "apelido", "primeiro", "novidade")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertNotIn("Traceback", r.stdout + r.stderr)
            self.assertLess(len((r.stdout + r.stderr).splitlines()), 4)
            self.assertEqual(arq.read_bytes(), bruto)
            self.assertEqual([f.name for f in arq.parent.iterdir()], ["situacao.md"])


class TestFrasesDaPeneira(unittest.TestCase):
    """Os 3 casos-problema do plano (apelido único, versões, cópia de trabalho), com nomes inventados."""

    def test_tres_casos_juntos(self):
        with casa_falsa() as (home, _):
            dev = home / "dev"
            cria(dev, "balcao", "chamados, atendimento, central do bairro, gerador de ordens, praca")
            cria(dev, "pombal", "praca, chat pombal")
            cria(dev, "buscaprod", "busca prod, prod busca")
            cria(dev, "buscaprodv2", "busca prod, prod busca")
            cria(dev, "campo", "clube, clube azul", extra_git="")
            cria(dev, "campo-copia", "clube, clube azul", git_arquivo=True)
            lp = kit_projetos.projetos(cfg_de(dev))
            self.assertEqual(nomes(kit_projetos.citados("chamados da praca", lp)[0]), ["balcao"])
            self.assertEqual(kit_projetos.citados("chamados da praca", lp)[1], {})
            achados, ambiguos = kit_projetos.citados("busca prod", lp)
            self.assertEqual(achados, [])
            self.assertEqual(sorted(sum(ambiguos.values(), [])), ["buscaprod", "buscaprodv2"])
            self.assertEqual(nomes(kit_projetos.citados("clube", lp)[0]), ["campo"])
            self.assertEqual(nomes(kit_projetos.citados("central do bairro", lp)[0]), ["balcao"])


if __name__ == "__main__":
    unittest.main()
