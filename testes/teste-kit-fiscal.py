#!/usr/bin/env python3
"""Testes do hooks/fiscal-economia.py do kit: medidor por modelo, pedido vago, trava do /clear e pedido guardado."""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = str(Path(__file__).resolve().parent.parent / 'hooks' / 'fiscal-economia.py')
spec = importlib.util.spec_from_file_location('fe', SCRIPT)
fe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fe)


def transcript_k(k):
    return json.dumps({'message': {'model': 'claude-opus-5-5', 'usage': {
        'input_tokens': k * 1000, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}}})


class RetomadaDocsCerebro(unittest.TestCase):
    def test_acha_estado_em_docs_cerebro_e_ignora_arquivo(self):
        with tempfile.TemporaryDirectory() as d:
            for rel in ("docs/ESTADO_A.md", "docs/cerebro/ESTADO_B.md", "docs/cerebro/arquivo/ESTADO_C.md"):
                os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
                Path(os.path.join(d, rel)).write_text("---\natualizado: 2026-10-27\n---\n")
            nomes = sorted(p.name for p in fe.arquivos_de_retomada(d))
            self.assertEqual(nomes, ["ESTADO_A.md", "ESTADO_B.md"])


class MedidorPorModelo(unittest.TestCase):
    def medidor(self, uso, modelo='claude-fable-5-2'):
        linha = json.dumps({'message': {'model': modelo, 'usage': {
            'input_tokens': 1000, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}}})
        with tempfile.TemporaryDirectory() as d:
            tp = os.path.join(d, 't.jsonl')
            Path(tp).write_text(linha + '\n')
            saida = {}
            with mock.patch.object(fe, 'ESTADO_DIR', fe.Path(d) / 'estado'), \
                    mock.patch.object(fe, 'uso_da_conta', return_value=uso), \
                    mock.patch.object(fe, 'responder', side_effect=lambda ev, ctx=None, msg=None: saida.update(
                        {'contexto': ctx})), \
                    mock.patch.object(fe, 'passou', side_effect=lambda medida, limite: list(limite)):
                fe.a_cada_mensagem({'session_id': 'pm', 'transcript_path': tp, 'prompt': 'oi' * 40})
            return saida.get('contexto') or ''

    def test_mostra_semanal_do_modelo_em_uso(self):
        ctx = self.medidor({'t': 0, 'h5': 83, 'sem': 11, 'por_modelo': {'opus': 3, 'fable': 10}})
        self.assertIn('sem 11%', ctx)
        self.assertIn('sem fable 10%', ctx)
        self.assertNotIn('sem opus', ctx)

    def test_sem_campo_por_modelo_nao_quebra(self):
        ctx = self.medidor({'t': 0, 'h5': 83, 'sem': 11})
        self.assertIn('sem 11%', ctx)
        self.assertNotIn('sem fable', ctx)


class TestPedidoVago(unittest.TestCase):
    NEG = ["ajusta o texto do botão", "como está o disco?", "faça um backup agora",
           "crie um teste para o login", "organiza a pasta de logs", "arruma o erro 500 no sistema",
           "preciso de um relatório do backup", "melhore o texto do aviso",
           "dá uma olhada no log do nginx", "como tá o cron do backup?"]
    POS = ["o que falta fazer?", "tem pendência?", "melhore isso", "organiza tudo", "analisar"]

    def test_negativas(self):
        for p in self.NEG:
            self.assertFalse(fe.eh_pedido_vago(p), p)

    def test_positivas(self):
        for p in self.POS:
            self.assertTrue(fe.eh_pedido_vago(p), p)


