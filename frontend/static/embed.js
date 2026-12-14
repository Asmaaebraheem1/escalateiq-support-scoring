/* EscalateIQ embeddable widget: launcher + isolated iframe. No dependencies. */
(function () {
  'use strict';
  var script = document.currentScript;
  if (!script) return;
  var key = script.getAttribute('data-key');
  if (!key) { console.warn('[EscalateIQ] data-key is required'); return; }
  var origin = new URL(script.src).origin;
  var position = script.getAttribute('data-position') === 'right' ? 'right' : 'left';
  var lang = script.getAttribute('data-lang') || 'ar';
  var api = { open: open, close: close, toggle: toggle, setVisitor: setVisitor };
  var visitorName = null;
  var frame = null;
  var launcher = null;
  var isOpen = false;

  function build() {
    if (frame) return;
    launcher = document.createElement('button');
    launcher.setAttribute('aria-label', 'Open support chat');
    launcher.setAttribute('data-escalateiq-launcher', '');
    launcher.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 11.5a8.4 8.4 0 0 1-9 8.4 8.6 8.6 0 0 1-3.8-.9L3 21l1.9-5.2A8.4 8.4 0 0 1 12 3a8.4 8.4 0 0 1 9 8.5z"/></svg>';
    launcher.style.cssText = [
      'position:fixed', 'bottom:22px', position + ':22px', 'width:56px', 'height:56px',
      'border-radius:50%', 'border:none', 'background:#0E6F7A', 'color:#fff', 'cursor:pointer',
      'box-shadow:0 10px 26px rgba(14,111,122,.35)', 'display:grid', 'place-items:center',
      'z-index:2147483000', 'transition:transform .15s ease'
    ].join(';');
    launcher.onmouseenter = function () { launcher.style.transform = 'scale(1.05)'; };
    launcher.onmouseleave = function () { launcher.style.transform = 'scale(1)'; };
    launcher.onclick = toggle;

    frame = document.createElement('iframe');
    frame.src = origin + '/w/' + encodeURIComponent(key) + '?lang=' + encodeURIComponent(lang);
    frame.title = 'Support chat';
    frame.style.cssText = [
      'position:fixed', 'bottom:92px', position + ':22px', 'width:380px', 'height:560px',
      'max-width:calc(100vw - 32px)', 'max-height:calc(100vh - 120px)', 'border:1px solid #E1E6EB',
      'border-radius:16px', 'box-shadow:0 18px 50px rgba(18,32,43,.22)', 'background:#fff',
      'z-index:2147483000', 'display:none', 'overflow:hidden'
    ].join(';');
    document.body.appendChild(frame);
    document.body.appendChild(launcher);
  }

  function open() {
    build();
    isOpen = true;
    frame.style.display = 'block';
    if (visitorName) {
      frame.contentWindow.postMessage({ type: 'escalateiq:visitor', name: visitorName }, origin);
    }
  }
  function close() { if (frame) { frame.style.display = 'none'; isOpen = false; } }
  function toggle() { isOpen ? close() : open(); }
  function setVisitor(name) { visitorName = name; if (isOpen) open(); }

  window.EscalateIQ = api;
  if (script.getAttribute('data-auto-open') === 'true') {
    window.addEventListener('load', open);
  } else {
    build();
  }
  window.addEventListener('message', function (event) {
    if (event.origin !== origin) return;
    if (event.data && event.data.type === 'escalateiq:close') close();
    if (event.data && event.data.type === 'escalateiq:open') open();
  });
})();
