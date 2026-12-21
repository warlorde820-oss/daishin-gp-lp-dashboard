/* ============================================================
   DAISHIN GP-LP MATCHING INTELLIGENCE 4.0
   Independent module for the existing GP-LP dashboard.
   Reads the existing DATA.gps / DATA.lps datasets and the
   GP Fundraising 3.x localStorage pipeline, without modifying
   either source dataset or its storage.
   ============================================================ */
(() => {
  'use strict';

  const VERSION = '4.0.0';
  const PIPELINE_KEY = 'daishin_gp_fundraising_pipeline_v203';
  const $ = id => document.getElementById(id);

  const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));

  const normalize = value => String(value ?? '')
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9+.#-]+/g, ' ')
    .trim();

  const firstValue = (record, keys) => {
    for (const key of keys) {
      const value = record && record[key];
      if (value !== undefined && value !== null && String(value).trim() !== '') {
        return String(value).trim();
      }
    }
    return '';
  };

  const STRATEGIES = {
    buyout: ['buyout', 'private equity', 'control investment', 'large cap', 'mid market', 'mid-market'],
    growth: ['growth equity', 'growth capital', 'growth investment', 'expansion capital'],
    venture: ['venture capital', 'venture', 'early stage', 'early-stage', 'startup'],
    infrastructure: ['infrastructure', 'energy transition', 'renewables', 'digital infrastructure'],
    realEstate: ['real estate', 'property', 'real assets'],
    credit: ['private credit', 'private debt', 'direct lending', 'credit', 'distressed', 'special situations'],
    secondaries: ['secondaries', 'secondary', 'continuation fund'],
    coInvestment: ['co-investment', 'co-invest', 'coinvest', 'direct investment'],
    fundOfFunds: ['fund of funds', 'fund-of-funds', 'fof']
  };

  const REGIONS = {
    asia: ['asia', 'asia-pacific', 'apac', 'korea', 'south korea', 'japan', 'china', 'india', 'southeast asia', 'hong kong', 'singapore', 'taiwan'],
    northAmerica: ['north america', 'united states', 'usa', 'canada', 'u.s.'],
    europe: ['europe', 'european', 'united kingdom', 'uk', 'germany', 'france', 'nordic'],
    global: ['global', 'worldwide', 'international', 'all markets']
  };

  function readPipeline() {
    try {
      const parsed = JSON.parse(localStorage.getItem(PIPELINE_KEY) || '[]');
      return Array.isArray(parsed) ? parsed : [];
    } catch (error) {
      console.warn('[GP-LP Matching 4.0] Could not read fundraising pipeline:', error);
      return [];
    }
  }

  function gpName(gp) {
    return firstValue(gp, ['GP Name', 'Manager', 'Name']);
  }

  function lpName(lp) {
    return firstValue(lp, ['LP Name (EN)', 'LP Name', 'Institution Name']);
  }

  function gpStrategy(gp) {
    return firstValue(gp, ['Primary Strategies', 'GP Type / Strategy', 'Primary Strategy', 'Strategy']);
  }

  function lpStrategy(lp) {
    return [
      firstValue(lp, ['Known / Potential Private Markets Appetite']),
      firstValue(lp, ['Mandate / Private Markets Appetite']),
      firstValue(lp, ['Commitment / co-invest focus']),
      firstValue(lp, ['Private capital allocation'])
    ].filter(Boolean).join('; ');
  }

  function gpGeography(gp) {
    return [
      firstValue(gp, ['Primary Markets']),
      firstValue(gp, ['APAC HQ / Key Office', 'APAC HQ / Offices (verify before outreach)']),
      firstValue(gp, ['HQ Country'])
    ].filter(Boolean).join('; ');
  }

  function lpGeography(lp) {
    return [
      firstValue(lp, ['Country / Region']),
      firstValue(lp, ['HQ / Location']),
      lpStrategy(lp)
    ].filter(Boolean).join('; ');
  }

  function taxonomyMatches(text, taxonomy) {
    const normalized = normalize(text);
    return Object.entries(taxonomy)
      .filter(([, terms]) => terms.some(term => {
        const t = normalize(term);
        return t && (` ${normalized} `).includes(` ${t} `);
      }))
      .map(([key]) => key);
  }

  function compareTaxonomies(aText, bText, taxonomy) {
    const a = taxonomyMatches(aText, taxonomy);
    const b = taxonomyMatches(bText, taxonomy);

    if (!a.length || !b.length) {
      return { score: 0, known: false, matches: [], note: '한쪽 또는 양쪽의 전략 정보가 부족합니다.' };
    }

    const matches = a.filter(key => b.includes(key));
    const score = matches.length
      ? Math.round((matches.length / Math.max(a.length, b.length)) * 100)
      : 0;

    return {
      score,
      known: true,
      matches,
      note: matches.length
        ? `공통 전략: ${matches.join(', ')}`
        : '기록된 전략 분류에서 직접적인 공통 항목을 찾지 못했습니다.'
    };
  }

  function compareGeography(gpText, lpText) {
    const gpRegions = taxonomyMatches(gpText, REGIONS);
    const lpRegions = taxonomyMatches(lpText, REGIONS);

    if (!gpRegions.length || !lpRegions.length) {
      return { score: 0, known: false, matches: [], note: '지역 정보가 충분하지 않습니다.' };
    }

    if (gpRegions.includes('global') || lpRegions.includes('global')) {
      return {
        score: 100,
        known: true,
        matches: ['global indication'],
        note: '한쪽 기록에 Global 투자 범위가 표시되어 있습니다. 실제 펀드 제한은 별도 확인해야 합니다.'
      };
    }

    const matches = gpRegions.filter(region => lpRegions.includes(region));
    return {
      score: matches.length ? 100 : 0,
      known: true,
      matches,
      note: matches.length
        ? `공통 지역 표시: ${matches.join(', ')}`
        : '기록된 지역 분류에서 공통 항목을 찾지 못했습니다.'
    };
  }

  function institutionProfile(lp) {
    const type = normalize(firstValue(lp, ['Institution Type', 'LP Type']));

    if (!type) {
      return { score: 0, known: false, note: 'LP 기관 유형이 기록되지 않았습니다.' };
    }

    if (/pension|sovereign|insurance|endowment|foundation|public fund|retirement/.test(type)) {
      return { score: 100, known: true, note: '장기 기관투자자 유형으로 기록되어 있습니다. 개별 위임은 확인이 필요합니다.' };
    }

    if (/asset manager|fund of funds|investment manager|family office/.test(type)) {
      return { score: 70, known: true, note: '투자 플랫폼 유형으로 기록되어 있습니다. 투자자 적격성은 별도 확인해야 합니다.' };
    }

    return { score: 40, known: true, note: '기관 유형은 기록되어 있으나 투자 적합성은 추가 검토가 필요합니다.' };
  }

  function profileCompleteness(gp, lp) {
    const gpFields = [
      gpStrategy(gp),
      gpGeography(gp),
      firstValue(gp, ['Source', 'Homepage', 'Website']),
      firstValue(gp, ['Source / Verification Note', 'Coverage / note'])
    ];
    const lpFields = [
      lpStrategy(lp),
      lpGeography(lp),
      firstValue(lp, ['Source', 'Homepage', 'Website']),
      firstValue(lp, ['Source / Verification Note', 'Coverage / note'])
    ];
    const populated = [...gpFields, ...lpFields].filter(Boolean).length;

    return {
      score: Math.round(populated / 8 * 100),
      known: true,
      note: `GP/LP 핵심 근거 필드 8개 중 ${populated}개 입력`
    };
  }

  function fundraisingStatus(gp) {
    const name = normalize(gpName(gp));
    const matches = readPipeline()
      .filter(row => normalize(row.gp || row.manager) === name)
      .sort((a, b) => String(b.updated || '').localeCompare(String(a.updated || '')));

    if (!matches.length) {
      return {
        score: 0,
        known: false,
        note: '연결된 Fundraising Pipeline 기록이 없습니다.'
      };
    }

    const row = matches[0];
    const stage = normalize(row.stage);
    let score = 35;

    if (/marketing|first close|fundraising ongoing/.test(stage)) score = 100;
    else if (/pre marketing/.test(stage)) score = 70;
    else if (/final close/.test(stage)) score = 60;
    else if (/completed|on hold|closed/.test(stage)) score = 10;

    return {
      score,
      known: true,
      note: `연결된 Fundraising 단계: ${row.stage || '미기록'}`
    };
  }

  function evaluatePair(gp, lp) {
    const components = [
      {
        key: 'strategy',
        label: '투자 전략 적합성',
        weight: 45,
        result: compareTaxonomies(gpStrategy(gp), lpStrategy(lp), STRATEGIES)
      },
      {
        key: 'geography',
        label: '지역 적합성',
        weight: 25,
        result: compareGeography(gpGeography(gp), lpGeography(lp))
      },
      {
        key: 'institution',
        label: 'LP 기관 유형',
        weight: 10,
        result: institutionProfile(lp)
      },
      {
        key: 'quality',
        label: '데이터 완성도',
        weight: 10,
        result: profileCompleteness(gp, lp)
      },
      {
        key: 'readiness',
        label: 'Fundraising 진행 단계',
        weight: 10,
        result: fundraisingStatus(gp)
      }
    ];

    const score = Math.round(components.reduce(
      (total, component) => total + component.result.score * component.weight / 100,
      0
    ));

    const knownWeight = components.reduce(
      (total, component) => total + (component.result.known ? component.weight : 0),
      0
    );

    const coverage = knownWeight >= 90
      ? '높음'
      : knownWeight >= 65
        ? '보통'
        : '낮음';

    return { score, components, knownWeight, coverage };
  }

  function injectStyles() {
    if ($('matching40Styles')) return;

    const style = document.createElement('style');
    style.id = 'matching40Styles';
    style.textContent = `
      #matching40Panel .m40-controls{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:11px;margin:14px 0}
      #matching40Panel .m40-controls label{display:block;font-size:11px;font-weight:800;color:#526579;margin-bottom:5px}
      #matching40Panel .m40-controls select,#matching40Panel .m40-controls input{width:100%;min-width:0;padding:10px;border:1px solid #cbd5df;border-radius:8px;background:#fff;color:#1c2d3d}
      #matching40Panel .m40-actions{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}
      #matching40Panel .m40-btn{border:1px solid #cbd5df;border-radius:8px;padding:8px 12px;background:#fff;color:#17334d;font-weight:700;cursor:pointer}
      #matching40Panel .m40-btn.primary{background:#17334d;color:#fff}
      #matching40Panel .m40-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:14px 0}
      #matching40Panel .m40-card{border:1px solid #dce4eb;border-radius:10px;padding:13px;min-width:0;background:#fff}
      #matching40Panel .m40-card h3{margin:0 0 10px;color:#17334d;font-size:15px}
      #matching40Panel .m40-note{font-size:12px;line-height:1.55;color:#64748b}
      #matching40Panel .m40-table{width:100%;min-width:900px;border-collapse:collapse}
      #matching40Panel .m40-table th{background:#17334d;color:#fff;padding:10px;text-align:left;font-size:12px}
      #matching40Panel .m40-table td{padding:10px;border-bottom:1px solid #e7edf2;font-size:12px;vertical-align:top}
      #matching40Panel .m40-table tbody tr{cursor:pointer}
      #matching40Panel .m40-table tbody tr:hover{background:#eef6f7}
      #matching40Panel .m40-score{font-size:19px;font-weight:850;color:#17334d}
      #matching40Panel .m40-track{height:7px;min-width:75px;background:#edf2f6;border-radius:9px;overflow:hidden;margin-top:4px}
      #matching40Panel .m40-track span{display:block;height:100%;background:#137b78}
      #matching40Panel .m40-breakdown{display:grid;grid-template-columns:1fr 2fr 42px;gap:9px;align-items:center;margin:9px 0;font-size:12px}
      #matching40Panel .m40-pill{display:inline-block;padding:3px 7px;border-radius:99px;background:#e8f3f4;color:#245b61;font-size:11px}
      #matching40Panel .m40-summary-row{display:flex;justify-content:space-between;gap:10px;padding:8px 0;border-bottom:1px solid #e7edf2;font-size:12px}
      #matching40Panel .m40-detail-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
      #matching40Panel .m40-detail-grid div{padding:9px;border-radius:8px;background:#f5f8fa;font-size:12px;overflow-wrap:anywhere}
      #matching40Panel .m40-detail-grid b{display:block;color:#17334d;margin-bottom:4px}
      @media(max-width:800px){#matching40Panel .m40-controls{grid-template-columns:1fr 1fr}#matching40Panel .m40-grid{grid-template-columns:1fr}}
      @media(max-width:560px){#matching40Panel .m40-controls,#matching40Panel .m40-detail-grid{grid-template-columns:1fr}}
    `;
    document.head.appendChild(style);
  }

  let results = [];

  function buildPanel() {
    const matchView = $('matchView');
    if (!matchView || $('matching40Panel')) return;

    const panel = document.createElement('div');
    panel.className = 'panel';
    panel.id = 'matching40Panel';
    panel.innerHTML = `
      <h2>GP–LP Matching Intelligence 4.0</h2>
      <p class="sub">기존 GP 98개 및 한국 LP 50개 데이터베이스를 이용해 후보를 자동 평가하고 우선순위별로 정렬합니다.</p>

      <div class="m40-controls">
        <div>
          <label for="m40Direction">매칭 방향</label>
          <select id="m40Direction">
            <option value="gp">GP 선택 → 적합 LP 찾기</option>
            <option value="lp">LP 선택 → 적합 GP 찾기</option>
          </select>
        </div>
        <div>
          <label for="m40Primary">기준 GP / LP</label>
          <select id="m40Primary"></select>
        </div>
        <div>
          <label for="m40Filter">후보 검색</label>
          <input id="m40Filter" type="search" placeholder="이름, 전략, 지역 검색">
        </div>
      </div>

      <div class="m40-actions">
        <button type="button" class="m40-btn primary" id="m40Analyze">매칭 분석 실행</button>
        <button type="button" class="m40-btn" id="m40Export">결과 CSV 다운로드</button>
      </div>

      <div class="m40-grid">
        <div class="m40-card">
          <h3 id="m40TopTitle">상위 매칭 후보</h3>
          <div id="m40TopCandidates" class="m40-note">기준 GP 또는 LP를 선택하면 자동 분석합니다.</div>
        </div>
        <div class="m40-card">
          <h3>평가 가중치</h3>
          <div class="m40-summary-row"><span>투자 전략 적합성</span><b>45%</b></div>
          <div class="m40-summary-row"><span>지역 적합성</span><b>25%</b></div>
          <div class="m40-summary-row"><span>LP 기관 유형</span><b>10%</b></div>
          <div class="m40-summary-row"><span>데이터 완성도</span><b>10%</b></div>
          <div class="m40-summary-row"><span>Fundraising 진행 단계</span><b>10%</b></div>
          <p class="m40-note">누락된 정보에는 긍정 점수를 부여하지 않습니다. 점수는 후보 발굴용 지표이며 투자 가능성이나 LP의 투자 의사를 의미하지 않습니다.</p>
        </div>
      </div>

      <div class="m40-card">
        <div class="m40-actions" style="justify-content:space-between;align-items:center">
          <h3 id="m40ResultsTitle" style="margin:0">매칭 후보 순위</h3>
          <span id="m40ResultCount" class="m40-note"></span>
        </div>
        <div class="table-wrap">
          <table class="m40-table">
            <thead>
              <tr>
                <th>순위</th><th>후보</th><th>점수</th><th>전략 적합성</th><th>지역 적합성</th><th>데이터 범위</th>
              </tr>
            </thead>
            <tbody id="m40ResultRows">
              <tr><td colspan="6">매칭 분석을 실행해 주세요.</td></tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="m40-card" id="m40CandidateDetail" style="margin-top:12px">
        <h3>후보별 평가 상세</h3>
        <p class="m40-note">결과 표의 후보를 클릭하면 평가 항목별 점수와 근거를 확인할 수 있습니다.</p>
      </div>

      <p class="m40-note" style="margin-top:12px">
        주의: 이 분석은 투자 권유, 투자 확약, LP의 투자 의사 또는 현재 위임계약의 증거가 아닙니다.
        실제 접촉 전에는 최신 투자 위임, 투자 가능 금액, 연간 투자 페이스, 미집행 약정,
        펀드 구조 및 빈티지 제한, 지역·통화 제한, 기존 GP 관계, 의사결정자와 IC 일정을 확인해야 합니다.
      </p>
    `;
    matchView.appendChild(panel);
  }

  function populatePrimary() {
    const direction = $('m40Direction').value;
    const select = $('m40Primary');
    const prior = select.value;
    const records = direction === 'gp' ? DATA.gps : DATA.lps;
    const label = direction === 'gp' ? gpName : lpName;

    select.innerHTML = records.map((record, index) =>
      `<option value="${index}">${escapeHTML(label(record) || `Unnamed ${index + 1}`)}</option>`
    ).join('');

    if (prior && Number(prior) < records.length) select.value = prior;
  }

  function selectedPrimary() {
    const direction = $('m40Direction').value;
    const records = direction === 'gp' ? DATA.gps : DATA.lps;
    return records[Number($('m40Primary').value)] || records[0];
  }

  function renderAnalysis() {
    if (!window.DATA && typeof DATA === 'undefined') return;

    const direction = $('m40Direction').value;
    const primary = selectedPrimary();
    if (!primary) return;

    const candidates = direction === 'gp' ? DATA.lps : DATA.gps;
    const query = normalize($('m40Filter').value);

    results = candidates.map(candidate => {
      const gp = direction === 'gp' ? primary : candidate;
      const lp = direction === 'gp' ? candidate : primary;
      return { candidate, gp, lp, assessment: evaluatePair(gp, lp) };
    }).filter(item => {
      if (!query) return true;
      const record = item.candidate;
      const searchable = direction === 'gp'
        ? [lpName(record), firstValue(record, ['LP Name (KR)', 'Institution Type', 'LP Type']), lpStrategy(record), lpGeography(record)].join(' ')
        : [gpName(record), gpStrategy(record), gpGeography(record)].join(' ');
      return normalize(searchable).includes(query);
    }).sort((a, b) => b.assessment.score - a.assessment.score);

    const primaryLabel = direction === 'gp' ? gpName(primary) : lpName(primary);
    $('m40TopTitle').textContent = direction === 'gp'
      ? `${primaryLabel} 기준 상위 LP 후보`
      : `${primaryLabel} 기준 상위 GP 후보`;

    $('m40ResultsTitle').textContent = direction === 'gp'
      ? '한국 LP 매칭 후보 순위'
      : 'GP 매칭 후보 순위';

    $('m40ResultCount').textContent = `${results.length}개 후보 평가`;

    $('m40TopCandidates').innerHTML = results.length
      ? results.slice(0, 5).map((item, index) => {
          const name = direction === 'gp' ? lpName(item.candidate) : gpName(item.candidate);
          return `<div class="m40-summary-row"><span>${index + 1}. ${escapeHTML(name)}</span><b>${item.assessment.score}/100</b></div>`;
        }).join('')
      : '검색 조건에 맞는 후보가 없습니다.';

    $('m40ResultRows').innerHTML = results.map((item, index) => {
      const assessment = item.assessment;
      const name = direction === 'gp' ? lpName(item.candidate) : gpName(item.candidate);
      const strategy = assessment.components[0].result;
      const geography = assessment.components[1].result;
      return `
        <tr data-m40-index="${index}">
          <td>${index + 1}</td>
          <td><b>${escapeHTML(name)}</b><br><span class="m40-note">${escapeHTML(direction === 'gp'
            ? firstValue(item.candidate, ['Institution Type', 'LP Type'])
            : firstValue(item.candidate, ['HQ Country', 'HQ City']))}</span></td>
          <td><span class="m40-score">${assessment.score}</span>/100
            <div class="m40-track"><span style="width:${assessment.score}%"></span></div>
          </td>
          <td>${strategy.score}/100<br><span class="m40-note">${escapeHTML(strategy.matches.join(', ') || '공통 전략 미확인')}</span></td>
          <td>${geography.score}/100<br><span class="m40-note">${escapeHTML(geography.matches.join(', ') || '공통 지역 미확인')}</span></td>
          <td><span class="m40-pill">${assessment.coverage}</span></td>
        </tr>
      `;
    }).join('') || '<tr><td colspan="6">후보가 없습니다.</td></tr>';

    $('m40CandidateDetail').innerHTML = `
      <h3>후보별 평가 상세</h3>
      <p class="m40-note">결과 표에서 후보를 선택해 평가 근거를 확인하세요.</p>
    `;
  }

  function showCandidateDetail(index) {
    const item = results[index];
    if (!item) return;

    const assessment = item.assessment;
    const direction = $('m40Direction').value;
    const name = direction === 'gp' ? lpName(item.candidate) : gpName(item.candidate);

    const breakdown = assessment.components.map(component => `
      <div class="m40-breakdown">
        <span>${escapeHTML(component.label)} (${component.weight}%)</span>
        <div class="m40-track"><span style="width:${component.result.score}%"></span></div>
        <b>${component.result.score}</b>
      </div>
      <p class="m40-note">${escapeHTML(component.result.note)}</p>
    `).join('');

    const gpSource = firstValue(item.gp, ['Source', 'Homepage', 'Website']);
    const lpSource = firstValue(item.lp, ['Source', 'Source / Contact Page', 'Homepage']);

    $('m40CandidateDetail').innerHTML = `
      <h3>${escapeHTML(name)} · ${assessment.score}/100</h3>
      <p class="m40-note">데이터 범위: ${assessment.coverage} (${assessment.knownWeight}%의 가중치 항목에 정보 존재)</p>
      ${breakdown}
      <div class="m40-detail-grid">
        <div><b>GP 전략</b>${escapeHTML(gpStrategy(item.gp) || '미기록')}</div>
        <div><b>GP 지역</b>${escapeHTML(gpGeography(item.gp) || '미기록')}</div>
        <div><b>LP 투자 성향</b>${escapeHTML(lpStrategy(item.lp) || '미기록')}</div>
        <div><b>LP 기관 유형</b>${escapeHTML(firstValue(item.lp, ['Institution Type', 'LP Type']) || '미기록')}</div>
        <div><b>LP AUM</b>${escapeHTML(firstValue(item.lp, ['Total AUM / FUM', 'Institutional AUM', 'AUM (USD)']) || '미기록')}</div>
        <div><b>GP 출처</b>${gpSource ? `<a href="${escapeHTML(gpSource)}" target="_blank" rel="noopener noreferrer">기록된 출처 열기</a>` : '미기록'}</div>
        <div><b>LP 출처</b>${lpSource ? `<a href="${escapeHTML(lpSource)}" target="_blank" rel="noopener noreferrer">기록된 출처 열기</a>` : '미기록'}</div>
      </div>
      <p class="m40-note">실제 투자 위임, 티켓 사이즈, 투자 페이스, 미집행 약정, 투자 제한, 의사결정자 및 최신 출처를 별도로 확인해야 합니다.</p>
    `;
  }

  function exportCSV() {
    if (!results.length) {
      alert('먼저 매칭 분석을 실행해 주세요.');
      return;
    }

    const direction = $('m40Direction').value;
    const primary = selectedPrimary();
    const primaryLabel = direction === 'gp' ? gpName(primary) : lpName(primary);
    const headers = [
      'Rank', 'Primary Entity', 'Candidate', 'Total Score',
      'Strategy Score', 'Geography Score', 'Institution Profile Score',
      'Data Quality Score', 'Fundraising Readiness Score', 'Data Coverage'
    ];

    const lines = [headers.join(',')];

    results.forEach((item, index) => {
      const assessment = item.assessment;
      const candidateLabel = direction === 'gp' ? lpName(item.candidate) : gpName(item.candidate);
      const values = [
        index + 1,
        primaryLabel,
        candidateLabel,
        assessment.score,
        ...assessment.components.map(component => component.result.score),
        assessment.coverage
      ];
      lines.push(values.map(value => `"${String(value ?? '').replace(/"/g, '""')}"`).join(','));
    });

    const blob = new Blob(['\ufeff' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'Daishin_GP_LP_Matching_4_0.csv';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function initialize() {
    if (typeof DATA === 'undefined' || !DATA || !Array.isArray(DATA.gps) || !Array.isArray(DATA.lps)) {
      console.error('[GP-LP Matching 4.0] Existing DATA.gps / DATA.lps was not found. Check script order in index.html.');
      return;
    }

    const matchView = $('matchView');
    if (!matchView) {
      console.error('[GP-LP Matching 4.0] #matchView was not found.');
      return;
    }

    injectStyles();
    buildPanel();
    populatePrimary();

    $('m40Direction').addEventListener('change', () => {
      populatePrimary();
      renderAnalysis();
    });
    $('m40Primary').addEventListener('change', renderAnalysis);
    $('m40Filter').addEventListener('input', renderAnalysis);
    $('m40Analyze').addEventListener('click', renderAnalysis);
    $('m40Export').addEventListener('click', exportCSV);
    $('m40ResultRows').addEventListener('click', event => {
      const row = event.target.closest('[data-m40-index]');
      if (row) showCandidateDetail(Number(row.dataset.m40Index));
    });

    renderAnalysis();
    console.info(`[GP-LP Matching ${VERSION}] Initialized with ${DATA.gps.length} GPs and ${DATA.lps.length} LPs.`);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initialize, { once: true });
  } else {
    initialize();
  }
})();
