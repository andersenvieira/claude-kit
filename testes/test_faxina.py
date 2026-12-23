"""Faxina do kit (beta.9): o que saiu não volta a falar, e o instalador aposenta as peças antigas com volta.
Tudo com HOME falso; nenhum teste toca o ~/.claude real."""
import importlib.util
import json
import unittest
from pathlib import Path

from testes.ajuda import HOOKS, KIT, RAIZ, casa_falsa, rodar

SPEC = importlib.util.spec_from_file_location("instalar_faxina", RAIZ / "instalar.py")
inst = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inst)

MANIFESTO = (RAIZ / "MANIFESTO.txt").read_text(encoding="utf-8")


def snapshot(claude):
    """rel -> bytes de todo arquivo fora de backups/."""
    saida = {}
    for p in sorted(Path(claude).rglob("*")):
        rel = p.relative_to(claude).as_posix()
        if rel == "backups" or rel.startswith("backups/") or p.is_dir():
            continue
        saida[rel] = p.read_bytes()
    return saida


def instalar(home, *args):
    return rodar(RAIZ / "instalar.py", *args, home=home, timeout=120)


def por_antigos(claude, *rels):
    for rel in rels:
        alvo = claude / rel
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_text(f"# antigo {rel}\n", encoding="utf-8")


def um_hook(comando, matcher=None):
    g = {"hooks": [{"type": "command", "command": comando, "timeout": 5}]}
    if matcher:
        g["matcher"] = matcher
    return g


def comandos(claude):
    s = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
    return [h["command"] for gs in s.get("hooks", {}).values() for g in gs for h in g.get("hooks", [])]


class TestSemRota(unittest.TestCase):
    def projeto(self, home):
        base = home / "dev" / "meuapp" / "docs"
        base.mkdir(parents=True)
        (base / "situacao.md").write_text("---\nprojeto: meuapp\nresumo: x\n---\n## Frentes\n", encoding="utf-8")

    def rodar_hook(self, home, prompt):
        return rodar(HOOKS / "projeto-citado.py", home=home, entrada=json.dumps({"prompt": prompt}))

    def test_so_a_linha_kit_sem_rota_e_sem_contador(self):
        with casa_falsa() as (home, claude):
            self.projeto(home)
            for prompt in ("Publica", "apaga o banco do meuapp", "corrige o meuapp que está quebrado",
                           "urgente: o meuapp está fora"):
                r = self.rodar_hook(home, prompt)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("[rota]", r.stdout, prompt)
            self.assertIn("[kit] meuapp", self.rodar_hook(home, "corrige o meuapp").stdout)
            self.assertEqual(self.rodar_hook(home, "Publica").stdout, "")
            self.assertFalse((claude / "state" / "kit-rota.jsonl").exists())

    def test_modulos_de_rota_sairam_do_pacote(self):
        for nome in ("kit_rota.py", "kit_contador.py"):
            self.assertFalse((KIT / nome).exists(), nome)
            self.assertNotIn(nome, MANIFESTO)
            self.assertTrue((RAIZ / "arquivo" / nome).is_file(), f"{nome} foi movido, não apagado")


class Aposentadoria(unittest.TestCase):
    """Instalação por cima de uma versão antiga: a peça sai do lugar, fica no backup e --voltar devolve."""

    def conferir_ida_e_volta(self, rels, settings=None, sobram=()):
        with casa_falsa() as (home, claude):
            por_antigos(claude, *rels)
            if settings is not None:
                (claude / "settings.json").write_text(json.dumps(settings(claude), indent=2), encoding="utf-8")
            antes = snapshot(claude)

            sim = instalar(home)
            self.assertEqual(sim.returncode, 0, sim.stdout + sim.stderr)
            self.assertEqual(snapshot(claude), antes, "a simulação não muda nada")
            for rel in rels:
                if rel not in sobram:
                    self.assertIn(rel, sim.stdout, "a simulação mostra o que vai aposentar")

            r = instalar(home, "--aplicar")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for rel in rels:
                if rel in sobram:
                    self.assertTrue((claude / rel).is_file(), rel)
                    continue
                self.assertFalse((claude / rel).exists(), rel)
                copias = list((claude / "backups").glob(f"kit-*/arquivos/{rel}"))
                self.assertEqual(len(copias), 1, f"{rel} fica guardado no backup")
                self.assertEqual(copias[0].read_bytes(), antes[rel])
            depois_cmds = comandos(claude)

            de_novo = instalar(home, "--aplicar")
            self.assertEqual(de_novo.returncode, 0, de_novo.stdout + de_novo.stderr)
            self.assertIn("Já está em dia", de_novo.stdout)

            volta = instalar(home, "--voltar", "--aplicar")
            self.assertEqual(volta.returncode, 0, volta.stdout + volta.stderr)
            self.assertEqual(snapshot(claude), antes)
            return depois_cmds, r.stdout


class TestAposentaRota(Aposentadoria):
    def test_modulos_antigos_vao_para_o_backup_e_voltam(self):
        self.conferir_ida_e_volta(["kit/kit_rota.py", "kit/kit_contador.py"])


if __name__ == "__main__":
    unittest.main()
