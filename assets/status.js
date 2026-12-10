// 수집 현황 페이지
import {
  $, $$, esc, safeUrl, todayKST, fmtDay, fmtDateTime, timeAgo, num, fmtBytes, loadJSON, loadBase, initHeader, icon,
} from './common.js?v=__BUILD__';

const ST_LABEL = { ok: '성공', fail: '실패', blocked: '해외 차단', needs_key: '키 필요', none: '기록 없음' };
// 게시일 기준 상태: done 확정 / pending 확정 전 / early 첫 수집분 / wait 수집 전
const CV_LABEL = { done: '확정', pending: '확정 전', fail: '실패', blocked: '해외 차단', needs_key: '키 필요', early: '첫 수집분', none: '기록 없음', wait: '수집 전' };
const CV_CLASS = { done: 'ok', pending: 'pend', fail: 'fail', blocked: 'blocked', needs_key: 'needs_key', early: 'none', none: 'none', wait: 'none' };
const S = { meta: null, sources: [], byId: {}, runs: [], collected: {}, coverFrom: null, cov: {}, calMonth: null, day: null, today: todayKST() };

const kstDay = (iso) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul' }).format(new Date(iso));
const kstTime = (iso) => new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(iso));
const addDays = (ymd, n) => { const t = new Date(`${ymd}T00:00:00Z`); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); };
const md = (ymd) => `${Number(ymd.slice(5, 7))}/${Number(ymd.slice(8, 10))}`;

/* 게시일 D의 글은 'D일 수집'(어제·오늘 글)과 'D+1일 수집'(어제·오늘 글) 두 번에 나뉘어 들어온다.
   실패로 하루 밀리면 다음 성공 수집이 마지막 성공 이후 글을 이어서 받는다(since ≤ D).
   그래서 게시판마다: D보다 뒤 날짜의 성공 수집이 D를 덮었으면 '확정', D일 수집만 성공했으면 '확정 전'. */
function coverage(day) {
  if (S.cov[day]) return S.cov[day];
  const out = {};
  const early = S.coverFrom && day < S.coverFrom;
  const runs = S.runs.filter((r) => kstDay(r.startedAt) >= day).reverse();   // 오래된 것부터
  for (const s of S.sources) {
    const hits = [];
    for (const r of runs) {
      const x = r.sources.find((y) => y.id === s.id);
      if (x && (!x.since || x.since <= day)) hits.push({ ...x, runDay: kstDay(r.startedAt), trigger: r.trigger, at: r.startedAt });
    }
    let state;
    if (early) state = 'early';
    else if (!hits.length) state = day >= S.today ? 'wait' : 'none';
    else if (hits.some((h) => h.status === 'ok' && h.runDay > day)) state = 'done';
    else {
      const last = hits[hits.length - 1].status;
      state = last === 'ok' ? 'pending' : last;
    }
    out[s.id] = { state, hits, last: hits[hits.length - 1] };
  }
  return (S.cov[day] = out);
}
function dayLevel(day) {
  if (S.coverFrom && day < S.coverFrom) return 'early';
  const st = Object.values(coverage(day)).map((x) => x.state);
  const fails = st.filter((x) => x === 'fail').length;
  const tried = st.filter((x) => ['done', 'pending', 'fail'].includes(x)).length;
  if (!tried) return '';
  // 해외 차단·키 필요는 매일 같은 '알려진 상태'라 경고로 치지 않는다 (진짜 실패만)
  if (fails && fails >= Math.ceil(tried / 2)) return 'fail';
  if (fails) return 'warn';
  return st.includes('pending') ? 'pend' : 'ok';
}

function renderStats() {
  const m = S.meta; const lr = m?.lastRun || {};
  if (m?.schedule) $('#schedText').textContent = `${m.schedule.replace(' (한국시간)', '')} 자동 수집`;
  const st = m?.storage || {};
  const pct = st.maxBytes ? Math.min(100, (st.usedBytes / st.maxBytes) * 100) : 0;
  const total = (lr.ok || 0) + (lr.fail || 0) + (lr.blocked || 0) + (lr.needsKey || 0);
  const card = (tone, ic, k, v, s) =>
    `<div class="stat"><span class="ic ${tone}">${icon(ic)}</span><div><div class="k">${k}</div><div class="v">${v}</div><div class="s">${s || '&nbsp;'}</div></div></div>`;
  $('#stats').innerHTML =
    card('peach', 'clock', '마지막 수집', esc(m ? timeAgo(m.generatedAt) : '-'), `${esc(m ? fmtDateTime(m.generatedAt) : '아직 없음')}${lr.trigger ? ` · ${esc(lr.trigger)}` : ''}`)
    + card('mint', 'check', '성공 / 전체', `${lr.ok ?? 0}<small>/ ${total}곳</small>`, `실패 ${lr.fail ?? 0} · 해외 차단 ${lr.blocked ?? 0} · 키 필요 ${lr.needsKey ?? 0}`)
    + card('lav', 'box', '저장된 공고', `${num(m?.totals?.unique ?? m?.totals?.items)}<small>건</small>`,
      esc(m?.totals?.unique != null && m.totals.items !== m.totals.unique ? `중복 ${num(m.totals.items - m.totals.unique)}건 제외 · 게시일 ${m.range.from} ~` : m?.range?.from ? `게시일 ${m.range.from} ~ ${m.range.to}` : '-'))
    + card('sky', 'db', '데이터 용량', fmtBytes(st.usedBytes || 0), `한도 ${fmtBytes(st.maxBytes || 0)}의 ${pct.toFixed(pct < 1 ? 2 : 1)}%`);
}

