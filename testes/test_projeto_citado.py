"""Hook projeto-citado (kit 4.1): ignora texto que não é do dono e entrega uma linha curta por projeto.
Nomes fictícios; HOME falso."""
import json
import sys
import unittest

from testes.ajuda import HOOKS, KIT, casa_falsa, rodar

sys.path.insert(0, str(KIT))
import kit_projetos  # noqa: E402

LIMITE = 350
MODELO = "(1 linha: o que é o projeto)"
FALAS_QUE_NAO_SAO_DO_DONO = {
    "formato real": "Another Claude session sent a message while you were working:\nmeuapp travou, olhe o meuapp",
    "lembrete antes do formato real": ("<system-reminder>\nAs tarefas estão paradas.\n</system-reminder>\n"
                                       "Another Claude session sent a message while you were working:\nmeuapp travou"),
    "lembrete": "<system-reminder>\nmeuapp mudou\n</system-reminder>",
    "tarefa": "<task-notification>\n<summary>meuapp terminou</summary>\n</task-notification>",
    "outra sessão": '<cross-session-message from="x">meuapp</cross-session-message>',
    "notificação": "[SYSTEM NOTIFICATION - NOT USER INPUT]\nmeuapp",
    "com espaço antes": "  \n\nAnother Claude session sent a message while you were working: meuapp",
}


def projeto(home, nome="meuapp", apelidos="", resumo="r", n_frentes=1, frentes_extra=""):
    base = home / "dev" / nome
    (base / "docs/frentes").mkdir(parents=True)
    itens = "".join(f"- frente{j:02d} (em andamento): r\n" for j in range(n_frentes))
    (base / "docs/situacao.md").write_text(
        f"---\nprojeto: {nome}\napelidos: {apelidos}\nstatus: em andamento\natualizado: 2026-12-16\nresumo: {resumo}\n---\n"
        f"## Frentes\n{itens}{frentes_extra}## Documentos\n## Decisões gerais\n", encoding="utf-8")
    for j in range(n_frentes):
        (base / f"docs/frentes/frente{j:02d}.md").write_text(
            f"---\nfrente: frente{j:02d}\napelidos: \nstatus: em andamento\natualizado: 2026-12-16\nresumo: r\n---\n"
            "## Objetivo\nx\n## Feito\n## Falta\n- a\n## Decisões\n## Em aberto\n", encoding="utf-8")
    return base


def hook(home, prompt):
    r = rodar(HOOKS / "projeto-citado.py", home=home, entrada=json.dumps({"prompt": prompt}))
    assert r.returncode == 0, r.stderr
    return r.stdout


def contexto(saida):
    return json.loads(saida)["hookSpecificOutput"]["additionalContext"] if saida else ""


class TestOrigemDaFala(unittest.TestCase):
    def test_texto_que_nao_e_do_dono_nao_gera_saida(self):
        with casa_falsa() as (home, _):
            projeto(home)
            for nome, fala in FALAS_QUE_NAO_SAO_DO_DONO.items():
                self.assertEqual(hook(home, fala), "", nome)

    def test_fala_do_dono_com_o_texto_no_meio_continua_valendo(self):
        with casa_falsa() as (home, _):
            projeto(home, "balcao", apelidos="chamados")
            falas = ["chamados: <task-notification> chegou assim", "o chamados recebeu <system-reminder> sem querer",
                     "no chamados apareceu Another Claude session sent a message while you were working: e agora?",
                     "chamados, veja [SYSTEM NOTIFICATION no log", "olha a <cross-session-message no chamados"]
            for fala in falas:
                self.assertIn("[kit] balcao", contexto(hook(home, fala)), fala)

    def test_funcao_de_filtro(self):
        for nome, fala in FALAS_QUE_NAO_SAO_DO_DONO.items():
            self.assertFalse(kit_projetos.fala_do_dono(fala), nome)
        for fala in ("o meuapp quebrou", "", "chamados: <task-notification>", "Another dia, outra fala"):
            self.assertTrue(kit_projetos.fala_do_dono(fala), fala)

    def test_vazio_e_barra_continuam_sem_saida(self):
        with casa_falsa() as (home, _):
            projeto(home)
            for fala in ("", "   ", "/meuapp"):
                self.assertEqual(hook(home, fala), "", repr(fala))


class TestLinhaCurta(unittest.TestCase):
    def test_projeto_com_18_frentes_mostra_uma_e_mais_17(self):
        with casa_falsa() as (home, _):
            projeto(home, n_frentes=18)
            linhas = contexto(hook(home, "o meuapp parou")).splitlines()
            linha = [l for l in linhas if l.startswith("[kit] meuapp")][0]
            self.assertIn("frente00", linha)
            self.assertNotIn("frente01", linha)
            self.assertIn("mais 17", linha)
            self.assertLessEqual(len(linha), LIMITE)

    def test_nunca_passa_de_350_mesmo_com_texto_comprido(self):
        with casa_falsa() as (home, _):
            nome = "projeto-com-nome-muito-comprido-" + "x" * 40
            projeto(home, nome, apelidos="apelidolongo", resumo="r" * 150, n_frentes=3)
            linha = [l for l in contexto(hook(home, "ajusta o apelidolongo")).splitlines() if l.startswith("[kit] proj")][0]
            self.assertLessEqual(len(linha), LIMITE, len(linha))

    def test_frente_citada_vem_primeiro(self):
        with casa_falsa() as (home, _):
            projeto(home, n_frentes=4)
            linha = [l for l in contexto(hook(home, "no meuapp, a frente03 quebrou")).splitlines()
                     if l.startswith("[kit] meuapp")][0]
            self.assertIn("frente03 (em andamento", linha)
            self.assertIn("mais 3", linha)

    def test_resumo_modelo_e_omitido_e_o_de_verdade_aparece(self):
        with casa_falsa() as (home, _):
            projeto(home, "modelo", resumo=MODELO)
            projeto(home, "pronto", resumo="agenda de reservas")
            self.assertNotIn("1 linha", contexto(hook(home, "o modelo")))
            self.assertIn("agenda de reservas", contexto(hook(home, "o pronto")))

    def test_aponta_onde_esta_o_falta_e_mantem_a_instrucao_de_leitura(self):
        with casa_falsa() as (home, _):
            projeto(home)
            ctx = contexto(hook(home, "o meuapp"))
            self.assertIn("docs/frentes/frente00.md l.", ctx)
            self.assertIn("Read com offset e limit", ctx)

    def test_sem_situacao_e_ambiguo_seguem_como_antes(self):
        with casa_falsa() as (home, _):
            (home / "dev/soumpasta").mkdir(parents=True)
            self.assertIn("sem docs/situacao.md", contexto(hook(home, "o soumpasta")))
            projeto(home, "a1", apelidos="comum2")
            projeto(home, "b1", apelidos="comum2")
            self.assertIn("'comum2' serve para a1 e b1", contexto(hook(home, "o comum2")))


if __name__ == "__main__":
    unittest.main()
