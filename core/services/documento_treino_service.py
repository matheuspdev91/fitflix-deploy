"""Geração de documentos de treino em PDF com snapshot imutável.

Fluxo centralizado (usado pelas views e pelos testes):

1. Monta uma fotografia lógica do treino (sem data de emissão/imagens).
2. Calcula uma assinatura SHA-256 dessa fotografia para detectar mudanças.
3. Se o treino mudou desde a última versão, cria ``TreinoVersao`` nova.
4. Prepara as imagens (PNG em Data URI) e renderiza o HTML existente.
5. Gera o PDF com WeasyPrint, persiste em storage privado e registra
   ``DocumentoTreino`` com hash e tamanho.

O documento emitido nunca é sobrescrito nem reconstruído a partir do
treino vivo. Se o treino for editado, a próxima emissão cria uma nova
versão; a anterior (conteúdo + PDF) permanece intacta.
"""

import hashlib
import json
import logging

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.template.loader import render_to_string
from django.utils import timezone

from core.models import DocumentoTreino, Treino, TreinoVersao
from core.services.processamento_midia import processar_midia_para_pdf

logger = logging.getLogger(__name__)

SLOGAN_PDF = "TREINE • EVOLUA • SUPERE"

_TAMANHO_BLOCO_LEITURA = 64 * 1024


class GeracaoDocumentoError(Exception):
    """Falha controlada na geração do documento de treino."""


class DocumentoDownloadError(Exception):
    """Falha controlada ao abrir/validar um documento para download."""


class DocumentoAusenteError(DocumentoDownloadError):
    """O arquivo físico não existe no storage."""


class DocumentoCorrompidoError(DocumentoDownloadError):
    """O arquivo existe, mas não corresponde ao hash/tamanho registrados."""


class StorageDocumentoIndisponivelError(DocumentoDownloadError):
    """O storage não pôde ser consultado/lido."""


class ConflitoVersaoError(Exception):
    """Conflito de concorrência detectado; a emissão deve reconsultar."""


def _letra_divisao(indice):
    """A, B, ..., Z, AA, AB... para o cabeçalho da divisão no PDF."""
    resultado = ""
    numero = indice + 1
    while numero > 0:
        numero, resto = divmod(numero - 1, 26)
        resultado = chr(65 + resto) + resultado
    return resultado


