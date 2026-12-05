/* Small progressive enhancements for the server-rendered panels. */
function copyText(id) {
  var el = document.getElementById(id);
  if (!el) return;
  var text = el.textContent.trim();
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(function () { flashButton('تم النسخ'); });
  } else {
    var area = document.createElement('textarea');
    area.value = text; document.body.appendChild(area); area.select();
    document.execCommand('copy'); area.remove(); flashButton('تم النسخ');
  }
}
function flashButton(message) {
  var note = document.createElement('div');
  note.textContent = message;
  note.style.cssText = 'position:fixed;bottom:24px;left:50%;transform:translateX(-50%);background:#12202B;color:#fff;padding:9px 16px;border-radius:99px;font-size:13px;z-index:9999';
  document.body.appendChild(note);
  setTimeout(function () { note.remove(); }, 1800);
}
function useSuggestion(button) {
  var box = document.getElementById('replyBox');
  if (!box) return;
  box.value = button.innerText.trim();
  box.focus();
  box.scrollIntoView({ behavior: 'smooth', block: 'center' });
}
document.addEventListener('DOMContentLoaded', function () {
  var chat = document.getElementById('chat');
  if (chat) chat.scrollTop = chat.scrollHeight;
  document.querySelectorAll('details.inline-form > summary').forEach(function (summary) {
    summary.addEventListener('click', function (event) {
      var details = summary.parentElement;
      if (details.open) { event.preventDefault(); details.open = false; }
    });
  });
});
