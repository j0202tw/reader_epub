// ─── Application Controller ─────────────────────────────────────────

let currentProjectId = null;
let currentChapterId = null;
let chapters = [];

document.addEventListener('DOMContentLoaded', () => {
    // Expose functions globally for cross-module access
    window.loadChaptersList = loadChaptersList;
    window.loadProject = loadProject;

    // Init Quill
    initEditor();

    // Check legal consent
    checkConsent();

    // Load project list
    loadProjectsList();

    // Event: Create new project
    document.getElementById('btn-new-project').addEventListener('click', () => {
        showCreateProjectDialog();
    });
    document.getElementById('btn-create-project').addEventListener('click', () => {
        showCreateProjectDialog();
    });

    // Event: Project select dropdown
    document.getElementById('project-select').addEventListener('change', (e) => {
        const pid = e.target.value;
        if (pid) {
            loadProject(parseInt(pid));
        } else {
            showProjectsView();
        }
    });

    // Event: Import chapters button
    document.getElementById('btn-import-chapters').addEventListener('click', () => {
        if (currentProjectId) openWizard(currentProjectId);
    });

    // Event: Insert new chapter
    document.getElementById('btn-insert-chapter').addEventListener('click', insertChapter);

    // Event: Back to home
    document.getElementById('btn-back-home').addEventListener('click', (e) => {
        e.preventDefault();
        showProjectsView();
    });

    // Event: Save button
    document.getElementById('btn-save').addEventListener('click', saveNow);

    // Event: Export button
    document.getElementById('btn-export').addEventListener('click', exportEpub);

    // Event: Reset to original
    document.getElementById('btn-reset-orig').addEventListener('click', resetToOriginal);

    // Event: Delete chapter
    document.getElementById('btn-delete-chapter').addEventListener('click', () => {
        if (currentChapterId && currentProjectId) {
            showConfirm('確定刪除這個章節？', () => deleteChapter(currentProjectId, currentChapterId));
        }
    });

    // Event: Batch rename
    document.getElementById('btn-batch-rename').addEventListener('click', openBatchRename);
    document.getElementById('btn-do-batch-rename').addEventListener('click', doBatchRename);
    // Live preview for batch rename
    ['br-start', 'br-end', 'br-pattern'].forEach(id => {
        document.getElementById(id)?.addEventListener('input', updateBatchRenamePreview);
    });
});

// ─── Project List ───────────────────────────────────────────────────

async function loadProjectsList() {
    try {
        const resp = await fetch('/api/projects');
        const projects = await resp.json();
        renderProjectsGrid(projects);
        renderProjectsDropdown(projects);
    } catch (e) {
        showToast('載入專案列表失敗：' + e.message, 'danger');
    }
}

function renderProjectsGrid(projects) {
    const grid = document.getElementById('project-grid');
    if (projects.length === 0) {
        grid.innerHTML = `<div class="col-12 text-center py-5 text-secondary">
            <p style="font-size:2em;">📚</p>
            <p>尚無專案，點擊上方按鈕建立</p>
        </div>`;
        return;
    }

    grid.innerHTML = projects.map(p => `
        <div class="col position-relative">
            <div class="card project-card h-100" onclick="loadProject(${p.id})">
                <button class="btn btn-sm btn-outline-danger position-absolute top-0 end-0 m-2 delete-project-btn"
                    data-id="${p.id}" data-title="${escHtml(p.title || '未命名')}"
                    onclick="event.stopPropagation(); showDeleteProject(${p.id}, '${escHtml(p.title || '未命名')}')"
                    title="刪除專案">✕</button>
                <div class="card-body">
                    <h5 class="card-title truncate">${escHtml(p.title || '未命名')}</h5>
                    <p class="card-text small text-secondary">${escHtml(p.author || '未填作者')}</p>
                    <p class="card-text">
                        <span class="badge bg-${statusBadge(p.status)}">${p.status}</span>
                        <span class="small text-secondary ms-2">${p.chapter_count || 0} 章</span>
                    </p>
                    <p class="card-text"><small class="text-secondary">${p.created_at || ''}</small></p>
                </div>
            </div>
        </div>
    `).join('');
}

function renderProjectsDropdown(projects) {
    const sel = document.getElementById('project-select');
    const currentVal = sel.value;
    sel.innerHTML = '<option value="">— 選擇專案 —</option>' +
        projects.map(p =>
            `<option value="${p.id}" ${p.id == currentVal ? 'selected' : ''}>${escHtml(p.title || '未命名')}</option>`
        ).join('');
    if (currentVal && !sel.value) {
        // Current selection no longer exists
    }
}

