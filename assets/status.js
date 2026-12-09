// 수집 현황 페이지
import {
  $, $$, esc, safeUrl, todayKST, fmtDay, fmtDateTime, timeAgo, num, fmtBytes, loadJSON, loadBase, initHeader, icon,
} from './common.js?v=__BUILD__';

const ST_LABEL = { ok: '성공', fail: '실패', blocked: '해외 차단', needs_key: '키 필요', none: '기록 없음' };
const S = { meta: null, sources: [], byId: {}, runs: [], byDay: {}, collected: {}, calMonth: null, day: null, today: todayKST() };

const kstDay = (iso) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul' }).format(new Date(iso));
const kstTime = (iso) => new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(iso));

// 그날 게시판별 '최종' 상태: 그날 실행들을 오래된 것부터 덮어써서, 나중 실행(재시도·재수집) 결과가 남게 한다
function finalStatus(day) {
  const out = {};
  for (const r of [...(S.byDay[day] || [])].reverse()) for (const x of r.sources) out[x.id] = { ...x, runTrigger: r.trigger, runAt: r.startedAt };
  return out;
}
function dayLevel(day) {
  const st = Object.values(finalStatus(day));
  if (!st.length) return '';
  const fails = st.filter((x) => x.status === 'fail').length;
  const tried = st.filter((x) => x.status === 'ok' || x.status === 'fail').length || 1;
  // 해외 차단·키 필요는 매일 같은 '알려진 상태'라 경고로 치지 않는다 (진짜 실패만)
  if (fails && fails >= Math.ceil(tried / 2)) return 'fail';
  return fails ? 'warn' : 'ok';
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
    const c = S.collected[ymd]; const hasRuns = !!S.byDay[ymd];
    const lv = dayLevel(ymd);
    const fails = hasRuns ? Object.values(finalStatus(ymd)).filter((x) => x.status === 'fail').length : 0;
    const cls = ['day', lv ? `r-${lv}` : '', ymd === S.today ? 'today' : '', S.day === ymd ? 'sel' : ''].filter(Boolean).join(' ');
    const has = c || hasRuns;
    html += `<button type="button" class="${cls}" data-d="${ymd}" ${has ? '' : 'disabled'} aria-label="${fmtDay(ymd)} ${c ? c.n : 0}건">
      <span>${d}</span><span class="rs">${has ? `<b class="cnt">${num(c ? c.n : 0)}<small>건</small></b>${fails ? `<span class="n">실패 ${fails}곳</span>` : ''}` : ''}</span></button>`;
  }
  $('#calGrid').innerHTML = html;
  $('#calNext').disabled = S.calMonth >= S.today.slice(0, 7);
}

// 선택한 날: 게시판별 수집 건수 + 합계 + 상태
function renderDay() {
  const day = S.day;
  const c = S.collected[day] || { n: 0, all: 0, dup: 0, base: 0, src: {} };
  const st = finalStatus(day);
  const runs = S.byDay[day] || [];
  $('#dayTitle').textContent = `${fmtDay(day)} 수집 결과`;
  const vals = Object.values(st);
  const fails = vals.filter((x) => x.status === 'fail').length;
  const blocked = vals.filter((x) => x.status === 'blocked').length;
  const keyN = vals.filter((x) => x.status === 'needs_key').length;
  $('#dayKpis').innerHTML = `
    <div class="kpi ok"><div class="k">합계 (중복 제외)</div><div class="v">${num(c.n)}<small>건</small></div></div>
    <div class="kpi"><div class="k">게시판별 합</div><div class="v">${num(c.all)}<small>건</small></div></div>
    <div class="kpi"><div class="k">중복</div><div class="v">${num(c.dup || 0)}<small>건</small></div></div>
    <div class="kpi ${fails ? 'fail' : ''}"><div class="k">실패 게시판</div><div class="v">${fails}<small>곳</small></div></div>`;
  const notes = [];
  if (c.base) notes.push(`처음 수집한 날이라 게시판에 이미 올라와 있던 글 ${num(c.base)}건이 포함되어 있습니다. 이후로는 수집 시점 기준 24시간 이내 글만 받습니다.`);
  if (c.dup) notes.push(`같은 공고가 여러 게시판에 올라온 ${num(c.dup)}건은 합계에서 한 번만 셉니다.`);
  if (blocked || keyN) notes.push(`해외 차단 ${blocked}곳 · 키 필요 ${keyN}곳은 매일 같은 상태라 실패로 세지 않습니다.`);
  $('#dayNote').innerHTML = notes.map(esc).join('<br>');

  const order = S.sources.filter((s) => s.enabled !== false);
  const row = (s) => {
    const x = st[s.id]; const n = c.src?.[s.id] || 0;
    const status = x ? x.status : 'none';
    const sub = !x ? '이날 수집하지 않음'
      : x.status === 'ok' ? [x.attempts > 1 ? '재시도 후 성공' : '', x.runTrigger === '실패 재수집' ? '실패 재수집으로 성공' : '', x.since ? `${x.since.slice(5).replace('-', '/')} 이후 글` : ''].filter(Boolean).join(' · ')
        : x.error || '';
    return `<tr class="${n ? '' : 'zero'}">
      <td class="num">${s.no}</td>
      <td><b>${esc(s.org)}</b> <span class="muted">${esc(s.board.split('>').pop().trim())}</span></td>
      <td class="num cntcell">${num(n)}</td>
      <td><span class="sbadge sb-${esc(status)}">${ST_LABEL[status] || status}</span>${sub ? `<div class="small muted st-sub" title="${esc(sub)}">${esc(sub)}</div>` : ''}</td>
    </tr>`;
  };
  $('#dayTable').innerHTML = `<thead><tr><th class="num">No</th><th>기관 · 게시판</th><th class="num">수집 건수</th><th>상태</th></tr></thead>
    <tbody>${order.map(row).join('')}</tbody>
    <tfoot><tr><td></td><td><b>합계</b> <span class="muted">(중복 ${num(c.dup || 0)}건 제외)</span></td><td class="num cntcell"><b>${num(c.n)}</b></td><td class="small muted">게시판별 합 ${num(c.all)}건</td></tr></tfoot>`;
  $('#dayRuns').innerHTML = runs.length
    ? `이날 실행: ${[...runs].reverse().map((r) => `${esc(kstTime(r.startedAt))} ${esc(r.trigger)}${r.retried ? ` (재시도 ${r.retried}곳)` : ''}${r.partial && r.trigger !== '실패 재수집' ? ` (${r.sources.length}곳만)` : ''}`).join(' · ')}`
    : '이날 실행 기록은 보관 기간이 지나 건수만 남아 있습니다.';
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
  for (const r of S.runs) (S.byDay[kstDay(r.startedAt)] ||= []).push(r);
  S.collected = meta?.collected || {};
  const lastCollected = Object.keys(S.collected).sort().pop();
  S.day = S.runs[0] ? kstDay(S.runs[0].startedAt) : lastCollected || S.today;
  S.calMonth = S.day.slice(0, 7);
  renderStats(); renderCal(); renderDay(); renderStorage(); renderSources();
  $('#footInfo').textContent = meta ? `최근 수집 ${fmtDateTime(meta.generatedAt)}` : '아직 수집 데이터가 없습니다.';
}
main();
