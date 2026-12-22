"""
Validação de mídia do catálogo de exercícios (PDF-06.3).

Uma variação só é liberada para montagem de treinos quando a mídia está
validada no Cloudinary:

- possui referência de mídia preenchida;
- a referência é um public_id do Cloudinary;
- o recurso existe no Cloudinary;
- o formato do recurso é GIF;
- a mídia está vinculada ao exercício (relação VariacaoExercicio.exercicio).

Não se libera um registro apenas porque ``gif.name`` começa com ``fitflix/``:
o recurso é realmente consultado no Cloudinary.

A validação afeta apenas NOVAS seleções no catálogo. ExerciciosTreino já
vinculados a treinos antigos nunca são alterados, excluídos ou ocultados.
"""

from typing import Dict, Optional

import cloudinary
import cloudinary.api
from django.conf import settings

from core.models import VariacaoExercicio, VideoExercicio

# Somente public_ids nesse prefixo são considerados referência de mídia do
# catálogo FitFlix hospedada no Cloudinary.
PREFIXO_CLOUDINARY_FITFLIX = "fitflix/"

# Quando não é possível consultar o Cloudinary (indisponibilidade, credenciais
# ausentes etc.), nada é liberado: falha fechada, evitando GIFs quebrados no
# catálogo de montagem.


class ValidadorMidiaExercicio:
    """Verifica quais variações têm mídia válida no Cloudinary."""

    def __init__(self, recursos: Optional[Dict[str, dict]] = None):
        """
        :param recursos: mapa opcional ``{public_id: {"format": ..., "secure_url": ...}}``.
            Quando informado, não consulta o Cloudinary (útil em testes).
            Quando omitido, consulta o Cloudinary (com cache por processo).
        """
        self._recursos = recursos
        self._carregado = recursos is not None

    # ------------------------------------------------------------------
    # Consulta ao Cloudinary
    # ------------------------------------------------------------------
    def _configurar_cloudinary(self):
        storage = settings.CLOUDINARY_STORAGE
        cloudinary.config(
            cloud_name=storage["CLOUD_NAME"],
            api_key=storage["API_KEY"],
            api_secret=storage["API_SECRET"],
            secure=storage.get("SECURE", True),
        )

    def obter_recursos(self) -> Dict[str, dict]:
        """Retorna mapa de public_id -> dados do recurso (cacheado por processo)."""
        if self._carregado:
            return self._recursos  # type: ignore[return-value]

        self._configurar_cloudinary()
        recursos: Dict[str, dict] = {}
        cursor = None
        try:
            while True:
                kwargs = dict(
                    type="upload",
                    max_results=500,
                    prefix=PREFIXO_CLOUDINARY_FITFLIX,
                )
                if cursor:
                    kwargs["next_cursor"] = cursor
                pagina = cloudinary.api.resources(**kwargs)
                for recurso in pagina.get("resources", []):
                    recursos[recurso["public_id"]] = {
                        "format": recurso.get("format"),
                        "secure_url": recurso.get("secure_url"),
                    }
                cursor = pagina.get("next_cursor")
                if not cursor:
                    break
        except Exception:
            # Falha fechada: sem Cloudinary, sem variações liberadas.
            recursos = {}

        self._recursos = recursos
        self._carregado = True
        return self._recursos

    # ------------------------------------------------------------------
    # Decisão de disponibilidade
    # ------------------------------------------------------------------
    def _recurso_da_variacao(self, variacao: VariacaoExercicio) -> Optional[dict]:
        gif = getattr(variacao, "gif", None)
        if not gif or not getattr(gif, "name", ""):
            return None
        nome = gif.name.strip()
        if not nome.startswith(PREFIXO_CLOUDINARY_FITFLIX):
            return None
        recursos = self.obter_recursos()
        recurso = recursos.get(nome)
        if recurso is None:
            # Alguns public_ids são gravados com extensão .gif no Cloudinary.
            recurso = recursos.get(nome + ".gif")
        return recurso

    def variacao_disponivel(self, variacao: VariacaoExercicio) -> bool:
        """True quando a variação pode aparecer no catálogo de montagem."""
        gif = getattr(variacao, "gif", None)
        if not gif or not getattr(gif, "name", ""):
            # Variação existe, mas não possui mídia: ainda pode ser usada na montagem.
            return True
        recurso = self._recurso_da_variacao(variacao)
        if recurso is None:
            # Referência inválida ou recurso não encontrado no Cloudinary.
            return False
        return recurso.get("format") == "gif"

    def exercicio_tem_variacao_disponivel(self, exercicio: VideoExercicio) -> bool:
        return any(
            self.variacao_disponivel(v) for v in exercicio.variacoes.all()
        )

    # ------------------------------------------------------------------
    # Consultas filtradas (servidor)
    # ------------------------------------------------------------------
    def variacoes_disponiveis(self, queryset):
        """QuerySet com somente as variações do queryset com mídia válida."""
        ids = [v.pk for v in queryset if self.variacao_disponivel(v)]
        return queryset.filter(pk__in=ids)

    def exercicios_com_variacao_disponivel(self):
        """QuerySet de VideoExercicio com pelo menos uma variação disponível."""
        ids = [
            ex.pk
            for ex in VideoExercicio.objects.prefetch_related("variacoes").order_by(
                "grupo_muscular", "nome"
            )
            if self.exercicio_tem_variacao_disponivel(ex)
        ]
        return VideoExercicio.objects.filter(pk__in=ids).order_by(
            "grupo_muscular", "nome"
        )