function renderCal() {
  if (!S.calMonth) S.calMonth = (S.day || S.today).slice(0, 7);
  const [y, m] = S.calMonth.split('-').map(Number);
  $('#calTitle').textContent = `${y}년 ${m}월`;
  const startDow = new Date(Date.UTC(y, m - 1, 1)).getUTCDay();
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  let html = ['일', '월', '화', '수', '목', '금', '토'].map((d, i) => `<div class="cal-dow ${i === 0 ? 'sun' : i === 6 ? 'sat' : ''}">${d}</div>`).join('');
  for (let i = 0; i < startDow; i++) html += '<div></div>';
  for (let d = 1; d <= days; d++) {
    const ymd = `${S.calMonth}-${String(d).padStart(2, '0')}`;
    const c = S.collected[ymd];
    const lv = ymd > S.today ? '' : dayLevel(ymd);
    const covered = lv && lv !== 'early';
    const fails = covered ? Object.values(coverage(ymd)).filter((x) => x.state === 'fail').length : 0;
    const cls = ['day', lv ? `r-${lv}` : '', ymd === S.today ? 'today' : '', S.day === ymd ? 'sel' : ''].filter(Boolean).join(' ');
    const has = c || covered;
    const sub = fails ? `실패 ${fails}곳` : lv === 'pend' ? '확정 전' : '';
    html += `<button type="button" class="${cls}" data-d="${ymd}" ${has ? '' : 'disabled'} aria-label="${fmtDay(ymd)} 게시 ${c ? c.n : 0}건">
      <span>${d}</span><span class="rs">${has ? `<b class="cnt">${num(c ? c.n : 0)}<small>건</small></b>${sub ? `<span class="n">${sub}</span>` : ''}` : ''}</span></button>`;
  }
  $('#calGrid').innerHTML = html;
  $('#calNext').disabled = S.calMonth >= S.today.slice(0, 7);
}

