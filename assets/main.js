// 공고 목록 페이지
import {
  $, $$, GRADES, GRADE_CLASS, GROUPS, esc, safeUrl, todayKST, addDays, diffDays, fmtDay, fmtDateTime,
  timeAgo, num, fmtBytes, loadJSON, loadBase, initHeader, icon,
} from './common.js?v=__BUILD__';

const PAGE = 40;
const S = {
  meta: null, sources: [], byId: {}, items: [], loaded: new Set(),
  group: 'all', basis: 'date', range: '30', day: null, calMonth: null,
  grades: new Set(['A', 'B', '참고', '일반']), srcs: new Set(),
  q: '', pub: false, open: false, ul: false, onlyNew: false, sort: 'date', shown: PAGE,
  today: todayKST(), runDay: null,
};
const GRADE_RANK = { A: 0, B: 1, '참고': 2, '일반': 3, '제외': 4 };

// ── URL ↔ 상태 ──
function readUrl() {
  const p = new URLSearchParams(location.search);
  if (p.get('tab')) S.group = p.get('tab');
  if (p.get('day')) { S.day = p.get('day'); S.range = 'day'; }
  if (p.get('range')) S.range = p.get('range');
  if (p.get('basis') === 'first') S.basis = 'first';
  if (p.get('q')) S.q = p.get('q');
  if (p.get('g')) S.grades = new Set(p.get('g').split(','));
  if (p.get('src')) S.srcs = new Set(p.get('src').split(','));
  for (const k of ['pub', 'open', 'ul']) if (p.get(k) === '1') S[k] = true;
  if (p.get('new') === '1') S.onlyNew = true;
  if (p.get('sort')) S.sort = p.get('sort');
}
function writeUrl() {
  const p = new URLSearchParams();
  if (S.group !== 'all') p.set('tab', S.group);
  if (S.range === 'day' && S.day) p.set('day', S.day); else if (S.range !== '30') p.set('range', S.range);
  if (S.basis === 'first') p.set('basis', 'first');
  if (S.q) p.set('q', S.q);
  const gd = ['A', 'B', '참고', '일반'];
  if ([...S.grades].sort().join() !== gd.sort().join()) p.set('g', [...S.grades].join(','));
  if (S.srcs.size) p.set('src', [...S.srcs].join(','));
  for (const k of ['pub', 'open', 'ul']) if (S[k]) p.set(k, '1');
  if (S.onlyNew) p.set('new', '1');
  if (S.sort !== 'date') p.set('sort', S.sort);
  const qs = p.toString();
  history.replaceState(null, '', qs ? `?${qs}` : location.pathname);
}

// ── 데이터 읽기 ──
async function ensureMonths(months) {
  const need = months.filter((m) => !S.loaded.has(m) && (S.meta?.months || []).some((x) => x.month === m));
  if (!need.length) return;
  const bust = S.meta?.generatedAt || Date.now();
  const lists = await Promise.all(need.map((m) => loadJSON(`data/items/${m}.json`, bust).catch(() => [])));
  need.forEach((m) => S.loaded.add(m));
  const seen = new Set(S.items.map((x) => x.id));
  for (const l of lists) for (const it of l) if (!seen.has(it.id)) { S.items.push(it); seen.add(it.id); }
}
const allMonths = () => (S.meta?.months || []).map((x) => x.month);
function monthsBetween(a, b) {
  const out = []; let [y, m] = a.slice(0, 7).split('-').map(Number); const [y2, m2] = b.slice(0, 7).split('-').map(Number);
  while (y < y2 || (y === y2 && m <= m2)) { out.push(`${y}-${String(m).padStart(2, '0')}`); m++; if (m > 12) { m = 1; y++; } }
  return out;
}
async function loadForView() {
  const total = (S.meta?.months || []).reduce((a, x) => a + x.bytes, 0);
  if (total < 3 * 1048576 || S.basis === 'first' || S.range === 'all' || S.q || S.onlyNew) return ensureMonths(allMonths());
  if (S.range === 'day') return ensureMonths([S.day.slice(0, 7), S.calMonth].filter(Boolean));
  const from = addDays(S.today, -Number(S.range || 30));
  return ensureMonths([...monthsBetween(from, S.today), S.calMonth].filter(Boolean));
}

