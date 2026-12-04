from django.urls import path
from django.contrib.auth import views as auth_views
from . import views

app_name = "core"

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.login_view, name="login"),
    path(
        "api/variacoes/<int:exercicio_id>/",
        views.buscar_variacoes,
        name="buscar_variacoes",),

    path("logout/", views.logout_view, name="logout"),
    path("register/", views.register_view, name="register"),
    path("alunos/novo/", views.criar_aluno, name="criar_aluno"),
    # Avaliações completas
    path("avaliacoes/nova/", views.criar_avaliacao, name="criar_avaliacao"),
    path(
        "avaliacoes/<int:id>/editar/", views.editar_avaliacao, name="editar_avaliacao"
    ),
    path(
        "avaliacoes/<int:id>/excluir/",
        views.excluir_avaliacao,
        name="excluir_avaliacao",
    ),
    path("avaliacoes/<int:id>/", views.detalhe_avaliacao, name="detalhe_avaliacao"),
    path("avaliacoes/", views.avaliacoes, name="avaliacoes"),
    path("avaliacoes/escolher-tipo/", views.escolher_tipo, name="escolher_tipo"),
    path(
        "avaliacoes/idoso/", views.criar_avaliacao_idoso, name="criar_avaliacao_idoso"
    ),
    path(
        "avaliacoes/crianca/",
        views.criar_avaliacao_crianca,
        name="criar_avaliacao_crianca",
    ),
    path(
        "treino/<int:treino_id>/exercicio/adicionar/",
        views.adicionar_exercicio,
        name="adicionar_exercicio",
    ),
    # Dashboard
    path("dashboard/<int:id>/", views.dashboard, name="dashboard"),
    # FitFlix
    path("fitflix/", views.fitflix, name="fitflix"),
    path("exercicios/novo/", views.criar_exercicio, name="criar_exercicio"),
    path("exercicio/<int:id>/", views.exercicio_detalhe, name="exercicio_detalhe"),
    path("treinos/novo/", views.criar_treino, name="criar_treino"),
    path("grupo/<int:id>/", views.lista_exercicios, name="lista_exercicios"),
    # Treinos
    path("treino/<int:treino_id>/", views.treino_detail, name="treino_detail"),
    path("aluno/<int:aluno_id>/", views.painel_aluno, name="painel_aluno"),
    path("treino/<uuid:token>/", views.ver_treino, name="ver_treino"),
    # Reset Password
    path(
        "password-reset/",
        auth_views.PasswordResetView.as_view(
            template_name="registration/password_reset_form.html",
            email_template_name="registration/password_reset_email.html",
            success_url="/password-reset/done/"
        ),
        name="password_reset",
    ),
    path(
        "password-reset/done/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="registration/password_reset_done.html"
        ),
        name="password_reset_done",
    ),
    path(
        "password-reset-confirm/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="registration/password_reset_confirm.html",
            success_url="/password-reset-complete/"
        ),
        name="password_reset_confirm",
    ),
    path(
        "password-reset-complete/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="registration/password_reset_complete.html"
        ),
        name="password_reset_complete",
    ),
    # Editar treino
    path("treino/<int:treino_id>/editar/", views.editar_treino, name="editar_treino"),
    # Divisões de treino
    path(
        "treino/<int:treino_id>/divisoes/nova/",
        views.criar_divisao,
        name="nova_divisao",
    ),
    path(
        "treino/<int:treino_id>/divisoes/<int:divisao_id>/editar/",
        views.editar_divisao,
        name="editar_divisao",
    ),
    path(
        "treino/<int:treino_id>/divisoes/<int:divisao_id>/excluir/",
        views.excluir_divisao,
        name="excluir_divisao",
    ),
    path(
        "treino/<int:treino_id>/divisoes/reordenar/",
        views.reordenar_divisoes,
        name="reordenar_divisoes",
    ),

    # Adicionar exercício (com suporte a divisão de destino)
    path(
        "treino/<int:treino_id>/exercicio/adicionar/",
        views.adicionar_exercicio,
        name="adicionar_exercicio",
    ),

    # Editar exercício de um treino (interface do personal)
    path(
        "treino/<int:treino_id>/exercicios/<int:exercicio_id>/editar/",
        views.editar_exercicio,
        name="editar_exercicio",
    ),


    # Webhook Asaas
    path(
        "webhooks/asaas/",
        views.asaas_webhook,
        name="asaas_webhook"
    ),

    path(
    "api/assinatura/criar/",
    views.criar_assinatura,
    name="criar_assinatura",
),

    path(
        "assinatura/status/",
        views.assinatura_status,
        name="assinatura_status",
    ),

    path(
        "api/checkout/criar/",
        views.criar_checkout,
        name="criar_checkout",
    ),

    path(
        "planos/",
        views.planos,
        name="planos",
    ),

    path(
        "assinatura/checkout/confirmado/",
        views.checkout_confirmado,
        name="checkout_confirmado",
    ),

    path(
        "assinatura/checkout/cancelado/",
        views.checkout_cancelado,
        name="checkout_cancelado",
    ),

    path(
        "assinatura/checkout/expirado/",
        views.checkout_expirado,
        name="checkout_expirado",
    ),
]
