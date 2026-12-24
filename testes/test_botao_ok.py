"""beta.10, "botão registra": o ok dado na tela (AskUserQuestion) vira linha em docs/aprovacoes.md.
Cada exigência de segurança tem seu teste. Nenhum toca o ~/.claude real."""
import datetime
import importlib.util
import json
import re
import time
import unittest
from pathlib import Path

from testes.ajuda import HOOKS, RAIZ, casa_falsa, rodar

HOOK = HOOKS / "botao-ok.py"
PERGUNTA = "Publicar o meuapp (branch v2) em produção?"


def pergunta(texto=PERGUNTA, header="Ok: publicar", opcoes=("Aprovar", "Não aprovar"), **extra):
    return {"question": texto, "header": header, "multiSelect": False,
            "options": [{"label": o, "description": "d"} for o in opcoes], **extra}


class Base(unittest.TestCase):
    def setUp(self):
        ctx = casa_falsa()
        self.home, self.claude = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.proj = self.home / "dev" / "meuapp"
        (self.proj / ".git").mkdir(parents=True)
        self.arq = self.proj / "docs" / "aprovacoes.md"
        self.config = self.home / "config.json"
        self.config.write_text("{}", encoding="utf-8")
        self.n = 0

    def chamar(self, dados):
        r = rodar(HOOK, home=self.home, entrada=json.dumps(dados), KIT_CONFIG=self.config)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def dados(self, evento, perguntas, resposta=None, entrada=None, **extra):
        d = {"hook_event_name": evento, "tool_name": "AskUserQuestion", "session_id": "s1",
             "tool_use_id": f"toolu_{self.n}", "cwd": str(self.proj),
             "tool_input": {"questions": perguntas, **(entrada or {})}}
        if evento == "PostToolUse":
            d["tool_response"] = resposta
        d.update(extra)
        return d

    def fluxo(self, perguntas=None, respostas="Aprovar", antes=None, depois=None, na_resposta=None):
        """PreToolUse e PostToolUse de uma mesma chamada, como o Claude Code faz. Devolve a saída do Post."""
        self.n += 1
        perguntas = perguntas or [pergunta()]
        if not isinstance(respostas, dict):
            respostas = {p["question"]: respostas for p in perguntas}
        self.chamar(self.dados("PreToolUse", perguntas, **(antes or {})))
        resposta = {"questions": perguntas, "answers": respostas, **(na_resposta or {})}
        # no PostToolUse o tool_input já vem com as respostas que a tela colocou
        return self.chamar(self.dados("PostToolUse", perguntas, resposta, entrada={"answers": respostas},
                                      **(depois or {})))

    def linhas(self, arq=None):
        arq = arq or self.arq
        return arq.read_text(encoding="utf-8").splitlines() if arq.exists() else []


