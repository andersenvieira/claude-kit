"""estado_em_dia (Stop) e guarda-docs: o ESTADO do MESMO assunto é atualizado em vez de pedir arquivo novo;
sobrescrever ESTADO de outro assunto continua proibido."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from testes.ajuda import HOOKS, casa_falsa, rodar

sys.path.insert(0, str(HOOKS))
import estado_em_dia as ee  # noqa: E402

SID = "sessao-1"
AGORA = 1_800_000_000.0  # fixo; o transcript usa instantes antes disso


def iso(epoch):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def uso(ferramenta, caminho, quando):
    return json.dumps({"type": "assistant", "timestamp": iso(quando), "message": {"content": [
        {"type": "tool_use", "name": ferramenta, "input": {"file_path": caminho}}]}})


def estado(pasta, nome, assunto="login"):
    p = pasta / nome
    p.write_text(f"---\nassunto: {assunto}\ntitulo: t\nultimo: 16/12\natualizado: 2026-12-16\nresumo: r\nstatus: aberto\n---\n"
                 "## Feito\n- a\n## Falta\n- b\n", encoding="utf-8")
    return p


class Base(unittest.TestCase):
    def setUp(self):
        self._cm = casa_falsa()
        self.home, self.claude = self._cm.__enter__()
        self.docs = self.home / "docs"
        self.docs.mkdir()
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home),
                                                "KIT_DIR": str(self.claude / "kit"),
                                                "KIT_ESTADO_DIR": str(self.docs)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self._cm.__exit__(None, None, None)

    def decidir(self, linhas):
        dados = {"session_id": SID, "cwd": str(self.home / "dev" / "app"), "transcript_path": ""}
        return ee.decidir(dados, agora=AGORA, linhas=linhas)


class TestStopAtualizaOMesmoAssunto(Base):
    def codigo(self, quando=AGORA - 3000):
        return uso("Edit", str(self.home / "dev/app/login.py"), quando)

    def test_sem_estado_nenhum_pede_arquivo_novo(self):
        txt = self.decidir([self.codigo()])
        self.assertIn("crie", txt)
        self.assertIn("ESTADO_<TEMA>.md", txt)

    def test_estado_lido_na_sessao_vira_o_alvo_da_atualizacao(self):
        estado(self.docs, "ESTADO_login.md")
        linhas = [uso("Read", str(self.docs / "ESTADO_login.md"), AGORA - 4000), self.codigo()]
        txt = self.decidir(linhas)
        self.assertIn("ESTADO_login.md", txt)
        self.assertIn("mesmo assunto", txt)
        self.assertIn("Edit", txt)
        self.assertIn("atualize", txt)
        self.assertIn("outro assunto", txt)          # nunca sobrescrever o de outro assunto
        self.assertIn("Só se nenhum", txt)           # arquivo novo só quando nenhum é do mesmo assunto

    def test_estado_citado_por_bash_na_sessao_tambem_conta_como_lido(self):
        estado(self.docs, "ESTADO_login.md")
        cat = json.dumps({"type": "assistant", "timestamp": iso(AGORA - 4000), "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": f"cat {self.docs}/ESTADO_login.md"}}]}})
        self.assertIn("ESTADO_login.md", self.decidir([cat, self.codigo()]))

    def test_estado_que_a_sessao_nao_leu_nao_e_oferecido_mas_o_pedido_diz_para_atualizar_se_for_do_assunto(self):
        estado(self.docs, "ESTADO_pagamento.md", "pagamento")      # existe, mas a sessao nao tocou nele
        txt = self.decidir([self.codigo()])
        self.assertNotIn("ESTADO_pagamento.md", txt)               # nao induz a editar o ESTADO de outro assunto
        self.assertIn("ESTADO_<TEMA>.md", txt)
        self.assertIn("mesmo assunto", txt)
        self.assertIn("Edit", txt)
        self.assertIn("Não apague nem sobrescreva", txt)

    def test_so_os_lidos_aparecem_e_no_maximo_3(self):
        for i in range(6):
            estado(self.docs, f"ESTADO_t{i}.md", f"t{i}")
        linhas = [uso("Read", str(self.docs / f"ESTADO_t{i}.md"), AGORA - 4000 + i) for i in range(5)] + [self.codigo()]
        txt = self.decidir(linhas)
        self.assertLessEqual(txt.count("ESTADO_t"), 3)
        self.assertNotIn("ESTADO_t5.md", txt)

    def test_estado_que_a_sessao_editou_continua_sendo_o_alvo(self):
        p = estado(self.docs, "ESTADO_login.md")
        estado(self.docs, "ESTADO_pagamento.md", "pagamento")
        txt = self.decidir([uso("Edit", str(p), AGORA - 5000), self.codigo(AGORA - 3000)])
        self.assertIn("ESTADO_login.md", txt)
        self.assertNotIn("ESTADO_pagamento.md", txt)
        self.assertIn("Edit (não Write)", txt)

    def test_pedido_nunca_manda_sobrescrever(self):
        estado(self.docs, "ESTADO_login.md")
        txt = self.decidir([uso("Read", str(self.docs / "ESTADO_login.md"), AGORA - 4000), self.codigo()])
        self.assertNotRegex(txt, r"(?i)sobrescreva (o|um) ESTADO")
        self.assertIn("Não apague nem sobrescreva", txt)

    def test_sem_trabalho_novo_nao_pede_nada(self):
        estado(self.docs, "ESTADO_login.md")
        self.assertIsNone(self.decidir([]))

    def test_sem_percentual_no_texto(self):
        estado(self.docs, "ESTADO_login.md")
        self.assertNotIn("%", self.decidir([uso("Read", str(self.docs / "ESTADO_login.md"), AGORA - 4000), self.codigo()]))

    def test_sem_percentual_no_texto_do_pedido_de_arquivo_novo(self):
        self.assertNotIn("%", self.decidir([self.codigo()]))


class TestGuardaDocsMesmoAssunto(unittest.TestCase):
    HOOK = HOOKS / "guarda-docs.py"

    def chamar(self, home, ferramenta, caminho, **ti):
        entrada = {"tool_name": ferramenta, "tool_input": {"file_path": str(caminho), **ti}}
        r = rodar(self.HOOK, home=home, entrada=json.dumps(entrada))
        return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else None

    def test_edit_no_estado_do_mesmo_assunto_passa(self):
        with casa_falsa() as (home, _):
            docs = home / "docs"
            docs.mkdir()
            p = estado(docs, "ESTADO_login.md")
            r = self.chamar(home, "Edit", p, old_string="- b", new_string="- b\n- c")
            self.assertIsNone(r)
            r = self.chamar(home, "Edit", p, old_string="assunto: login", new_string="assunto: login")
            self.assertIsNone(r)

    def test_write_sobre_estado_existente_continua_negado(self):
        with casa_falsa() as (home, _):
            docs = home / "docs"
            docs.mkdir()
            p = estado(docs, "ESTADO_login.md")
            r = self.chamar(home, "Write", p, content="---\nassunto: login\n---\n")
            self.assertEqual(r["permissionDecision"], "deny")
            self.assertIn("Edit", r["permissionDecisionReason"])

    def test_trocar_para_outro_assunto_continua_negado_e_a_mensagem_diz_o_que_pode(self):
        with casa_falsa() as (home, _):
            docs = home / "docs"
            docs.mkdir()
            p = estado(docs, "ESTADO_login.md")
            r = self.chamar(home, "Edit", p, old_string="assunto: login", new_string="assunto: pagamento")
            self.assertEqual(r["permissionDecision"], "deny")
            motivo = r["permissionDecisionReason"]
            self.assertIn("ESTADO próprio", motivo)
            self.assertIn("mesmo assunto", motivo)       # o que pode: atualizar com Edit sem trocar o assunto


if __name__ == "__main__":
    unittest.main()
