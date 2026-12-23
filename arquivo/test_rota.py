"""kit_rota (beta.8): a rota só manda perguntar quando falta objeto ou a palavra é realmente destrutiva."""
import sys
import unittest

from testes.ajuda import KIT

sys.path.insert(0, str(KIT))
import kit_rota  # noqa: E402


def linhas(texto, locais=()):
    return kit_rota.rota(texto, locais, urgencia=False)["linhas"]


def tem(texto, trecho, locais=()):
    return any(trecho in l for l in linhas(texto, locais))


class TestPedidoClaroNaoPergunta(unittest.TestCase):
    def test_verbo_e_objeto_claros_nao_viram_duvida_nem_nao_aja(self):
        claros = [
            "tira o redirecionamento do chat", "remove o redirecionamento antigo do nginx",
            "desativa o modo de manutenção do site", "substitui o logotipo da home pelo novo",
            "ajusta o botão de salvar da tela de reservas", "troca a cor do menu lateral",
            "cancela o agendamento duplicado de teste do staging", "limpa o cache de views do staging",
            "coloca o rodapé novo na página inicial",
        ]
        for pedido in claros:
            with self.subTest(pedido=pedido):
                texto = " ".join(linhas(pedido))
                self.assertNotIn("dúbio", texto)
                self.assertNotIn("não aja", texto)
                self.assertNotIn("pergunte", texto)
                self.assertTrue(linhas(pedido), "ainda sugere o caminho")

    def test_pedido_claro_sem_projeto_citado_nao_e_duvida(self):
        self.assertFalse(tem("ajusta o botão de salvar", "dúbio"))
        self.assertFalse(tem("corrige o erro da tela de login", "dúbio"))

    def test_remocao_fraca_com_objeto_lembra_do_backup(self):
        self.assertTrue(tem("remove o redirecionamento antigo do nginx", "backup"))


class TestPalavraRealmenteDestrutivaPergunta(unittest.TestCase):
    def test_palavras_fortes_mantem_o_nao_aja(self):
        fortes = ["apaga o banco de teste do projeto", "apagar os pedidos antigos", "trunca a tabela de logs",
                  "faz drop da tabela pedidos", "roda um reset --hard no repositório", "faz um wipe na pasta de uploads",
                  "deleta os usuários inativos", "exclui os registros de 2024",
                  "roda migrate:fresh no banco"]
        for pedido in fortes:
            with self.subTest(pedido=pedido):
                self.assertTrue(tem(pedido, "não aja"), linhas(pedido))

    def test_destrutivo_sem_objeto_pergunta(self):
        for pedido in ("apaga", "remove isso", "limpa", "tira isso daí", "desativa tudo"):
            with self.subTest(pedido=pedido):
                self.assertTrue(tem(pedido, "pergunte") or tem(pedido, "não aja"), linhas(pedido))


class TestDubioSoSemObjeto(unittest.TestCase):
    def test_sem_objeto_continua_duvidoso(self):
        for pedido in ("ajusta isso", "troca aquilo", "corrige", "muda"):
            with self.subTest(pedido=pedido):
                self.assertTrue(tem(pedido, "dúbio"), linhas(pedido))

    def test_contador_continua_recebendo_tipo_e_palavra(self):
        r = kit_rota.rota("tira o redirecionamento do chat", (), urgencia=False)
        self.assertEqual(r["tipo"], "destrutivo")
        self.assertEqual(r["palavra"], "tir")
        self.assertIn("tir", kit_rota.PALAVRAS)
        r = kit_rota.rota("ajusta o botão de salvar da tela", (), urgencia=False)
        self.assertEqual((r["tipo"], r["palavra"]), ("alterar", "ajust"))


if __name__ == "__main__":
    unittest.main()