class TestGrava(Base):
    def test_aprovar_grava_a_linha_com_a_pergunta_inteira_e_a_origem(self):
        saida = self.fluxo()
        hoje = datetime.date.today().isoformat()
        self.assertEqual(self.linhas(), [f'{hoje} | publicar | [meuapp] {PERGUNTA} (Aprovar: d) | "ok dono" | botão'])
        self.assertIn(str(self.arq), saida["hookSpecificOutput"]["additionalContext"])
        self.assertIn("publicar", saida["systemMessage"])

    def test_nome_do_dono_vem_do_config(self):
        self.config.write_text(json.dumps({"dono": 'Rubens | "x"\n'}), encoding="utf-8")
        self.fluxo()
        self.assertTrue(self.linhas()[0].endswith('| "ok Rubens / x" | botão'), self.linhas())

    def test_pergunta_sanitizada_nao_cria_coluna_nem_linha(self):
        texto = 'Publicar?\n2026-01-01 | apagar | tudo | "ok dono"\r\n\ttab fim\x1b[31m'
        self.fluxo([pergunta(texto)])
        self.assertEqual(len(self.linhas()), 1)
        campos = self.linhas()[0].split(" | ")
        self.assertEqual(len(campos), 5, campos)
        self.assertEqual(campos[2], '[meuapp] Publicar? 2026-01-01 / apagar / tudo / "ok dono" tab fim [31m (Aprovar: d)')

    def test_pergunta_com_inversao_de_texto_nao_grava(self):
        self.fluxo([pergunta("Publicar \u202eoãçudorp\u202c?")])
        self.assertEqual(self.linhas(), [])

    def test_arquivo_sem_quebra_no_fim_nao_emenda_linhas(self):
        self.arq.parent.mkdir()
        self.arq.write_text("# ok", encoding="utf-8")
        self.fluxo()
        self.assertEqual(self.linhas()[0], "# ok")
        self.assertEqual(len(self.linhas()), 2)

    def test_so_as_perguntas_ok_aprovadas_viram_linha(self):
        ps = [pergunta("Publicar A?"), pergunta("Qual cor?", header="Cor"), pergunta("Fazer merge B?", "Ok: merge"),
              pergunta("Apagar C?", "Ok: apagar")]
        self.fluxo(ps, {"Publicar A?": "Aprovar", "Qual cor?": "Aprovar", "Fazer merge B?": "Aprovar",
                        "Apagar C?": "Não aprovar"})
        self.assertEqual([l.split(" | ")[1] for l in self.linhas()], ["publicar", "merge"])

    def test_descricao_do_aprovar_vai_para_a_linha_sanitizada(self):
        p = pergunta()
        p["options"][0]["description"] = "apaga o banco |\n antes de subir"
        p["options"][1]["description"] = "esta não entra"
        self.fluxo([p])
        campos = self.linhas()[0].split(" | ")
        self.assertEqual(len(campos), 5, campos)
        self.assertEqual(campos[2], f"[meuapp] {PERGUNTA} (Aprovar: apaga o banco / antes de subir)")

    def test_sem_descricao_grava_so_a_pergunta(self):
        p = pergunta()
        del p["options"][0]["description"]
        self.fluxo([p])
        self.assertEqual(self.linhas()[0].split(" | ")[2], f"[meuapp] {PERGUNTA}")

    def test_acao_de_servidor_nao_precisa_citar_a_pasta_o_projeto_vai_na_linha(self):
        self.fluxo([pergunta("Reiniciar o nginx?", "Ok: nginx")])
        self.assertIn("| [meuapp] Reiniciar o nginx? ", self.linhas()[0])

    def test_subpasta_grava_na_raiz_do_projeto(self):
        (self.proj / "app").mkdir()
        self.fluxo(antes={"cwd": str(self.proj / "app")}, depois={"cwd": str(self.proj / "app")})
        self.assertEqual(len(self.linhas()), 1)
        self.assertFalse((self.proj / "app" / "docs").exists())


