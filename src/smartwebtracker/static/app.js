import { editor, icon, labels, statuses, stamp } from './components.js';
import { overview, analytics } from './metrics.js';
import { changes, monitors, settings } from './views.js';

const $ = (selector) => document.querySelector(selector);
const views = { overview, monitors, changes, analytics, settings };
const modal = $('#editor');
let data,
  version,
  busy = false,
  toastTimer,
  dirty = false;
let ui = { route: 'overview', more: false, split: false };
$('nav').innerHTML = Object.entries(labels)
  .map(([id, title]) => `<a href="#${id}">${icon(id, 18)}${title}</a>`)
  .join('');
$('#new').insertAdjacentHTML('afterbegin', icon('plus'));
$('#refresh').innerHTML = icon('refresh');
$('#refresh').classList.add('tip');

function message(text, error = false) {
  clearTimeout(toastTimer);
  const el = $('#toast');
  el.textContent = text;
  el.classList.toggle('bad', error);
  el.hidden = false;
  toastTimer = setTimeout(
    () => {
      el.hidden = true;
    },
    error ? 5000 : 2000,
  );
}

function render() {
  if (!data) return;
  const focus = document.activeElement;
  const controls = ['query', 'filter'];
  const retained = controls.includes(focus.id) ? focus.id : '';
  const position = focus.selectionStart;
  const log = $('details.panel')?.open;
  $('#content').innerHTML = views[ui.route](data, ui);
  if (log && $('details.panel')) $('details.panel').open = true;
  const target = retained && $('#' + retained);
  if (target) {
    target.focus({ preventScroll: true });
    if (retained === 'query') target.setSelectionRange(position, position);
  } else if (focus.dataset.action && focus.dataset.id && /^\d+$/.test(focus.dataset.id)) {
    const next = Array.from($('#content').querySelectorAll('button')).find(
      (b) => b.dataset.action === focus.dataset.action && b.dataset.id === focus.dataset.id,
    );
    next?.focus({ preventScroll: true });
  }
}

function navigate() {
  const [route, part] = location.hash.slice(1).split('/');
  ui = {
    ...ui,
    route: Object.hasOwn(views, route) ? route : 'overview',
    query: '',
    summary: false,
    filter: route === 'monitors' && part === 'errors' ? 'errors' : '',
    pid: route === 'monitors' ? Number(part) || 0 : 0,
    eid: route === 'changes' ? Number(part) || 0 : 0,
  };
  dirty = false;
  $('#page-title').textContent = labels[ui.route];
  document.title = labels[ui.route] + ' · SmartWebTracker';
  document.querySelectorAll('nav a').forEach((el) => {
    if (el.hash === '#' + ui.route) el.setAttribute('aria-current', 'page');
    else el.removeAttribute('aria-current');
  });
  render();
  window.scrollTo(0, 0);
}
function go(hash) {
  if (location.hash === '#' + hash) navigate();
  else location.hash = hash;
}
window.addEventListener('hashchange', navigate);

