// ─── Quill Editor ─────────────────────────────────────────────────

let quill = null;
let autoSaveTimer = null;
let isDirty = false;
let saveInProgress = false;

function initEditor() {
    quill = new Quill('#editor-container', {
        theme: 'snow',
        modules: {
            toolbar: [
                [{ 'header': [1, 2, 3, false] }],
                ['bold', 'italic', 'underline', 'strike'],
                [{ 'list': 'ordered' }, { 'list': 'bullet' }],
                ['blockquote', 'code-block'],
                ['link', 'image'],
                ['clean']
            ]
        },
        placeholder: '選擇章節開始編輯…',
    });

    quill.on('text-change', () => {
        isDirty = true;
        updateSaveIndicator('unsaved');
        clearTimeout(autoSaveTimer);
        autoSaveTimer = setTimeout(autoSave, 3000);
    });
}

function loadChapterIntoEditor(chapterId, projectId) {
    if (!quill) initEditor();

    // Save current chapter first if dirty
    if (isDirty && currentChapterId) {
        saveNow();
    }

    currentProjectId = projectId;
    currentChapterId = chapterId;

    fetch(`/api/projects/${projectId}/chapters/${chapterId}`)
        .then(r => r.json())
        .then(ch => {
            if (ch.error) {
                showToast(ch.error, 'danger');
                return;
            }

            // Show editor, hide placeholder
            document.getElementById('editor-placeholder').style.display = 'none';
            document.getElementById('editor-container').style.display = 'flex';
            document.getElementById('editor-toolbar').style.display = 'flex';
            document.getElementById('chapter-props').closest('.editor-right').style.display = 'block';

            // Load content via Quill API
            const content = ch.edited_html || ch.orig_html || '';
            if (content) {
                quill.clipboard.dangerouslyPasteHTML(content);
            } else {
                quill.root.innerHTML = '';
            }
            isDirty = false;
            updateSaveIndicator('saved');

            // Update properties panel
            document.getElementById('prop-title').textContent = ch.edited_title || ch.orig_title;
            document.getElementById('prop-status').textContent = ch.status;
            document.getElementById('prop-status').className = 'badge bg-' + statusBadgeClass(ch.status);
            document.getElementById('prop-source').textContent = ch.source;
            document.getElementById('prop-url').textContent = ch.url || '—';

            // Store chapter data for reset
            quill.__origHtml = ch.orig_html || '';
        });
}

function autoSave() {
    if (!isDirty || !currentChapterId || !currentProjectId) return;
    saveNow();
}

function saveNow() {
    if (!currentChapterId || !currentProjectId) return;
    if (saveInProgress) return;

    const html = quill ? quill.root.innerHTML : '';
    saveInProgress = true;
    updateSaveIndicator('saving');

    fetch(`/api/projects/${currentProjectId}/chapters/${currentChapterId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ edited_html: html })
    })
    .then(r => r.json())
    .then(data => {
        if (data.error) {
            showToast('儲存失敗：' + data.error, 'danger');
            updateSaveIndicator('error');
        } else {
            isDirty = false;
            updateSaveIndicator('saved');
        }
    })
    .catch(e => {
        showToast('儲存失敗：' + e.message, 'danger');
        updateSaveIndicator('error');
    })
    .finally(() => {
        saveInProgress = false;
    });
}

function resetToOriginal() {
    if (!quill || !quill.__origHtml) {
        showToast('無原始內容可供恢復', 'warning');
        return;
    }
    quill.clipboard.dangerouslyPasteHTML(quill.__origHtml);
    isDirty = true;
    updateSaveIndicator('unsaved');
    showToast('已重置為原始內容，請儲存', 'info');
}

function statusBadgeClass(status) {
    switch (status) {
        case 'success': return 'success';
        case 'failed': return 'danger';
        case 'edited': return 'warning';
        case 'pending': return 'secondary';
        case 'fetching': return 'info';
        default: return 'secondary';
    }
}

function updateSaveIndicator(state) {
    const el = document.getElementById('save-indicator');
    if (!el) return;
    switch (state) {
        case 'saved': el.textContent = '✔ 已儲存'; el.className = 'small text-success me-auto'; break;
        case 'saving': el.textContent = '⏳ 儲存中…'; el.className = 'small text-primary me-auto'; break;
        case 'unsaved': el.textContent = '⚠ 未儲存'; el.className = 'small text-warning me-auto'; break;
        case 'error': el.textContent = '✖ 儲存失敗'; el.className = 'small text-danger me-auto'; break;
        default: el.textContent = '就緒'; el.className = 'small text-secondary me-auto';
    }
}