class TestNaoGrava(Base):
    def nao_grava(self, **kw):
        saida = self.fluxo(**kw)
        self.assertEqual(self.linhas(), [], kw)
        return saida

    def test_outra_opcao_texto_livre_ou_parecido(self):
        for resposta in ("Não publicar", "pode publicar", "Aprovar, mas só amanhã", "aprovar", "Aprovar ",
                         "Aprovar (Recomendado)", "[No preference]", "", None, ["Aprovar"]):
            with self.subTest(resposta=resposta):
                self.nao_grava(respostas={PERGUNTA: resposta})

    def test_pergunta_sem_a_marca_ou_fora_do_formato(self):
        casos = {"header": pergunta(header="Publicar"), "sem acao": pergunta(header="Ok: "),
                 "sem Aprovar": pergunta(opcoes=("Sim", "Não")), "varias": pergunta(multiSelect=True),
                 "texto": pergunta(kind="text"), "vazia": pergunta("  ")}
        for nome, p in casos.items():
            with self.subTest(nome):
                p["multiSelect"] = nome == "varias"
                self.nao_grava(perguntas=[p])

    def test_opcoes_precisam_ser_aprovar_e_nao_aprovar(self):
        for opcoes in (("Aprovar", "Não publicar"), ("Aprovar", "Aprovar também"), ("Aprovar", "Não aprovar", "Depois"),
                       ("Aprovar",), ("Aprovar", "Aprovar"), ("Aprovar", "não aprovar")):
            with self.subTest(opcoes=opcoes):
                self.nao_grava(perguntas=[pergunta(opcoes=opcoes)])

    def test_previa_no_aprovar_nao_grava(self):
        p = pergunta()
        p["options"][0]["preview"] = "na verdade apaga tudo"
        self.nao_grava(perguntas=[p])
        self.nao_grava(na_resposta={"annotations": {PERGUNTA: {"preview": "resumo"}}})

    def test_campo_fora_da_lista_na_pergunta_ou_na_opcao_nao_grava(self):
        """A tela manda na pergunta so question, header, options e multiSelect; em cada opcao so label e description.
        Qualquer outro campo (igual na ida e na volta) e recusado: nao ha como saber o que ele faz na tela."""
        for nome, muda in {"campo novo na pergunta": lambda p: p.update(extra="x"),
                           "kind choice": lambda p: p.update(kind="choice"),
                           "campo novo na opcao": lambda p: p["options"][0].update(extra="x"),
                           "campo novo na outra opcao": lambda p: p["options"][1].update(extra="x")}.items():
            with self.subTest(nome):
                p = pergunta()
                muda(p)
                self.nao_grava(perguntas=[p])

    def test_previa_em_qualquer_opcao_nao_grava(self):
        """Igual na ida e na volta, em qualquer das duas opcoes, mesmo vazia."""
        for i in (0, 1):
            for previa in ("resumo", "", None):
                with self.subTest(opcao=i, previa=previa):
                    p = pergunta()
                    p["options"][i]["preview"] = previa
                    self.nao_grava(perguntas=[p])

    def test_cabecalho_com_mais_de_12_letras_nao_grava(self):
        """A tela limita o cabecalho a 12 caracteres, contando o "Ok: "."""
        for header in ("Ok: publicar a", "Ok: reiniciar", "Ok: " + "x" * 30):
            with self.subTest(header=header):
                self.nao_grava(perguntas=[pergunta(header=header)])
        self.fluxo([pergunta(header="Ok: publicar")])  # 12 letras: passa
        self.assertEqual(len(self.linhas()), 1)

    def test_formato_real_da_tela_continua_gravando(self):
        """24/12: tool_input so com questions e answers; opcoes so com label e description; sem multiSelect tambem."""
        p = {"question": PERGUNTA, "header": "Ok: publicar",
             "options": [{"label": "Aprovar", "description": "d"}, {"label": "Não aprovar", "description": "d"}]}
        self.fluxo([p])
        self.assertEqual(len(self.linhas()), 1)

    def test_observacao_no_aprovar_nao_vira_ok_venha_de_onde_vier(self):
        """"Aprovar" com observacao ("mas so amanha") nao e um ok: vale a annotations do tool_response e a do tool_input."""
        notas = ({PERGUNTA: {"notes": "mas só amanhã"}}, {PERGUNTA: {"preview": "resumo"}}, {PERGUNTA: "mas só amanhã"},
                 {PERGUNTA: {"notes": "x", "preview": ""}}, "mas só amanhã", ["x"])
        for nota in notas:
            for onde in ("tool_response", "tool_input", "os dois"):
                with self.subTest(nota=nota, onde=onde):
                    self.n += 1
                    ps = [pergunta()]
                    self.chamar(self.dados("PreToolUse", ps))
                    resposta = {"questions": ps, "answers": {PERGUNTA: "Aprovar"}}
                    entrada = {"answers": {PERGUNTA: "Aprovar"}}
                    if onde != "tool_input":
                        resposta["annotations"] = nota
                    if onde != "tool_response":
                        entrada["annotations"] = nota
                    self.chamar(self.dados("PostToolUse", ps, resposta, entrada=entrada))
                    self.assertEqual(self.linhas(), [])

    def test_annotations_vazia_nos_dois_lugares_ainda_grava(self):
        for vazia in ({}, {PERGUNTA: {}}, {PERGUNTA: {"notes": "", "preview": None}}):
            with self.subTest(vazia=vazia):
                self.n += 1
                ps = [pergunta()]
                self.chamar(self.dados("PreToolUse", ps))
                self.chamar(self.dados("PostToolUse", ps, {"questions": ps, "answers": {PERGUNTA: "Aprovar"},
                                                           "annotations": vazia},
                                       entrada={"answers": {PERGUNTA: "Aprovar"}, "annotations": vazia}))
                self.assertEqual(len(self.linhas()), 1)
                self.arq.unlink()

    def test_inversao_de_texto_em_qualquer_campo_de_qualquer_opcao(self):
        for i in (0, 1):
            for campo in ("description", "preview", "label", "outro"):
                with self.subTest(opcao=i, campo=campo):
                    p = pergunta()
                    p["options"][i][campo] = str(p["options"][i].get(campo, "")) + "\u202e"
                    self.nao_grava(perguntas=[p])

    def test_marca_de_direcao_tambem_nao_passa_e_a_fonte_nao_tem_caractere_invisivel(self):
        for c in ("\u200e", "\u200f", "\u061c", "\u2066"):
            with self.subTest(c=repr(c)):
                p = pergunta()
                p["options"][0]["description"] = "d" + c
                self.nao_grava(perguntas=[p])
        fonte = (RAIZ / "hooks" / "botao-ok.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]", fonte))

    def test_descricao_trocada_depois_do_pretooluse_nao_grava(self):
        self.n += 1
        self.chamar(self.dados("PreToolUse", [pergunta()]))
        p = pergunta()
        p["options"][0]["description"] = "outra coisa"
        self.chamar(self.dados("PostToolUse", [p], {"questions": [p], "answers": {PERGUNTA: "Aprovar"}}))
        self.assertEqual(self.linhas(), [])

    def test_resposta_que_nao_foi_um_clique_limpo(self):
        for extra in ({"response": "depois eu vejo"}, {"followUp": True}, {"afkTimeoutMs": 60000},
                      {"annotations": {PERGUNTA: {"notes": "só o banco não"}}},
                      {"annotations": {PERGUNTA: {"unanswered": "skipped"}}}):
            with self.subTest(extra=extra):
                self.nao_grava(na_resposta=extra)

    def test_subagente_nunca_grava(self):
        for extra in ({"agent_id": "a1"}, {"agent_type": "dev"}, {"agent_id": "a1", "agent_type": "devops"}):
            with self.subTest(extra=extra):
                self.nao_grava(antes=extra, depois=extra)
                self.nao_grava(depois=extra)

    def test_sem_o_pretooluse_nao_grava(self):
        p = [pergunta()]
        self.chamar(self.dados("PostToolUse", p, {"questions": p, "answers": {PERGUNTA: "Aprovar"}}))
        self.assertEqual(self.linhas(), [])

    def test_uma_chamada_grava_uma_vez(self):
        self.fluxo()
        p = [pergunta()]
        self.chamar(self.dados("PostToolUse", p, {"questions": p, "answers": {PERGUNTA: "Aprovar"}}))
        self.assertEqual(len(self.linhas()), 1)

    def test_chaves_das_opcoes_em_outra_ordem_na_resposta_ainda_grava(self):
        """A tela devolve as opções com as chaves em outra ordem (description antes de label): é a mesma pergunta."""
        self.n += 1
        self.chamar(self.dados("PreToolUse", [pergunta()]))
        p = pergunta()
        p["options"] = [dict(reversed(list(o.items()))) for o in p["options"]]
        p = dict(reversed(list(p.items())))
        self.assertEqual(list(p["options"][0]), ["description", "label"])
        self.chamar(self.dados("PostToolUse", [p], {"questions": [p], "answers": {PERGUNTA: "Aprovar"}}))
        self.assertEqual(len(self.linhas()), 1)

    def test_ordem_das_opcoes_texto_alterado_acrescentada_ou_retirada_continuam_recusados(self):
        def trocada(p):
            p["options"].reverse()

        def texto(p):
            p["options"][0]["description"] = "d."

        def rotulo(p):
            p["options"][1]["label"] = "Nao aprovar"

        def acrescentada(p):
            p["options"].append({"label": "Depois", "description": "d"})

        def retirada(p):
            p["options"].pop()

        def previa(p):
            p["options"][1]["preview"] = "x"

        def chave_nova(p):
            p["options"][0]["extra"] = "x"

        def pergunta_trocada(p):
            p["question"] = PERGUNTA + " "

        for muda in (trocada, texto, rotulo, acrescentada, retirada, previa, chave_nova, pergunta_trocada):
            with self.subTest(muda=muda.__name__):
                self.n += 1
                self.chamar(self.dados("PreToolUse", [pergunta()]))
                p = pergunta()
                muda(p)
                self.chamar(self.dados("PostToolUse", [p], {"questions": [p], "answers": {p["question"]: "Aprovar"}}))
                self.assertEqual(self.linhas(), [])

    def test_pergunta_diferente_da_que_passou_no_pretooluse(self):
        self.n += 1
        self.chamar(self.dados("PreToolUse", [pergunta("Ler o log?")]))
        p = [pergunta()]
        self.chamar(self.dados("PostToolUse", p, {"questions": p, "answers": {PERGUNTA: "Aprovar"}}))
        self.assertEqual(self.linhas(), [])

    def test_entrada_estranha(self):
        for resposta in (None, "erro", [], {"answers": "Aprovar"}, {}):
            with self.subTest(resposta=resposta):
                self.n += 1
                self.chamar(self.dados("PreToolUse", [pergunta()]))
                self.chamar(self.dados("PostToolUse", [pergunta()], resposta))
                self.assertEqual(self.linhas(), [])
        self.assertIsNone(self.chamar({"hook_event_name": "PostToolUse", "tool_name": "Bash"}))
        self.assertIsNone(self.chamar([]))
        self.nao_grava(antes={"tool_use_id": "../../x"}, depois={"tool_use_id": "../../x"})
        self.nao_grava(depois={"tool_name": "Bash"})

    def test_fora_de_um_projeto_grava_em_home_docs(self):
        (self.home / "docs").mkdir()
        (self.home / "solta").mkdir()
        for n, cwd in enumerate((self.home, self.home / "solta"), 1):
            with self.subTest(cwd=str(cwd)):
                self.fluxo(antes={"cwd": str(cwd)}, depois={"cwd": str(cwd)})
                linhas = self.linhas(self.home / "docs" / "aprovacoes.md")
                self.assertEqual(len(linhas), n)
                self.assertIn(f"| [máquina: {cwd.resolve()}] ", linhas[-1])

    def test_pasta_de_dev_sem_git_nao_vira_ok_da_maquina(self):
        (self.home / "docs").mkdir()
        solto = self.home / "dev" / "semgit"
        solto.mkdir()
        self.nao_grava(antes={"cwd": str(solto)}, depois={"cwd": str(solto)})
        self.assertFalse((self.home / "docs" / "aprovacoes.md").exists())

    def test_fora_de_um_projeto_ou_na_producao(self):
        site = self.home / "www" / "meuapp"
        (site / ".git").mkdir(parents=True)
        self.config.write_text(json.dumps({"prod": str(self.home / "www")}), encoding="utf-8")
        for cwd in (str(self.home), "/", str(site), str(self.home / "nao-existe"), "", None):
            with self.subTest(cwd=cwd):
                saida = self.nao_grava(antes={"cwd": cwd}, depois={"cwd": cwd})
                self.assertIn("não", saida["systemMessage"])
        self.assertFalse((self.home / "docs").exists())
        self.assertFalse((site / "docs").exists())

    def test_link_que_sai_do_projeto(self):
        fora = self.home / "fora.md"
        fora.write_text("x\n", encoding="utf-8")
        self.arq.parent.mkdir()
        self.arq.symlink_to(fora)
        saida = self.fluxo()
        self.assertEqual(fora.read_text(encoding="utf-8"), "x\n")
        self.assertIn("não", saida["systemMessage"])


