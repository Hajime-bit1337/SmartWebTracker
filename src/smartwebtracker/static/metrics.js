import {
  blank,
  demoButton,
  esc,
  icon,
  more,
  ms,
  number,
  source,
  stamp,
  status,
  statuses,
} from './components.js';

function figures(items) {
  return (
    '<div class="panel figures">' +
    items
      .map(([i, label, n]) => `<div><span>${icon(i, 16)} ${label}</span><b>${n}</b></div>`)
      .join('') +
    '</div>'
  );
}

function chart(data) {
  const values = data.slice().reverse();
  if (!values.length) return blank('Нет измерений', 'Длительность появится после первой проверки.');
  const max = Math.max(0.01, ...values.map((r) => r.duration_ms));
  const unit = 10 ** Math.floor(Math.log10(max));
  const ceiling = (Math.ceil((max / unit) * 2) * unit) / 2;
  const x = (i) => (values.length === 1 ? 300 : 8 + (i * 584) / (values.length - 1));
  const y = (r) => 151 - (146 * r.duration_ms) / ceiling;
  const line = values.map((r, i) => x(i) + ',' + y(r)).join(' ');
  const axes = [0, 1, 2, 3, 4].map((t) => `<span>${number((ceiling * (4 - t)) / 4)}</span>`).join('');
  const points = values
    .map(
      (r, i) => `<g class="point" data-row="${i}" tabindex="${i === 0 ? 0 : -1}" role="img"
    aria-label="${esc(r.title)}, ${stamp(r.checked_at)}, ${ms(r.duration_ms)}, ${statuses[r.status]}">
    <circle cx="${x(i)}" cy="${y(r)}" r="${values.length > 32 ? 2 : 3.2}"/>
    <rect x="${x(i) - Math.min(50, 292 / (values.length - 1))}" width="${Math.min(100, 584 / (values.length - 1))}" height="156" fill="transparent"/></g>`,
    )
    .join('');
  const ticks = [
    ...new Set([
      0,
      ...[0.25, 0.5, 0.75]
        .filter(() => values.length >= 5)
        .map((f) => Math.round(f * (values.length - 1))),
      values.length - 1,
    ]),
  ];
  return `<div class="chart">
    <div class="axis">${axes}</div>
    <div class="plot">
      <svg viewBox="0 0 600 156" preserveAspectRatio="none" width="100%" height="156" aria-label="Время каждой проверки в миллисекундах. Перемещайтесь стрелками влево и вправо.">
        <path class="grid" d="M0 5H600M0 41.5H600M0 78H600M0 114.5H600M0 151H600"/>
        ${
          values.length > 1
            ? `<polygon class="area" points="8,151 ${line} 592,151"/>
        <polyline points="${line}" fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke"/>`
            : ''
        }
        ${points}
      </svg>
      <div class="ticks">${ticks.map((i) => `<span>№ ${values[i].id}</span>`).join('')}</div>
    </div>
    <span id="tooltip" hidden></span></div>`;
}

function outcomes(a) {
  const labels = {
    changed: 'Значимые',
    unchanged: 'Без изменений',
    filtered: 'Отфильтровано',
    baseline: 'Первые снимки',
    error: 'Ошибки',
  };
  let offset = 0;
  let sections = '',
    legend = '';
  for (const [k, v] of Object.entries(labels)) {
    const portion = a.checks ? (a[k] * 100) / a.checks : 0;
    if (portion)
      sections += `<circle class="${k}" cx="60" cy="60" r="52" pathLength="100" stroke-dasharray="${Math.max(0.05, portion - (portion < 100 ? 0.55 : 0))} 100" stroke-dashoffset="-${offset}" />`;
    legend += `<div><i class="${k}"></i><span>${v}</span><strong>${number(a[k])}</strong></div>`;
    offset += portion;
  }
  return `<div class="breakdown"><div class="ring"><svg aria-hidden="true" viewBox="0 0 120 120">${sections}</svg>
    <strong>${number(a.checks)}</strong><small>всего</small></div><div class="legend">${legend}</div></div>`;
}

function graphs(a) {
  return `<div class="graphs"><section class="panel">
    <div class="row cap"><h2>Время проверки <span class="muted">· мс</span></h2><small>Среднее&nbsp; ${ms(a.avg_ms)}</small></div>
    ${chart(a.recent)}</section>
    <section class="panel"><div class="row cap"><h2>Результаты проверок</h2></div>${outcomes(a)}</section></div>`;
}
export function overview(data) {
  const { pages, history, analytics: a } = data;
  if (!pages.length)
    return `<section class="welcome panel"><div class="glyph">${icon('monitors', 27)}</div>
    <h2>Добавьте первый монитор</h2><p>Укажите адрес страницы и период проверки. Первая версия станет точкой отсчёта для сравнения.</p>
    <div><button data-action="add" class="primary">${icon('plus')}Добавить страницу</button>${demoButton}</div>
    <small>Демо использует локальное расписание и работает без интернета.</small></section>`;
  const errors = pages.filter((p) => p.status === 'error').length;
  return (
    figures([
      [
        'monitors',
        'Активные мониторы',
        pages.filter((p) => p.active).length + '<small> из ' + pages.length + '</small>',
      ],
      ['activity', 'Проверки', number(a.checks)],
      ['changes', 'Значимые изменения', number(a.changed)],
      ['alert', 'Ошибки проверок', number(a.error)],
    ]) +
    (errors
      ? `<a class="alert" href="#monitors/errors">${icon('alert')} Последняя проверка не удалась у ${errors} из ${pages.length}. Открыть список ${icon('arrow')}</a>`
      : '') +
    graphs(a) +
    `<div class="panels">
      <section class="panel"><div class="row cap"><h2>Мониторы</h2>${more('monitors', 'Все мониторы')}</div>
      <div class="list">${pages
        .slice(0, 4)
        .map(
          (p) =>
            `<a href="#monitors/${p.id}">${source(p)}${p.active ? status(p.status) : '<span class="muted">На паузе</span>'}<time>${stamp(p.checked_at, false)}</time>${icon('next', 15)}</a>`,
        )
        .join('')}</div></section>
      <section class="panel"><div class="row cap"><h2>Последние изменения</h2>${more('changes', 'Все')}</div>
      <div class="list updates">${
        history
          .slice(0, 4)
          .map(
            (h) =>
              `<a href="#changes/${h.id}"><span class="truncate"><strong>${esc(h.title)}</strong><small>${(h.changes[0].after ? '' : 'Удалено · ') + esc(h.changes[0].after || h.changes[0].before)}</small></span><time>${stamp(h.created_at, false)}</time>${icon('next', 15)}</a>`,
          )
          .join('') || blank('Пока нет изменений', 'Здесь появятся значимые правки.')
      }</div></section></div>`
  );
}

export function analytics({ pages, analytics: a }) {
  const names = new Map(pages.map((p) => [p.id, p]));
  return (
    figures([
      ['activity', 'Проверки', number(a.checks)],
      ['changes', 'Значимые изменения', number(a.changed)],
      ['filter', 'Отфильтровано', number(a.filtered)],
      ['alert', 'Ошибки', number(a.error)],
    ]) +
    graphs(a) +
    `<section class="panel"><div class="cap row"><h2>По мониторам</h2><small>За всё время ведения журнала</small></div>
    ${
      pages.length
        ? `<div class="scroll"><table><thead><tr><th>Источник</th><th>Проверки</th><th>Значимые</th><th>Без изменений</th><th>Отфильтровано</th><th>Ошибки</th><th>Среднее</th></tr></thead><tbody>
    ${a.by_page.map((r) => `<tr><td><a href="#monitors/${r.page_id}">${source(names.get(r.page_id))}</a></td><td>${r.checks}</td><td>${r.changed}</td><td>${r.unchanged}</td><td>${r.filtered}</td><td>${r.error}</td><td>${ms(r.avg_ms)}</td></tr>`).join('')}
    </tbody></table></div>`
        : blank('Нет мониторов', 'Добавьте источник для сбора статистики.')
    }</section>
    <p class="muted">График показывает до 60 последних проверок по порядку. Время включает получение и анализ, без ожидания очереди и записи в базу. Счётчики включают первые снимки. Удалённые мониторы и проверки до появления журнала не учитываются.</p>
    ${a.recent.length ? `<details class="panel"><summary>Журнал последних проверок (${a.recent.length})</summary><div class="scroll"><table><thead><tr><th>№</th><th>Монитор</th><th>Время</th><th>Результат</th><th>Длительность</th></tr></thead><tbody>${a.recent.map((r) => `<tr><td>${r.id}</td><td>${esc(r.title)}</td><td>${stamp(r.checked_at)}</td><td>${status(r.status)}</td><td>${ms(r.duration_ms)}</td></tr>`).join('')}</tbody></table></div></details>` : ''}`
  );
}
