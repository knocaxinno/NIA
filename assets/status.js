// 수집 현황 페이지
import {
  $, $$, esc, safeUrl, todayKST, fmtDay, fmtDateTime, timeAgo, num, fmtBytes, loadJSON, loadBase, initHeader, icon,
} from './common.js?v=__BUILD__';

const ST_LABEL = { ok: '성공', fail: '실패', blocked: '해외 차단', needs_key: '키 필요', none: '기록 없음' };
const S = { meta: null, sources: [], byId: {}, runs: [], byDay: {}, calMonth: null, day: null, runId: null, today: todayKST() };

const kstDay = (iso) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul' }).format(new Date(iso));
const kstTime = (iso) => new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(iso));

function dayLevel(runs) {
  // 그날 마지막 '전체' 실행 기준 (일부 소스만 돌린 실행은 참고)
  const full = runs.filter((r) => !r.partial);
  const r = (full.length ? full : runs)[0];
  const total = r.sources.length || 1;
  if (r.fail >= Math.ceil(total / 2) || r.ok === 0) return 'fail';
  // 해외 차단·키 필요는 매일 같은 '알려진 상태'라 경고로 치지 않는다 (진짜 실패만 주황)
  if (r.fail) return 'warn';
  return 'ok';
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
    + card('lav', 'box', '저장된 공고', `${num(m?.totals?.items)}<small>건</small>`, esc(m?.range?.from ? `게시일 ${m.range.from} ~ ${m.range.to}` : '-'))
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
    const runs = S.byDay[ymd];
    const lv = runs ? dayLevel(runs) : '';
    const txt = runs ? { ok: '정상', warn: '일부 실패', fail: '실패' }[lv] : '';
    const newN = runs ? runs.reduce((a, r) => a + (r.new || 0), 0) : 0;
    const baseN = runs ? runs.reduce((a, r) => a + (r.base || 0), 0) : 0;
    const cls = ['day', lv ? `r-${lv}` : '', ymd === S.today ? 'today' : '', S.day === ymd ? 'sel' : ''].filter(Boolean).join(' ');
    html += `<button type="button" class="${cls}" data-d="${ymd}" ${runs ? '' : 'disabled'}>
      <span>${d}</span><span class="rs">${txt}${runs ? `<br><span class="n">${!newN && baseN ? '첫 수집' : `신규 ${newN}`} · ${runs.length}회</span>` : ''}</span></button>`;
  }
  $('#calGrid').innerHTML = html;
  $('#calNext').disabled = S.calMonth >= S.today.slice(0, 7);
}

function renderRun() {
  const runs = S.byDay[S.day] || [];
  if (!runs.length) {
    $('#runTitle').textContent = '실행 기록';
    $('#runList').innerHTML = ''; $('#runKpis').innerHTML = '';
    $('#runRows').innerHTML = '<div class="empty" style="padding:30px"><strong>실행 기록이 없습니다</strong>첫 수집이 끝나면 표시됩니다.</div>';
    return;
  }
  const run = runs.find((r) => r.id === S.runId) || runs[0];
  S.runId = run.id;
  $('#runTitle').textContent = `${fmtDay(S.day)} 실행 기록`;
  $('#runList').innerHTML = runs.map((r) => `<button type="button" class="chip" data-run="${esc(r.id)}" aria-pressed="${r.id === run.id}">
      ${esc(kstTime(r.startedAt))} · ${esc(r.trigger)}${r.partial ? ' · 일부' : ''}</button>`).join('');
  const dur = Math.round((new Date(run.finishedAt) - new Date(run.startedAt)) / 1000);
  $('#runKpis').innerHTML = `
    <div class="kpi ok"><div class="k">성공</div><div class="v">${run.ok}</div></div>
    <div class="kpi fail"><div class="k">실패</div><div class="v">${run.fail}</div></div>
    <div class="kpi warn"><div class="k">해외 차단</div><div class="v">${run.blocked || 0}</div></div>
    <div class="kpi key"><div class="k">키 필요</div><div class="v">${run.needsKey || 0}</div></div>`;
  const order = { fail: 0, blocked: 1, needs_key: 2, ok: 3 };
  const rows = [...run.sources].sort((a, b) => (order[a.status] - order[b.status]) || a.no - b.no);
  $('#runRows').innerHTML = `<div class="small muted runinfo">신규 ${run.new}건${run.base ? ` · 기준선 ${num(run.base)}건(처음 수집한 게시판의 기존 글)` : ''} · 소요 ${Math.floor(dur / 60)}분 ${dur % 60}초${run.pruned ? ` · 용량 정리 ${run.pruned}건 삭제` : ''}${run.num ? ` · 실행 #${esc(run.num)}` : ''}</div>` +
    rows.map((r) => {
      const s = S.byId[r.id] || { orgFull: r.id, board: '' };
      return `<div class="srow st-${esc(r.status)}">
        <span class="no">${s.no ?? ''}</span>
        <span class="nm">${esc(s.orgFull)}<small>${esc(s.board)} · ${esc(s.method || '')}</small></span>
        <span style="text-align:right"><span class="sbadge sb-${esc(r.status)}">${ST_LABEL[r.status] || r.status}</span>
          <div class="small muted" style="margin-top:3px">${r.status === 'ok' ? `${r.found}건 · ${r.base ? `기준선 ${r.base}` : `신규 ${r.new}`}` : ''} ${(r.ms / 1000).toFixed(1)}초</div></span>
        ${r.error ? `<div class="err">${esc(r.error)}</div>` : ''}
      </div>`;
    }).join('');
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
  $('#calGrid').addEventListener('click', (e) => { const b = e.target.closest('.day'); if (!b || b.disabled) return; S.day = b.dataset.d; S.runId = null; renderCal(); renderRun(); });
  $('#runList').addEventListener('click', (e) => { const b = e.target.closest('[data-run]'); if (!b) return; S.runId = b.dataset.run; renderRun(); });
}

async function main() {
  bind();
  const { meta, sources, byId } = await loadBase();
  Object.assign(S, { meta, sources, byId });
  initHeader({ meta, sources });
  S.runs = meta ? await loadJSON('data/runs.json', meta.generatedAt).catch(() => []) : [];
  for (const r of S.runs) (S.byDay[kstDay(r.startedAt)] ||= []).push(r);
  S.day = S.runs[0] ? kstDay(S.runs[0].startedAt) : S.today;
  S.calMonth = S.day.slice(0, 7);
  renderStats(); renderCal(); renderRun(); renderStorage(); renderSources();
  $('#footInfo').textContent = meta ? `최근 수집 ${fmtDateTime(meta.generatedAt)}` : '아직 수집 데이터가 없습니다.';
}
main();
