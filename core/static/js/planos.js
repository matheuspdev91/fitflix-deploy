(function () {

  // ============================================================
  // Helpers
  // ============================================================

  function csrfToken() {
    const match = document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function jsonPost(url, body) {
    return fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken(),
        "X-Requested-With": "XMLHttpRequest",
      },
      body: JSON.stringify(body),
      credentials: "same-origin",
      redirect: "manual",
    });
  }

  function show(id) {
    const el = document.getElementById(id);
    if (el) el.style.display = "block";
  }

  function hide(id) {
    const el = document.getElementById(id);
    if (el) el.style.display = "none";
  }

  // Estado do plano selecionado
  let selecionado = {
    plano: null,
    billing: null,
  };

  // Sinaleira de requisição em andamento (evita chamadas concorrentes).
  let requisicaoEmAndamento = false;

  // ============================================================
  // Seleção do plano
  // ============================================================

  const btnsPlano = document.querySelectorAll(".plano-card-btn");

  btnsPlano.forEach(function (btn) {
    btn.addEventListener("click", function () {
      // Se houver requisição em andamento, ignora a seleção.
      if (requisicaoEmAndamento) {
        return;
      }

      const plano = btn.getAttribute("data-plano");
      const billing = btn.getAttribute("data-billing");
      selecionado.plano = plano;
      selecionado.billing = billing;

      // Fecha estados anteriores do modal
      hide("planos-modal-sucesso");
      hide("planos-modal-erro");
      hide("planos-modal-ambiguo");
      hide("planos-modal-alerta");
      hide("planos-modal-loading");

      // Renderiza métodos de pagamento conforme o plano
      renderMetodosPagamento(plano, billing);

      // Abre modal
      const overlay = document.getElementById("planos-pagamento-overlay");
      const panel = document.getElementById("planos-pagamento-panel");
      if (overlay) overlay.style.display = "block";
      if (panel) panel.style.display = "block";

      lucide.createIcons();
    });
  });

  // Fecha modal
  const btnClose = document.getElementById("planos-pagamento-close");
  const overlay = document.getElementById("planos-pagamento-overlay");

  if (btnClose) {
    btnClose.addEventListener("click", fecharModal);
  }
  if (overlay) {
    overlay.addEventListener("click", fecharModal);
  }

  function fecharModal() {
    if (overlay) overlay.style.display = "none";
    const panel = document.getElementById("planos-pagamento-panel");
    if (panel) panel.style.display = "none";
    selecionado = { plano: null, billing: null };
    // Restaura o botão apenas quando não há requisição em andamento.
    if (!requisicaoEmAndamento) {
      restaurarBotaoContinuar();
    }
  }

  // ============================================================
  // Botão Continuar (estado e prevenção de duplicidade)
  // ============================================================

  function getBotaoContinuar() {
    return document.getElementById("planos-modal-btn-continuar");
  }

  function desabilitarBotaoContinuar() {
    const btn = getBotaoContinuar();
    if (!btn) return;
    btn.disabled = true;
    btn.textContent = "Processando...";
    btn.setAttribute("aria-busy", "true");
  }

  function restaurarBotaoContinuar() {
    const btn = getBotaoContinuar();
    if (!btn) return;
    btn.disabled = false;
    btn.textContent = "Continuar";
    btn.removeAttribute("aria-busy");
  }

  // ============================================================
  // Renderização dos métodos de pagamento
  // ============================================================

  function renderMetodosPagamento(plano, billing) {
    const container = document.getElementById("planos-modal-metodos");
    if (!container) return;

    // PIX e Boleto estão temporariamente ocultos (fora de escopo desta
    // missão: não há geração de QR Code nem boleto no backend).
    // Apenas Cartão de crédito (checkout hospedado) está disponível.
    let metodos = [];

    if (billing === "CREDIT_CARD") {
      metodos = [
        {
          chave: "CREDIT_CARD",
          label: "Cartão de crédito",
          descricao: "Pagamento seguro via checkout hospedado do Asaas.",
          fluxo: "checkout",
          disponivel: true,
        },
      ];
    } else {
      // PIX e boleto: ocultados temporariamente (indisponíveis).
      metodos = [
        {
          chave: "PIX",
          label: "PIX",
          descricao:
            "Temporariamente indisponível. Em breve, pagamento via PIX.",
          fluxo: "assinatura",
          disponivel: false,
        },
        {
          chave: "BOLETO",
          label: "Boleto bancário",
          descricao:
            "Temporariamente indisponível. Em breve, pagamento via boleto.",
          fluxo: "assinatura",
          disponivel: false,
        },
      ];
    }

    container.innerHTML = metodos
      .map(
        function (m) {
          const disabled = !m.disponivel
            ? ' disabled="disabled"'
            : '';
          const checked = m.disponivel ? ' checked' : '';
          return (
            '<label class="plano-metodo' +
            (m.disponivel ? '' : ' plano-metodo--indisponivel') +
            '">' +
            '<input type="radio" name="metodo_pagamento" value="' +
            m.chave +
            '" data-fluxo="' +
            m.fluxo +
            '" data-disponivel="' +
            m.disponivel +
            '"' +
            checked +
            disabled +
            '>' +
            '<div class="plano-metodo-card">' +
            '<div class="plano-metodo-info">' +
            '<strong>' +
            m.label +
            "</strong>" +
            '<p class="plano-metodo-desc">' +
            m.descricao +
            "</p>" +
            "</div>" +
            "</div>" +
            "</label>"
          );
        }
      )
      .join("");

    const btnContinuar = getBotaoContinuar();
    if (!btnContinuar) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = "planos-modal-btn-continuar";
      btn.className = "planos-modal-btn planos-modal-btn--primario";
      btn.textContent = "Continuar";
      container.parentNode.insertBefore(btn, container.nextSibling);
      btn.addEventListener("click", onContinuar);
    }
    // Garante estado inicial: habilitado apenas se houver método disponível.
    const algumDisponivel = metodos.some(function (m) { return m.disponivel; });
    if (algumDisponivel) {
      restaurarBotaoContinuar();
    } else {
      desabilitarBotaoContinuar();
    }
  }

  // ============================================================
  // Ação Continuar
  // ============================================================

  function onContinuar() {
    // Prevenção de chamadas concorrentes.
    if (requisicaoEmAndamento) {
      return;
    }

    const selecionadoRadio = document.querySelector(
      'input[name="metodo_pagamento"]:checked'
    );
    if (!selecionadoRadio) {
      mostrarAlerta("Selecione uma forma de pagamento.");
      return;
    }

    const metodo = selecionadoRadio.value;
    const fluxo = selecionadoRadio.getAttribute("data-fluxo");
    const disponivel =
      selecionadoRadio.getAttribute("data-disponivel") === "true";

    if (!disponivel) {
      mostrarAlerta(
        "Esta forma de pagamento está temporariamente indisponível."
      );
      return;
    }

    if (fluxo === "checkout") {
      iniciarCheckout(metodo);
    } else {
      iniciarAssinaturaDireta(metodo);
    }
  }

  // ============================================================
  // Fluxo: Checkout hospedado (Cartão de crédito)
  // ============================================================

  function iniciarCheckout(billingType) {
    hide("planos-modal-sucesso");
    hide("planos-modal-erro");
    hide("planos-modal-ambiguo");
    hide("planos-modal-alerta");
    show("planos-modal-loading");
    desabilitarBotaoContinuar();
    requisicaoEmAndamento = true;

    jsonPost("/api/checkout/criar/", {
      plano: selecionado.plano,
      billing_type: billingType,
    })
      .then(function (response) {
        // O endpoint retorna JSON em caso de sucesso (200) com o link do
        // checkout hospedado. Em caso de reserva ambígua, retorna 202.
        if (response.status === 202) {
          return response.json().then(function (data) {
            throw new AmbiguoError(
              data.error || "Contratação já em andamento.",
              data.checkout_id,
              data.status
            );
          });
        }

        if (!response.ok) {
          return response
            .json()
            .then(function (data) {
              throw new Error(
                data.error || "Erro no checkout."
              );
            });
        }

        return response.json();
      })
      .then(function (data) {
        // Sucesso: valida a presença do link antes de navegar.
        if (!data || !data.link) {
          throw new Error("Resposta do checkout sem link de pagamento.");
        }

        esconderLoading();
        requisicaoEmAndamento = false;
        // Não restaura o botão: o usuário saiu da página para o Asaas.

        // Validação explícita do destino antes de navegar.
        try {
          const urlDestino = new URL(data.link);
          if (urlDestino.protocol !== "https:") {
            throw new Error("Protocolo não permitido.");
          }
          if (urlDestino.hostname !== "asaas.com") {
            throw new Error("Destino não permitido.");
          }
        } catch (err) {
          mostrarErro("Não foi possível iniciar a contratação.");
          return;
        }

        // Navega para o checkout hospedado do Asaas.
        window.location.assign(data.link);
      })
      .catch(function (err) {
        if (err instanceof AmbiguoError) {
          // Resultado ambíguo: não repete automaticamente.
          esconderLoading();
          requisicaoEmAndamento = false;
          // Não restaura o botão: evita segunda contratação enquanto
          // a situação não for esclarecida.
          mostrarAmbiguo(
            err.checkoutId,
            err.status,
            err.message
          );
          return;
        }

        // Erro de rede ou falha 4xx/5xx.
        esconderLoading();
        requisicaoEmAndamento = false;
        restaurarBotaoContinuar();
        mostrarErro(err.message || "Erro ao processar a contratação.");
      });
  }

  // ============================================================
  // Fluxo: Assinatura direta (PIX / Boleto) — ocultados temporariamente
  // ============================================================

  function iniciarAssinaturaDireta(billingType) {
    // Mantido para compatibilidade, mas PIX/boleto estão indisponíveis.
    // Não há geração de QR Code nem boleto no backend nesta missão.
    esconderLoading();
    requisicaoEmAndamento = false;
    restaurarBotaoContinuar();
    mostrarErro(
      "Esta forma de pagamento está temporariamente indisponível."
    );
  }

  // ============================================================
  // Erro de reserva ambígua (tipo personalizado)
  // ============================================================

  function AmbiguoError(message, checkoutId, status) {
    this.name = "AmbiguoError";
    this.message = message;
    this.checkoutId = checkoutId;
    this.status = status;
  }
  AmbiguoError.prototype = Object.create(Error.prototype);
  AmbiguoError.prototype.constructor = AmbiguoError;

  // ============================================================
  // Estados modais
  // ============================================================

  function esconderLoading() {
    hide("planos-modal-loading");
  }

  function mostrarSucesso(msg) {
    const el = document.getElementById("planos-modal-sucesso-msg");
    if (el) el.textContent = msg;
    show("planos-modal-sucesso");

    const btnVer = document.getElementById("planos-modal-btn-ver-status");
    if (btnVer) {
      btnVer.onclick = function () {
        fecharModal();
        window.location.href = "/assinatura/status/";
      };
    }
  }

  function mostrarAmbiguo(checkoutId, status, msg) {
    const el = document.getElementById("planos-modal-ambiguo-msg");
    if (el) {
      el.textContent =
        msg +
        " (checkout #" +
        checkoutId +
        ", status " +
        status +
        ").";
    }
    show("planos-modal-ambiguo");

    const btnOk = document.getElementById("planos-modal-btn-ambiguo-ok");
    if (btnOk) {
      btnOk.onclick = function () {
        // Não restaura o botão: evita segunda contratação.
        // O usuário deve consultar o status comercial.
        fecharModal();
      };
    }
  }

  function mostrarErro(msg) {
    const el = document.getElementById("planos-modal-erro-msg");
    if (el) el.textContent = msg;
    show("planos-modal-erro");

    const btnTentar = document.getElementById(
      "planos-modal-btn-tentar-novamente"
    );
    if (btnTentar) {
      btnTentar.onclick = function () {
        hide("planos-modal-erro");
        selecionado = { plano: null, billing: null };
        fecharModal();
      };
    }
  }

  function mostrarAlerta(msg) {
    const el = document.getElementById("planos-modal-alerta-msg");
    const container = document.getElementById("planos-modal-alerta");
    if (el) el.textContent = msg;
    if (container) show("planos-modal-alerta");
    setTimeout(function () {
      hide("planos-modal-alerta");
    }, 4000);
  }

  // ============================================================
  // Tecla ESC fecha modal
  // ============================================================

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      fecharModal();
    }
  });

})();