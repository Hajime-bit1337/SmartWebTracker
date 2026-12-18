import {
  act,
  blank,
  demoButton,
  esc,
  fields,
  icon,
  more,
  ms,
  number,
  period,
  source,
  stamp,
  status,
} from './components.js';

function filter(ui, placeholder, label, options) {
  return `<div class="filters"><label class="search">${icon('search')}<input type="search" id="query" aria-label="${placeholder}" placeholder="${placeholder}" value="${esc(ui.query)}"><kbd>/</kbd></label>
    <select aria-label="${label}" id="filter">${options.map(([id, text]) => `<option value="${id}" ${String(id) === ui.filter ? 'selected' : ''}>${esc(text)}</option>`).join('')}</select></div>`;
}
const matches = (text, q) => text.toLocaleLowerCase().includes(q.trim().toLocaleLowerCase());
const reset = '<button class="link" data-action="reset">Сбросить фильтры</button>';
function monitorRow(p, history) {
  const h = history.find((e) => e.page_id === p.id);
  const local = p.url.startsWith('demo://');
  const mode = p.active
    ? act('pause', p.id, 'Приостановить', 'pause', true)
    : act('resume', p.id, 'Возобновить', 'resume', true);
  return `<tr class="monitor" data-pid="${p.id}">
    <td>${source(p)}${!p.active ? '<small class="paused">На паузе</small>' : ''}</td>
    <td>${status(p.status)}<small>${stamp(p.checked_at)}</small></td>
    <td>${period(p.interval)}<small>${p.active ? 'Далее в ' + stamp(p.next_at, false) : 'Пауза'}</small></td>
    <td class="actions"><div>${act('check', p.id, 'Проверить', 'refresh')}${mode}${act('edit', p.id, 'Изменить монитор', 'edit', true)}${act('delete', p.id, 'Удалить монитор', 'delete', true)}</div></td>
  </tr>${
    local || p.error || h
      ? `<tr class="subrow"><td colspan="4">
    ${p.error ? `<p class="form-error">${esc(p.error)}</p>` : ''}
    <div>${local ? `<span class="local">Локальная версия ${p.stage + 1} из 4</span><button class="link" data-action="advance" data-id="${p.id}">Изменить источник</button>` : ''}
    ${h ? more('changes/' + h.id, 'Сравнить') : ''}</div></td></tr>`
      : ''
  }`;
}
export function monitors(data, ui) {
  const conditions = {
    '': () => true,
    active: (p) => p.active,
    paused: (p) => !p.active,
    errors: (p) => p.status === 'error',
    changed: (p) => p.status === 'changed',
  };
  const pages = data.pages.filter(
    (p) =>
      matches(p.title + ' ' + p.url, ui.query) &&
      (conditions[ui.filter] || conditions[''])(p) &&
      (!ui.pid || p.id === ui.pid),
  );
  const checks =
    pages.length === 1
      ? data.analytics.recent.filter((r) => r.page_id === pages[0].id).slice(0, 6)
      : [];
  const details = checks.length
    ? `<section class="panel"><div class="row cap"><h2>Последние проверки</h2>${more('analytics', 'Аналитика')}</div>
    <div class="scroll"><table><thead><tr><th>Время</th><th>Результат</th><th>Обработка</th></tr></thead>
    <tbody>${checks.map((r) => `<tr><td>${stamp(r.checked_at)}</td><td>${status(r.status)}</td><td>${ms(r.duration_ms)}</td></tr>`).join('')}</tbody></table></div></section>`
    : '';
  return `<div class="row wrap">${filter(ui, 'Поиск по названию или URL', 'Состояние', [
    ['', 'Все состояния'],
    ['active', 'Активные'],
    ['paused', 'На паузе'],
    ['changed', 'Есть изменения'],
    ['errors', 'С ошибками'],
  ])}
    ${!data.pages.some((p) => p.url === 'demo://schedule') ? demoButton : ''}</div>
    ${ui.pid ? `<div>${reset}</div>` : ''}
    <section class="panel">${
      pages.length
        ? `<table class="monitor-table"><thead><tr><th>Монитор</th><th>Последняя проверка</th><th>Интервал</th><th>Действия</th></tr></thead>
    <tbody>${pages.map((p) => monitorRow(p, data.history)).join('')}</tbody></table>`
        : data.pages.length
          ? blank('Мониторов не найдено', reset)
          : blank('Нет мониторов', 'Добавьте страницу или локальный пример расписания.')
    }</section>${details}`;
}