// 선택한 게시일: 게시판별 게시 건수 + 합계 + 수집 상태
function renderDay() {
  const day = S.day;
  const c = S.collected[day] || { n: 0, all: 0, dup: 0, src: {}, via: {} };
  const early = S.coverFrom && day < S.coverFrom;
  const cov = coverage(day);
  const vals = Object.values(cov).map((x) => x.state);
  const cnt = (k) => vals.filter((x) => x === k).length;
  const fails = cnt('fail');
  $('#dayTitle').textContent = `${fmtDay(day)} 게시 공고`;
  $('#dayKpis').innerHTML = `
    <div class="kpi ok"><div class="k">합계 (중복 제외)</div><div class="v">${num(c.n)}<small>건</small></div></div>
    <div class="kpi"><div class="k">게시판별 합</div><div class="v">${num(c.all)}<small>건</small></div></div>
    <div class="kpi"><div class="k">중복</div><div class="v">${num(c.dup || 0)}<small>건</small></div></div>
    <div class="kpi ${fails ? 'fail' : ''}"><div class="k">실패 게시판</div><div class="v">${fails}<small>곳</small></div></div>`;

  const notes = [`<b>${esc(fmtDay(day))}에 게시판에 올라온 공고</b>입니다. 수집한 날짜가 아니라 글이 올라온 날짜(게시일)로 셉니다.`];
  const via = Object.entries(c.via || {});
  if (early) {
    notes.push(`정기 수집을 시작한 ${esc(md(S.meta.firstRunAt ? kstDay(S.meta.firstRunAt) : addDays(S.coverFrom, 1)))} 이전 날짜입니다. 첫 수집 때 게시판 1~3쪽에 남아 있던 글만 받았으므로 실제 게시 건수보다 적을 수 있습니다.`);
  } else {
    if (via.length) notes.push(`매일 수집은 '어제·오늘 날짜 글'을 받으므로 하루치 글이 두 번의 수집에 나뉘어 들어옵니다. 이 날짜 글: ${via.map(([d, n]) => `${md(d)} 수집에서 ${num(n)}건`).join(' · ')}.`);
    if (cnt('pending') || cnt('wait')) notes.push(`<b>아직 확정 전</b>입니다. 이날 늦게 올라오는 글은 ${esc(md(addDays(day, 1)))} 13:00 수집 때 이 날짜에 더해집니다.`);
  }
  if (c.dup) notes.push(`같은 공고가 여러 게시판에 올라온 ${num(c.dup)}건은 합계에서 한 번만 셉니다.`);
  if (!early && (cnt('blocked') || cnt('needs_key'))) notes.push(`해외 차단 ${cnt('blocked')}곳 · 키 필요 ${cnt('needs_key')}곳은 매일 같은 상태라 실패로 세지 않습니다.`);
  $('#dayNote').innerHTML = notes.join('<br>');

  const order = S.sources.filter((s) => s.enabled !== false);
  const row = (s) => {
    const x = cov[s.id] || { state: 'none', hits: [] }; const n = c.src?.[s.id] || 0;
    const okDays = [...new Set(x.hits.filter((h) => h.status === 'ok').map((h) => md(h.runDay)))];
    const flags = [x.hits.some((h) => h.status === 'ok' && h.attempts > 1) ? '재시도 후 성공' : '',
      x.hits.some((h) => h.status === 'ok' && h.trigger === '실패 재수집') ? '실패 재수집으로 성공' : ''].filter(Boolean);
    const sub = {
      done: [`${okDays.join('·')} 수집`, ...flags].join(' · '),
      pending: [`${okDays.join('·')} 수집분까지`, ...flags, `${md(addDays(day, 1))} 수집 후 확정`].join(' · '),
      fail: `${x.last?.error || ''} — 다음 성공 수집 때 이어서 받습니다`,
      blocked: x.last?.error || '', needs_key: x.last?.error || '',
      early: '', none: '이 날짜를 받은 수집 기록 없음', wait: `${md(day)} 13:00 수집 전`,
    }[x.state] || '';
    return `<tr class="${n ? '' : 'zero'}">
      <td class="num">${s.no}</td>
      <td><b>${esc(s.org)}</b> <span class="muted">${esc(s.board.split('>').pop().trim())}</span></td>
      <td class="num cntcell">${num(n)}</td>
      <td><span class="sbadge sb-${CV_CLASS[x.state]}">${CV_LABEL[x.state]}</span>${sub ? `<div class="small muted st-sub" title="${esc(sub)}">${esc(sub)}</div>` : ''}</td>
    </tr>`;
  };
  $('#dayTable').innerHTML = `<thead><tr><th class="num">No</th><th>기관 · 게시판</th><th class="num">게시 건수</th><th>수집 상태</th></tr></thead>
    <tbody>${order.map(row).join('')}</tbody>
    <tfoot><tr><td></td><td><b>합계</b> <span class="muted">(중복 ${num(c.dup || 0)}건 제외)</span></td><td class="num cntcell"><b>${num(c.n)}</b></td><td class="small muted">게시판별 합 ${num(c.all)}건</td></tr></tfoot>`;

  const runIds = new Set(Object.values(cov).flatMap((x) => x.hits.map((h) => h.at)));
  const runs = S.runs.filter((r) => runIds.has(r.startedAt)).reverse();
  $('#dayRuns').innerHTML = early ? ''
    : runs.length ? `이 날짜 글을 받은 수집: ${runs.map((r) => `${esc(md(kstDay(r.startedAt)))} ${esc(kstTime(r.startedAt))} ${esc(r.trigger)}${r.retried ? ` (재시도 ${r.retried}곳)` : ''}${r.partial && r.trigger !== '실패 재수집' ? ` (${r.sources.length}곳만)` : ''}`).join(' · ')}`
      : day >= S.today ? '' : '이 날짜의 수집 기록은 보관 기간이 지나 건수만 남아 있습니다.';
}