function statusBadge(status) {
    switch (status) {
        case 'draft': return 'secondary';
        case 'importing': return 'info';
        case 'editing': return 'primary';
        case 'completed': return 'success';
        default: return 'secondary';
    }
}

// ─── Create Project ─────────────────────────────────────────────────

function showCreateProjectDialog() {
    const title = prompt('請輸入書名：');
    if (!title) return;
    const author = prompt('請輸入作者：') || '';
    createProject(title.trim(), author.trim());
}

async function createProject(title, author) {
    try {
        const resp = await fetch('/api/projects', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ title, author }),
        });
        const project = await resp.json();
        if (project.error) { showToast(project.error, 'danger'); return; }
        loadProject(project.id);
        showToast(`專案「${title}」已建立`, 'success');
    } catch (e) {
        showToast('建立專案失敗：' + e.message, 'danger');
    }
}

// ─── Load Project ──────────────────────────────────────────────────

async function loadProject(pid) {
    currentProjectId = pid;
    currentChapterId = null;

    try {
        const resp = await fetch(`/api/projects/${pid}`);
        const project = await resp.json();
        if (project.error) { showToast(project.error, 'danger'); return; }

        // Switch to editor view
        document.getElementById('view-projects').style.display = 'none';
        document.getElementById('view-editor').style.display = 'flex';

        // Update header
        document.getElementById('editor-project-title').textContent = project.title || '未命名';
        document.getElementById('project-status-badge').textContent = project.status;
        document.getElementById('project-status-badge').className = 'badge bg-' + statusBadge(project.status);

        // Select in dropdown
        document.getElementById('project-select').value = pid;

        // Join SocketIO room
        joinProjectSocket(pid);

        // Load chapters
        chapters = project.chapters || [];
        renderChapterList();

        // Reset editor
        document.getElementById('editor-placeholder').style.display = 'flex';
        document.getElementById('editor-container').style.display = 'none';
        document.getElementById('editor-toolbar').style.display = 'none';
        document.getElementById('chapter-props').closest('.editor-right').style.display = 'none';
        currentChapterId = null;
    } catch (e) {
        showToast('載入專案失敗：' + e.message, 'danger');
    }
}

function showProjectsView() {
    document.getElementById('view-projects').style.display = 'block';
    document.getElementById('view-editor').style.display = 'none';
    document.getElementById('project-select').value = '';
    currentProjectId = null;
    currentChapterId = null;
    joinProjectSocket(null);
    loadProjectsList();
}

// ─── Chapter List ──────────────────────────────────────────────────

async function loadChaptersList() {
    if (!currentProjectId) return;
    try {
        const resp = await fetch(`/api/projects/${currentProjectId}/chapters`);
        chapters = await resp.json();
        renderChapterList();
    } catch (e) {
        showToast('載入章節列表失敗', 'danger');
    }
}

function renderChapterList() {
    const list = document.getElementById('chapter-list');
    if (chapters.length === 0) {
        list.innerHTML = '<div class="text-center text-secondary p-4 small">尚無章節，點擊上方「導入章節」開始</div>';
        return;
    }

    list.innerHTML = chapters.map((ch, i) => {
        const isActive = ch.id === currentChapterId;
        return `<div class="chapter-item ${isActive ? 'active' : ''}" data-chapter-id="${ch.id}">
            <span class="drag-handle">⠿</span>
            <span class="ch-num">${i + 1}</span>
            <span class="ch-title">${escHtml(ch.edited_title || ch.orig_title || '無標題')}</span>
            <span class="ch-status"><span class="badge bg-${chapterBadge(ch.status)}">${ch.status}</span></span>
        </div>`;
    }).join('');

    // Click to load chapter
    list.querySelectorAll('.chapter-item').forEach(item => {
        item.addEventListener('click', (e) => {
            if (e.target.closest('.drag-handle')) return; // Ignore drag handle clicks
            const cid = parseInt(item.dataset.chapterId);
            loadChapter(cid);
        });

        // Double-click to rename
        item.addEventListener('dblclick', (e) => {
            if (e.target.closest('.drag-handle')) return;
            const cid = parseInt(item.dataset.chapterId);
            const ch = chapters.find(c => c.id === cid);
            if (!ch) return;
            inlineRename(item, cid, ch.edited_title || ch.orig_title || '');
        });
    });

    // Init SortableJS for drag-and-drop reorder
    initSortable();
}