// Highlight the changed range at token boundaries. Work stays linear for long blocks.
function pair({ before, after }) {
  const tokens = (value) => value.match(/\d+(?:[.:,]\d+)*|[\p{L}]+|\s+|./gu) || [];
  const a = tokens(before),
    b = tokens(after);
  let left = 0,
    right = 0;
  while (left < Math.min(a.length, b.length) && a[left] === b[left]) left++;
  while (right < Math.min(a.length, b.length) - left && a.at(-1 - right) === b.at(-1 - right)) right++;
  const line = (parts, tag) => {
    if (!parts.length) return '';
    const stop = parts.length - right;
    return (
      esc(parts.slice(0, left).join('')) +
      '<' +
      tag +
      '>' +
      esc(parts.slice(left, stop).join('')) +
      '</' +
      tag +
      '>' +
      esc(parts.slice(stop).join(''))
    );
  };
  return [line(a, 'del'), line(b, 'ins')];
}
function diff(c, i) {
  const [a, b] = pair(c);
  return `<section class="diff"><div class="row"><strong>${i + 1}. ${esc(c.reason)}</strong><small>Значимость ${number(c.score)}</small></div>
    <div class="lines">${a ? `<div class="old"><span>−</span><code>${a}</code></div>` : ''}${b ? `<div class="new"><span>+</span><code>${b}</code></div>` : ''}</div></section>`;
}
function detail(item, ui) {
  return `<article class="panel detail ${ui.split ? 'split' : ''}">
    <div class="cap row wrap">${source(item)}<time>${stamp(item.created_at)}</time></div>
    <div class="diffbar row wrap"><h2>Сравнение версий</h2><div class="toggle">
      <button data-action="unified" aria-pressed="${!ui.split}">Строки</button><button data-action="split" aria-pressed="${ui.split}">Колонки</button>
    </div></div>
    <div class="key"><span>− Было</span><span>+ Стало</span></div>
    ${item.changes.map(diff).join('')}
    <details class="summary" ${ui.summary ? 'open' : ''}><summary>${icon('telegram')} Текст уведомления</summary><pre>${esc(item.summary)}</pre></details>
  </article>`;
}
export function changes(data, ui) {
  const events = data.history.filter(
    (h) =>
      (!ui.filter || String(h.page_id) === ui.filter) &&
      matches(
        [h.title, h.url, ...h.changes.flatMap((c) => [c.before, c.after, c.reason])].join(' '),
        ui.query,
      ),
  );
  const selected = events.find((e) => e.id === ui.eid) || events[0];
  const options = [['', 'Все мониторы'], ...data.pages.map((p) => [p.id, p.title])];
  return `<div class="row wrap">${filter(ui, 'Поиск по тексту изменений', 'Монитор', options)}<small>Найдено среди загруженных · ${events.length}</small></div>
    <div class="timeline"><div class="panel feed">
    ${
      events
        .map(
          (h) =>
            `<button data-action="select" data-id="${h.id}" aria-current="${h === selected}"><span class="row"><time>${stamp(h.created_at)}</time><small>№ ${h.id}</small></span><strong>${esc(h.title)}</strong><span>${esc(h.changes[0].reason)}${h.changes.length > 1 ? ' и ещё ' + (h.changes.length - 1) : ''}</span></button>`,
        )
        .join('') || blank('Нет совпадений', ui.query || ui.filter ? reset : 'Список пока пуст.')
    }
    ${ui.more ? '<button class="link" data-action="older">Загрузить ещё</button>' : ''}</div>
    ${selected ? detail(selected, ui) : '<div class="panel">' + blank('Нет изменений', 'После обнаружения значимой правки здесь появятся обе версии текста.') + '</div>'}
    </div>`;
}

export function settings(data) {
  return `<form id="preferences" class="panel">
    <section><div><h2>Новые мониторы</h2><p>Значения по умолчанию для добавления страниц. Для действующих мониторов используйте редактор в разделе «Мониторы».</p></div>
    <div class="stack">${fields(data.settings)}</div></section>
    <section><div><h2>Уведомления</h2><p>${data.telegram ? 'Параметры Telegram заданы.' : 'Telegram не подключён. Для подключения задайте TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID перед запуском.'}</p></div>
    <div class="stack"><label class="check"><input name="notifications" type="checkbox" ${data.settings.notifications ? 'checked' : ''}>Отправлять изменения в Telegram</label>
    <small>Доставка возможна только при подключённом боте. При выключении новые сообщения не ставятся в очередь. Ранее отложенные будут отправлены после включения. История сохраняется всегда.</small>
    <div class="row"><span class="muted">В очереди</span><strong>${data.pending}</strong></div></div></section>
    <div class="buttons"><span class="form-error" role="alert" hidden></span><button type="reset">Отменить</button><button type="submit" class="primary">Сохранить настройки</button></div>
  </form>`;
}
