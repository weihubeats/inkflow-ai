function copyMarkdown() {
  const textarea = document.getElementById('article-edit');
  if (textarea) {
    navigator.clipboard.writeText(textarea.value).then(() => {
      showToast('Markdown 已复制');
    });
  }
}

function copyHTML() {
  const preview = document.getElementById('html-preview');
  if (preview) {
    navigator.clipboard.writeText(preview.innerHTML).then(() => {
      showToast('HTML 已复制');
    });
  }
}

function showToast(msg) {
  const toast = document.createElement('div');
  toast.textContent = msg;
  toast.style.cssText = 'position:fixed;bottom:20px;left:50%;transform:translateX(-50%);'
    + 'background:#22c55e;color:#fff;padding:8px 16px;border-radius:6px;font-size:13px;z-index:9999;';
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 2000);
}

// Save final content form
document.addEventListener('click', (e) => {
  if (e.target.closest('button[onclick=""]') || e.target.closest('button:not([type="submit"])')) {
    return;
  }
});
