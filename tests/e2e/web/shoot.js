// The site's layout check, run by tests/e2e/web/run.sh in headless Chrome: every page of the players' site and of the
// admin site (its own port, its own sign-in) in English and Korean, at a desktop width and two phone widths, signed in
// as the admin, each page's frame the site's own (measure.js: frame). Per page it prints what the layout's measure finds (measure.js: what
// sticks out past the right edge, words cut off inside a box that hides its overflow, a cell of a stacked row with no
// label at the phone width, a word of the phone menu that does not fit, a button's words out of its middle), saves a
// full-page screenshot, then opens the
// questions asked before something goes (a player deleted, a player's plays reset, a new password, every play reset,
// a backup deleted, a token revoked, a player banned, one's own account deleted, a move to a new card on My account and
// on a player's page, a crew disbanded, a member removed and a member made the leader on the crew's page and on its
// admin page, a crew left by a member) and checks each fits the screen, makes an
// account and measures the page with its message to send, shows the Status page's list of what to look at, types in
// the songs filter (rows hide with no request, the count follows), makes an API token and measures it shown once,
// uploads a file too large for the page's limit (told before sending) and a real backup, does the same on the Song
// list tab with the song list the seed saved, and shows the Status page with maintenance off (the seeded server has it
// on, so every other page shows its line beside the notice). Before each upload its field is checked as a person meets
// it (drop()): the site's own box in the page's language with no word of the browser's own control showing, reached
// with Tab and opened with Space, naming the chosen file, and for a screen reader the browser's own control with the
// field's name and what is chosen.
// The last line is a summary the runner reads:
// {"pages": N, "sticking": N, "cut": N, "unlabelled": N, "menu_cut": N, "askew": N, "dialogs": N, "dialog_faults": N,
//  "filters": N, "filter_faults": N, "messages": N,
//  "message_faults": N, "looks": N, "look_faults": N, "tokens": N, "token_faults": N, "uploads": N, "upload_faults": N,
//  "song_lists": N, "song_list_faults": N, "drops": N, "drop_faults": N, "maintenances": N, "maintenance_faults": N,
//  ..., "sheets": N, "copies": N, "copy_faults": N, "pickers": N, "picker_faults": N}.
const fs = require('fs');
const puppeteer = require('puppeteer');
// The layout's measure, shared with the empty server's run (empty.js).
const {layout, gaps, layers, frame, record: recorded, compose, edges} = require('/w/measure.js');
// Every page again as the headless shell draws it, for the gaps inside numbers (shell.js).
const shellGaps = require('/w/shell.js');

const base = process.env.SITE || 'http://site:4730';
// The admin site, a site of its own on its own port, signed in to on its own door.
const admin = process.env.ADMIN || 'http://site:4731';
// The server by its address on the network (run.sh: the container's own), as a player on the LAN reaches it: plain http,
// so the browser gives the page no clipboard of its own (navigator.clipboard is a secure context's).
const lan = process.env.LANIP || '';
// The upload field's words in both languages, from the site's own table (run.sh reads strings.py): {key: [en, ko]}.
const words = JSON.parse(process.env.WORDS || '{}');
const pages = ['/', '/rankings', '/rankings?by=best30', '/rankings?by=week', '/rankings?by=month', '/rankings/levels',
               '/rankings/songs', '/rankings/crews', '/rankings/crews?by=week', '/songs', '/songs/4', '/dj/4',
               // CLUB's sets: their podiums, their list and one's board.
               '/rankings/songs?mode=2', '/songs?kind=sets', '/songs/100001',
               // NOVA's page, where BOSS, the first crew's leader, may ask NOVA in; the crew BOSS leads (its leader's
               // page, then with the DJs a name finds: one to invite, others already in a crew or invited) and another
               // (a visitor's).
               '/dj/2', '/crews/1', '/crews/1?find=a', '/crews/2', '/crews/missions', '/download', '/account', '/licenses'];
// Other players' own pages, each signed in on the players' site after the admin's round: NOVA in no crew with two
// invites (CREW, and a crew that invited them), HANA a member of the first crew (its page, with the way out).
const players = [['NOVA', ['/crews', '/crews/2']], ['HANA', ['/crews/1']]];
// The admin site's pages, and its Licenses page (the console's frame on a page of no tab).
const adminPages = ['/admin/players', '/admin/cabinets', '/admin/status', '/admin/server', '/admin/song_list', '/admin/log',
                    '/admin/log/plays', '/admin/log/requests', '/admin/backups',
                    // The admin's page of a player: one decorated (a picture, MAX points, a level set), one banned.
                    '/admin/players/HANA', '/admin/players/RIO',
                    // The crews, and the first's admin page (a disabled member, invites waiting, its ledger), then its
                    // ledger's second page (Newer and Older either side of the page's number).
                    '/admin/crews', '/admin/crews/1', '/admin/crews/1?page=2',
                    // Every set of missions, a new one, one of the server's own, then an admin's set, a new mission of it
                    // and one it has ({set} and {mission}: their numbers come of the time they were made).
                    '/admin/crews/missions', '/admin/crews/missions/new', '/admin/crews/missions/warm_up',
                    '/admin/crews/missions/{set}', '/admin/crews/missions/{set}/new', '/admin/crews/missions/{set}/{mission}',
                    '/licenses'];
