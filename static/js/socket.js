// ─── SocketIO Client ─────────────────────────────────────────────
const socket = io();

// Auto-join project when one is selected
let socketProjectId = null;

function joinProjectSocket(pid) {
    if (socketProjectId === pid) return;
    if (socketProjectId) {
        socket.emit('leave_project', { project_id: socketProjectId });
    }
    socketProjectId = pid;
    if (pid) {
        socket.emit('join_project', { project_id: pid });
    }
}

socket.on('connect', () => {
    console.log('Socket connected');
    if (socketProjectId) {
        socket.emit('join_project', { project_id: socketProjectId });
    }
});

socket.on('joined', (data) => {
    console.log('Joined project room:', data.room);
});

socket.on('fetch_progress', (data) => {
    const pct = data.total > 0 ? Math.round((data.completed / data.total) * 100) : 0;
    document.getElementById('progress-fill').style.width = pct + '%';
    const text = `正在抓取：${data.current_title || ''} (${data.completed}/${data.total})`;
    document.getElementById('progress-text').textContent = text;
    updateChapterStatus(data.current_url, 'fetching');
});

socket.on('chapter_fetched', (data) => {
    // Reload chapter list if this chapter belongs to current project
    if (window.loadChaptersList) {
        window.loadChaptersList();
    }
});

socket.on('fetch_complete', (data) => {
    document.getElementById('progress-fill').style.width = '100%';
    const failed = data.failed || 0;
    const msg = failed > 0
        ? `完成！${data.completed}/${data.total} 章，${failed} 章失敗`
        : `✅ 全部完成！共 ${data.total} 章`;
    document.getElementById('progress-text').textContent = msg;
    setTimeout(() => {
        document.getElementById('progress-area').style.display = 'none';
    }, 3000);
    if (window.loadChaptersList) {
        window.loadChaptersList();
    }
});

socket.on('fetch_error', (data) => {
    showToast(`抓取失敗：${data.chapter_title} — ${data.error}`, 'danger');
});

// Minimal toast notification
function showToast(message, type, timeout) {
    const container = document.getElementById('toast-container');
    const toast = document.createElement('div');
    toast.className = `toast align-items-center text-bg-${type} border-0 show`;
    toast.innerHTML = `
        <div class="d-flex">
            <div class="toast-body">${message}</div>
            <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
        </div>`;
    container.appendChild(toast);
    const ttl = timeout !== undefined ? timeout : 5000;
    if (ttl > 0) {
        setTimeout(() => { toast.remove(); }, ttl);
    }
}

function updateChapterStatus(url, status) {
    // Visual feedback in chapter list (optional)
}