function chapterBadge(status) {
    switch (status) {
        case 'success': return 'success';
        case 'failed': return 'danger';
        case 'edited': return 'warning';
        case 'pending': return 'secondary';
        case 'fetching': return 'info';
        default: return 'secondary';
    }
}

function initSortable() {
    const list = document.getElementById('chapter-list');
    // Destroy previous instance if any
    if (list.__sortable) {
        list.__sortable.destroy();
    }
    list.__sortable = new Sortable(list, {
        animation: 150,
        handle: '.drag-handle',
        onEnd: async (evt) => {
            const order = Array.from(evt.from.children).map(li => parseInt(li.dataset.chapterId));
            try {
                await fetch(`/api/projects/${currentProjectId}/chapters/reorder`, {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ order }),
                });
                // Reload chapter list to update numbers
                loadChaptersList();
            } catch (e) {
                showToast('排序更新失敗', 'danger');
            }
        },
    });
}

function inlineRename(item, cid, currentTitle) {
    const titleSpan = item.querySelector('.ch-title');
    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'ch-edit-input';
    input.value = currentTitle;
    titleSpan.replaceWith(input);
    input.focus();
    input.select();

    const finishRename = async () => {
        const newTitle = input.value.trim() || currentTitle;
        try {
            await fetch(`/api/projects/${currentProjectId}/chapters/${cid}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ edited_title: newTitle }),
            });
            loadChaptersList();
        } catch (e) {
            showToast('重新命名失敗', 'danger');
            loadChaptersList();
        }
    };

    input.addEventListener('blur', finishRename);
    input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') { input.blur(); }
        if (e.key === 'Escape') { loadChaptersList(); }
    });
}

// ─── Load Chapter into Editor ──────────────────────────────────────

function loadChapter(cid) {
    currentChapterId = cid;
    // Highlight active
    document.querySelectorAll('.chapter-item').forEach(el => {
        el.classList.toggle('active', parseInt(el.dataset.chapterId) === cid);
    });
    loadChapterIntoEditor(cid, currentProjectId);
}

// ─── Delete Chapter ────────────────────────────────────────────────

async function deleteChapter(pid, cid) {
    try {
        await fetch(`/api/projects/${pid}/chapters/${cid}`, { method: 'DELETE' });
        if (currentChapterId === cid) {
            currentChapterId = null;
            document.getElementById('editor-placeholder').style.display = 'flex';
            document.getElementById('editor-container').style.display = 'none';
        }
        loadChaptersList();
        showToast('章節已刪除', 'success');
    } catch (e) {
        showToast('刪除失敗：' + e.message, 'danger');
    }
}

// ─── Insert Chapter ─────────────────────────────────────────────────

async function insertChapter() {
    if (!currentProjectId) return;
    const title = prompt('請輸入章節名稱：');
    if (!title) return;
    const posHint = chapters.length > 0 ? `1-${chapters.length + 1}` : '1';
    const posInput = prompt(`請輸入插入位置（1-${chapters.length + 1}，預設為最後）：`, String(chapters.length + 1));
    if (posInput === null) return;
    const position = parseInt(posInput);
    if (isNaN(position) || position < 1) {
        showToast('無效的位置', 'warning');
        return;
    }
    try {
        const resp = await fetch(`/api/projects/${currentProjectId}/chapters`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ title: title.trim(), position: position - 1 }),
        });
        const chapter = await resp.json();
        if (chapter.error) { showToast(chapter.error, 'danger'); return; }
        loadChaptersList();
        loadChapter(chapter.id);
        showToast(`章節「${title}」已建立`, 'success');
    } catch (e) {
        showToast('新增章節失敗：' + e.message, 'danger');
    }
}

// ─── Batch Rename ─────────────────────────────────────────────────

function openBatchRename() {
    if (!currentProjectId || chapters.length === 0) {
        showToast('沒有章節可重新命名', 'warning');
        return;
    }
    document.getElementById('br-start').value = 1;
    document.getElementById('br-end').value = chapters.length;
    document.getElementById('br-preview').style.display = 'none';
    const modal = new bootstrap.Modal(document.getElementById('batch-rename-modal'));
    modal.show();
    updateBatchRenamePreview();
}

function updateBatchRenamePreview() {
    const start = parseInt(document.getElementById('br-start').value) || 0;
    const end = parseInt(document.getElementById('br-end').value) || 0;
    const pattern = document.getElementById('br-pattern').value.trim();
    const preview = document.getElementById('br-preview');

    if (!start || !end || !pattern || start > end || start < 1 || end > chapters.length) {
        preview.style.display = 'none';
        return;
    }

    // Calculate padding from pattern e.g. {0001} → 4
    let padLen = 0;
    const m = pattern.match(/\{0*(\d*)\}/);
    if (m) {
        padLen = m[0].length - 2;
    }
    const showCount = Math.min(5, end - start + 1);
    const lines = [];
    for (let i = 0; i < showCount; i++) {
        const seq = start + i;
        const name = pattern.replace(/\{(\d+)\}/, (_, d) => String(seq).padStart(padLen || d.length, '0'));
        lines.push(`<div>${seq}. ${escHtml(name)}</div>`);
    }
    if (end - start + 1 > showCount) {
        lines.push(`<div class="text-secondary">… 共 ${end - start + 1} 章</div>`);
    }
    preview.innerHTML = `<div class="mt-2 p-2 bg-light rounded"><strong>預覽：</strong>${lines.join('')}</div>`;
    preview.style.display = 'block';
}

async function doBatchRename() {
    const start = parseInt(document.getElementById('br-start').value);
    const end = parseInt(document.getElementById('br-end').value);
    const pattern = document.getElementById('br-pattern').value.trim();

    if (!start || !end || !pattern || start < 1 || end > chapters.length || start > end) {
        showToast('請確認範圍和模式', 'warning');
        return;
    }

    try {
        const resp = await fetch(`/api/projects/${currentProjectId}/chapters/batch-rename`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ start, end, pattern }),
        });
        const data = await resp.json();
        if (data.error) { showToast(data.error, 'danger'); return; }
        bootstrap.Modal.getInstance(document.getElementById('batch-rename-modal')).hide();
        loadChaptersList();
        showToast(`已重新命名 ${data.renamed} 個章節`, 'success');
    } catch (e) {
        showToast('重新命名失敗：' + e.message, 'danger');
    }
}

// ─── Export EPUB ───────────────────────────────────────────────────

async function exportEpub() {
    if (!currentProjectId) return;

    // Save current chapter first
    if (isDirty) saveNow();

    try {
        const resp = await fetch(`/api/projects/${currentProjectId}/export`);
        if (!resp.ok) {
            const err = await resp.json().catch(() => ({}));
            showToast('匯出失敗：' + (err.error || resp.statusText), 'danger');
            return;
        }

        const blob = await resp.blob();
        let filename = 'book.epub';
        const cd = resp.headers.get('Content-Disposition');
        if (cd) {
            const match = cd.match(/filename\*=UTF-8''([^;]+)/);
            if (match) filename = decodeURIComponent(match[1]);
        }

        const savePath = resp.headers.get('X-Save-Path') || '';

        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);

        const pathMsg = savePath ? `<br><small>📁 ${savePath}</small>` : '';
        showToast(`✅ 匯出成功！<br><strong>${filename}</strong>${pathMsg}`, 'success', 15000);
    } catch (e) {
        showToast('匯出失敗：' + e.message, 'danger');
    }
}

// ─── Confirm Dialog ────────────────────────────────────────────────

function showConfirm(msg, onConfirm) {
    document.getElementById('confirm-msg').textContent = msg;
    document.getElementById('confirm-yes').onclick = () => {
        onConfirm();
        bootstrap.Modal.getInstance(document.getElementById('confirm-modal')).hide();
    };
    const modal = new bootstrap.Modal(document.getElementById('confirm-modal'));
    modal.show();
}

async function deleteProjectById(pid) {
    try {
        await fetch(`/api/projects/${pid}`, { method: 'DELETE' });
        if (currentProjectId === pid) {
            showProjectsView();
        }
        loadProjectsList();
        showToast('專案已刪除', 'success');
    } catch (e) {
        showToast('刪除專案失敗：' + e.message, 'danger');
    }
}

function showDeleteProject(pid, title) {
    showConfirm(`確定刪除專案「${title}」？此操作無法復原。`, () => deleteProjectById(pid));
}

// ─── Legal Consent ────────────────────────────────────────────────

async function checkConsent() {
    try {
        const resp = await fetch('/api/consent');
        const data = await resp.json();
        if (!data.consented) {
            const modal = new bootstrap.Modal(document.getElementById('disclaimer-modal'));
            modal.show();
        }
    } catch (e) {
        // Silently fail - consent check is non-critical
    }
}

document.getElementById('btn-consent')?.addEventListener('click', async () => {
    try {
        await fetch('/api/consent', { method: 'POST' });
        bootstrap.Modal.getInstance(document.getElementById('disclaimer-modal')).hide();
    } catch (e) {
        showToast('無法儲存同意狀態', 'warning');
    }
});