class TravaClear(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.p = [mock.patch.object(fe, 'ESTADO_DIR', fe.Path(self.d) / 'estado'),
                  mock.patch.object(fe, 'uso_da_conta', return_value=None)]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        self.tmp.cleanup()

    def roda(self, k, prompt, sessao='A'):
        tp = os.path.join(self.d, f't{k}.jsonl')
        Path(tp).write_text(transcript_k(k) + '\n')
        saida, impresso = {}, []
        with mock.patch.object(fe, 'responder', side_effect=lambda ev, ctx=None, msg=None: saida.update(
                {'contexto': ctx, 'mensagem': msg})), \
             mock.patch('builtins.print', side_effect=lambda s, *a, **kw: impresso.append(s)):
            fe.a_cada_mensagem({'session_id': sessao, 'transcript_path': tp, 'prompt': prompt, 'cwd': '/x/y'})
        return saida, [json.loads(s) for s in impresso]

    def trava(self, prompt='arruma o botão', sessao='A'):
        self.roda(101, 'pedido que cruzou', sessao)       # 1º acima de 100k: instrução do /clear
        return self.roda(101, prompt, sessao)             # 2º: travado

    def test_99k_passa(self):
        _, imp = self.roda(99, 'arruma o botão')
        _, imp2 = self.roda(99, 'outro')
        self.assertEqual(imp + imp2, [])

    def test_cruzar_100k_nao_trava_e_pede_clear(self):
        saida, imp = self.roda(101, 'arruma o botão')
        self.assertEqual(imp, [])
        self.assertIn('HORA DO /clear', saida['contexto'])
        self.assertFalse(fe._pendente_path('/x/y').exists())

    def test_depois_do_aviso_barra_e_guarda(self):
        saida, imp = self.trava()
        self.assertEqual(imp[0]['decision'], 'block')
        self.assertIn('/clear', imp[0]['reason'])
        self.assertEqual(saida, {})
        self.assertEqual(json.loads(fe._pendente_path('/x/y').read_text())['texto'], 'arruma o botão')

    def test_prefixo_fura(self):
        _, imp = self.trava('++ só isso')
        self.assertEqual(imp, [])

    def test_comando_barra_passa(self):
        _, imp = self.trava('/economia')
        self.assertEqual(imp, [])

    def inicio(self, sessao='B', source='clear', arquivos=None):
        saida = {}
        chamado = mock.Mock(return_value=arquivos or [])
        with mock.patch.object(fe, 'responder', side_effect=lambda ev, ctx=None, msg=None: saida.update(
                {'contexto': ctx, 'mensagem': msg})), \
             mock.patch.object(fe, 'arquivos_de_retomada', chamado):
            fe.inicio_de_sessao({'session_id': sessao, 'cwd': '/x/y', 'source': source})
        return saida, chamado

    def test_paralela_sem_clear_nao_recebe(self):
        """Auditoria 06/12 item 1: sessão aberta em paralelo (startup) na mesma pasta não herda o pedido."""
        self.trava()
        self.inicio('C', 'startup')
        s, _ = self.roda(5, 'outra coisa', 'C')
        self.assertNotIn('arruma o botão', s.get('contexto') or '')
        self.inicio('B', 'clear')
        s2, _ = self.roda(5, 'ok', 'B')
        self.assertIn('arruma o botão', s2['contexto'])

    def test_segunda_clear_nao_rouba(self):
        self.trava()
        self.inicio('B', 'clear')
        self.inicio('D', 'clear')
        s, _ = self.roda(5, 'ok', 'D')
        self.assertNotIn('arruma o botão', s.get('contexto') or '')

    def test_startup_e_resume_mostram_lista(self):
        """Auditoria 06/12 item 2: só source=clear esconde a lista de retomada."""
        self.trava()
        for src in ('startup', 'resume'):
            saida, chamado = self.inicio('C', src)
            chamado.assert_called()
            self.assertNotIn('Pedido guardado', saida.get('mensagem') or '')

    def test_entrega_uma_vez_em_outra_sessao(self):
        self.trava()
        self.inicio('B', 'clear')
        s1, _ = self.roda(5, 'ok', 'B')
        self.assertIn('arruma o botão', s1['contexto'])
        self.assertIn('MANDA', s1['contexto'])
        s2, _ = self.roda(5, 'ok', 'B')
        self.assertNotIn('arruma o botão', s2.get('contexto') or '')

    def test_pastas_genericas_compartilham_o_pedido(self):
        home = str(Path.home())
        self.assertEqual(fe._pendente_path(home), fe._pendente_path('/home'))
        self.assertEqual(fe._pendente_path('/home/'), fe._pendente_path('/'))
        self.assertNotEqual(fe._pendente_path('/x/y'), fe._pendente_path('/home'))

    def test_mesma_sessao_nao_recebe(self):
        self.trava()
        s, _ = self.roda(5, '++ outra', 'A')
        self.assertNotIn('arruma o botão', s.get('contexto') or '')

    def test_velho_ignorado(self):
        self.trava()
        p = fe._pendente_path('/x/y')
        d = json.loads(p.read_text()); d['ts'] -= 31 * 60; p.write_text(json.dumps(d))
        s, _ = self.roda(5, 'ok', 'B')
        self.assertNotIn('arruma o botão', s.get('contexto') or '')
        self.assertFalse(p.exists())

    def test_sessionstart_avisa(self):
        self.trava()
        saida = {}
        with mock.patch.object(fe, 'responder', side_effect=lambda ev, ctx=None, msg=None: saida.update(
                {'contexto': ctx, 'mensagem': msg})), \
             mock.patch.object(fe, 'arquivos_de_retomada', return_value=[]):
            fe.inicio_de_sessao({'session_id': 'B', 'cwd': '/x/y', 'source': 'clear'})
        self.assertIn('Pedido guardado', saida['mensagem'])
        self.assertIn('mande ok', saida['mensagem'])

    def test_sessionstart_com_guardado_sem_lista(self):
        self.trava()
        chamado = mock.Mock(return_value=[])
        with mock.patch.object(fe, 'responder'), mock.patch.object(fe, 'arquivos_de_retomada', chamado):
            fe.inicio_de_sessao({'session_id': 'B', 'cwd': '/x/y', 'source': 'clear'})
        chamado.assert_not_called()


class TestRetornoDeAgente(unittest.TestCase):
    def test_reconhece_hand_back(self):
        self.assertTrue(fe.eh_retorno_de_agente("<task-notification>x</task-notification>"))
        self.assertTrue(fe.eh_retorno_de_agente("  <agent-message from=a>x"))
        self.assertFalse(fe.eh_retorno_de_agente("arruma o botão"))

    def test_retorno_de_agente_nao_e_barrado_nem_guardado(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(fe, 'ESTADO_DIR', fe.Path(d) / 'estado'):
            m = {"ctx_k": 150.0, "imagens": 0, "esperado": None, "atual": "claude-opus-5-5"}
            dados = {"session_id": "A", "cwd": "/x/y", "prompt": "<task-notification>pronto</task-notification>"}
            self.assertFalse(fe.travar(dados, m, True))
            self.assertFalse(fe._pendente_path("/x/y").exists())


if __name__ == '__main__':
    unittest.main()
