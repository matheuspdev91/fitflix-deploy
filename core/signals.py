"""Ciclo de vida dos arquivos de documentos de treino.

A exclusão física do PDF é agendada para depois do commit da transação que
removeu o registro. Assim, um rollback não apaga um arquivo que continua
referenciado. O arquivo só é removido quando não existe mais nenhum
``DocumentoTreino`` apontando para o mesmo nome.
"""

import logging

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from core.models import DocumentoTreino

logger = logging.getLogger(__name__)


@receiver(post_delete, sender=DocumentoTreino)
def agendar_exclusao_do_arquivo(sender, instance, **kwargs):
    nome = getattr(instance.arquivo, "name", "") or ""
    if not nome:
        return

    storage = instance.arquivo.storage
    documento_id = instance.pk

    def _remover():
        try:
            # Proteção contra arquivo ainda referenciado por outro registro.
            if DocumentoTreino.objects.filter(arquivo=nome).exists():
                return
            storage.delete(nome)
        except Exception:
            logger.exception(
                "Falha ao remover arquivo de documento após exclusão.",
                extra={"documento_id": documento_id},
            )

    transaction.on_commit(_remover)
