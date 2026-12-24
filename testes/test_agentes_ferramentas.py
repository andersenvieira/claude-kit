"""Lista `tools` dos agentes: dev e devops precisam de WebSearch (e de WebFetch). A regra do kit manda conferir versão,
preço e API na fonte oficial; só com WebFetch o agente não acha a página."""
import re
import unittest

from testes.ajuda import RAIZ


def ferramentas(agente):
    texto = (RAIZ / "agents" / f"{agente}.md").read_text(encoding="utf-8")
    cabecalho = texto.split("---", 2)[1]
    linha = re.search(r"^tools:\s*(.+)$", cabecalho, re.MULTILINE)
    assert linha, agente
    return [t.strip() for t in linha.group(1).split(",")]


class TestFerramentasDosAgentes(unittest.TestCase):
    def test_dev_e_devops_tem_websearch_e_webfetch(self):
        for agente in ("dev", "devops"):
            with self.subTest(agente):
                lista = ferramentas(agente)
                self.assertIn("WebSearch", lista)
                self.assertIn("WebFetch", lista)
                self.assertEqual(len(lista), len(set(lista)), "ferramenta repetida")


if __name__ == "__main__":
    unittest.main()
