// Paths are static. User-controlled text and attributes always go through esc().
const paths = {
  overview: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  monitors: 'M4 4h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V6q0-2 2-2M8 21h8M12 18v3M5 11h4l2-4 3 8 2-4h3',
  changes: 'M3 7h14m-4-4 4 4-4 4M21 17H7m4-4-4 4 4 4',
  analytics: 'M4 20V10m6 10V4m6 16v-7m5 7H2',
  settings: 'M3 6h4m4 0h10M3 18h10m4 0h4M7 4h4v4H7zM13 16h4v4h-4z',
  telegram: 'M3 11 21 3l-4 18-6-5-3 3v-6l9-7-7 9 1 1-3-3z',
  plus: 'M5 12h14M12 5v14',
  close: 'M6 6l12 12M6 18 18 6',
  refresh: 'M20 5v5h-5M4 19v-5h5M4 10a8 8 0 0 1 15-2l1 2M4 14l1 2a8 8 0 0 0 15-2',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  next: 'm9 6 6 6-6 6',
  activity: 'M2 12h5l4-9 4 18 3-9h4',
  check: 'm4 12 5 5L20 6',
  pause: 'M7 5v14M17 5v14',
  resume: 'M6 4v16l13-8z',
  edit: 'M4 15 16 3l5 5L9 20l-6 1zM13 6l5 5',
  delete: 'M4 6h16M9 6V3h6v3m-9 0 1 15h10l1-15m-8 4v7m4-7v7',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l3 2',
  globe: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M3 12h18M12 3q-8 9 0 18 8-9 0-18',
  alert: 'M12 3 2 20h20zM12 9v4m0 3v.5',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M15 15l6 6',
  schedule: 'M4 5h16v16H4zM8 3v4m8-4v4M4 10h16M8 14h2m4 0h2m-8 3h2',
  faculty: 'M3 5h15v14a2 2 0 0 0 4 0V9h-4M3 5v14q0 2 2 2h15M7 9h7m-7 4h7m-7 4h4',
  docs: 'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14',
  catalog: 'M3 4h9l9 9-8 8-10-10zM8 8h.1',
  file: 'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4',
  filter: 'M3 5h18l-7 8v6l-4 2v-8z',
  more: 'M4 12h.2M12 12h.2M20 12h.2',
};
export const labels = {
  overview: 'Обзор',
  monitors: 'Мониторы',
  changes: 'Изменения',
  analytics: 'Аналитика',
  settings: 'Настройки',
};
export const statuses = {
  changed: 'Есть изменения',
  unchanged: 'Без изменений',
  filtered: 'Отфильтровано',
  baseline: 'Снимок сохранён',
  error: 'Ошибка',
  new: 'Ожидание',
};
const entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => entities[c]);
export const icon = (id, size = 17) =>
  `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[id]}"/></svg>`;
export const number = (n) => n.toLocaleString('ru-RU', { maximumFractionDigits: 2 });
export const ms = (n) => (n == null ? '—' : number(n) + ' мс');
export const stamp = (value, date = true) =>
  !value
    ? '—'
    : new Date(value).toLocaleString('ru-RU', {
        ...(date && { day: '2-digit', month: 'short' }),
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      });
export const period = (m) =>
  m % 1440 === 0 ? m / 1440 + ' дн.' : m % 60 === 0 ? m / 60 + ' ч' : m + ' мин';
export const status = (s) => `<span class="status ${s}"><i></i>${statuses[s]}</span>`;
export const source = (p) =>
  `<span class="source"><span class="glyph">${icon(p.url.startsWith('demo://') ? p.url.slice(7) : 'globe', 18)}</span><span class="truncate"><strong>${esc(p.title)}</strong><small>${esc(p.url)}</small></span></span>`;
export const act = (a, id, label, symbol, compact = false) =>
  `<button type="button" class="${compact ? 'icon tip' : ''}" data-action="${a}" data-id="${id}" aria-label="${label}">${icon(symbol, 16)}${compact ? '' : label}</button>`;
export const more = (route, label) =>
  `<a class="link" href="#${route}">${label} ${icon('arrow', 15)}</a>`;
export const blank = (label, hint) => `<div class="blank"><h3>${label}</h3><p>${hint}</p></div>`;
export const demoButton =
  '<button type="button" data-action="demo">' + icon('schedule') + 'Добавить демо</button>';
export function fields(p) {
  return `<label>Интервал проверки, мин<input name="interval" required type="number" min="1" max="10080" value="${p.interval}"></label>
    <label>Интересующие слова<input name="interests" maxlength="250" placeholder="Например, Python, лекция" value="${esc(p.interests)}"><small>Через запятую. Оставьте поле пустым, чтобы отслеживать весь текст.</small></label>
    <label><span class="row">Чувствительность <output>${Math.round(p.sensitivity * 100)}%</output></span>
    <input name="sensitivity" type="range" min="0" max="100" step="1" value="${p.sensitivity * 100}">
    <small>Чем выше значение, тем меньше правка, которую заметит алгоритм. Изменения чисел учитываются при любом пороге в выбранных темах.</small></label>`;
}
export function editor(p, remove) {
  const title = remove ? 'Удалить монитор?' : p.id ? 'Изменить монитор' : 'Добавить монитор';
  return `<form id="edit" data-id="${p.id || ''}" data-remove="${remove}">
    <div class="row"><h2 id="modal-title">${title}</h2>${act('close', '', 'Закрыть', 'close', true)}</div>
    ${
      remove
        ? `<p>Монитор «${esc(p.title)}», все его снимки, проверки и изменения будут удалены без возможности восстановления.</p>`
        : `<label>Название<input name="title" maxlength="100" required placeholder="Расписание занятий" value="${esc(p.title)}" autofocus></label>
       <label>Адрес страницы<input name="url" required maxlength="2048" placeholder="https://example.org/schedule" value="${esc(p.url)}" ${p.id ? 'disabled' : ''}></label>
       ${p.id ? '' : `<label class="picker">Локальный пример<select name="example"><option value="">Выбрать источник…</option><option value="schedule">Расписание занятий</option><option value="catalog">Каталог учебников</option><option value="faculty">Новости факультета</option><option value="docs">Документация библиотеки</option></select></label>`}
       ${fields(p)}`
    }
    <p class="form-error" role="alert" hidden></p>
    <div class="buttons"><button type="button" data-action="close">Отмена</button>
    <button class="${remove ? 'danger' : 'primary'}" type="submit">${remove ? 'Удалить' : p.id ? 'Сохранить' : 'Добавить'}</button></div>
  </form>`;
}