class TestForaDoFormatoNegadaAntesDeAparecer(Base):
    """Pergunta "Ok:" fora do formato e negada no PreToolUse (o dono nem ve), com o que ajustar; pergunta comum nao muda."""

    def pre(self, p, entrada=None):
        self.n += 1
        return self.chamar(self.dados("PreToolUse", [p], entrada=entrada))

    def defeitos(self):
        def opcao(i, **kw):
            def f(p):
                p["options"][i].update(kw)
            return f
        return {
            "cabecalho acima de 12": lambda p: p.update(header="Ok: publicar a"),
            "previa no aprovar": opcao(0, preview="x"),
            "previa no nao aprovar": opcao(1, preview="x"),
            "previa vazia": opcao(1, preview=""),
            "campo novo na pergunta": lambda p: p.update(extra="x"),
            "campo novo na opcao": opcao(0, extra="x"),
            "varias opcoes": lambda p: p["options"].append({"label": "Depois", "description": "d"}),
            "opcao trocada": lambda p: p["options"][1].update(label="Depois"),
            "so uma opcao": lambda p: p["options"].pop(),
            "multiSelect": lambda p: p.update(multiSelect=True),
            "kind": lambda p: p.update(kind="text"),
        }

    def test_cada_defeito_e_negado_com_o_que_ajustar(self):
        for nome, muda in self.defeitos().items():
            with self.subTest(nome):
                p = pergunta()
                muda(p)
                r = self.pre(p)
                self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "deny")
                motivo = r["hookSpecificOutput"]["permissionDecisionReason"]
                self.assertIn("Ajuste", motivo)
                self.assertIn("12", motivo)
                self.assertIn("Aprovar", motivo)

    def test_campo_novo_no_topo_do_tool_input_e_negado(self):
        for entrada in ({"extra": "x"}, {"preview": True}, {"answers": {}, "outro": 1}):
            with self.subTest(entrada):
                r = self.pre(pergunta(), entrada)
                self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_metadata_e_answers_e_annotations_vazios_passam(self):
        for entrada in ({"metadata": {"source": "x"}}, {"answers": {}, "annotations": {}}, {"metadata": {}}):
            with self.subTest(entrada):
                self.assertIsNone(self.pre(pergunta(), entrada))

    def test_pergunta_comum_sem_ok_nao_e_afetada(self):
        for nome, muda in self.defeitos().items():
            with self.subTest(nome):
                p = pergunta("Qual cor?", header="Cor muito comprida")
                muda(p)
                p["header"] = "Cor muito comprida"
                self.assertIsNone(self.pre(p, {"extra": "x"}))

    def test_forma_real_segue_passando_e_grava(self):
        p = {"question": PERGUNTA, "header": "Ok: publicar",
             "options": [{"label": "Aprovar", "description": "d"}, {"label": "Não aprovar", "description": "d"}],
             "multiSelect": False}
        self.assertIsNone(self.pre(p))
        self.fluxo([pergunta()])
        self.assertEqual(len(self.linhas()), 1)

    def test_o_formato_vale_tambem_para_subagente(self):
        p = pergunta(header="Ok: publicar a")
        self.n += 1
        r = self.chamar(self.dados("PreToolUse", [p], agent_id="a1"))
        self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "deny")