async function api(path, body) {
  const options = body
    ? {
        method: 'POST',
        headers: { 'X-SWT': '1', 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      }
    : {};
  const response = await fetch('/api/' + path, { ...options, signal: AbortSignal.timeout(90000) });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Запрос отклонён');
  return result;
}

async function refresh(force = false) {
  try {
    const next = await api('state');
    if (
      !Array.isArray(next?.pages) ||
      !Array.isArray(next.history) ||
      !next.analytics ||
      !next.settings
    ) {
      throw new Error('Сервис вернул неполные данные. Обновите страницу.');
    }
    const key = JSON.stringify(next);
    if (force || version !== key) {
      // Preserve pages of older history without retaining records for deleted sources.
      if (next.history.length === 100 && data && !force) {
        const ids = new Set(next.pages.map((p) => p.id));
        const oldest = next.history.at(-1).id;
        if (data.history.length < 100) ui.more = true;
        next.history.push(...data.history.filter((h) => h.id < oldest && ids.has(h.page_id)));
      } else ui.more = next.history.length === 100;
      data = next;
      version = key;
      if (!dirty) render();
    }
    $('#new').disabled = false;
    $('#offline').hidden = true;
    $('#connection').textContent = 'Сервис доступен';
    $('.connection').classList.add('ok');
    $('#integration').innerHTML =
      icon('telegram', 16) +
      'Telegram<span>' +
      (data.telegram ? (data.settings.notifications ? 'Включён' : 'Пауза') : 'Отключён') +
      '</span>';
    $('#updated').textContent = 'Обновлено в ' + stamp(Date.now(), false);
  } catch (e) {
    $('#offline').hidden = false;
    $('#connection').textContent = 'Нет связи';
    $('.connection').classList.remove('ok');
    if (!data) $('#content').textContent = 'Не удалось загрузить данные.';
    throw e;
  }
}
async function run(operation, quiet = false) {
  if (busy) return;
  busy = true;
  const previous = $('#updated').textContent;
  if (!quiet) {
    document.body.classList.add('busy');
    $('#content').setAttribute('aria-busy', 'true');
    $('#updated').textContent = 'Загрузка…';
  }
  try {
    await operation();
  } catch (e) {
    const error =
      e.name === 'TimeoutError'
        ? 'Время ожидания истекло. Обновите данные.'
        : e instanceof TypeError
          ? 'Нет связи с приложением. Повторите запрос.'
          : e.message;
    const label = modal.open ? $('#edit .form-error') : $('#preferences .form-error');
    if (label) {
      label.hidden = false;
      label.textContent = error;
    } else if (!quiet) message(error, true);
  } finally {
    busy = false;
    document.body.classList.remove('busy');
    $('#content').removeAttribute('aria-busy');
    if ($('#updated').textContent === 'Загрузка…') $('#updated').textContent = previous;
  }
}
function openEditor(page, remove = false) {
  modal.innerHTML = editor(page || data.settings, remove);
  modal.showModal();
}
async function mutate(path, body, text, route) {
  await api(path, body);
  if (modal.open) modal.close();
  dirty = false;
  await refresh(true);
  if (route) go(route);
  message(text);
}
async function handle(action, id) {
  const page = data.pages.find((p) => p.id === id);
  if (action === 'close') return modal.close();
  if (action === 'add') return openEditor();
  if (action === 'edit' || action === 'delete') return openEditor(page, action === 'delete');
  if (action === 'reset') return go(ui.route);
  if (action === 'demo')
    return mutate(
      'pages',
      {
        url: 'demo://schedule',
        title: 'Расписание занятий',
        interval: 60,
        sensitivity: 0.5,
        interests: '',
      },
      'Расписание добавлено',
      'monitors',
    );
  if (action === 'select') {
    ui.eid = id;
    ui.summary = false;
    history.replaceState(null, '', '#changes/' + id);
    render();
    if (matchMedia('(max-width: 860px)').matches) $('.detail')?.scrollIntoView();
    return;
  }
  if (action === 'split' || action === 'unified') {
    ui.split = action === 'split';
    render();
    $('[data-action="' + action + '"]').focus({ preventScroll: true });
    return;
  }
  if (action === 'older') {
    const { history } = await api('history?before=' + data.history.at(-1).id);
    data.history.push(...history);
    ui.more = history.length === 100;
    render();
    return;
  }
  const texts = {
    advance: 'Источник изменён. Нажмите «Проверить».',
    pause: 'Монитор приостановлен',
    resume: 'Монитор возобновлён',
  };
  if (!page || !(Object.hasOwn(texts, action) || action === 'check')) return;
  await api('pages/' + id + '/' + action, {});
  await refresh();
  const updated = data.pages.find((p) => p.id === id);
  if (updated)
    message(
      texts[action] || updated.error || statuses[updated.status],
      action === 'check' && updated.status === 'error',
    );
}

$('.skip').onclick = (e) => {
  e.preventDefault();
  $('#content').focus();
};
$('#new').onclick = () => openEditor();
$('#refresh').onclick = () => run(() => refresh(true));
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-action]');
  if (b) {
    const { action, id } = b.dataset;
    if (['edit', 'add', 'delete', 'close', 'select', 'reset', 'split', 'unified'].includes(action))
      handle(action, Number(id));
    else run(() => handle(action, Number(id)));
  }
});
document.addEventListener('keydown', (e) => {
  if (e.target.closest('.point') && ['ArrowLeft', 'ArrowRight'].includes(e.key)) {
    e.preventDefault();
    const item = e.target.closest('.point');
    const next = e.key === 'ArrowRight' ? item.nextElementSibling : item.previousElementSibling;
    if (next?.classList.contains('point')) {
      item.setAttribute('tabindex', '-1');
      next.setAttribute('tabindex', '0');
      next.focus();
    }
  }
  if (
    e.key === '/' &&
    !e.ctrlKey &&
    !e.metaKey &&
    !modal.open &&
    $('#query') &&
    !e.target.matches('input,select,textarea')
  ) {
    e.preventDefault();
    $('#query').focus();
  }
});
document.addEventListener('input', (e) => {
  const el = e.target;
  if (el.closest('#preferences')) dirty = true;
  if (el.name === 'sensitivity') el.form.querySelector('output').value = el.value + '%';
  if (el.id === 'query' && !e.isComposing) {
    ui.query = el.value;
    ui.eid = 0;
    render();
  }
});
document.addEventListener('change', (e) => {
  const el = e.target;
  if (el.id === 'filter') {
    ui.filter = el.value;
    ui.eid = 0;
    render();
  }
  if (el.name === 'example') {
    el.form.elements.url.value = el.value ? 'demo://' + el.value : '';
    el.form.elements.title.value = el.value ? el.selectedOptions[0].text : '';
  }
});
document.addEventListener(
  'toggle',
  (e) => {
    if (e.target.matches('.summary')) ui.summary = e.target.open;
  },
  true,
);
document.addEventListener('reset', () => {
  dirty = false;
  setTimeout(render, 0);
});
document.addEventListener('submit', (e) => {
  e.preventDefault();
  const form = e.target;
  const { id, remove } = form.dataset;
  if (remove === 'true')
    return run(() => mutate('pages/' + id + '/delete', {}, 'Монитор удалён', 'monitors'));
  const body = Object.fromEntries(new FormData(form));
  delete body.example;
  body.interval = Number(body.interval);
  body.sensitivity = Number(body.sensitivity) / 100;
  if (form.id === 'preferences') {
    body.notifications = form.elements.notifications.checked;
    return run(() => mutate('settings', body, 'Настройки сохранены'));
  }
  return run(() =>
    mutate(
      id ? 'pages/' + id + '/settings' : 'pages',
      body,
      id ? 'Монитор обновлён' : 'Монитор добавлен',
      'monitors',
    ),
  );
});
function pointInfo(e) {
  const target = e.target.closest('.point');
  const tip = $('#tooltip');
  if (!tip) return;
  tip.hidden = !target;
  if (target) tip.textContent = target.getAttribute('aria-label');
}
for (const name of ['pointerover', 'focusin']) document.addEventListener(name, pointInfo);
navigate();
run(() => refresh());
setInterval(() => {
  if (!document.hidden && !modal.open && !dirty) run(() => refresh(), true);
}, 10000);
