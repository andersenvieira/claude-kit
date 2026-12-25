"""Cabeçalho dos agentes.
- `tools`: dev e devops precisam de WebSearch (e de WebFetch). A regra do kit manda conferir versão, preço e API na
  fonte oficial; só com WebFetch o agente não acha a página.
- `model`: decisão do dono (5.0.0). Quem executa e confere usa `opus`; quem decide regra, desenho e segurança usa `fable`.
  Trocar o modelo muda custo e qualidade: só com decisão dele, e este teste segura a troca sem querer.
- `effort`: agente em modelo diferente do da conversa não herda o esforço da sessão (documentação do Claude Code,
  página model-config, lida em 25/12/2026); sem a linha, ele roda no padrão do modelo sem ninguém ter escolhido.
- `fiscal`: confere os outros; se puder editar ou chamar agente, deixa de ser fiscal."""
import re
import unittest

from testes.ajuda import RAIZ


MODELOS = {"dev": "opus", "qa": "opus", "devops": "opus", "investigador": "opus",
           "revisor-seg": "fable", "analista": "fable", "arquiteto": "fable", "fiscal": "fable"}
ESFORCOS = ("low", "medium", "high", "xhigh", "max")


def campo(agente, nome):
    texto = (RAIZ / "agents" / f"{agente}.md").read_text(encoding="utf-8")
    cabecalho = texto.split("---", 2)[1]
    linha = re.search(rf"^{nome}:\s*(.+)$", cabecalho, re.MULTILINE)
    assert linha, f"{agente} sem {nome}"
    return linha.group(1).strip()


def ferramentas(agente):
    return [t.strip() for t in campo(agente, "tools").split(",")]


class TestFerramentasDosAgentes(unittest.TestCase):
    def test_dev_e_devops_tem_websearch_e_webfetch(self):
        for agente in ("dev", "devops"):
            with self.subTest(agente):
                lista = ferramentas(agente)
                self.assertIn("WebSearch", lista)
                self.assertIn("WebFetch", lista)
                self.assertEqual(len(lista), len(set(lista)), "ferramenta repetida")

    def test_modelo_de_cada_agente_e_o_que_o_dono_decidiu(self):
        agentes = {p.stem for p in (RAIZ / "agents").glob("*.md")}
        self.assertEqual(agentes, set(MODELOS), "agente novo ou removido: decida o modelo e ponha aqui")
        for agente, modelo in MODELOS.items():
            with self.subTest(agente):
                self.assertEqual(campo(agente, "model"), modelo)
                self.assertIn(campo(agente, "effort"), ESFORCOS)

    def test_fiscal_nao_edita_nem_chama_agente(self):
        lista = ferramentas("fiscal")
        for proibida in ("Edit", "NotebookEdit", "Agent"):
            self.assertNotIn(proibida, lista)
            self.assertIn(proibida, campo("fiscal", "disallowedTools"))

    def test_nenhum_texto_do_kit_cita_modelo_de_agente_pelo_nome(self):
        """O modelo fica só no cabeçalho do agente: citado em skill ou regra, envelhece na primeira troca."""
        for pasta in ("skills", "nucleo", "agents"):
            for arq in (RAIZ / pasta).rglob("*.md"):
                corpo = arq.read_text(encoding="utf-8")
                if pasta == "agents":
                    corpo = corpo.split("---", 2)[2]
                with self.subTest(str(arq.relative_to(RAIZ))):
                    self.assertIsNone(re.search(r"\b(haiku|sonnet|opus|fable)\b", corpo, re.IGNORECASE))


if __name__ == "__main__":
    unittest.main()