function renderStorage() {
  const m = S.meta; const st = m?.storage || {};
  const pct = st.maxBytes ? Math.min(100, (st.usedBytes / st.maxBytes) * 100) : 0;
  const months = (m?.months || []);
  const lp = st.lastPrune;
  $('#storage').innerHTML = `
    <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;align-items:baseline">
      <div><b style="font-size:20px">${fmtBytes(st.usedBytes || 0)}</b> <span class="muted">/ 한도 ${fmtBytes(st.maxBytes || 0)}</span></div>
      <div class="small muted">한도를 넘으면 ${Math.round((st.pruneToRatio || 0.85) * 100)}%까지 줄임 · 지금까지 정리 ${num(st.prunedTotal || 0)}건</div>
    </div>
    <div class="gauge ${pct > 80 ? 'hi' : ''}"><i style="width:${pct}%"></i></div>
    <p class="small muted" style="margin:6px 0 14px">${lp ? `마지막 정리: ${esc(fmtDateTime(lp.at))} — 게시일 ${esc(lp.fromDay)} ~ ${esc(lp.toDay)} 공고 ${num(lp.removed)}건 삭제` : '아직 용량 정리가 실행된 적 없습니다.'}
      데이터는 GitHub의 <code>data</code> 브랜치에 커밋 하나만 남기는 방식으로 저장해, 지운 만큼 저장소 용량도 실제로 줄어듭니다.</p>
    <div class="tbl-wrap" style="max-height:280px"><table class="tbl">
      <thead><tr><th>월 (게시일 기준)</th><th class="num">공고 수</th><th class="num">파일 크기</th></tr></thead>
      <tbody>${months.map((x) => `<tr><td>${esc(x.month)}</td><td class="num">${num(x.items)}</td><td class="num">${fmtBytes(x.bytes)}</td></tr>`).join('') || '<tr><td colspan="3" class="muted">데이터 없음</td></tr>'}</tbody>
    </table></div>`;
}

function renderSources() {
  const ss = S.meta?.sources || {};
  const ttl = $('#srcTitle');
  if (ttl) ttl.textContent = `수집 대상 ${S.sources.length}곳`;
  $('#srcTable').innerHTML = `<thead><tr><th>No</th><th>우선</th><th>기관 · 게시판</th><th>수집 방식</th><th>참여 유형</th><th class="num">저장 건수</th><th>최근 상태</th><th>유의점</th></tr></thead><tbody>` +
    S.sources.map((s) => {
      const x = ss[s.id] || {};
      const stt = x.lastStatus || 'none';
      return `<tr>
        <td class="num">${s.no}</td>
        <td><span class="prio ${esc(s.priority)}">${esc(s.priority)}</span></td>
        <td><a href="${esc(safeUrl(s.url))}" target="_blank" rel="noopener" style="font-weight:700">${esc(s.orgFull)}</a><div class="small muted">${esc(s.board)}</div></td>
        <td>${esc(s.method)}</td>
        <td>${esc(s.types)}</td>
        <td class="num">${num(x.items || 0)}</td>
        <td><span class="sbadge sb-${esc(stt)}">${ST_LABEL[stt] || stt}</span>${x.lastOkAt ? `<div class="small muted" style="margin-top:3px">성공 ${esc(timeAgo(x.lastOkAt))}</div>` : ''}</td>
        <td class="small muted" style="min-width:220px">${esc(s.note || '')}</td>
      </tr>`;
    }).join('') + '</tbody>';
}

function bind() {
  $('#calPrev').innerHTML = icon('left'); $('#calNext').innerHTML = icon('right');
  $('#icCal').innerHTML = icon('cal');
  const shift = (n) => {
    let [y, m] = S.calMonth.split('-').map(Number); m += n; if (m < 1) { m = 12; y--; } if (m > 12) { m = 1; y++; }
    S.calMonth = `${y}-${String(m).padStart(2, '0')}`; renderCal();
  };
  $('#calPrev').addEventListener('click', () => shift(-1));
  $('#calNext').addEventListener('click', () => shift(1));
  $('#calGrid').addEventListener('click', (e) => { const b = e.target.closest('.day'); if (!b || b.disabled) return; S.day = b.dataset.d; renderCal(); renderDay(); });
}

async function main() {
  bind();
  const { meta, sources, byId } = await loadBase();
  Object.assign(S, { meta, sources, byId });
  initHeader({ meta, sources });
  S.runs = meta ? await loadJSON('data/runs.json', meta.generatedAt).catch(() => []) : [];
  S.collected = meta?.collected || {};
  // 정기 수집으로 빠짐없이 받는 첫 게시일 (이전 날짜는 첫 수집 때 받은 과거 글 일부)
  const firstRun = S.runs.length ? S.runs[S.runs.length - 1].startedAt : null;
  S.coverFrom = meta?.coverFrom || (meta?.firstRunAt || firstRun ? addDays(kstDay(meta?.firstRunAt || firstRun), -1) : null);
  // 처음엔 오늘(게시일)을 보여 준다
  const lastCollected = Object.keys(S.collected).filter((d) => d <= S.today).sort().pop();
  S.day = S.runs.length || S.collected[S.today] ? S.today : lastCollected || S.today;
  S.calMonth = S.day.slice(0, 7);
  renderStats(); renderCal(); renderDay(); renderStorage(); renderSources();
  $('#footInfo').textContent = meta ? `최근 수집 ${fmtDateTime(meta.generatedAt)}` : '아직 수집 데이터가 없습니다.';
}
main();