const MISSIONS = '/admin/crews/missions';
// The questions asked first: what each is, on which site, where, and the button of the form that asks it.
const asking = action => `form[data-ask]:has(input[name=action][value=${action}]) button.danger`;
// A player's own changes are on their page (the Players list leads there).
const questions = [['player delete', admin, '/admin/players/NOVA', asking('delete')],
                   ['player reset', admin, '/admin/players/NOVA', asking('reset_plays')],
                   // A new password ends the account's sign-ins: asked first too (its button is a plain one).
                   ['player new password', admin, '/admin/players/NOVA', 'form[data-ask]:has(input[name=action][value=password]) button'],
                   ['every play reset', admin, '/admin/players', asking('reset_all')],
                   ['backup delete', admin, '/admin/backups', asking('delete')],
                   ['token revoke', base, '/account', asking('token_revoke')],
                   // A form whose field is needed asks only once it is filled (the browser's own check comes first).
                   ['player ban', admin, '/admin/players/HANA', asking('ban'), ['input[name=reason]', 'Made-up reason']],
                   ['account delete', base, '/account', asking('delete_me'), ['#delete-current', 'pass1234']],
                   // The moves to a new card (asked in the warn tone: plain keys, never the password's Show inside
                   // its field), one's own with the password first.
                   ['card move', base, '/account', 'form[data-ask]:has(input[name=action][value=card_move]) button.btn',
                    ['#move-current', 'pass1234']],
                   ['player new card', admin, '/admin/players/NOVA',
                    'form[data-ask]:has(input[name=action][value=card_move]) button.btn'],
                   // A crew's: its leader's on its page, and an admin's on its admin page.
                   ['crew disband', base, '/crews/1', asking('disband')],
                   ['crew remove', base, '/crews/1', asking('remove')],
                   ['crew make leader', base, '/crews/1', 'form[data-ask]:has(input[name=action][value=leader]) button'],
                   ['admin crew disband', admin, '/admin/crews/1', asking('disband')],
                   ['admin crew remove', admin, '/admin/crews/1', asking('remove')],
                   ['mission remove', admin, MISSIONS + '/{set}', '.mission-lines form[data-ask] button'],
                   ['mission set remove', admin, MISSIONS + '/{set}', 'button[form=remove-set]'],
                   ['admin crew make leader', admin, '/admin/crews/1',
                    'form[data-ask]:has(input[name=action][value=leader]) button']];

