/**
 * ETAPA 4.0.6 - Interface de Revisao Visual Assistida
 * Fitflix - Revisao de GIFs Historicos
 */
const CONFIG = {
    recordsUrl: 'data/cloudinary_review_preparation_v1.json',
    decisionsUrl: '/api/decisions',
    recordsPerPage: 10
};

const STATES = [
    { value: 'PENDENTE', label: 'Pendente', class: 'status-pending' },
    { value: 'APROVADO', label: 'Aprovado', class: 'status-approved' },
    { value: 'REJEITADO', label: 'Rejeitado', class: 'status-rejected' },
    { value: 'NECESSITA_INVESTIGACAO', label: 'Necessita Investigacao', class: 'status-investigation' },
    { value: 'COMPATIVEL', label: 'Compativel', class: 'status-compatible' },
    { value: 'PARCIALMENTE_COMPATIVEL', label: 'Parcialmente Compativel', class: 'status-partial' },
    { value: 'INCOMPATIVEL', label: 'Incompativel', class: 'status-incompatible' },
    { value: 'SEM_EQUIVALENTE', label: 'Sem Equivalente', class: 'status-without-equivalent' },
    { value: 'NAO_IDENTIFICAVEL', label: 'Nao Identificavel', class: 'status-not-identifiable' }
];

const state = {
    records: [],
    decisions: {},
    currentIndex: 0,
    totalReviewed: 0,
    filteredRecords: []
};

const elements = {
    grid: document.querySelector('.grid'),
    search: document.getElementById('search'),
    filterMuscular: document.getElementById('filter-muscular'),
    filterState: document.getElementById('filter-state'),
    progressBar: document.querySelector('.progress-bar-fill'),
    progressText: document.querySelector('.progress-text'),
    prevBtn: document.getElementById('prev'),
    nextBtn: document.getElementById('next'),
    saveBtn: document.getElementById('save'),
    toast: document.querySelector('.toast')
};

document.addEventListener('DOMContentLoaded', () => {
    initialize();
});

async function initialize() {
    try {
        await loadRecords();
        await loadDecisions();
        buildToolbar();
        // Garantir que o filtro de estado inicia com "Todos os estados"
        elements.filterState.value = '';
        renderAll();
        updateProgress();
        updatePagination();
    } catch (error) {
        showToast('Erro de inicializacao: ' + error.message, true);
    }
}

async function loadRecords() {
    try {
        const response = await fetch(CONFIG.recordsUrl);
        if (!response.ok) throw new Error('HTTP ' + response.status);
        state.records = await response.json();
        state.filteredRecords = [...state.records];
        renderAll();
    } catch (error) {
        showToast('Erro ao carregar registros: ' + error.message, true);
        throw error;
    }
}

async function loadDecisions() {
    try {
        const response = await fetch(CONFIG.decisionsUrl);
        if (response.ok) {
            state.decisions = await response.json();
        } else {
            state.decisions = {};
        }
    } catch (error) {
        state.decisions = {};
    }
}

async function saveDecisions(recordId, newState) {
    try {
        const response = await fetch(CONFIG.decisionsUrl, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id_historico: parseInt(recordId), state: newState })
        });
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.error || 'HTTP ' + response.status);
        }
        // Atualizar o estado local depois de salvar com sucesso
        state.decisions[recordId] = {
            timestamp: new Date().toISOString(),
            state: newState
        };
        state.totalReviewed++;
        updateProgress();
        showToast('Decisão registrada com sucesso!');
    } catch (error) {
        showToast('Erro ao salvar decisão: ' + error.message, true);
    }
}

function buildToolbar() {
    const muscularSet = new Set();
    state.records.forEach(r => {
        if (r.grupo_muscular_atual) {
            r.grupo_muscular_atual.forEach(g => muscularSet.add(g));
        }
    });
    const muscularOptions = [...muscularSet].sort();
    muscularOptions.forEach(g => {
        const option = document.createElement('option');
        option.value = g;
        option.textContent = g;
        elements.filterMuscular.appendChild(option);
    });
    // Registrar eventos de navegacao
    elements.prevBtn.addEventListener('click', () => {
        if (state.currentIndex > 0) {
            state.currentIndex--;
            updateUI();
            updateNavigationButtons();
        }
    });
    elements.nextBtn.addEventListener('click', () => {
        if (state.currentIndex < state.filteredRecords.length - 1) {
            state.currentIndex++;
            updateUI();
            updateNavigationButtons();
        }
    });
}