// ── 판정 도우미 ──
const dayOf = (it) => (S.basis === 'first' ? it.first : it.date || it.first) || '';
const groupOf = (it) => S.byId[it.src]?.group || '기타';
function endDate(it) {
  const ds = String(it.period || '').match(/20\d{2}[-.]\d{1,2}[-.]\d{1,2}/g);
  if (!ds) return null;
  const [y, m, d] = ds[ds.length - 1].split(/[-.]/).map(Number);
  return `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
}
function openState(it) {
  const st = it.state || '';
  if (/마감|종료|완료/.test(st)) return 'closed';
  const e = endDate(it);
  if (e) return e >= S.today ? 'open' : 'closed';
  if (/접수중|진행|공고예고|접수전|예정/.test(st)) return 'open';
  return null;
}
const isNew = (it) => !it.base && it.first === S.runDay;
function matchQ(it, terms) {
  if (!terms.length) return true;
  const s = S.byId[it.src] || {};
  const hay = `${it.title} ${it.summary || ''} ${it.dept || ''} ${it.noticeNo || ''} ${s.org || ''} ${s.orgFull || ''} ${s.board || ''}`.toLowerCase();
  return terms.every((t) => hay.includes(t));
}
function inRange(it) {
  const d = dayOf(it);
  if (S.range === 'day') return d === S.day;
  if (S.range === 'all') return true;
  return d >= addDays(S.today, -Number(S.range)) && d <= S.today;
}

function filtered(skip = '') {
  const terms = S.q.toLowerCase().split(/\s+/).filter(Boolean);
  return S.items.filter((it) =>
    (skip === 'group' || S.group === 'all' || groupOf(it) === S.group) &&
    (skip === 'date' || inRange(it)) &&
    (skip === 'grade' || S.grades.has(it.grade || '일반')) &&
    (skip === 'src' || !S.srcs.size || S.srcs.has(it.src)) &&
    (!S.pub || it.pub) && (!S.ul || it.ul) && (!S.onlyNew || isNew(it)) &&
    (!S.open || openState(it) === 'open') &&
    matchQ(it, terms));
}

// ── 그리기 ──
function renderStats() {
  const m = S.meta; const el = $('#stats');
  if (!m) return;
  const newN = S.items.filter(isNew).length;
  const from30 = addDays(S.today, -30);
  const ab = S.items.filter((it) => (it.grade === 'A' || it.grade === 'B') && (it.date || it.first) >= from30);
  const aN = ab.filter((x) => x.grade === 'A').length;
  const openN = S.items.filter((it) => it.grade !== '제외' && openState(it) === 'open').length;
  const lr = m.lastRun || {};
  const totalSrc = (lr.ok || 0) + (lr.fail || 0) + (lr.blocked || 0) + (lr.needsKey || 0);
  const dot = (lr.ok || 0) === 0 ? 'fail' : lr.fail ? 'warn' : 'ok';
  const newSub = !newN && lr.base ? `첫 수집 · 기존 글 ${num(lr.base)}건은 기준선` : S.runDay ? `${fmtDay(S.runDay)} 수집분` : '';
  el.innerHTML = statCard('pink', 'sparkle', '최근 수집 신규', `${num(newN)}<small>건</small>`, newSub)
    + statCard('lav', 'star', 'A·B 등급 (최근 30일)', `${num(ab.length)}<small>건</small>`, `A ${aN} · B ${ab.length - aN}`)
    + statCard('mint', 'door', '접수 중인 공고', `${num(openN)}<small>건</small>`, '접수기간·상태가 확인된 공고')
    + statCard('peach', 'clock', `<i class="dot ${dot}"></i>마지막 수집`, `<span title="${esc(fmtDateTime(m.generatedAt))}">${esc(timeAgo(m.generatedAt))}</span>`,
      `성공 ${lr.ok ?? 0}/${totalSrc || 23}곳 · ${esc(fmtDateTime(m.generatedAt))}`);
  if (m.schedule) $('#heroBadge').textContent = `${m.schedule.replace(' (한국시간)', '')} 자동 수집`;
}
const statCard = (tone, ic, k, v, s) =>
  `<div class="stat"><span class="ic ${tone}">${icon(ic)}</span><div><div class="k">${k}</div><div class="v">${v}</div><div class="s">${s || '&nbsp;'}</div></div></div>`;

function renderTabs() {
  const base = filtered('group');
  const cnt = (g) => (g === 'all' ? base.length : base.filter((it) => groupOf(it) === g).length);
  const tabs = [['all', '전체'], ...GROUPS.map((g) => [g, g])];
  $('#tabs').innerHTML = tabs.map(([k, l]) =>
    `<button class="tab" role="tab" data-g="${esc(k)}" aria-selected="${S.group === k}">${esc(l)}<span class="cnt">${num(cnt(k))}</span></button>`).join('');
}

function renderCalendar() {
  if (!S.calMonth) S.calMonth = (S.day || S.today).slice(0, 7);
  const [y, m] = S.calMonth.split('-').map(Number);
  $('#calTitle').textContent = `${y}년 ${m}월`;
  const base = filtered('date');
  const counts = {}; const best = {};
  for (const it of base) {
    const d = dayOf(it); if (!d.startsWith(S.calMonth)) continue;
    counts[d] = (counts[d] || 0) + 1;
    const r = GRADE_RANK[it.grade] ?? 3; best[d] = Math.min(best[d] ?? 9, r);
  }
  const max = Math.max(1, ...Object.values(counts));
  const first = new Date(Date.UTC(y, m - 1, 1)); const startDow = first.getUTCDay();
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  let html = ['일', '월', '화', '수', '목', '금', '토'].map((d, i) => `<div class="cal-dow ${i === 0 ? 'sun' : i === 6 ? 'sat' : ''}">${d}</div>`).join('');
  for (let i = 0; i < startDow; i++) html += '<div></div>';
  for (let d = 1; d <= days; d++) {
    const ymd = `${S.calMonth}-${String(d).padStart(2, '0')}`;
    const c = counts[ymd] || 0; const dow = (startDow + d - 1) % 7;
    const heat = c ? Math.round(14 + (c / max) * 56) : 0;
    const cls = ['day', c ? 'has' : '', ymd === S.today ? 'today' : '', S.range === 'day' && S.day === ymd ? 'sel' : '',
      dow === 0 ? 'sun-c' : dow === 6 ? 'sat-c' : ''].filter(Boolean).join(' ');
    const mk = best[ymd] === 0 ? '<i class="mk"></i>' : best[ymd] === 1 ? '<i class="mk b"></i>' : '';
    const future = ymd > S.today;
    html += `<button type="button" class="${cls}" style="--h:${heat}" data-d="${ymd}" ${future ? 'disabled' : ''} aria-label="${fmtDay(ymd)} ${c}건">${mk}${d}<span class="n">${c || ''}</span></button>`;
  }
  $('#calGrid').innerHTML = html;
  $('#calNext').disabled = S.calMonth >= S.today.slice(0, 7);
  $$('#rangeChips .chip').forEach((b) => b.setAttribute('aria-pressed', String(S.range === b.dataset.r)));
  $$('#basisSeg button').forEach((b) => b.setAttribute('aria-pressed', String(S.basis === b.dataset.b)));
}

function renderGrades() {
  const base = filtered('grade');
  const cnt = {}; base.forEach((it) => { const g = it.grade || '일반'; cnt[g] = (cnt[g] || 0) + 1; });
  $('#gradeList').innerHTML = GRADES.map((g) => `
    <button type="button" class="gopt" data-g="${esc(g.key)}" aria-pressed="${S.grades.has(g.key)}">
      <span class="gbadge g-${esc(g.key)}">${esc(g.label)}</span>
      <span><div class="gname">${esc(g.name)}</div><div class="gdesc">${esc(g.desc)}</div></span>
      <span class="gnum">${num(cnt[g.key] || 0)}</span>
    </button>`).join('');
}

function renderSources() {
  const base = filtered('src');
  const cnt = {}; base.forEach((it) => { cnt[it.src] = (cnt[it.src] || 0) + 1; });
  const list = S.sources.filter((s) => S.group === 'all' || s.group === S.group);
  $('#srcList').innerHTML = list.map((s) => `
    <label class="srcopt" title="${esc(s.orgFull)} · ${esc(s.board)}">
      <input type="checkbox" value="${esc(s.id)}" ${S.srcs.has(s.id) ? 'checked' : ''}>
      <span class="nm">${esc(s.org)} <small>${esc(s.board.split('>').pop().trim())}</small></span>
      <span class="c">${num(cnt[s.id] || 0)}</span>
    </label>`).join('') || '<div class="small muted">해당 묶음의 게시판이 없습니다.</div>';
}

function sortItems(list) {
  const byDate = (a, b) => dayOf(b).localeCompare(dayOf(a)) || (GRADE_RANK[a.grade] ?? 3) - (GRADE_RANK[b.grade] ?? 3);
  if (S.sort === 'grade') return list.sort((a, b) => (GRADE_RANK[a.grade] ?? 3) - (GRADE_RANK[b.grade] ?? 3) || byDate(a, b));
  if (S.sort === 'deadline') {
    const key = (it) => { const e = endDate(it); return e && e >= S.today ? e : '9999'; };
    return list.sort((a, b) => key(a).localeCompare(key(b)) || byDate(a, b));
  }
  return list.sort(byDate);
}

function kwChips(it) {
  const k = it.kw || {}; const out = [];
  (k.apply || []).forEach((w) => out.push(`<span class="kw a">${esc(w)}</span>`));
  (k.topic || []).forEach((w) => out.push(`<span class="kw t">${esc(w)}</span>`));
  (k.target || []).slice(0, 3).forEach((w) => out.push(`<span class="kw p">${esc(w)}</span>`));
  (k.exclude || []).forEach((w) => out.push(`<span class="kw">제외: ${esc(w)}</span>`));
  return out.length ? `<div class="kws">${out.join('')}</div>` : '';
}

function card(it) {
  const s = S.byId[it.src] || { org: it.src, board: '' };
  const g = it.grade || '일반';
  const st = openState(it); const e = endDate(it);
  const dd = st === 'open' && e ? diffDays(e, S.today) : null;
  const tags = [
    isNew(it) ? '<span class="tag new">NEW</span>' : '',
    it.pub ? '<span class="tag pub">공공기관 대상</span>' : '',
    it.ul ? '<span class="tag ul">울산</span>' : '',
    st === 'open' ? `<span class="tag open">${esc(it.state && !/마감|종료/.test(it.state) ? it.state : '접수 중')}</span>` : st === 'closed' ? '<span class="tag closed">마감</span>' : (it.state ? `<span class="tag">${esc(it.state)}</span>` : ''),
    it.pinned ? '<span class="tag pin">상단 고정</span>' : '',
  ].join('');
  const meta = [
    `<span>${icon('cal')}게시 <b>${esc(it.date ? fmtDay(it.date, it.date.slice(0, 4) !== S.today.slice(0, 4)) : '날짜 없음')}</b></span>`,
    it.period ? `<span>${icon('clock')}접수 <b>${esc(it.period)}</b></span>` : '',
    it.dept ? `<span>${icon('building')}${esc(it.dept)}</span>` : '',
    it.noticeNo ? `<span>${esc(it.noticeNo)}</span>` : '',
    `<span>수집 ${esc(fmtDay(it.first))}</span>`,
  ].join('');
  const board = String(s.board || '').split('>').pop().trim();
  return `<article class="item ${GRADE_CLASS[g] || ''}">
    <div class="item-top"><span class="gbadge g-${esc(g)}" title="${esc(GRADES.find((x) => x.key === g)?.desc || '')}">${esc(g)}</span>
      <span class="org" title="${esc(s.orgFull || s.org)} · ${esc(s.board)}">${esc(s.org)}<span class="sep"></span><span class="board">${esc(board)}</span></span>${tags}</div>
    <div>
      <h3><a href="${esc(safeUrl(it.url))}" target="_blank" rel="noopener noreferrer">${esc(it.title)}</a></h3>
      <div class="meta">${meta}</div>
      ${it.summary ? `<p class="summary">${esc(it.summary)}</p>` : ''}
      ${kwChips(it)}
    </div>
    <div class="item-actions">
      <a class="btn btn-sm" href="${esc(safeUrl(it.url))}" target="_blank" rel="noopener noreferrer">원문 ${icon('ext')}</a>
      ${dd !== null ? `<span class="dday ${dd <= 7 ? 'soon' : ''}">${dd === 0 ? 'D-DAY' : `D-${dd}`}</span>` : ''}
    </div>
  </article>`;
}

function renderList() {
  const list = sortItems(filtered());
  const title = S.range === 'day' ? fmtDay(S.day, true)
    : S.range === 'all' ? '전체 기간' : `최근 ${S.range}일`;
  const basis = S.basis === 'first' ? '수집일 기준' : '게시일 기준';
  $('#resTitle').innerHTML = `${esc(title)} · <em>${num(list.length)}</em>건`;
  const hidden = GRADES.filter((g) => !S.grades.has(g.key)).map((g) => g.name);
  $('#resSub').textContent = `${basis}${hidden.length ? ` · 숨김: ${hidden.join(', ')}` : ''}`;
  const box = $('#items');
  if (!S.meta) {
    box.innerHTML = `<div class="empty"><strong>아직 수집된 데이터가 없습니다</strong>첫 수집이 끝나면 여기에 공고가 표시됩니다. 오른쪽 위 ‘지금 수집’으로 바로 실행할 수 있습니다.</div>`;
    $('#moreBtn').hidden = true; return;
  }
  if (!list.length) {
    box.innerHTML = `<div class="empty"><strong>조건에 맞는 공고가 없습니다</strong>기간을 넓히거나 등급·기관 조건을 풀어 보세요.<div style="margin-top:14px"><button class="btn btn-sm" id="resetAll">조건 초기화</button></div></div>`;
    $('#moreBtn').hidden = true; return;
  }
  box.innerHTML = list.slice(0, S.shown).map(card).join('');
  const more = $('#moreBtn');
  more.hidden = list.length <= S.shown;
  more.textContent = `더 보기 (${num(list.length - S.shown)}건 남음)`;
}

function renderFoot() {
  const m = S.meta; if (!m) { $('#footInfo').textContent = '아직 수집 데이터가 없습니다.'; return; }
  const st = m.storage || {};
  const info = `저장 공고 ${num(m.totals?.items)}건 · 데이터 ${fmtBytes(st.usedBytes || 0)} / 한도 ${fmtBytes(st.maxBytes || 0)} · 최근 수집 ${fmtDateTime(m.generatedAt)}`;
  $('#footInfo').textContent = info;
  // 넓은 화면에선 페이지 아래 푸터가 없으므로 목록 맨 아래에 같은 안내를 둔다
  $('#listFoot').innerHTML = `${esc(info)}<br>출처: 각 기관 누리집 게시판·RSS·API · 공고 내용은 반드시 원문에서 확인하세요.`;
}

function renderAll() {
  renderTabs(); renderCalendar(); renderGrades(); renderSources(); renderList(); writeUrl();
}
async function refresh(resetShown = true) {
  if (resetShown) S.shown = PAGE;
  await loadForView();
  renderAll();
  if (resetShown) $('#listScroll').scrollTop = 0;  // 조건이 바뀌면 목록을 맨 위부터
}

// ── 이벤트 ──
function bind() {
  $('#calPrev').innerHTML = icon('left'); $('#calNext').innerHTML = icon('right');
  $('#icCal').innerHTML = icon('cal'); $('#icGrade').innerHTML = icon('star'); $('#icSrc').innerHTML = icon('building');
  $('#tabs').addEventListener('click', (e) => { const b = e.target.closest('.tab'); if (!b) return; S.group = b.dataset.g; S.srcs.clear(); refresh(); });
  $('#calGrid').addEventListener('click', (e) => {
    const b = e.target.closest('.day'); if (!b || b.disabled) return;
    if (S.range === 'day' && S.day === b.dataset.d) { S.range = '30'; S.day = null; } else { S.range = 'day'; S.day = b.dataset.d; }
    refresh();
  });
  const shiftMonth = async (n) => {
    let [y, m] = S.calMonth.split('-').map(Number); m += n; if (m < 1) { m = 12; y--; } if (m > 12) { m = 1; y++; }
    S.calMonth = `${y}-${String(m).padStart(2, '0')}`;
    await loadForView(); renderCalendar();
  };
  $('#calPrev').addEventListener('click', () => shiftMonth(-1));
  $('#calNext').addEventListener('click', () => shiftMonth(1));
  $('#rangeChips').addEventListener('click', (e) => { const b = e.target.closest('.chip'); if (!b) return; S.range = b.dataset.r; S.day = null; refresh(); });
  $('#basisSeg').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; S.basis = b.dataset.b; refresh(); });
  $('#gradeList').addEventListener('click', (e) => {
    const b = e.target.closest('.gopt'); if (!b) return; const g = b.dataset.g;
    S.grades.has(g) ? S.grades.delete(g) : S.grades.add(g); refresh();
  });
  $('#gradeAll').addEventListener('click', () => {
    const all = GRADES.map((g) => g.key);
    S.grades = S.grades.size === all.length ? new Set(['A', 'B', '참고', '일반']) : new Set(all); refresh();
  });
  $('#srcList').addEventListener('change', (e) => { const c = e.target; if (c.type !== 'checkbox') return; c.checked ? S.srcs.add(c.value) : S.srcs.delete(c.value); refresh(); });
  $('#srcClear').addEventListener('click', () => { S.srcs.clear(); refresh(); });
  let t; $('#q').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { S.q = e.target.value.trim(); refresh(); }, 180); });
  $('#sort').addEventListener('change', (e) => { S.sort = e.target.value; refresh(); });
  for (const [id, k] of [['tPub', 'pub'], ['tOpen', 'open'], ['tUl', 'ul'], ['tNew', 'onlyNew']]) {
    $(`#${id}`).addEventListener('click', (e) => { S[k] = !S[k]; e.currentTarget.setAttribute('aria-pressed', String(S[k])); refresh(); });
  }
  $('#moreBtn').addEventListener('click', () => { S.shown += PAGE; renderList(); });
  // 목록 끝('더 보기' 버튼)이 보이면 다음 공고를 자동으로 이어 붙임
  if ('IntersectionObserver' in window) {
    new IntersectionObserver((ents) => {
      if (ents.some((x) => x.isIntersecting) && !$('#moreBtn').hidden) { S.shown += PAGE; renderList(); }
    }, { rootMargin: '300px 0px' }).observe($('#moreBtn'));
  }
  $('#items').addEventListener('click', (e) => {
    if (e.target.id === 'resetAll') {
      Object.assign(S, { group: 'all', range: '30', day: null, q: '', pub: false, open: false, ul: false, onlyNew: false, grades: new Set(['A', 'B', '참고', '일반']) });
      S.srcs.clear(); $('#q').value = ''; $$('.toggles .chip').forEach((b) => b.setAttribute('aria-pressed', 'false')); refresh();
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === '/' && !/input|select|textarea/i.test(document.activeElement.tagName)) { e.preventDefault(); $('#q').focus(); }
  });
}

async function main() {
  readUrl();
  bind();
  try {
    const { meta, sources, byId } = await loadBase();
    Object.assign(S, { meta, sources, byId });
    initHeader({ meta, sources });
    if (meta?.generatedAt) {
      S.runDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul' }).format(new Date(meta.generatedAt));
    }
  } catch (e) {
    $('#resTitle').textContent = '데이터를 불러오지 못했습니다';
    $('#items').innerHTML = `<div class="empty"><strong>데이터를 불러오지 못했습니다</strong>${esc(e.message)}</div>`;
    initHeader({});
    return;
  }
  $('#q').value = S.q; $('#sort').value = S.sort;
  for (const [id, k] of [['tPub', 'pub'], ['tOpen', 'open'], ['tUl', 'ul'], ['tNew', 'onlyNew']]) $(`#${id}`).setAttribute('aria-pressed', String(S[k]));
  if (S.day) S.calMonth = S.day.slice(0, 7);
  await refresh();
  renderStats(); renderFoot();
  // 통계(신규·접수 중)는 전체 데이터 기준이라 나머지 달도 뒤에서 읽어 둔다
  ensureMonths(allMonths()).then(() => { renderStats(); renderTabs(); renderGrades(); renderSources(); });
}
main();
