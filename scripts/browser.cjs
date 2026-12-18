// Run via scripts/browser_test.py. Only --capture writes documentation evidence.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { pathToFileURL } = require('node:url');
const [, , demo, showcase, capture] = process.argv;
for (const base of [demo, showcase]) assert.match(base || '', /^http:\/\/127\.0\.0\.1:\d+$/);
(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true, chromiumSandbox: true });
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 },
      locale: 'ru-RU',
      timezoneId: 'Europe/Moscow',
      colorScheme: 'light',
    });
    page.setDefaultTimeout(4800);
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    page.on('console', (m) => {
      if (m.type() === 'error' && !m.text().includes('400 (Bad Request)')) errors.push(m.text());
    });
    const q = (s) => page.locator(s);
    const ready = async () => q('body:not(.busy)').waitFor();
    const click = async (selector) => {
      await q(selector).first().click();
      await ready();
    };
    const nav = async (name) => {
      await click('nav a[href="#' + name + '"]');
      await q('nav a[href="#' + name + '"][aria-current]').waitFor();
    };
    const act = (name) => click('[data-action="' + name + '"]');
    const state = async () => await (await page.request.get(demo + '/api/state')).json();
    const layout = async () => {
      const check = await page.evaluate(() => ({
        width: document.documentElement.scrollWidth,
        viewport: innerWidth,
        scheme: getComputedStyle(document.documentElement).colorScheme,
        light: [...document.querySelectorAll('body *:not(svg *)')]
          .filter(
            (e) =>
              e.clientHeight > 0 &&
              /^rgb\(2[3-5]\d, 2[3-5]\d, 2[3-5]\d\)$/.test(getComputedStyle(e).backgroundColor),
          )
          .map((e) => e.tagName),
      }));
      assert.ok(check.width <= check.viewport, JSON.stringify(check) + ' ' + page.url());
      assert.ok(check.scheme.includes('dark'));
      assert.deepEqual(check.light, []);
    };
    const shot = async (name, fullPage = true) => {
      await layout();
      if (capture === '--capture' || capture === '--capture-' + name) {
        await page.mouse.move(1, 1);
        await q('#toast').waitFor({ state: 'hidden', timeout: 6200 });
        await page.screenshot({ path: 'docs/screenshots/' + name + '.png', fullPage });
      }
      console.log('OK', name);
    };
    let release;
    const gate = new Promise((resolve) => {
      release = resolve;
    });
    await page.route(
      '**/api/state',
      async (route) => {
        await gate;
        await route.continue();
      },
      { times: 1 },
    );
    await page.goto(showcase, { waitUntil: 'domcontentloaded' });
    await q('[aria-busy=true]').waitFor();
    assert.match(await q('#content').innerText(), /Загрузка/);
    release();
    await q('.figures').waitFor();
    await shot('overview');
    await q('.point').first().focus();
    await q('#tooltip').waitFor();
    await page.keyboard.press('ArrowRight');
    assert.equal(await q('.point:focus').getAttribute('data-row'), '1');
    await q('.skip').focus();
    await page.keyboard.press('Enter');
    assert.ok(await q('#content').evaluate((el) => el === document.activeElement));
    await nav('monitors');
    await shot('monitors');
    await page.keyboard.press('/');
    assert.ok(await q('#query').evaluate((el) => el === document.activeElement));
    await q('#query').fill('распис');
    assert.equal(await q('.monitor').count(), 1);
    await q('#filter').selectOption('paused');
    assert.equal(await q('.monitor').count(), 0);
    await act('reset');
    assert.equal(await q('.monitor').count(), 4);
    await nav('changes');
    await shot('changes');
    await q('#filter').selectOption({ label: 'Расписание занятий' });
    assert.equal(await q('.feed button').count(), 1);
    await q('#query').fill('10:00');
    assert.equal(await q('del').first().innerText(), '10:00');
    await act('split');
    assert.equal(await q('.split .lines').count(), 1);
    await act('unified');
    await nav('analytics');
    await shot('analytics');
    await click('details summary');
    assert.equal(await q('details tbody tr').count(), 29);
    await nav('settings');
    await shot('settings');
    await click('#new');
    await shot('editor', false);
    await page.keyboard.press('Escape');
    await q('#editor').waitFor({ state: 'hidden' });
    for (const width of [320, 390, 760, 820, 1024, 1130, 1366]) {
      await page.setViewportSize({ width, height: 840 });
      for (const name of ['overview', 'monitors', 'changes', 'analytics', 'settings']) {
        await nav(name);
        await layout();
        if (width === 390 && name === 'overview') await shot('mobile');
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(demo);
    await q('.welcome').waitFor();
    await shot('empty');
    await act('demo');
    await q('.monitor').waitFor();
    assert.equal((await state()).pages[0].status, 'baseline');
    await shot('baseline');
    await act('advance');
    await act('check');
    assert.equal((await state()).pages[0].status, 'unchanged');
    await shot('noise');
    await act('advance');
    await act('check');
    await click('.subrow a');
    await q('del').waitFor();
    assert.equal(await q('del').innerText(), '10:00');
    assert.equal(await q('ins').innerText(), '12:30');
    await click('.summary summary');
    await q('pre').waitFor();
    await shot('changed');
    const recorded = await state();
    assert.equal(recorded.history.length, 1);
    assert.equal(recorded.analytics.checks, 3);
    if (capture === '--capture')
      fs.writeFileSync('demo/recorded.json', JSON.stringify(recorded, null, 2) + '\n');
    await nav('analytics');
    assert.equal(await q('.figures b').first().innerText(), '3');
    await nav('monitors');
    await act('advance');
    await act('check');
    await click('.subrow a');
    await q('.diff').nth(1).waitFor();
    await shot('multiple');
    await act('select');
    await nav('monitors');
    await act('pause');
    assert.equal((await state()).pages[0].active, false);
    await act('resume');
    await act('edit');
    await q('dialog [name=interval]').fill('15');
    await q('dialog [name=title]').fill('<img src=x onerror=alert(1)>');
    await click('dialog [type=submit]');
    assert.equal((await state()).pages[0].interval, 15);
    assert.equal(await q('.source img').count(), 0);
    await act('delete');
    await click('dialog [type=submit]');
    assert.equal((await state()).pages.length, 0);
    await nav('settings');
    await q('[name=interval]').fill('25');
    await q('[name=notifications]').uncheck();
    await q('[name=sensitivity]').press('ArrowRight');
    await q('[name=interests]').fill('цена');
    await click('#preferences [type=submit]');
    assert.deepEqual((await state()).settings, {
      interval: 25,
      notifications: false,
      sensitivity: 0.51,
      interests: 'цена',
    });
    await q('[name=interval]').fill('90');
    await click('#preferences [type=reset]');
    await page.waitForFunction(() => document.querySelector('[name=interval]').value === '25');
    await click('#new');
    await q('dialog [name=title]').fill('Проверка URL');
    await q('dialog [name=url]').fill('file:///etc/hosts');
    await click('dialog [type=submit]');
    await q('dialog .form-error').waitFor();
    await q('dialog [name=example]').selectOption('catalog');
    await click('dialog [type=submit]');
    await q('.monitor').waitFor();
    assert.equal((await state()).pages[0].interval, 25);
    await act('advance');
    await act('check');
    assert.equal((await state()).analytics.filtered, 1);
    await click('#refresh');
    // Populate two history pages by checking real local versions through the API.
    const post = async (path, data = {}) => {
      const response = await page.request.post(demo + '/api/' + path, {
        data,
        headers: { 'X-SWT': '1' },
      });
      assert.ok(response.ok(), response.statusText());
    };
    await post('pages', { url: 'demo://faculty', title: 'Новости', interests: '' });
    const pid = (await state()).pages[0].id;
    for (let i = 0; i < 101; i++) {
      await post('pages/' + pid + '/advance');
      await post('pages/' + pid + '/check');
    }
    await click('#refresh');
    await nav('changes');
    assert.equal(await q('.feed [data-action=select]').count(), 100);
    await act('older');
    assert.equal(await q('.feed [data-action=select]').count(), 101);
    await q('.feed [data-action=select]').last().click();
    assert.equal(await q('.feed button[aria-current=true]').count(), 1);
    await q('.skip').focus();
    await page.keyboard.press('Enter');
    assert.match(page.url(), /#changes/);
    await page.route(
      '**/api/state',
      (route) => route.fulfill({ status: 200, body: 'null', contentType: 'application/json' }),
      { times: 1 },
    );
    await click('#refresh');
    await q('#offline').waitFor();
    assert.equal(await q('.feed [data-action=select]').count(), 101);
    await click('#refresh');
    await q('#offline').waitFor({ state: 'hidden' });
    console.log('OK loading, keyboard, 101 history entries, rejected state and recovery');
    await page.goto(pathToFileURL(process.cwd() + '/demo/backup.html').href);
    await click('#next');
    await page.keyboard.press('ArrowRight');
    await click('#enlarge');
    await q('dialog[open]').waitFor();
    assert.ok(
      await q('#full').evaluate((e) => e.naturalWidth > 1000 && e.src.endsWith('changed.png')),
    );
    await click('#close');
    await page.keyboard.press('ArrowLeft');
    await click('#prev');
    assert.equal(await q('#counter').innerText(), '1 / 4');
    assert.deepEqual(errors, []);
    console.log(
      'OK controls, settings, offline backup, escaping, filters, 35 responsive layouts, no JS errors',
    );
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