function renderAll() {
    elements.grid.innerHTML = '';
    state.filteredRecords.forEach(r => {
        elements.grid.appendChild(createCard(r));
    });
    state.currentIndex = 0;
    updateUI();
    updateNavigationButtons();
    updateProgress();
}

function renderFiltered(filtered) {
    elements.grid.innerHTML = '';
    filtered.forEach(r => {
        elements.grid.appendChild(createCard(r));
    });
    state.currentIndex = 0;
    updateUI();
    updateNavigationButtons();
    updateProgress();
}

function updateNavigationButtons() {
    const total = state.filteredRecords.length;
    if (elements.prevBtn) {
        elements.prevBtn.disabled = state.currentIndex <= 0;
    }
    if (elements.nextBtn) {
        elements.nextBtn.disabled = state.currentIndex >= total - 1;
    }
}

function createCard(record) {
    const card = document.createElement('div');
    card.className = 'card';
    card.dataset.id = record.id_historico;
    card.dataset.estado = record.estado_revisao;

    const header = document.createElement('div');
    header.className = 'card-header';
    header.innerHTML =
        '<h3 class="card-title">' + escapeHtml(record.nome_variacao_historica) + '</h3>' +
        '<span class="card-status ' + getStatusClass(getActiveState(record)) + '">' + getActiveState(record) + '</span>' +
        '<span class="catalog-state">original: ' + record.estado_revisao + '</span>';
    card.appendChild(header);

    const gifContainer = document.createElement('div');
    gifContainer.className = 'gif-container';

    const historic = document.createElement('div');
    historic.className = 'gif-historic';
    historic.innerHTML = '<h3>GIF Historico</h3><img src="' + record.url_gif_historico + '" alt="GIF do exercicio">';
    gifContainer.appendChild(historic);

    const current = document.createElement('div');
    current.className = 'gif-current';
    if (record.candidato_atual_id && record.candidato_atual_id.length > 0) {
        current.innerHTML = '<div class="placeholder"><img src="https://res.cloudinary.com/dkdpsbvri/image/upload/v1786624369/fitflix/gifs-academia/costas/pullover-com-cabo-sentado.gif" alt="GIF atual"></div>';
    } else {
        current.innerHTML = '<div class="placeholder">Sem candidato atual</div>';
    }
    gifContainer.appendChild(current);
    card.appendChild(gifContainer);

    const metadata = document.createElement('div');
    metadata.className = 'metadata';
    const rows = [
        ['Public ID', record.public_id],
        ['Equipamento', record.equipamento_contextual],
        ['Movimento', record.movimento_contextual],
        ['Pegada', record.pegada_contextual],
        ['Fonte de evidencia', record.fonte_evidencia]
    ];
    const metaRows = rows.map(r =>
        '<div class="metadata-row">' +
        '<span class="metadata-label">' + escapeHtml(r[0]) + '</span>' +
        '<span class="metadata-value">' + escapeHtml(r[1]) + '</span>' +
        '</div>'
    ).join('');
    metadata.innerHTML = metaRows;
    card.appendChild(metadata);

    const actions = document.createElement('div');
    actions.className = 'card-actions';

    const select = document.createElement('select');
    select.className = 'state-select';
    STATES.forEach(s => {
        const option = document.createElement('option');
        option.value = s.value;
        option.textContent = s.label;
        if (getActiveState(record) === s.value) {
            option.selected = true;
        }
        select.appendChild(option);
    });

    const btn = document.createElement('button');
    btn.className = 'btn-save';
    btn.textContent = 'Salvar decisao';
    btn.addEventListener('click', async () => {
        const newState = select.value;
        const recordId = record.id_historico;
        await saveDecisions(recordId, newState);
        refreshCardVisual(record);
    });

    actions.appendChild(select);
    actions.appendChild(btn);
    card.appendChild(actions);

    card.addEventListener('click', (e) => {
        if (e.target.tagName !== 'BUTTON') {
            state.currentIndex = state.filteredRecords.indexOf(record);
            updateUI();
        }
    });

    return card;
}

function updateUI(record) {
    const current = record || state.records[state.currentIndex];
    if (!current) return;
    document.querySelectorAll('.card').forEach(card => {
        const isCurrent = parseInt(card.dataset.id) === current.id_historico;
        card.style.display = isCurrent ? 'block' : 'none';
        const select = card.querySelector('.state-select');
        if (select && isCurrent) {
            select.value = getActiveState(current);
        }
    });
}

