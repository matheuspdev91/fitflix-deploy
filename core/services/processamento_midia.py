"""Processamento de mídias de exercícios para exportação PDF.

Responsabilidade unica: converter uma mídia de exercicio (GIF, PNG, JPG,
JPEG ou WebP) em um Data URI PNG compatível com a renderizacao do WeasyPrint.

Nao mistura logica de recuperacao da mídia (URL/storage) com logica de
conversao: recebe ja o arquivo (FieldFile, bytes ou file-like) e devolve
o Data URI pronto para incorporacao no template, ou string vazia quando
nao e possivel processar.

Os arquivos originais nunca sao modificados; todo o processamento ocorre
em memoria (BytesIO).
"""

import base64
import io
from typing import Optional

from PIL import Image, ImageSequence, UnidentifiedImageError

# Formatos lidos pelo Pillow que sao considerados validos para o PDF.
# O Pillow le "JPG" como "JPEG".
FORMATOS_SUPORTADOS = {"GIF", "PNG", "JPEG", "WEBP"}


def _obter_bytes_do_arquivo(arquivo) -> Optional[bytes]:
    """Extrai bytes brutos de um arquivo de mídia.

    Aceita:
      - FieldFile (com .open/.read, storage local ou Cloudinary);
      - bytes / bytearray / memoryview ja em memoria;
      - qualquer objeto file-like com .read.

    Nao faz download HTTP nem presume que o arquivo exista fisicamente.
    Devolve None quando nao e possivel obter os bytes.
    """
    if arquivo is None:
        return None

    if isinstance(arquivo, (bytes, bytearray, memoryview)):
        return bytes(arquivo)

    # FieldFile / storage file do Django (local ou Cloudinary).
    if hasattr(arquivo, "open"):
        try:
            arquivo.open()
            dados = arquivo.read()
            return dados if dados else None
        except Exception:
            return None

    # File-like generico.
    if hasattr(arquivo, "read"):
        try:
            dados = arquivo.read()
            return dados if dados else None
        except Exception:
            return None

    return None


def processar_midia_para_pdf(arquivo) -> str:
    """Converte uma mídia de exercício em Data URI PNG.

    Entrada: arquivo de mídia (FieldFile, bytes ou file-like).
    Saída: "data:image/png;base64,...." ou "" quando não for possível
           processar (arquivo ausente, corrompido, formato não suportado,
           exceção de leitura).

    Uma falha no processamento de uma mídia nunca interrompe a
    exportação inteira: qualquer exceção resulta em string vazia.
    """
    try:
        bytes_imagem = _obter_bytes_do_arquivo(arquivo)
        if not bytes_imagem:
            return ""

        buffer_entrada = io.BytesIO(bytes_imagem)

        with Image.open(buffer_entrada) as img:
            formato = (img.format or "").upper()
            if formato not in FORMATOS_SUPORTADOS:
                return ""

            # GIF animado: extrai um frame representativo (o primeiro).
            # GIFs com um único frame e imagens estaticas seguem o fluxo
            # normal de conversao direta.
            if formato == "GIF" and getattr(img, "n_frames", 1) > 1:
                frames = list(ImageSequence.Iterator(img))
                frame = frames[0]
                frame = frame.convert("RGBA")
            else:
                modo = img.mode
                if modo in ("RGBA", "LA", "P"):
                    frame = img.convert("RGBA")
                else:
                    frame = img.convert("RGB")

            saida = io.BytesIO()
            frame.save(saida, format="PNG")
            saida.seek(0)

            dados_b64 = base64.b64encode(saida.read()).decode("ascii")
            return f"data:image/png;base64,{dados_b64}"
    except UnidentifiedImageError:
        return ""
    except (OSError, ValueError, TypeError, AttributeError):
        return ""
    except Exception:
        # Regra: falha no processamento de uma mídia nunca interrompe
        # a exportação inteira.
        return ""