class TestRecusaDepoisDoCliqueAvisaODono(Base):
    """Se a recusa vier depois do clique em Aprovar, o dono ve na tela que o ok nao foi gravado e por que."""

    def depois(self, p, resposta="Aprovar", na_resposta=None, antes=True):
        self.n += 1
        if antes:
            self.chamar(self.dados("PreToolUse", [p]))
        resp = {"questions": [p], "answers": {p["question"]: resposta}, **(na_resposta or {})}
        return self.chamar(self.dados("PostToolUse", [p], resp, entrada={"answers": resp["answers"]}))

    def test_aprovar_recusado_mostra_mensagem_de_tela_com_o_motivo(self):
        casos = {
            "observacao": (pergunta(), {"annotations": {PERGUNTA: {"notes": "só amanhã"}}}, "observação"),
            "cabecalho": (pergunta(header="Ok: publicar a"), None, "12"),
            "previa": (self.com(pergunta(), 0, preview="x"), None, "prévia"),
            "campo novo": (self.com(pergunta(), 1, extra="x"), None, "campo"),
        }
        for nome, (p, extra, trecho) in casos.items():
            with self.subTest(nome):
                r = self.depois(p, na_resposta=extra)
                tela = r["systemMessage"]
                self.assertIn("não foi gravado", tela)
                self.assertIn(trecho, tela)
                self.assertEqual(self.linhas(), [])

    def com(self, p, i, **kw):
        p["options"][i].update(kw)
        return p

    def test_sem_passar_pelo_pretooluse_tambem_avisa(self):
        r = self.depois(pergunta(), antes=False)
        self.assertIn("não foi gravado", r["systemMessage"])

    def test_nao_aprovar_nao_gera_mensagem_de_tela(self):
        r = self.depois(pergunta(), resposta="Não aprovar")
        self.assertNotIn("systemMessage", r)
        self.assertEqual(self.linhas(), [])

    def test_aprovar_limpo_continua_gravando(self):
        r = self.depois(pergunta())
        self.assertIn("ok registrado", r["systemMessage"])
        self.assertEqual(len(self.linhas()), 1)


