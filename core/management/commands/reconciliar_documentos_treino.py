"""Reconciliação entre registros de documentos e arquivos no storage.

Por padrão o comando é somente leitura: lista registros sem arquivo,
arquivos sem registro e, opcionalmente, divergências de hash/tamanho.

A remoção de arquivos órfãos exige duas flags explícitas:
``--apagar-orfaos --confirmar``. Nenhuma exclusão ocorre implicitamente.
"""

import logging

from django.core.management.base import BaseCommand, CommandError

from core.models import DocumentoTreino
from core.services.documento_treino_service import DocumentoTreinoService
from core.storages import documento_storage

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Compara DocumentoTreino com os arquivos do storage privado. "
        "Somente leitura por padrão."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--verificar-integridade",
            action="store_true",
            help="Confere SHA-256 e tamanho dos registros existentes.",
        )
        parser.add_argument(
            "--apagar-orfaos",
            action="store_true",
            help=(
                "Remove arquivos sem registro. Exige --confirmar; nunca é "
                "executado implicitamente."
            ),
        )
        parser.add_argument(
            "--confirmar",
            action="store_true",
            help="Autoriza explicitamente a operação destrutiva.",
        )

    def handle(self, *args, **options):
        if options["apagar_orfaos"] and not options["confirmar"]:
            raise CommandError(
                "--apagar-orfaos exige --confirmar de forma explícita."
            )

        try:
            arquivos = set(documento_storage.iter_arquivos())
        except Exception as exc:
            raise CommandError(
                "Não foi possível listar os arquivos do storage."
            ) from exc

        try:
            registros = list(
                DocumentoTreino.objects.all().only(
                    "id",
                    "arquivo",
                    "hash_arquivo",
                    "tamanho",
                    "status",
                )
            )
        except Exception as exc:
            raise CommandError(
                "Não foi possível ler os registros de documentos."
            ) from exc

        por_nome = {}
        sem_nome = []
        for documento in registros:
            nome = getattr(documento.arquivo, "name", "") or ""
            if nome:
                por_nome[nome] = documento
            else:
                sem_nome.append(documento)

        sem_arquivo = sem_nome + [
            documento
            for nome, documento in por_nome.items()
            if nome not in arquivos
        ]
        orfaos = sorted(arquivos - set(por_nome))

        self.stdout.write(f"Registros no banco: {len(registros)}")
        self.stdout.write(f"Arquivos no storage: {len(arquivos)}")

        self.stdout.write(f"Registros sem arquivo: {len(sem_arquivo)}")
        for documento in sem_arquivo:
            self.stdout.write(
                f"  - documento_id={documento.id} "
                f"status={documento.status} arquivo={documento.arquivo.name}"
            )

        self.stdout.write(f"Arquivos sem registro: {len(orfaos)}")
        for nome in orfaos:
            self.stdout.write(f"  - {nome}")

        divergentes = []
        if options["verificar_integridade"]:
            service = DocumentoTreinoService()
            for documento in registros:
                if not (getattr(documento.arquivo, "name", "") or ""):
                    continue
                if not service.documento_integro(documento):
                    divergentes.append(documento)

            self.stdout.write(
                f"Documentos com integridade divergente: {len(divergentes)}"
            )
            for documento in divergentes:
                self.stdout.write(
                    f"  - documento_id={documento.id} "
                    f"status={documento.status} arquivo={documento.arquivo.name}"
                )

        if not options["apagar_orfaos"]:
            self.stdout.write(
                "Modo somente leitura: nenhum arquivo foi removido."
            )
            return

        removidos = 0
        falhas = 0
        for nome in orfaos:
            # Rechecagem defensiva: nunca remover um arquivo que passou a
            # ter registro entre a listagem e a exclusão.
            if DocumentoTreino.objects.filter(arquivo=nome).exists():
                continue
            try:
                documento_storage.delete(nome)
                removidos += 1
                self.stdout.write(f"Arquivo órfão removido: {nome}")
            except Exception:
                falhas += 1
                logger.exception(
                    "Falha ao remover arquivo órfão.",
                    extra={"arquivo": nome},
                )
                self.stderr.write(f"Falha ao remover: {nome}")

        self.stdout.write(
            f"Órfãos removidos: {removidos}; falhas: {falhas}."
        )
