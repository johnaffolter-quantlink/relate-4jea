// The command palette (Ctrl/Cmd-K): one place to reach every view, query template, canvas action and graph node.
// Commands are data ({id, title, group, icon, hint, run}); providers add results for the typed text (graph search).
// Keyboard: arrows move, Enter runs, Escape closes and gives focus back to where it was.
import { icon } from '../ui/icons.js';

export function createPalette({ doc = document } = {}) {
  const commands = new Map();
  const providers = [];
  let el = null;
  let back = null;
  let items = [];
  let at = 0;
  let seq = 0;

  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const score = (q, c) => {
    if (!q) return 1;
    const t = (c.title + ' ' + (c.group || '') + ' ' + (c.hint || '')).toLowerCase();
    const i = t.indexOf(q);
    return i < 0 ? 0 : 2 - i / (t.length + 1);
  };

  function build() {
    el = doc.createElement('div');
    el.className = 'pal';
    el.hidden = true;
    el.innerHTML = `<div class="pal-scrim" data-close></div><div class="pal-box" role="dialog" aria-modal="true" aria-label="Command palette">
      <div class="pal-in">${icon('search')}<input id="pal-q" type="text" role="combobox" aria-expanded="true" aria-controls="pal-list" aria-autocomplete="list" placeholder="Search views, questions, actions and graph nodes" autocomplete="off"><kbd>Esc</kbd></div>
      <ul id="pal-list" role="listbox" aria-label="Results"></ul><p class="pal-foot" id="pal-foot" role="status"></p></div>`;
    doc.body.appendChild(el);
    const q = el.querySelector('#pal-q');
    q.addEventListener('input', () => refresh(q.value));
    q.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        move(e.key === 'ArrowDown' ? 1 : -1);
      } else if (e.key === 'Enter') {
        e.preventDefault();
        runAt(at);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        close();
      } else if (e.key === 'Tab') e.preventDefault();
    });
    el.addEventListener('click', (e) => {
      if (e.target.closest('[data-close]')) return close();
      const li = e.target.closest('[data-i]');
      if (li) runAt(+li.dataset.i);
    });
  }

  function move(d) {
    if (!items.length) return;
    at = (at + d + items.length) % items.length;
    paint();
  }

  function paint() {
    const list = el.querySelector('#pal-list');
    let group = null;
    list.innerHTML = items
      .map((c, i) => {
        const head = c.group !== group ? `<li class="pal-g" role="presentation">${esc((group = c.group) || '')}</li>` : '';
        return `${head}<li role="option" id="pal-o${i}" data-i="${i}" aria-selected="${i === at}" class="pal-o">${icon(c.icon || 'next')}<span>${esc(c.title)}</span>${c.hint ? `<small>${esc(c.hint)}</small>` : ''}${c.keys ? `<kbd>${esc(c.keys)}</kbd>` : ''}</li>`;
      })
      .join('');
    const q = el.querySelector('#pal-q');
    if (items.length) q.setAttribute('aria-activedescendant', 'pal-o' + at);
    else q.removeAttribute('aria-activedescendant');
    el.querySelector('#pal-foot').textContent = items.length ? `${items.length} result${items.length === 1 ? '' : 's'}` : 'No match. Try a statute, a decision or a view name.';
    el.querySelector('#pal-o' + at)?.scrollIntoView({ block: 'nearest' });
  }

  async function refresh(text) {
    const q = text.trim().toLowerCase();
    const mine = ++seq;
    let out = [...commands.values()]
      .filter((c) => !c.when || c.when())
      .map((c) => [score(q, c), c])
      .filter(([s]) => s > 0)
      .sort((a, b) => b[0] - a[0])
      .map(([, c]) => c);
    if (!q) out = out.slice(0, 40);
    items = out;
    at = 0;
    paint();
    if (q.length < 2 || !providers.length) return;
    // Providers may query the store: wait for a pause in typing so each burst costs one bounded query.
    await new Promise((r) => setTimeout(r, 150));
    if (mine !== seq) return;
    for (const p of providers) {
      let extra = [];
      try {
        extra = await p(q);
      } catch {
        extra = [];
      }
      if (mine !== seq) return;
      items = items.concat(extra.slice(0, 12));
      paint();
    }
  }

  function runAt(i) {
    const c = items[i];
    if (!c) return;
    close(false);
    try {
      c.run();
    } catch (e) {
      console.error(e);
    }
  }

  function open(prefill = '') {
    if (!el) build();
    back = doc.activeElement;
    el.hidden = false;
    doc.body.classList.add('pal-open');
    const q = el.querySelector('#pal-q');
    q.value = prefill;
    refresh(prefill);
    q.focus();
  }

  function close(restore = true) {
    if (!el || el.hidden) return;
    el.hidden = true;
    doc.body.classList.remove('pal-open');
    if (restore && back && back.focus) back.focus();
  }

  doc.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      el && !el.hidden ? close() : open();
    }
  });

  return {
    open,
    close,
    isOpen: () => !!el && !el.hidden,
    add(cmd) {
      commands.set(cmd.id, cmd);
    },
    remove(id) {
      commands.delete(id);
    },
    provide(fn) {
      providers.push(fn);
    },
    list: () => [...commands.values()],
  };
}