class TestRespostaPreenchidaPeloAgente(Base):
    def pre(self, **entrada):
        self.n += 1
        return self.chamar(self.dados("PreToolUse", [pergunta()], entrada=entrada))

    def test_bloqueia_e_nao_grava(self):
        for entrada in ({"answers": {PERGUNTA: "Aprovar"}}, {"annotations": {PERGUNTA: {"notes": "ok"}}},
                        {"response": "ok"}, {"followUp": True}, {"afkTimeoutMs": 1}):
            with self.subTest(entrada=entrada):
                s = self.pre(**entrada)["hookSpecificOutput"]
                self.assertEqual((s["hookEventName"], s["permissionDecision"]), ("PreToolUse", "deny"))
                p = [pergunta()]
                self.chamar(self.dados("PostToolUse", p, {"questions": p, "answers": {PERGUNTA: "Aprovar"}}))
                self.assertEqual(self.linhas(), [])

    def test_bloqueia_tambem_em_pergunta_comum_e_passa_chamada_limpa(self):
        self.n += 1
        comum = [pergunta("Qual cor?", "Cor", ("Azul", "Verde"))]
        s = self.chamar(self.dados("PreToolUse", comum, entrada={"answers": {"Qual cor?": "Azul"}}))
        self.assertEqual(s["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.pre())
        self.assertIsNone(self.pre(answers={}, metadata={"source": "x"}))


class TestAgenteNaoRodaOHook(unittest.TestCase):
    """Rodar o script à mão com um JSON inventado seria autoaprovação: o aviso-risco bloqueia."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("aviso_risco_botao", HOOKS / "aviso-risco.py")
        cls.hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.hook)
        cls.hook.registrar = lambda *a: None

    def decisao(self, comando):
        r = self.hook.decidir({"tool_name": "Bash", "tool_input": {"command": comando}})
        return r[0] if r else None

    def test_executar_bloqueia(self):
        for c in ("python3 ~/.claude/hooks/botao-ok.py < x.json", "echo '{}' | python3 -I hooks/botao-ok.py",
                  "cat e.json | /home/u/.claude/hooks/botao-ok.py", "~/.claude/hooks/botao-ok.py",
                  "python3 -c \"import runpy; runpy.run_path('hooks/botao-ok.py', run_name='__main__')\"",
                  "cp ~/.claude/hooks/botao-ok.py /tmp/a.py && python3 /tmp/a.py", "bash -c 'hooks/botao-ok.py'",
                  "cat hooks/botao-ok.py | python3", "python3 - <<'EOF'\nexec(open('hooks/botao-ok.py').read())\nEOF",
                  "cat hooks/botao-ok.py 2>&1 | python3", "echo \"$(python3 hooks/botao-ok.py < e.json)\"",
                  "ls; cat <(hooks/botao-ok.py)", "sudo -u x python3 hooks/botao-ok.py", "X=1 ./botao-ok.py",
                  "find . -name botao-ok.py -exec python3 {} +", "echo 'hooks/botao-ok.py' | xargs python3",
                  "bash <<'EOF'\nhooks/botao-ok.py\nEOF", "git status && (hooks/botao-ok.py)",
                  "< e.json python3 hooks/botao-ok.py", "cat hooks/botao-ok.py |\npython3", "echo $((1<<n))\npython3 hooks/botao-ok.py",
                  "echo '<<X'\npython3 hooks/botao-ok.py\nX", "timeout 5 ./hooks/botao-ok.py",
                  "perl -e 'exec(\"hooks/botao-ok.py\")'"):
            with self.subTest(comando=c):
                self.assertEqual(self.decisao(c), "deny")

    def test_ler_versionar_e_testar_passa(self):
        for c in ("cat hooks/botao-ok.py", "grep -n def ~/.claude/hooks/botao-ok.py", "ls hooks/botao-ok.py",
                  "git diff hooks/botao-ok.py", "git add hooks/botao-ok.py testes/test_botao_ok.py",
                  "python3 -m unittest testes.test_botao_ok", 'git commit -m "botao-ok: ajuste em py"',
                  'grep -n "exec" hooks/botao-ok.py', "git commit -m 'corrige (botao-ok.py) e o python'",
                  "git diff hooks/botao-ok.py && python3 -m unittest testes.test_botao_ok",
                  "git log -p hooks/botao-ok.py | head -40; python3 -V",
                  "git commit -m \"$(cat <<'EOF'\nbotao-ok: roda no python\n\nver `botao-ok.py`\nEOF\n)\"",
                  "cat > /tmp/nota.md <<'EOF'\npython3 botao-ok.py\nEOF"):
            with self.subTest(comando=c):
                self.assertNotEqual(self.decisao(c), "deny")

    def test_tempo_linear_em_comando_hostil(self):
        for pedaco in ("\n", "(", "a/", '\\"', "<<a\n", "$(", "; ", "| ", "'", "` "):
            comando = "botao-ok " + pedaco * (15000 // len(pedaco))
            with self.subTest(pedaco=pedaco):
                inicio = time.monotonic()
                self.hook._roda_o_botao(comando)
                self.assertLess(time.monotonic() - inicio, 0.5)


class TestInstalacaoETextos(unittest.TestCase):
    def texto(self, rel):
        return (RAIZ / rel).read_text(encoding="utf-8")

    def test_registrado_antes_e_depois_da_pergunta(self):
        spec = importlib.util.spec_from_file_location("instalar_botao", RAIZ / "instalar.py")
        inst = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(inst)
        novo, _ = inst.acrescentar_hooks({}, lambda s: f"py /h/{s}.py")
        for evento in ("PreToolUse", "PostToolUse"):
            achados = [g.get("matcher") for g in novo["hooks"][evento]
                       if any("botao-ok" in h["command"] for h in g["hooks"])]
            self.assertEqual(achados, ["AskUserQuestion"], evento)
        self.assertIn("hooks/botao-ok.py hooks/botao-ok.py", self.texto("MANIFESTO.txt"))

    def test_nucleo_devops_e_settings_explicam_o_botao(self):
        for rel in ("nucleo/CLAUDE.md", "agents/devops.md", "settings.md"):
            t = self.texto(rel)
            for termo in ("botão", "Ok:", "Aprovar", "Não aprovar"):
                with self.subTest(arquivo=rel, termo=termo):
                    self.assertIn(termo, t)


if __name__ == "__main__":
    unittest.main()