class DocumentoTreinoService:
    """Serviço único de snapshot + geração + persistência do PDF."""

    # ------------------------------------------------------------------
    # Snapshot
    # ------------------------------------------------------------------
    @staticmethod
    def _nome_personal(personal):
        if personal is None:
            return ""
        nome = (personal.get_full_name() or "").strip()
        return nome or personal.username or personal.email or ""

    @staticmethod
    def _media_ref(exercicio_treino):
        """Referência estável da mídia escolhida para o exercício."""
        variacao = exercicio_treino.variacao
        exercicio = exercicio_treino.exercicio
        for arquivo in (getattr(variacao, "gif", None), getattr(exercicio, "gif", None)):
            nome = getattr(arquivo, "name", "") if arquivo else ""
            if nome:
                return nome
        return ""

    @staticmethod
    def _imagem_src(exercicio_treino):
        """PNG em Data URI; string vazia quando não há mídia utilizável."""
        variacao = exercicio_treino.variacao
        exercicio = exercicio_treino.exercicio
        for arquivo in (getattr(variacao, "gif", None), getattr(exercicio, "gif", None)):
            if not arquivo:
                continue
            try:
                src = processar_midia_para_pdf(arquivo)
            except Exception:
                # Falha de mídia (Cloudinary indisponível, arquivo
                # corrompido etc.) nunca derruba o documento inteiro.
                src = ""
            if src:
                return src
        return ""

    def _montar_conteudo(self, treino, incluir_imagens):
        aluno = treino.aluno
        personal = aluno.personal
        criado_em = treino.criado_em

        conteudo = {
            "treino": {
                "id": treino.id,
                "nome": treino.nome,
                "descricao": treino.descricao,
                "criado_em": criado_em.isoformat() if criado_em else "",
                "criado_em_formatada": (
                    timezone.localtime(criado_em).strftime("%d/%m/%Y")
                    if criado_em
                    else ""
                ),
            },
            "personal": {
                "nome": self._nome_personal(personal),
                "email": getattr(personal, "email", "") or "",
            },
            # Apenas a identificação estritamente necessária do aluno.
            # Não inclui telefone, data de nascimento nem observações.
            "aluno": {"nome": aluno.nome},
            "divisoes": [],
        }

        divisoes = treino.divisoes.order_by("ordem", "id")
        for indice, divisao in enumerate(divisoes):
            exercicios = divisao.exercicios.select_related(
                "exercicio", "variacao"
            ).order_by("ordem", "id")
            conteudo["divisoes"].append(
                self._montar_divisao(
                    divisao, indice, exercicios, incluir_imagens
                )
            )

        # Exercícios sem divisão não podem desaparecer do documento.
        sem_divisao = (
            treino.exercicios.filter(divisao__isnull=True)
            .select_related("exercicio", "variacao")
            .order_by("ordem", "id")
        )
        if sem_divisao.exists():
            indice = len(conteudo["divisoes"])
            conteudo["divisoes"].append(
                self._montar_divisao(
                    None, indice, sem_divisao, incluir_imagens
                )
            )

        return conteudo

    def _montar_divisao(self, divisao, indice, exercicios, incluir_imagens):
        itens = []
        for exercicio_treino in exercicios:
            item = {
                "id": exercicio_treino.id,
                "ordem": exercicio_treino.ordem,
                "series": exercicio_treino.series,
                "repeticoes": exercicio_treino.repeticoes,
                "carga": exercicio_treino.carga,
                "descanso": exercicio_treino.descanso,
                "exercicio": {
                    "id": exercicio_treino.exercicio_id,
                    "nome": exercicio_treino.exercicio.nome,
                },
                "variacao": {
                    "id": exercicio_treino.variacao_id,
                    "nome": exercicio_treino.variacao.nome,
                },
                "media_ref": self._media_ref(exercicio_treino),
            }
            if incluir_imagens:
                item["imagem_src"] = self._imagem_src(exercicio_treino)
            itens.append(item)

        if divisao is None:
            nome = "Sem divisão"
            descricao = ""
            ordem = 0
        else:
            nome = divisao.nome
            descricao = divisao.descricao
            ordem = divisao.ordem

        return {
            "id": getattr(divisao, "id", None),
            "nome": nome,
            "descricao": descricao,
            "ordem": ordem,
            "letter": _letra_divisao(indice),
            "sintetica": divisao is None,
            "exercicios": itens,
        }

    # ------------------------------------------------------------------
    # Hashes
    # ------------------------------------------------------------------
    @staticmethod
    def _json_canonico(dados):
        return json.dumps(
            dados,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

    @classmethod
    def _hash(cls, dados):
        return hashlib.sha256(cls._json_canonico(dados)).hexdigest()

    def calcular_assinatura(self, treino):
        """Hash do conteúdo lógico, sem data de emissão nem imagens."""
        return self._hash(self._montar_conteudo(treino, incluir_imagens=False))

    # ------------------------------------------------------------------
    # Geração
    # ------------------------------------------------------------------
    def _renderizar_pdf(self, conteudo):
        try:
            from weasyprint import HTML
        except Exception as exc:  # pragma: no cover - depende do ambiente
            raise GeracaoDocumentoError(
                "WeasyPrint não está disponível neste ambiente."
            ) from exc

        try:
            html = render_to_string("core/treino_pdf.html", conteudo)
            pdf = HTML(
                string=html, base_url=str(settings.BASE_DIR)
            ).write_pdf()
        except GeracaoDocumentoError:
            raise
        except Exception as exc:
            raise GeracaoDocumentoError(
                "Falha ao renderizar o PDF do treino."
            ) from exc

        if not pdf or not bytes(pdf).startswith(b"%PDF"):
            raise GeracaoDocumentoError("O PDF gerado é vazio ou inválido.")
        return bytes(pdf)

    @staticmethod
    def _arquivo_disponivel(documento):
        try:
            return bool(
                documento.arquivo
                and documento.arquivo.name
                and documento.arquivo.storage.exists(documento.arquivo.name)
            )
        except Exception:
            return False

    @staticmethod
    def _extra_log(documento):
        """Campos não sensíveis para rastrear falhas por documento."""
        return {
            "documento_id": getattr(documento, "pk", None),
            "versao_id": getattr(documento, "versao_id", None),
        }

    def abrir_documento_verificado(self, documento):
        """Abre o PDF somente após conferir SHA-256, tamanho e assinatura.

        Retorna um arquivo posicionado no início, pronto para ser entregue.
        Nunca recalcula nem sobrescreve o hash esperado: se os bytes não
        corresponderem ao registro, o download é recusado.
        """
        nome = getattr(documento.arquivo, "name", "") or ""
        if not nome:
            raise DocumentoAusenteError("Documento sem arquivo registrado.")

        try:
            arquivo = documento.arquivo.open("rb")
        except FileNotFoundError as exc:
            logger.warning(
                "Arquivo de documento ausente no storage.",
                extra=self._extra_log(documento),
            )
            raise DocumentoAusenteError("Documento ausente.") from exc
        except Exception as exc:
            logger.exception(
                "Falha ao abrir documento no storage.",
                extra=self._extra_log(documento),
            )
            raise StorageDocumentoIndisponivelError(
                "Storage indisponível."
            ) from exc

        digest = hashlib.sha256()
        total = 0
        primeiros_bytes = b""
        try:
            while True:
                bloco = arquivo.read(_TAMANHO_BLOCO_LEITURA)
                if not bloco:
                    break
                if len(primeiros_bytes) < 5:
                    primeiros_bytes += bloco[: 5 - len(primeiros_bytes)]
                digest.update(bloco)
                total += len(bloco)
            arquivo.seek(0)
        except Exception as exc:
            try:
                arquivo.close()
            except Exception:
                pass
            logger.exception(
                "Falha ao ler documento no storage.",
                extra=self._extra_log(documento),
            )
            raise StorageDocumentoIndisponivelError(
                "Storage indisponível."
            ) from exc

        hash_confere = digest.hexdigest() == documento.hash_arquivo
        tamanho_confere = total == documento.tamanho
        pdf_valido = primeiros_bytes.startswith(b"%PDF")

        if not hash_confere or not tamanho_confere or not pdf_valido:
            try:
                arquivo.close()
            except Exception:
                pass
            logger.error(
                "Documento de treino com integridade inválida.",
                extra={
                    **self._extra_log(documento),
                    "tamanho_esperado": documento.tamanho,
                    "tamanho_lido": total,
                    "hash_confere": hash_confere,
                    "pdf_valido": pdf_valido,
                },
            )
            raise DocumentoCorrompidoError(
                "Documento corrompido ou divergente."
            )

        return arquivo

    def documento_integro(self, documento):
        """True apenas quando o arquivo existe e confere com o registro."""
        if (
            documento is None
            or documento.status != DocumentoTreino.STATUS_PRONTO
        ):
            return False
        try:
            arquivo = self.abrir_documento_verificado(documento)
        except DocumentoDownloadError:
            return False
        try:
            arquivo.close()
        except Exception:
            pass
        return True

    def _persistir_documento(
        self,
        versao,
        pdf_bytes,
        usuario,
        documento=None,
        permitir_substituicao=False,
    ):
        """Grava o PDF e o registro correspondente.

        ``permitir_substituicao`` é usado apenas no reparo de um registro já
        existente cujo arquivo desapareceu ou está corrompido. Um arquivo
        válido já existente nunca é sobrescrito.
        """
        nome_anterior = ""
        if documento is None:
            documento = DocumentoTreino(
                versao=versao,
                criado_por=usuario,
            )
        else:
            nome_anterior = getattr(documento.arquivo, "name", "") or ""
            if (
                not permitir_substituicao
                and self._arquivo_disponivel(documento)
            ):
                raise GeracaoDocumentoError(
                    "Já existe um arquivo emitido para esta versão."
                )

        documento.hash_arquivo = hashlib.sha256(pdf_bytes).hexdigest()
        documento.tamanho = len(pdf_bytes)
        documento.status = DocumentoTreino.STATUS_PRONTO
        if documento.criado_por_id is None:
            documento.criado_por = usuario

        nome = f"treino-{versao.treino_id}-v{versao.numero}.pdf"
        documento.arquivo.save(nome, ContentFile(pdf_bytes), save=False)
        try:
            documento.save()
        except Exception:
            # Evita arquivo órfão quando o registro não pôde ser salvo.
            logger.exception(
                "Falha ao salvar registro de documento de treino.",
                extra=self._extra_log(documento),
            )
            try:
                documento.arquivo.delete(save=False)
            except Exception:
                logger.exception(
                    "Falha ao remover arquivo após erro de registro.",
                    extra=self._extra_log(documento),
                )
            raise

        # Em reparo, o arquivo antigo (ausente/corrompido) só pode ser
        # removido depois que a transação confirmar o novo registro.
        nome_novo = documento.arquivo.name
        if nome_anterior and nome_anterior != nome_novo:
            storage = documento.arquivo.storage

            def _remover_anterior():
                try:
                    if DocumentoTreino.objects.filter(
                        arquivo=nome_anterior
                    ).exists():
                        return
                    storage.delete(nome_anterior)
                except Exception:
                    logger.exception(
                        "Falha ao remover arquivo anterior de documento.",
                        extra={"documento_id": documento.pk},
                    )

            transaction.on_commit(_remover_anterior)

        return documento

    def _ultima_versao(self, treino):
        return (
            TreinoVersao.objects.filter(treino=treino)
            .order_by("-numero")
            .first()
        )

    def _buscar_reutilizavel(self, treino, assinatura):
        """Retorna (documento íntegro ou None, última versão)."""
        ultima = self._ultima_versao(treino)
        if ultima is None or ultima.assinatura_conteudo != assinatura:
            return None, ultima

        documento = getattr(ultima, "documento", None)
        if (
            documento is not None
            and documento.status == DocumentoTreino.STATUS_PRONTO
            and self.documento_integro(documento)
        ):
            return documento, ultima
        return None, ultima

    def _persistir_nova_versao(
        self,
        treino,
        assinatura,
        conteudo,
        hash_conteudo,
        pdf_bytes,
        usuario,
    ):
        """Cria versão + documento sob lock da linha do treino.

        O render ocorre antes do lock. Se outra requisição vencer a corrida,
        a transação reconsulta a última versão e sinaliza conflito para que
        o chamador reutilize o documento já emitido.
        """
        with transaction.atomic():
            Treino.objects.select_for_update().get(pk=treino.pk)
            ultima = self._ultima_versao(treino)

            if (
                ultima is not None
                and ultima.assinatura_conteudo == assinatura
            ):
                documento = getattr(ultima, "documento", None)
                if (
                    documento is not None
                    and documento.status == DocumentoTreino.STATUS_PRONTO
                    and self.documento_integro(documento)
                ):
                    return documento, False
                raise ConflitoVersaoError

            numero = (ultima.numero if ultima is not None else 0) + 1
            try:
                versao = TreinoVersao.objects.create(
                    treino=treino,
                    numero=numero,
                    conteudo=conteudo,
                    hash=hash_conteudo,
                    assinatura_conteudo=assinatura,
                    criado_por=usuario,
                )
            except IntegrityError as exc:
                raise ConflitoVersaoError from exc

            try:
                documento = self._persistir_documento(
                    versao, pdf_bytes, usuario
                )
            except GeracaoDocumentoError:
                raise
            except Exception as exc:
                logger.exception(
                    "Falha ao persistir documento de treino.",
                    extra={"treino_id": treino.pk},
                )
                raise GeracaoDocumentoError(
                    "Não foi possível persistir o documento do treino."
                ) from exc

            return documento, True

    def _reparar_documento(
        self,
        treino,
        assinatura,
        pdf_bytes,
        usuario,
    ):
        """Rematerializa uma versão existente a partir do snapshot congelado."""
        documento_existente = None
        try:
            with transaction.atomic():
                Treino.objects.select_for_update().get(pk=treino.pk)
                ultima = self._ultima_versao(treino)
                if (
                    ultima is None
                    or ultima.assinatura_conteudo != assinatura
                ):
                    raise ConflitoVersaoError

                documento_existente = getattr(ultima, "documento", None)
                if (
                    documento_existente is not None
                    and documento_existente.status
                    == DocumentoTreino.STATUS_PRONTO
                    and self.documento_integro(documento_existente)
                ):
                    return documento_existente, False

                documento = self._persistir_documento(
                    ultima,
                    pdf_bytes,
                    usuario,
                    documento=documento_existente,
                    permitir_substituicao=True,
                )
                return documento, False
        except ConflitoVersaoError:
            raise
        except GeracaoDocumentoError:
            if documento_existente is not None:
                self._marcar_falha(documento_existente.pk)
            raise
        except Exception as exc:
            if documento_existente is not None:
                self._marcar_falha(documento_existente.pk)
            logger.exception(
                "Falha ao reparar documento de treino.",
                extra={"treino_id": treino.pk},
            )
            raise GeracaoDocumentoError(
                "Não foi possível reparar o documento do treino."
            ) from exc

    @staticmethod
    def _marcar_falha(documento_id):
        """Registra estado FALHOU sem tocar no snapshot nem no hash."""
        try:
            DocumentoTreino.objects.filter(pk=documento_id).update(
                status=DocumentoTreino.STATUS_FALHOU
            )
        except Exception:
            logger.exception(
                "Falha ao marcar documento como FALHOU.",
                extra={"documento_id": documento_id},
            )

    def emitir_documento(self, treino, usuario):
        """Emite (ou reutiliza) o documento do estado atual do treino.

        Retorna ``(documento, criou_nova_versao)``.

        Estratégia de concorrência:
        1. renderiza fora do lock;
        2. abre transação, trava a linha de ``Treino`` (PostgreSQL) e
           reconsulta a última versão;
        3. se outra requisição já emitiu o mesmo conteúdo, reutiliza;
        4. conflitos de unicidade são convertidos em reconsulta, não em
           erro genérico para o usuário.
        """
        for _tentativa in range(3):
            assinatura = self.calcular_assinatura(treino)
            reutilizavel, ultima = self._buscar_reutilizavel(
                treino, assinatura
            )
            if reutilizavel is not None:
                return reutilizavel, False

            try:
                if (
                    ultima is not None
                    and ultima.assinatura_conteudo == assinatura
                ):
                    # Versão congelada sem arquivo íntegro: reconstrói
                    # exclusivamente a partir do snapshot, nunca do treino
                    # vivo.
                    pdf_bytes = self._renderizar_pdf(ultima.conteudo)
                    return self._reparar_documento(
                        treino, assinatura, pdf_bytes, usuario
                    )

                conteudo = self._montar_conteudo(
                    treino, incluir_imagens=True
                )
                agora = timezone.localtime()
                conteudo["data_emissao"] = agora.strftime("%d/%m/%Y %H:%M")
                conteudo["emitido_em"] = agora.isoformat()
                conteudo["logo_url"] = ""
                conteudo["slogan"] = SLOGAN_PDF

                hash_conteudo = self._hash(conteudo)
                pdf_bytes = self._renderizar_pdf(conteudo)
                return self._persistir_nova_versao(
                    treino,
                    assinatura,
                    conteudo,
                    hash_conteudo,
                    pdf_bytes,
                    usuario,
                )
            except ConflitoVersaoError:
                logger.info(
                    "Conflito de emissão de PDF; reconsultando.",
                    extra={"treino_id": treino.pk},
                )
                continue
            except GeracaoDocumentoError:
                logger.exception(
                    "Falha controlada na geração de PDF.",
                    extra={"treino_id": treino.pk},
                )
                raise

        logger.error(
            "Não foi possível concluir a emissão após conflitos repetidos.",
            extra={"treino_id": treino.pk},
        )
        raise GeracaoDocumentoError(
            "Não foi possível concluir a emissão do documento."
        )

    # ------------------------------------------------------------------
    # Consulta
    # ------------------------------------------------------------------
    def documento_atual(self, treino):
        """Documento da última versão, somente se ainda refletir o treino."""
        ultima = self._ultima_versao(treino)
        if ultima is None:
            return None
        if ultima.assinatura_conteudo != self.calcular_assinatura(treino):
            return None

        documento = getattr(ultima, "documento", None)
        if (
            documento is not None
            and documento.status == DocumentoTreino.STATUS_PRONTO
            and self._arquivo_disponivel(documento)
        ):
            return documento
        return None