// Decisao conta como revisada somente quando é uma decisao final registrada
// pelo revisor. As regras:
//  - PENDENTE: nao conta como revisado (nao concluida).
//  - APROVADO / REJEITADO: sao decisoes finais e sempre contam.
//  - NECESSITA_INVESTIGACAO: conta somente se representar uma decisao
//    final registrada pelo revisor; se for um estado provisorio, nao conta.
//  - IDs fora do catálogo dos 117 registros: nao contam.
function countsAsReviewed(decision) {
    if (!decision || typeof decision !== 'object') return false;
    const stateValue = decision.state;
    if (stateValue === 'PENDENTE') return false;
    if (stateValue === 'APROVADO' || stateValue === 'REJEITADO') return true;
    if (stateValue === 'NECESSITA_INVESTIGACAO') {
        // Decisao final quando possuir marcador explcito de finalidade;
        // estado provisorio (sem marcador) nao conta.
        return !!(decision.final === true || decision.reviewerFinal === true);
    }
    return false;
}

function updateProgress() {
    // Apenas IDs existentes no catálogo dos 117 registros podem participar.
    const validIds = new Set(state.records.map(r => String(r.id_historico)));
    let completed = 0;
    for (const key of Object.keys(state.decisions)) {
        if (!validIds.has(key)) {
            continue; // ID nao pertence ao catálogo dos 117 registros
        }
        const decision = state.decisions[key];
        if (countsAsReviewed(decision)) {
            completed++;
        }
    }
    const progress = (completed / state.records.length) * 100;
    if (elements.progressBar) {
        elements.progressBar.style.width = progress + '%';
    }
    if (elements.progressText) {
        elements.progressText.textContent = completed + '/' + state.records.length + ' revisados';
    }
}

function getActiveState(record) {
    const saved = state.decisions[record.id_historico];
    return (saved && saved.state) ? saved.state : record.estado_revisao;
}

function refreshCardVisual(record) {
    const card = document.querySelector('.card[data-id="' + record.id_historico + '"]');
    if (!card) return;
    const select = card.querySelector('.state-select');
    if (select) select.value = getActiveState(record);
    const status = card.querySelector('.card-status');
    if (status) {
        const active = getActiveState(record);
        status.textContent = active;
        status.className = 'card-status ' + getStatusClass(active);
    }
    const catLabel = card.querySelector('.catalog-state');
    if (catLabel) {
        catLabel.textContent = 'original: ' + record.estado_revisao;
    }
}

function updatePagination() {
    const totalPages = Math.ceil(state.filteredRecords.length / CONFIG.recordsPerPage);
    if (!elements.pagination) return;
    elements.pagination.innerHTML = '';
    for (let i = 0; i < totalPages; i++) {
        const btn = document.createElement('button');
        btn.textContent = i + 1;
        btn.className = i === 0 ? 'active' : '';
        btn.disabled = totalPages <= 1;
        btn.addEventListener('click', () => {});
        elements.pagination.appendChild(btn);
    }
}

function setupFilters() {
    elements.search.addEventListener('input', (e) => {
        const query = e.target.value.toLowerCase();
        state.filteredRecords = state.records.filter(r =>
            r.nome_variacao_historica.toLowerCase().includes(query) ||
            r.id_historico.toString().includes(query)
        );
        renderFiltered(state.filteredRecords);
    });

    elements.filterMuscular.addEventListener('change', (e) => {
        const filter = e.target.value;
        if (filter) {
            state.filteredRecords = state.records.filter(r =>
                r.grupo_muscular_atual && r.grupo_muscular_atual.includes(filter)
            );
        } else {
            state.filteredRecords = [...state.records];
        }
        renderFiltered(state.filteredRecords);
    });

    elements.filterState.addEventListener('change', (e) => {
        const filter = e.target.value;
        if (filter) {
            state.filteredRecords = state.records.filter(r => r.estado_revisao === filter);
        } else {
            state.filteredRecords = [...state.records];
        }
        renderFiltered(state.filteredRecords);
    });
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

function getStatusClass(stateValue) {
    const state = STATES.find(s => s.value === stateValue);
    return state ? state.class : 'status-pending';
}

function showToast(message, isError = false) {
    if (elements.toast) {
        elements.toast.textContent = message;
        elements.toast.style.borderColor = isError ? '#ff6b6b' : '#00ff88';
        elements.toast.classList.add('show');
        setTimeout(() => {
            elements.toast.classList.remove('show');
        }, 3000);
    }
}