(async () => {
  const browser = await puppeteer.launch({args: ['--no-sandbox']});
  const page = await browser.newPage();
  const summary = {pages: 0, sticking: 0, cut: 0, unlabelled: 0, menu_cut: 0, askew: 0, spacing: 0, layer_faults: 0,
                   layers: 0, dialogs: 0, dialog_faults: 0,
                   filters: 0, filter_faults: 0, messages: 0,
                   message_faults: 0, looks: 0, look_faults: 0, tokens: 0, token_faults: 0, uploads: 0,
                   upload_faults: 0, song_lists: 0, song_list_faults: 0, drops: 0, drop_faults: 0, maintenances: 0,
                   maintenance_faults: 0, form_faults: 0, frame_faults: 0, wrap_faults: 0, gap_faults: 0, shell_pages: 0, bars: 0,
                   bar_faults: 0, missions: 0, mission_faults: 0,
                   sheets: 0, copies: 0, copy_faults: 0, pickers: 0, picker_faults: 0};
  // What the layout's measure finds on the page showing (measure.js), and its line and place in the summary.
  // The layout's measure, then the page's floating layers opened one by one (measure.js: layers), together.
  // Last, the page's frame on screen (measure.js: frame), which leaves the page at its top for its picture: the frame of
  // the site the page is on, `kind` ('players', or 'console' for the admin site's).
  const measure = async (kind = 'players') => {
    // The layout's measure, the page's composition and its edges (measure.js: compose, edges).
    const over = Object.assign(await layout(page), await compose(page), await edges(page), {gaps: await gaps(page)});
    const opened = await layers(page);
    summary.layers += opened.opened;
    const framed = await frame(page, kind);
    return Object.assign(over, {layers: opened.faults, frame: framed});
  };
  // MENU's sheet as a person opens it (MENU pressed), its picture, and closed again: the window's own picture, at the top.
  const sheet = async path => {
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.click('.menu-key');
    await new Promise(done => setTimeout(done, 300));
    const open = await page.evaluate(() => document.getElementById('menu-sheet').matches(':popover-open'));
    await page.screenshot({path});
    await page.evaluate(() => document.getElementById('menu-sheet').hidePopover());
    summary.sheets += 1;
    if (!open) summary.bar_faults += 1;
    console.log('menu sheet pictured', path, open ? 'ok' : 'FAULT (it did not open)');
  };
  // Every whole page's picture is taken at rest at its top (one taken scrolled draws the sticky bar halfway down).
  const full = async path => {
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))));
    await page.screenshot({path, fullPage: true});
  };
  const record = (lang, width, path, over) => recorded(summary, lang, width, path, over);
  // An upload field on the page as a person meets it, before the round's upload: what it says and that the browser's own
  // words never show, the keyboard reaching it (Tab) and opening it (Space) with its ring showing, the file chosen
  // named with its size and the button then sending, and what a screen reader is told. Screenshots of the field in its
  // states go to /out. Returns whether all of it held.
  const drop = async (lang, width, which, file, name) => {
    const say = key => words[key][lang === 'en' ? 0 : 1];
    const look = () => page.evaluate(() => {
      const box = document.querySelector('form.upload .drop'), input = box.querySelector('input[type=file]');
      const b = box.getBoundingClientRect(), i = input.getBoundingClientRect(), style = getComputedStyle(box);
      return {pick: box.querySelector('.drop-pick').textContent, hint: box.querySelector('.drop-hint').textContent,
              text: box.innerText, sends: !box.closest('form').querySelector('button.send').disabled,
              hidden: getComputedStyle(input).opacity === '0',
              covers: Math.abs(b.left - i.left) < 1 && Math.abs(b.right - i.right) < 1 && Math.abs(b.top - i.top) < 1 &&
                      Math.abs(b.bottom - i.bottom) < 1,
              focused: document.activeElement === input, ring: style.outlineStyle + ' ' + style.outlineColor,
              edge: style.borderTopStyle + ' ' + style.borderTopColor, chosen: box.classList.contains('has-file'),
              // The section's colour as the page has it, for the edge of a box with a file in it.
              accent: (() => { const probe = document.createElement('i'); probe.style.color = 'var(--accent)';
                               document.body.append(probe); const colour = getComputedStyle(probe).color; probe.remove();
                               return colour; })()};
    });
    // The field's card, its heading, the form and the lines under it, as the page shows them.
    const shot = async state => (await page.$('.card:has(form.upload)')).screenshot(
      {path: `/out/${lang}-upload-${which}-${state}-${width}.png`});
    const before = await look();
    await shot('empty');
    // The browser's own control's words, in either language, are nowhere in what the box shows (its own "No file chosen
    // yet" is the site's).
    const own = /Choose File|No file chosen(?! yet)|Browse\.\.\.|파일 선택|선택된 파일 없음/;
    // From the card's heading (given a place in the focus order for this) the next stop of Tab is the field: the form's
    // hidden token takes none.
    await page.evaluate(() => { const h = document.querySelector('form.upload').closest('.card').querySelector('h3');
                                h.tabIndex = -1; h.focus(); });
    await page.keyboard.press('Tab');
    const keyed = await look();
    await shot('focus');
    // What a screen reader is told of the field: the browser's own control, named by the field, described by its hint.
    const reader = async () => {
      const node = await page.accessibility.snapshot({root: await page.$('form.upload input[type=file]'), interestingOnly: false});
      return node ? {role: node.role, name: node.name, description: node.description || ''} : null;
    };
    const told = await reader();
    // Space opens the file chooser, as on the browser's own control; the file chosen there is named in the box.
    const [chooser] = await Promise.all([page.waitForFileChooser({timeout: 5000}), page.keyboard.press('Space')]);
    await chooser.accept([file]);
    await page.waitForFunction(() => document.querySelector('form.upload .drop').classList.contains('has-file'), {timeout: 5000});
    // The edge eases to its colour: measured once it is there.
    await new Promise(r => setTimeout(r, 400));
    const after = await look();
    const toldAfter = await reader();
    await shot('chosen');
    const fine = before.pick === say('upload.choose') && before.hint.startsWith(say('upload.none')) && !before.sends &&
      before.hidden && before.covers && before.edge.startsWith('dashed') && !own.test(before.text) && keyed.focused &&
      keyed.ring.startsWith('solid') && after.edge === 'solid ' + after.accent &&
      keyed.ring.includes('95, 211, 255') && told && told.role === 'button' && told.name.length > 0 &&
      told.description.startsWith(say('upload.none')) && after.chosen && after.sends && after.pick === say('upload.change') &&
      after.hint.startsWith(name + ' · ') && / (KB|MB)$/.test(after.hint) && !own.test(after.text) && toldAfter &&
      toldAfter.description.startsWith(name);
    summary.drops += 1;
    if (!fine) summary.drop_faults += 1;
    console.log(lang, width, which + ' upload field', fine ? 'ok' : 'FAULT', JSON.stringify({before, keyed, told, after, toldAfter}));
  };
  let round = 0;
  for (const lang of ['en', 'ko']) {
    // A desktop, a phone and the narrowest phone looked after (360: a key that fit 390 ran past it).
    for (const [width, height] of [[1280, 860], [390, 844], [360, 740]]) {
      round += 1;
      await page.setViewport({width, height});
      await page.goto(base + '/lang/' + lang, {waitUntil: 'networkidle0'});
      // Each site's door first, then signed in on it for the rest: the players' site, then the admin site (its own
      // sign-in: the players' one never opens it).
      const door = async (site, kind, shot) => {
        await page.goto(site + '/signin', {waitUntil: 'networkidle0'});
        record(lang, width, (kind === 'console' ? 'admin ' : '') + '/signin', await measure(kind));
        await full(`/out/${lang}-${shot}-${width}.png`);
        await page.type('input[name=login_id]', 'BOSS');
        await page.type('input[name=password]', 'pass1234');
        await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}), page.click('button.primary')]);
      };
      // A page looked at: everything folded opened first (the DJ card's choices, the tables behind charts, the
      // licences), so it is measured too; the pictures that load when they come into view loaded before the measure.
      // `who`: another player's sign-in than the admin's, named on the page's line.
      const visit = async (site, kind, path, shot, who = '') => {
        await page.goto(site + path, {waitUntil: 'networkidle0'});
        await page.evaluate(() => document.querySelectorAll('details').forEach(d => { d.open = true; }));
        await page.evaluate(() => Promise.all([...document.images].map(i => { i.loading = 'eager';
          return i.complete ? null : new Promise(done => { i.onload = i.onerror = done; }); })));
        record(lang, width, (kind === 'console' ? 'admin ' : '') + path + (who ? ' (' + who + ')' : ''), await measure(kind));
        await full(`/out/${lang}-${shot}-${width}.png`);
      };
      // A question asked first: open, inside the screen, its question filled in, its edges and its words on its panel's
      // padding (measure.js: edges); Esc closes it and nothing goes.
      const question = async (what, site, path, button, fill) => {
        await page.goto(site + path, {waitUntil: 'networkidle0'});
        const before = await page.evaluate(() => document.querySelectorAll('form[data-ask]').length);
        if (fill) await page.type(fill[0], fill[1]);
        await page.click(button);
        await new Promise(r => setTimeout(r, 400));
        const ask = await page.evaluate(() => {
          const box = document.getElementById('ask').getBoundingClientRect();
          return {open: document.getElementById('ask').open, question: document.getElementById('ask-question').textContent,
                  inside: box.left >= 0 && box.right <= document.documentElement.clientWidth && box.width > 0};
        });
        ask.edges = Object.values(await edges(page)).flat();
        await page.screenshot({path: `/out/${lang}-dialog-${what}-${width}.png`});
        await page.keyboard.press('Escape');
        await new Promise(r => setTimeout(r, 200));
        const after = await page.evaluate(() => ({open: document.getElementById('ask').open,
                                                  forms: document.querySelectorAll('form[data-ask]').length}));
        const fine = ask.open && ask.inside && ask.question.length > 0 && !ask.edges.length && !after.open && after.forms === before;
        summary.dialogs += 1;
        if (!fine) summary.dialog_faults += 1;
        console.log(lang, width, what + ' question', fine ? 'ok' : 'FAULT', JSON.stringify({ask, after, before}));
      };
      await door(base, 'players', 'signin');
      for (const path of pages) {
        await visit(base, 'players', path, path.replace(/[\/?=&]/g, '_') || '_');
        // On a phone, the players' MENU sheet as a person opens it, pictured (Home only: the sheet is the same on every
        // page but for the item lit).
        if (path === '/' && width <= 760) await sheet(`/out/${lang}-menu-sheet-${width}.png`);
      }
      // The admin pages' old address on the players' port, from this browser (another PC than the server's): the
      // players' page that is not there.
      await visit(base, 'players', '/admin/status', 'players-port-admin');
      await door(admin, 'console', 'admin-signin');
      if (round === 1) {
        // The admin's set and its first mission, put where the lists name them.
        await page.goto(admin + MISSIONS, {waitUntil: 'networkidle0'});
        const set = await page.evaluate(() => [...document.querySelectorAll('a.set-name')].map(a => a.getAttribute('href').split('/').pop())
          .find(key => key.startsWith('admin_')));
        await page.goto(admin + MISSIONS + '/' + set, {waitUntil: 'networkidle0'});
        const mission = await page.evaluate(() => document.querySelector('.line-keys a').getAttribute('href').split('/').pop());
        const named = path => path.replace('{set}', set).replace('{mission}', mission);
        adminPages.forEach((path, n) => { adminPages[n] = named(path); });
        questions.forEach(each => { each[2] = named(each[2]); });
      }
      for (const path of adminPages) {
        await visit(admin, 'console', path, path === '/licenses' ? 'admin-licenses' : path.replace(/[\/?=&]/g, '_'));
        // The admin site's MENU sheet, pictured on its Status page.
        if (path === '/admin/status' && width <= 760) await sheet(`/out/${lang}-admin-menu-sheet-${width}.png`);
      }
      // The DJ card's pickers as a person opens them, a tap on each (the page fresh: all of them closed), on the admin's
      // page of a player whose chosen plate is the last of five, below its box's fold on a phone: the chosen picture of
      // each is whole in its box (the box scrolled to it, never the page), and each box is a well, not a cut part.
      await page.goto(admin + '/admin/players/HANA', {waitUntil: 'networkidle0'});
      for (const head of await page.$$('#card details.picker > summary')) {
        await head.click();
        // The box scrolls on the picker's toggle, which the browser fires a moment after it opens.
        await new Promise(done => setTimeout(done, 150));
      }
      const pickers = await page.evaluate(() => [...document.querySelectorAll('#card details.picker')].map(d => {
        const box = d.querySelector('.choices'), chosen = d.querySelector('input:checked');
        if (!box || !chosen) return {kind: box ? box.className : '', chosen: false};
        const item = chosen.closest('.choice').getBoundingClientRect(), frame = box.getBoundingClientRect();
        return {kind: box.className, open: d.open, scrolled: box.scrollTop,
                whole: item.top >= frame.top - 0.5 && item.bottom <= frame.bottom + 0.5,
                well: getComputedStyle(box).clipPath === 'none'};
      }));
      // Four pickers (icon, plate, pattern, note skin), every one opened, its chosen one whole, its box a well.
      const pickersFine = pickers.length === 4 && pickers.every(p => p.open && p.whole && p.well);
      summary.pickers += 1;
      if (!pickersFine) summary.picker_faults += 1;
      console.log(lang, width, 'card pickers opened', pickersFine ? 'ok' : 'FAULT', JSON.stringify(pickers));
      // Each question asked first (question(), above).
      for (const [what, site, path, button, fill] of questions) await question(what, site, path, button, fill);
      // A mission made as a person makes one: saved with no song picked, which is said at the first stage and posts
      // nothing; each stage's song found in the sheet by typing and picked with Enter; what it needs pressed, its number
      // ready; saved, it is in the set's list and said; then taken away through its question. The sheet and the form as
      // refused are measured and pictured.
      const set = adminPages.find(path => /\/admin_\d+$/.test(path));
      await page.goto(admin + set + '/new', {waitUntil: 'networkidle0'});
      let sent = 0;
      const sending = r => { if (r.method() === 'POST') sent += 1; };
      page.on('request', sending);
      await page.type('#mission-title', 'Round ' + round);
      await page.click('.mission-form .form-actions button');
      await new Promise(r => setTimeout(r, 300));
      const unpicked = await page.evaluate(() => {
        const plates = [...document.querySelectorAll('[data-stage]')], said = plates[0].querySelector('.field-error, .form-error');
        return {said: !!said && said.offsetHeight > 0 && said.textContent.length > 0, key: document.activeElement.matches('[data-pick]'),
                others: plates.slice(1).some(p => p.querySelector('.field-error, .form-error'))};
      });
      page.off('request', sending);
      record(lang, width, 'admin ' + MISSIONS + '/{set}/new (no song)', await measure('console'));
      await full(`/out/${lang}-_admin_mission-no-song-${width}.png`);
      const picked = [];
      for (const n of [1, 2, 3]) {
        await page.click(`[data-stage]:nth-of-type(${n}) [data-pick]`);
        await new Promise(r => setTimeout(r, 300));
        picked.push(await page.evaluate(() => {
          const s = document.getElementById('song-sheet'), b = s.getBoundingClientRect();
          return {open: s.open, find: document.activeElement.type === 'search', all: s.querySelectorAll('.song-key').length,
                  inside: b.left >= 0 && b.right <= document.documentElement.clientWidth && b.top >= 0 && b.bottom <= innerHeight,
                  wide: [...s.querySelectorAll('.song-key')].every(k => k.scrollWidth <= k.clientWidth)};
        }));
        await page.keyboard.type('made');
        await new Promise(r => setTimeout(r, 100));
        picked[n - 1].shown = await page.evaluate(() => [...document.querySelectorAll('.song-key')].filter(k => k.offsetHeight > 0).length);
        if (n === 1) await page.screenshot({path: `/out/${lang}-song-sheet-${width}.png`});
        await page.keyboard.press('Enter');
        await new Promise(r => setTimeout(r, 200));
        picked[n - 1].song = await page.evaluate(n => !document.getElementById('song-sheet').open &&
          document.querySelectorAll('[data-stage] [data-title]')[n - 1].textContent.length > 0, n);
      }
      // The second thing it may need, and its number typed over.
      await page.click('.need-plate:nth-child(2) .need-choice');
      await page.keyboard.type('321');
      const numbered = await page.evaluate(() => document.querySelector('.need-plate:nth-child(2) .need-value').value);
      await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}), page.click('.mission-form .form-actions button')]);
      const listed = () => page.evaluate(title => ({
        rows: document.querySelectorAll('.mission-lines > li').length,
        there: [...document.querySelectorAll('.mission-lines > li')].some(li => li.textContent.includes(title)),
        said: (document.querySelector('.toast[data-toast]:not(.bad) .toast-words') || {}).textContent || ''}), 'Round ' + round);
      const made = await listed();
      // Taken away again: the last one's question, answered yes.
      await page.click('.mission-lines > li:last-child form[data-ask] button');
      // A question that did not open (something lies over its key) is a fault of this step: the mission is still listed.
      const opened = await page.waitForSelector('#ask-yes', {visible: true, timeout: 3000}).catch(() => null);
      if (opened) {
        await new Promise(r => setTimeout(r, 300));
        await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}), page.click('#ask-yes')]);
      }
      const gone = await listed();
      const missionFine = sent === 0 && unpicked.said && unpicked.key && !unpicked.others && numbered === '321' &&
        picked.every(p => p.open && p.find && p.inside && p.wide && p.all > p.shown && p.shown > 0 && p.song) &&
        made.there && made.said.length > 0 && !gone.there && gone.rows === made.rows - 1 && gone.said.length > 0;
      summary.missions += 1;
      if (!missionFine) summary.mission_faults += 1;
      console.log(lang, width, 'a mission made and taken away', missionFine ? 'ok' : 'FAULT',
                  JSON.stringify({sent, unpicked, picked, numbered, made, gone}));
      // The message to send: an account made here (an ID of its own each round), the page measured with the message.
      await page.goto(admin + '/admin/players', {waitUntil: 'networkidle0'});
      await page.type('form:has(input[name=action][value=make]) input[name=login_id]', 'MSG' + round);
      await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}),
                         page.click('form:has(input[name=action][value=make]) button.primary')]);
      const message = await page.evaluate(() => {
        const box = document.getElementById('message'), toast = document.querySelector('.toast[data-toast]');
        // Seen at once: the message, with the password shown this once, under what says the account was made.
        const over = toast && toast.offsetHeight ? toast.getBoundingClientRect().bottom : 0;
        return box ? {seen: box.getBoundingClientRect().top >= over && box.getBoundingClientRect().top < innerHeight / 2,
                      lines: box.value.split('\n').length, rows: box.rows, scrolls: box.scrollHeight > box.clientHeight + 1,
                      // The address the server was given for its players (run.sh), never the one this browser used;
                      // one other PCs reach, so the page has nothing to add about it.
                      chosen: box.value.includes('http://192.168.0.5:4730/\n') && box.value.includes('http://192.168.0.5:4730/download') &&
                              !box.value.includes('site:4730') && !box.value.includes('4731'),
                      local: !!document.querySelector('.message-local')} : null;
      });
      record(lang, width, 'admin /admin/players (message)', await measure('console'));
      await full(`/out/${lang}-_admin_players-message-${width}.png`);
      summary.messages += 1;
      const messageFine = message !== null && message.lines === message.rows && message.seen && !message.scrolls && message.chosen &&
        !message.local;
      if (!messageFine) summary.message_faults += 1;
      console.log(lang, width, 'message to send', messageFine ? 'ok' : 'FAULT', JSON.stringify(message));
      // The bar's floating layers pressed, not only pictured: the toast the account just made left stands inside the bar
      // or on its strip right under it, its middle its own; on a phone MENU opens its sheet from under the bar to the
      // window's foot, across it, its middle its own, MENU saying it is open, and it closes again.
      // In one round (English, the desktop) its time too: kept while the keyboard is on it, gone six seconds after the
      // keyboard leaves it (a toast once focused used to stay for good).
      const bar = await page.evaluate(async (timed) => {
        const out = {}, b = document.querySelector('.bar').getBoundingClientRect();
        const t = document.querySelector('.toast[data-toast]');
        if (t) {
          const r = t.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          out.toast = {open: t.matches(':popover-open'), mine: t.contains(hit), under: t.classList.contains('under'),
                       inBar: r.top >= b.top - 1 && r.bottom <= b.bottom + 1, onBar: Math.abs(r.top - b.bottom) <= 1};
          if (timed && out.toast.open) {
            t.querySelector('.toast-close').focus();
            await new Promise(done => setTimeout(done, 6600));
            out.toast.held = t.matches(':popover-open');
            document.activeElement.blur();
            await new Promise(done => setTimeout(done, 6600));
            out.toast.let_go = !t.matches(':popover-open');
          }
        }
        const key = document.querySelector('.menu-key');
        if (key && key.offsetWidth) {
          key.click();
          await new Promise(done => setTimeout(done, 200));
          const sheet = document.getElementById('menu-sheet'), r = sheet.getBoundingClientRect();
          const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          out.sheet = {open: sheet.matches(':popover-open'), mine: sheet.contains(hit), top: Math.abs(r.top - b.bottom) <= 1,
                       foot: Math.abs(r.bottom - innerHeight) <= 1, across: r.left === 0 && Math.abs(r.right - innerWidth) <= 1,
                       said: key.getAttribute('aria-expanded') === 'true'};
          sheet.hidePopover();
          out.sheet.closed = !sheet.matches(':popover-open');
        }
        return out;
      }, lang === 'en' && width > 760);
      const toastFine = bar.toast && bar.toast.open && bar.toast.mine &&
        ((!bar.toast.under && bar.toast.inBar) || (bar.toast.under && bar.toast.onBar)) &&
        (!('held' in bar.toast) || (bar.toast.held && bar.toast.let_go));
      const sheetFine = width > 760 || (bar.sheet && Object.values(bar.sheet).every(Boolean));
      summary.bars += 1;
      if (!toastFine || !sheetFine) summary.bar_faults += 1;
      console.log(lang, width, 'toast and menu sheet', toastFine && sheetFine ? 'ok' : 'FAULT', JSON.stringify(bar));
      // The Status page's list of what to look at, made so for a moment: every other account disabled through the
      // API (the seeded server has a backup, a song list and an installer), the page measured, then all enabled again.
      const others = await page.evaluate(async () => {
        const json = r => r.json();
        const token = (await fetch('/api/v1/session', {method: 'POST', headers: {'content-type': 'application/json'},
          body: JSON.stringify({login_id: 'BOSS', password: 'pass1234'})}).then(json)).token;
        const auth = {Authorization: 'Bearer ' + token};
        const ids = (await fetch('/api/v1/players', {headers: auth}).then(json)).players
          .filter(p => p.login_id !== 'BOSS' && !p.disabled).map(p => p.login_id);
        for (const id of ids) { await fetch('/api/v1/players/' + id + '/disable', {method: 'POST', headers: auth}); }
        return {token, ids};
      });
      await page.goto(admin + '/admin/status', {waitUntil: 'networkidle0'});
      const looks = await page.evaluate(() => document.querySelectorAll('p.alert.look').length);
      record(lang, width, 'admin /admin/status (to look at)', await measure('console'));
      await full(`/out/${lang}-_admin_status-look-${width}.png`);
      await page.evaluate(async others => {
        for (const id of others.ids) {
          await fetch('/api/v1/players/' + id + '/enable', {method: 'POST', headers: {Authorization: 'Bearer ' + others.token}});
        }
      }, others);
      summary.looks += 1;
      const lookFine = others.ids.length > 0 && looks === 1;
      if (!lookFine) summary.look_faults += 1;
      console.log(lang, width, 'to look at', lookFine ? 'ok' : 'FAULT', JSON.stringify({disabled: others.ids.length, looks}));
      // The songs filter: typing hides the rows that do not match, asks the server nothing, and the count follows.
      await page.goto(base + '/songs', {waitUntil: 'networkidle0'});
      let asked = 0;
      const counted = () => { asked += 1; };
      page.on('request', counted);
      await page.type('#song-filter', 'made');
      await new Promise(r => setTimeout(r, 300));
      page.off('request', counted);
      const filtered = await page.evaluate(() => {
        const rows = [...document.querySelectorAll('table.songs tbody tr')];
        return {shown: rows.filter(r => !r.hidden && r.offsetHeight > 0).length, all: rows.length,
                count: document.getElementById('song-count').textContent};
      });
      record(lang, width, '/songs (typed)', await measure());
      await full(`/out/${lang}-_songs-typed-${width}.png`);
      summary.filters += 1;
      const filterFine = asked === 0 && filtered.shown === 2 && filtered.all === 5 && filtered.count.includes('2')
        && filtered.count.includes('5');
      if (!filterFine) summary.filter_faults += 1;
      console.log(lang, width, 'songs filter', filterFine ? 'ok' : 'FAULT', JSON.stringify({asked, filtered}));
      // An API token made on the Account page: shown once in its box, whole (no scroll bar of its own), inside the
      // screen; the page measured with it.
      await page.goto(base + '/account', {waitUntil: 'networkidle0'});
      await page.type('form:has(input[name=action][value=token_make]) input[name=name]', 'Layout check ' + round);
      await page.select('form:has(input[name=action][value=token_make]) select[name=scope]', 'write');
      await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}),
                         page.click('form:has(input[name=action][value=token_make]) button')]);
      const token = await page.evaluate(() => {
        const box = document.getElementById('made-token');
        return box ? {shape: /^odt3_[0-9a-f]{12}_[A-Za-z0-9_-]{43}$/.test(box.value),
                      scrolls: box.scrollHeight > box.clientHeight + 1,
                      inside: box.getBoundingClientRect().right <= document.documentElement.clientWidth} : null;
      });
      record(lang, width, '/account (token made)', await measure());
      await full(`/out/${lang}-_account-token-${width}.png`);
      summary.tokens += 1;
      const tokenFine = token !== null && token.shape && !token.scrolls && token.inside;
      if (!tokenFine) summary.token_faults += 1;
      console.log(lang, width, 'token shown once', tokenFine ? 'ok' : 'FAULT', JSON.stringify(token));
      // The Backups tab's upload: its field as a person meets it, then a file past the page's limit (made small here) is
      // told on the page and never sent; then a real backup (one of the list's, downloaded) is uploaded, checked and
      // listed, the page measured.
      await page.goto(admin + '/admin/backups', {waitUntil: 'networkidle0'});
      fs.writeFileSync('/tmp/notes.txt', 'Not a database, and longer than the limit set here.');
      await drop(lang, width, 'backup', '/tmp/notes.txt', 'notes.txt');
      await page.goto(admin + '/admin/backups', {waitUntil: 'networkidle0'});
      await (await page.$('form.upload input[type=file]')).uploadFile('/tmp/notes.txt');
      await page.evaluate(() => { document.querySelector('form[data-upload-most]').dataset.uploadMost = '4'; });
      let posted = 0;
      const posting = r => { if (r.method() === 'POST') posted += 1; };
      page.on('request', posting);
      await page.click('form.upload button.send');
      await new Promise(r => setTimeout(r, 400));
      page.off('request', posting);
      const told = await page.evaluate(() => {
        const said = document.querySelector('.upload-too-large'), box = document.querySelector('.drop');
        return {shown: !said.hidden && said.offsetHeight > 0, where: location.pathname,
                box: box.classList.contains('too-big') && getComputedStyle(box).borderTopColor === 'rgb(255, 79, 160)',
                sends: !box.closest('form').querySelector('button.send').disabled};
      });
      const name = await page.evaluate(() => document.querySelector('a.btn[download]').getAttribute('href').split('/').pop());
      const bytes = await page.evaluate(async name => {
        const data = new Uint8Array(await (await fetch('/admin/backups/' + name)).arrayBuffer());
        let text = '';
        for (const b of data) { text += String.fromCharCode(b); }
        return btoa(text);
      }, name);
      fs.writeFileSync('/tmp/backup.sqlite', Buffer.from(bytes, 'base64'));
      await page.goto(admin + '/admin/backups', {waitUntil: 'networkidle0'});
      await (await page.$('form.upload input[type=file]')).uploadFile('/tmp/backup.sqlite');
      await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}), page.click('form.upload button.send')]);
      // What the upload did is said in the toast in the bar's place.
      const uploaded = await page.evaluate(() => ({ok: (document.querySelector('.toast[data-toast]:not(.bad) .toast-words') || {}).textContent || '',
                                                   rows: document.querySelectorAll('table.table tbody tr').length}));
      record(lang, width, 'admin /admin/backups (uploaded)', await measure('console'));
      await full(`/out/${lang}-_admin_backups-uploaded-${width}.png`);
      summary.uploads += 1;
      const uploadFine = posted === 0 && told.shown && told.box && !told.sends && told.where === '/admin/backups' &&
        uploaded.ok.includes('upload.sqlite');
      if (!uploadFine) summary.upload_faults += 1;
      console.log(lang, width, 'upload', uploadFine ? 'ok' : 'FAULT', JSON.stringify({posted, told, uploaded}));
      // The Song list tab's upload, as the Backups tab's: its field, then a file past the page's limit (made small here)
      // is told on the page and never sent; then the song list the seed saved is uploaded, taken in and said, the page
      // measured.
      await page.goto(admin + '/admin/song_list', {waitUntil: 'networkidle0'});
      await drop(lang, width, 'song-list', '/out/opendmt3-song-list.zip', 'opendmt3-song-list.zip');
      await page.goto(admin + '/admin/song_list', {waitUntil: 'networkidle0'});
      await (await page.$('form.upload input[type=file]')).uploadFile('/tmp/notes.txt');
      await page.evaluate(() => { document.querySelector('form[data-upload-most]').dataset.uploadMost = '4'; });
      let listPosted = 0;
      const listPosting = r => { if (r.method() === 'POST') listPosted += 1; };
      page.on('request', listPosting);
      await page.click('form.upload button.send');
      await new Promise(r => setTimeout(r, 400));
      page.off('request', listPosting);
      const listTold = await page.evaluate(() => {
        const said = document.querySelector('.upload-too-large'), box = document.querySelector('.drop');
        return {shown: !said.hidden && said.offsetHeight > 0, where: location.pathname,
                box: box.classList.contains('too-big') && getComputedStyle(box).borderTopColor === 'rgb(255, 79, 160)',
                sends: !box.closest('form').querySelector('button.send').disabled};
      });
      await (await page.$('.card:has(form.upload)')).screenshot({path: `/out/${lang}-upload-song-list-too-big-${width}.png`});
      await page.goto(admin + '/admin/song_list', {waitUntil: 'networkidle0'});
      await (await page.$('form.upload input[type=file]')).uploadFile('/out/opendmt3-song-list.zip');
      await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}), page.click('form.upload button.send')]);
      // What the import did, or why it did not, is said in the toast in the bar's place.
      const taken = await page.evaluate(() => ({ok: (document.querySelector('.toast[data-toast]:not(.bad) .toast-words') || {}).textContent || '',
                                                 bad: (document.querySelector('.toast.bad[data-toast] .toast-words') || {}).textContent || ''}));
      record(lang, width, 'admin /admin/song_list (uploaded)', await measure('console'));
      await full(`/out/${lang}-_admin_song_list-uploaded-${width}.png`);
      summary.song_lists += 1;
      const songListFine = listPosted === 0 && listTold.shown && listTold.box && !listTold.sends &&
        listTold.where === '/admin/song_list' &&
        /5/.test(taken.ok) && !taken.bad;
      if (!songListFine) summary.song_list_faults += 1;
      console.log(lang, width, 'song list upload', songListFine ? 'ok' : 'FAULT', JSON.stringify({listPosted, listTold, taken}));
      // The Status page with maintenance off (the API turns it off for a moment, then on again): its card offers to
      // start it, and no page shows the maintenance line.
      const status = await page.evaluate(async token => {
        const auth = {Authorization: 'Bearer ' + token};
        const off = await fetch('/api/v1/maintenance', {method: 'DELETE', headers: auth}).then(r => r.json());
        return {off: off.on === false};
      }, others.token);
      await page.goto(admin + '/admin/status', {waitUntil: 'networkidle0'});
      // The rail's MAINTENANCE no longer in pink (the admin site has the rail where the players' site has its line).
      const offered = await page.evaluate(() => ({start: !!document.querySelector('input[name=action][value=maintenance_on]'),
                                                  line: !!document.querySelector('.site-notice.maintenance'),
                                                  rail: (document.querySelector('.rail a[href$="#maintenance"]') || {}).className}));
      record(lang, width, 'admin /admin/status (maintenance off)', await measure('console'));
      await full(`/out/${lang}-_admin_status-maintenance-off-${width}.png`);
      const back = await page.evaluate(async token => (await fetch('/api/v1/maintenance', {method: 'POST',
        headers: {Authorization: 'Bearer ' + token}}).then(r => r.json())).on, others.token);
      summary.maintenances += 1;
      const maintenanceFine = status.off && offered.start && !offered.line && offered.rail === 'item' && back === true;
      if (!maintenanceFine) summary.maintenance_faults += 1;
      console.log(lang, width, 'maintenance off and on', maintenanceFine ? 'ok' : 'FAULT', JSON.stringify({status, offered, back}));
      // Signed out for the next round (its form needs the page's token, so through the page's own button): the account's
      // round of sign-ins ends, on both sites.
      await page.goto(base + '/', {waitUntil: 'networkidle0'});
      await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}),
                         page.evaluate(() => document.querySelector('form[action="/signout"]').requestSubmit())]);
      // Other players' own pages (players), each signed in on the players' site: what only they see (CREW's invites,
      // a crew that invited them, a member's way out), measured as every page is; a member's way out asked first.
      for (const [login, own] of players) {
        await page.goto(base + '/signin', {waitUntil: 'networkidle0'});
        await page.type('input[name=login_id]', login);
        await page.type('input[name=password]', 'pass1234');
        await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}), page.click('button.primary')]);
        for (const path of own) await visit(base, 'players', path, login.toLowerCase() + path.replace(/[\/?=&]/g, '_'), login);
        if (login === 'HANA') {
          await question('crew leave', base, '/crews/1', 'form[data-ask]:has(input[name=action][value=leave]) button');
        }
        await page.goto(base + '/', {waitUntil: 'networkidle0'});
        await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}),
                           page.evaluate(() => document.querySelector('form[action="/signout"]').requestSubmit())]);
      }
    }
  }
  // Every page of both sites at the browser's 150 % on a 1920 px wide screen (1280 CSS pixels at 1.5 device pixels
  // each, the window's height less the browser's own bars): measured whole, the composition with it, and pictured.
  await page.setViewport({width: 1280, height: 640, deviceScaleFactor: 1.5});
  for (const lang of ['en', 'ko']) {
    await page.goto(base + '/lang/' + lang, {waitUntil: 'networkidle0'});
    for (const [site, kind] of [[base, 'players'], [admin, 'console']]) {
      await page.goto(site + '/signin', {waitUntil: 'networkidle0'});
      record(lang, 'z150', (kind === 'console' ? 'admin ' : '') + '/signin', await measure(kind));
      await full(`/out/${lang}-${kind === 'console' ? 'admin-signin' : 'signin'}-z150.png`);
      await page.type('input[name=login_id]', 'BOSS');
      await page.type('input[name=password]', 'pass1234');
      await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}), page.click('button.primary')]);
      for (const path of kind === 'console' ? adminPages : pages) {
        await page.goto(site + path, {waitUntil: 'networkidle0'});
        await page.evaluate(() => Promise.all([...document.images].map(i => { i.loading = 'eager';
          return i.complete ? null : new Promise(done => { i.onload = i.onerror = done; }); })));
        record(lang, 'z150', (kind === 'console' ? 'admin ' : '') + path, await measure(kind));
        await full(`/out/${lang}-${kind === 'console' && path === '/licenses' ? 'admin-licenses' : path.replace(/[\/?=&]/g, '_') || '_'}-z150.png`);
      }
    }
    await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}),
                       page.evaluate(() => document.querySelector('form[action="/signout"]').requestSubmit())]);
  }
  await page.setViewport({width: 1280, height: 860, deviceScaleFactor: 1});
  // Copy over plain http on the network: the server by its LAN address (no clipboard for the page there). On the players'
  // site a token made on My account, on the admin site the message to send an account made there: the key shows, and
  // pressed it copies the whole value (the browser's copy fired with all of it selected, the key saying Copied) or,
  // where the browser refuses even that, leaves all of it selected and says Selected. Both languages.
  if (lan) {
    for (const lang of ['en', 'ko']) {
      await page.setViewport({width: 1280, height: 860});
      for (const [site, kind] of [['http://' + lan + ':4730', 'players'], ['http://' + lan + ':4731', 'console']]) {
        await page.goto(site + '/lang/' + lang, {waitUntil: 'networkidle0'});
        await page.goto(site + '/signin', {waitUntil: 'networkidle0'});
        await page.type('input[name=login_id]', 'BOSS');
        await page.type('input[name=password]', 'pass1234');
        await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}), page.click('button.primary')]);
        let field;
        if (kind === 'players') {
          await page.goto(site + '/account', {waitUntil: 'networkidle0'});
          await page.type('form:has(input[name=action][value=token_make]) input[name=name]', 'LAN copy ' + lang);
          await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}),
                             page.click('form:has(input[name=action][value=token_make]) button')]);
          field = 'made-token';
        } else {
          await page.goto(site + '/admin/players', {waitUntil: 'networkidle0'});
          await page.type('form:has(input[name=action][value=make]) input[name=login_id]', 'LAN' + (lang === 'en' ? '1' : '2'));
          await Promise.all([page.waitForNavigation({waitUntil: 'networkidle0'}),
                             page.click('form:has(input[name=action][value=make]) button.primary')]);
          field = 'message';
        }
        const before = await page.evaluate(field => {
          // What the browser's copy takes, as it fires: the selection's text.
          window.copied = null;
          document.addEventListener('copy', () => { window.copied = String(window.getSelection()) ||
            (document.activeElement && document.activeElement.value ? document.activeElement.value.slice(
              document.activeElement.selectionStart, document.activeElement.selectionEnd) : ''); });
          const key = document.querySelector('button[data-copy="' + field + '"]');
          return {secure: window.isSecureContext, clipboard: !!navigator.clipboard, shown: !!key && !key.hidden && key.offsetWidth > 0};
        }, field);
        await page.click('button[data-copy="' + field + '"]');
        await new Promise(done => setTimeout(done, 200));
        const after = await page.evaluate(field => {
          const box = document.getElementById(field), key = document.querySelector('button[data-copy="' + field + '"]');
          const all = box.selectionStart === 0 && box.selectionEnd === box.value.length && box.value.length > 0;
          return {said: key.textContent, done: key.dataset.done, selectedWord: key.dataset.selected, copied: window.copied,
                  whole: window.copied === box.value, all};
        }, field);
        const fine = !before.secure && before.shown &&
          ((after.said === after.done && after.whole) || (after.said === after.selectedWord && after.all));
        summary.copies += 1;
        if (!fine) summary.copy_faults += 1;
        await page.screenshot({path: `/out/${lang}-lan-copy-${kind}-1280.png`});
        console.log(lang, 1280, 'copy over plain http (' + kind + ')', fine ? 'ok' : 'FAULT', JSON.stringify({before, after}));
      }
    }
  }
  await browser.close();
  // The gaps inside numbers on every page as the headless shell draws them (the owner's pictures are drawn so).
  await shellGaps(puppeteer, summary, {base, admin, pages, adminPages, label: ''});
  console.log(JSON.stringify(summary));
})().catch(e => { console.error(e); process.exit(1); });
