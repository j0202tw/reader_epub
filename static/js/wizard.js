// ─── Import Wizard ─────────────────────────────────────────────────

let wizardProjectId = null;
let catalogChapters = [];
let selectedMode = null;

document.addEventListener('DOMContentLoaded', () => {
    // Step 1: Mode selection
    document.querySelectorAll('.wizard-option').forEach(card => {
        card.addEventListener('click', () => {
            document.querySelectorAll('.wizard-option').forEach(c => c.classList.remove('selected'));
            card.classList.add('selected');
            selectedMode = card.dataset.mode;
            document.getElementById('wizard-step1').style.display = 'none';
            if (selectedMode === 'url') {
                document.getElementById('wizard-step2-url').style.display = 'block';
            } else {
                document.getElementById('wizard-step2-epub').style.display = 'block';
            }
        });
    });

    // Preview catalog
    document.getElementById('wiz-preview-btn').addEventListener('click', previewCatalog);

    // Start fetch
    document.getElementById('wiz-fetch-btn').addEventListener('click', startFetch);

    // Upload EPUB
    document.getElementById('wiz-upload-btn').addEventListener('click', uploadEpub);
});

function openWizard(projectId) {
    wizardProjectId = projectId;
    selectedMode = null;
    catalogChapters = [];

    // Reset wizard
    document.getElementById('wizard-step1').style.display = 'block';
    document.getElementById('wizard-step2-url').style.display = 'none';
    document.getElementById('wizard-step2-epub').style.display = 'none';
    document.getElementById('wiz-preview-area').style.display = 'none';
    document.getElementById('wiz-fetch-btn').style.display = 'none';
    document.getElementById('wiz-url').value = '';
    document.getElementById('wiz-selector').value = '';
    document.getElementById('wiz-url-pattern').value = '';
    document.getElementById('wiz-follow-chain').checked = false;
    document.getElementById('wiz-epub-file').value = '';
    document.getElementById('wiz-epub-title').value = '';
    document.getElementById('wiz-epub-author').value = '';

    document.querySelectorAll('.wizard-option').forEach(c => c.classList.remove('selected'));

    const modal = new bootstrap.Modal(document.getElementById('wizard-modal'));
    modal.show();
}

async function previewCatalog() {
    const url = document.getElementById('wiz-url').value.trim();
    if (!url) { showToast('請輸入目錄網址', 'warning'); return; }

    const btn = document.getElementById('wiz-preview-btn');
    btn.disabled = true;
    btn.textContent = '解析中…';

    try {
        const resp = await fetch(`/api/projects/${wizardProjectId}/parse-catalog`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                url,
                selector: document.getElementById('wiz-selector').value.trim() || undefined,
                url_pattern: document.getElementById('wiz-url-pattern').value.trim() || undefined,
                follow_chain: document.getElementById('wiz-follow-chain').checked,
            }),
        });
        const data = await resp.json();
        if (data.error) { showToast(data.error, 'danger'); return; }

        catalogChapters = data.chapters || [];
        renderCatalogPreview(data);
        document.getElementById('wiz-fetch-btn').style.display = 'inline-block';
    } catch (e) {
        showToast('解析失敗：' + e.message, 'danger');
    } finally {
        btn.disabled = false;
        btn.textContent = '預覽目錄';
    }
}

function renderCatalogPreview(data) {
    const area = document.getElementById('wiz-preview-area');
    area.style.display = 'block';

    const checkedAll = catalogChapters.every(c => c._checked !== false);
    const total = catalogChapters.length;

    let html = `<p class="mb-2">共 ${total} 個章節</p>
        <div class="catalog-ch-list">`;

    catalogChapters.forEach((ch, i) => {
        const checked = ch._checked !== false ? 'checked' : '';
        html += `<div class="catalog-ch-item">
            <input type="checkbox" class="form-check-input me-2 ch-cb" data-index="${i}" ${checked}>
            <span class="text-secondary me-1">${i+1}.</span>
            <span class="truncate" style="flex:1;">${escHtml(ch.title)}</span>
        </div>`;
    });

    html += '</div>';
    if (data.detected_pattern) {
        html += `<p class="small text-success mt-2">偵測到 URL 規則：<code>${escHtml(data.detected_pattern)}</code></p>`;
    }
    area.innerHTML = html;

    // Update checked state on change
    area.querySelectorAll('.ch-cb').forEach(cb => {
        cb.addEventListener('change', () => {
            const idx = parseInt(cb.dataset.index);
            catalogChapters[idx]._checked = cb.checked;
        });
    });
}

async function startFetch() {
    const selected = catalogChapters.filter(ch => ch._checked !== false);
    if (selected.length === 0) {
        showToast('請至少選擇一個章節', 'warning');
        return;
    }

    document.getElementById('wiz-fetch-btn').disabled = true;
    document.getElementById('wiz-fetch-btn').textContent = '抓取中…';
    document.getElementById('progress-area').style.display = 'block';
    document.getElementById('progress-fill').style.width = '0%';

    try {
        const resp = await fetch(`/api/projects/${wizardProjectId}/start-fetch`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                chapters: selected.map(ch => ({ title: ch.title, url: ch.url })),
                content_selector: document.getElementById('wiz-content-selector')?.value?.trim() || undefined,
            }),
        });
        const data = await resp.json();
        if (data.error) { showToast(data.error, 'danger'); return; }

        // Close modal, progress will be tracked via SocketIO
        bootstrap.Modal.getInstance(document.getElementById('wizard-modal')).hide();

        // Reload chapter list
        if (window.loadChaptersList) {
            window.loadChaptersList();
        }
    } catch (e) {
        showToast('啟動抓取失敗：' + e.message, 'danger');
    } finally {
        document.getElementById('wiz-fetch-btn').disabled = false;
        document.getElementById('wiz-fetch-btn').textContent = '開始抓取';
    }
}

async function uploadEpub() {
    const fileInput = document.getElementById('wiz-epub-file');
    const file = fileInput.files[0];
    if (!file) { showToast('請選擇 EPUB 檔案', 'warning'); return; }

    const btn = document.getElementById('wiz-upload-btn');
    btn.disabled = true;
    btn.textContent = '上傳中…';

    try {
        const formData = new FormData();
        formData.append('file', file);
        const title = document.getElementById('wiz-epub-title').value.trim();
        const author = document.getElementById('wiz-epub-author').value.trim();
        if (title) formData.append('title', title);
        if (author) formData.append('author', author);

        const resp = await fetch('/api/import/epub', {
            method: 'POST',
            body: formData,
        });
        const data = await resp.json();
        if (data.error) { showToast(data.error, 'danger'); return; }

        bootstrap.Modal.getInstance(document.getElementById('wizard-modal')).hide();
        showToast(`已導入 ${data.chapter_count} 個章節`, 'success');

        // Load this project
        if (window.loadProject) {
            window.loadProject(data.project_id);
        }
    } catch (e) {
        showToast('上傳失敗：' + e.message, 'danger');
    } finally {
        btn.disabled = false;
        btn.textContent = '上傳並導入';
    }
}

function escHtml(s) {
    if (!s) return '';
    const d = document.createElement('div');
    d.textContent = s;
    return d.innerHTML;
}
