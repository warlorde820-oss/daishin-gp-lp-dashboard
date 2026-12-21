/* ============================================================
   DAISHIN GP-LP MATCHING INTELLIGENCE 4.1.1
   Independent module.
   - Explicit analysis button only
   - Bilingual GP-LP Matching and PA CRM interface
   - Preserves DATA.gps / DATA.lps and pipeline storage
   ============================================================ */
(() => {
  'use strict';

  const VERSION = '4.1.2';
  const PIPELINE_KEY = 'daishin_gp_fundraising_pipeline_v203';
  const $ = id => document.getElementById(id);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
  const norm = value => String(value ?? '').toLowerCase()
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9+.#-]+/g, ' ').trim();

  const get = (row, keys) => {
    for (const key of keys) {
      const value = row && row[key];
      if (value !== undefined && value !== null && String(value).trim() !== '') return String(value).trim();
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

  const gpName = gp => get(gp, ['GP Name', 'Manager', 'Name']);
  const lpName = lp => get(lp, ['LP Name (EN)', 'LP Name', 'Institution Name']);

  // Display names follow the selected UI language. Original DATA values remain untouched.
  const GP_NAME_KO = {
    'KKR': 'KKR',
    'EQT': 'EQT',
    'Blackstone': '블랙스톤',
    'Thoma Bravo': '토마 브라보',
    'TPG': 'TPG',
    'CVC Capital Partners': 'CVC 캐피털 파트너스',
    'Hg': 'Hg',
    'Hellman & Friedman': '헬먼 앤 프리드먼',
    'Clayton Dubilier & Rice': '클레이턴 듀빌리어 앤 라이스',
    'Insight Partners': '인사이트 파트너스',
    'Advent International': '어드벤트 인터내셔널',
    'Apollo Global Management': '아폴로 글로벌 매니지먼트',
    'Ares Management': '아레스 매니지먼트',
    'Brookfield Asset Management': '브룩필드 자산운용',
    'The Carlyle Group': '칼라일 그룹',
    'Bain Capital': '베인캐피탈',
    'Warburg Pincus': '워버그 핀커스',
    'General Atlantic': '제너럴 애틀랜틱',
    'Silver Lake': '실버레이크',
    'Vista Equity Partners': '비스타 에쿼티 파트너스',
    'Partners Group': '파트너스 그룹',
    'Ardian': '아디안',
    'PAG': 'PAG',
    'MBK Partners': 'MBK파트너스',
    'Hillhouse Investment': '힐하우스 인베스트먼트',
    'Macquarie Asset Management': '맥쿼리자산운용',
    'IFM Investors': 'IFM 인베스터스',
    'HarbourVest Partners': '하버베스트 파트너스',
    'Goldman Sachs Asset Management': '골드만삭스 자산운용',
    'BlackRock Private Markets': '블랙록 프라이빗 마켓츠',
    'Oaktree Capital Management': '오크트리 캐피털 매니지먼트',
    'Permira': '퍼미라',
    'Cinven': '신벤',
    'Apax Partners': '아팍스 파트너스',
    'Bridgepoint': '브리지포인트',
    'Eurazeo': '유라제오',
    'PAI Partners': 'PAI 파트너스',
    'Stonepeak': '스톤피크',
    'DigitalBridge': '디지털브리지',
    'AustralianSuper': '오스트레일리안슈퍼',
    'Affinity Equity Partners': '어피니티 에쿼티 파트너스',
    'CITIC Capital': 'CITIC 캐피털',
    'FountainVest Partners': '파운틴베스트 파트너스',
    'Boyu Capital': '보위 캐피털',
    'Gaw Capital Partners': 'Gaw 캐피털 파트너스',
    'CapitaLand Investment': '캐피타랜드 인베스트먼트'
  };

  const isKorean = () => document.documentElement.lang === 'ko';
  const gpDisplayName = gp => {
    const name = gpName(gp);
    if (!isKorean() || !name) return name;
    return get(gp, ['GP Name (KR)', 'Manager (KR)', 'Name (KR)']) || GP_NAME_KO[name] || (typeof GP_KR_NAMES !== 'undefined' ? GP_KR_NAMES[name] : '') || name;
  };
  const lpDisplayName = lp => {
    const name = lpName(lp);
    if (!isKorean() || !name) return name;
    return get(lp, ['LP Name (KR)', 'Institution Name (KR)']) || name;
  };
  const displayEntityName = (row, type) => type === 'gp' ? gpDisplayName(row) : lpDisplayName(row);

  const gpStrategy = gp => get(gp, [
    'Primary Strategies', 'GP Type / Strategy', 'Primary Strategy', 'Strategy'
  ]);

  const lpStrategy = lp => [
    get(lp, ['Known / Potential Private Markets Appetite']),
    get(lp, ['Mandate / Private Markets Appetite']),
    get(lp, ['Commitment / co-invest focus']),
    get(lp, ['Private capital allocation'])
  ].filter(Boolean).join('; ');

  const gpGeo = gp => [
    get(gp, ['Primary Markets']),
    get(gp, ['APAC HQ / Offices (verify before outreach)', 'APAC HQ / Key Office']),
    get(gp, ['HQ Country'])
  ].filter(Boolean).join('; ');

  const lpGeo = lp => [
    get(lp, ['Country / Region']),
    get(lp, ['HQ / Location'])
  ].filter(Boolean).join('; ');

  function taxonomy(text, map) {
    const value = norm(text);
    return Object.entries(map).filter(([, terms]) =>
      terms.some(term => (` ${value} `).includes(` ${norm(term)} `))
    ).map(([key]) => key);
  }

  function compareStrategy(gp, lp) {
    const a = taxonomy(gpStrategy(gp), STRATEGIES);
    const b = taxonomy(lpStrategy(lp), STRATEGIES);

    if (!a.length || !b.length) return {
      score: 0,
      known: false,
      matches: [],
      note: 'GP 또는 LP의 투자 전략 데이터가 없어 점수를 부여하지 않았습니다.'
    };

    const matches = a.filter(item => b.includes(item));

    return {
      score: matches.length
        ? Math.round(matches.length / Math.max(a.length, b.length) * 100)
        : 0,
      known: true,
      matches,
      note: matches.length
        ? `공통 전략 분류: ${matches.join(', ')}`
        : '기록된 전략 분류에 공통 항목이 없습니다.'
    };
  }

  function compareGeography(gp, lp) {
    const a = taxonomy(gpGeo(gp), REGIONS);
    const b = taxonomy(lpGeo(lp), REGIONS);

    if (!a.length || !b.length) return {
      score: 0,
      known: false,
      matches: [],
      note: 'GP 또는 LP의 소재지·투자 지역 정보가 부족합니다.'
    };

    if (a.includes('global') && b.includes('global')) return {
      score: 100,
      known: true,
      matches: ['global'],
      note: '양측 모두 Global 범위가 기록되어 있습니다. 개별 펀드 제한은 별도 확인해야 합니다.'
    };

    if (a.includes('global') || b.includes('global')) return {
      score: 75,
      known: true,
      matches: ['global overlap'],
      note: '한쪽이 Global로 기록되어 있습니다. 실제 국가별 제한을 확인해야 합니다.'
    };

    const matches = a.filter(item => b.includes(item));

    return {
      score: matches.length
        ? Math.round(matches.length / Math.max(a.length, b.length) * 100)
        : 0,
      known: true,
      matches,
      note: matches.length
        ? `공통 지역 분류: ${matches.join(', ')}`
        : '기록된 지역 분류에 공통 항목이 없습니다.'
    };
  }

  function institutionFit(lp) {
    const type = norm(get(lp, ['Institution Type', 'LP Type']));

    if (!type) return {
      score: 0, known: false, note: 'LP 기관 유형 미기록'
    };

    if (/public pension|pension fund|retirement|sovereign wealth|sovereign fund/.test(type))
      return { score: 100, known: true, note: '연기금·국부펀드 유형. 실제 위임과 사모시장 배분 확인 필요' };

    if (/insurance|life insurer|non life insurer/.test(type))
      return { score: 90, known: true, note: '보험사 유형. 자산군 한도와 규제 제약 확인 필요' };

    if (/endowment|foundation|university/.test(type))
      return { score: 85, known: true, note: '기금·재단 유형. 투자정책 및 사모시장 배분 확인 필요' };

    if (/mutual aid|credit union|cooperative|financial cooperative/.test(type))
      return { score: 75, known: true, note: '공제회·협동조합 계열. 자체 투자권한과 위탁 가능 여부 확인 필요' };

    if (/asset manager|fund of funds|investment manager|family office/.test(type))
      return { score: 65, known: true, note: '운용 플랫폼·패밀리오피스 유형. 자기계정 투자 여부 확인 필요' };

    if (/bank|commercial bank/.test(type))
      return { score: 55, known: true, note: '은행 유형. 규제·자본·투자 목적에 따른 적격성 확인 필요' };

    return {
      score: 35,
      known: true,
      note: '기관 유형은 확인되나 LP 역할 및 투자 적합성 추가 검토 필요'
    };
  }

  function dataQuality(gp, lp) {
    const fields = [
      ['GP 전략', gpStrategy(gp)],
      ['GP 지역', gpGeo(gp)],
      ['GP 공식 홈페이지', get(gp, ['Homepage', 'Website', 'Source'])],
      ['GP 출처·검증 메모', get(gp, ['Source / Verification Note', 'Coverage / note'])],
      ['LP 사모시장 투자 성향', lpStrategy(lp)],
      ['LP 소재지', get(lp, ['HQ / Location', 'Country / Region'])],
      ['LP 공식 홈페이지', get(lp, ['Homepage', 'Website', 'Source'])],
      ['LP 출처·검증 메모', get(lp, ['Source / Verification Note', 'Coverage / note'])]
    ];

    const present = fields.filter(([, value]) => Boolean(String(value || '').trim()));
    const missing = fields.filter(([, value]) => !String(value || '').trim()).map(([label]) => label);

    return {
      score: Math.round(present.length / fields.length * 100),
      known: true,
      note: `핵심 필드 ${present.length}/8 입력${missing.length ? `; 누락: ${missing.join(', ')}` : '; 누락 없음'}`
    };
  }

  function readPipeline() {
    try {
      const data = JSON.parse(localStorage.getItem(PIPELINE_KEY) || '[]');
      return Array.isArray(data) ? data : [];
    } catch (error) {
      console.warn(`[GP-LP Matching ${VERSION}] Pipeline JSON read failed`, error);
      return [];
    }
  }

  function fundraisingReadiness(gp) {
    const name = norm(gpName(gp));

    if (!name) return {
      score: 0,
      known: false,
      note: 'GP 이름이 없어 파이프라인 연결 불가'
    };

    const matches = readPipeline().filter(row =>
      norm(row.gp || row.manager || row.gpName) === name
    ).sort((a, b) =>
      String(b.updated || b.lastUpdated || '').localeCompare(
        String(a.updated || a.lastUpdated || '')
      )
    );

    if (!matches.length) return {
      score: 0,
      known: false,
      note: '동일 GP명 파이프라인 기록 없음. 유사 명칭은 오연결 방지를 위해 자동 매칭하지 않음'
    };

    const row = matches[0];
    const stage = norm(row.stage);
    let score = 35;

    if (/fundraising completed|completed|closed/.test(stage)) score = 20;
    else if (/final close/.test(stage)) score = 55;
    else if (/fundraising ongoing|first close/.test(stage)) score = 100;
    else if (/^marketing$/.test(stage)) score = 90;
    else if (/pre marketing/.test(stage)) score = 70;
    else if (/on hold/.test(stage)) score = 15;

    return {
      score,
      known: true,
      note: `동일 GP명 파이프라인 단계: ${row.stage || '미기록'}; 현재 위임·펀드 모집 여부는 별도 검증 필요`
    };
  }

  function evaluate(gp, lp) {
    const parts = [
      { key: 'strategy', label: '투자 전략 적합성', weight: 40, result: compareStrategy(gp, lp) },
      { key: 'geography', label: '지역 적합성', weight: 20, result: compareGeography(gp, lp) },
      { key: 'institution', label: 'LP 기관 유형', weight: 10, result: institutionFit(lp) },
      { key: 'quality', label: '데이터 완성도', weight: 15, result: dataQuality(gp, lp) },
      { key: 'readiness', label: 'Fundraising 진행 단계', weight: 15, result: fundraisingReadiness(gp) }
    ];

    const score = Math.round(
      parts.reduce((sum, part) => sum + part.result.score * part.weight / 100, 0)
    );

    const knownWeight = parts.reduce(
      (sum, part) => sum + (part.result.known ? part.weight : 0), 0
    );

    return {
      score,
      parts,
      knownWeight,
      coverage: knownWeight >= 85 ? '높음' : knownWeight >= 60 ? '보통' : '낮음'
    };
  }

  let results = [];
  let primaryRecord = null;
  let direction = 'gp';

  function styles() {
    if ($('matching41Styles')) return;

    const style = document.createElement('style');
    style.id = 'matching41Styles';
    style.textContent = `
      #matching40Panel .m41-controls{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:11px;margin:14px 0}
      #matching40Panel .m41-controls label{display:block;font-size:11px;font-weight:800;color:#526579;margin-bottom:5px}
      #matching40Panel .m41-controls select,#matching40Panel .m41-controls input{width:100%;min-width:0;padding:10px;border:1px solid #cbd5df;border-radius:8px;background:#fff;color:#1c2d3d}
      #matching40Panel .m41-actions{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}
      #matching40Panel .m41-btn{border:1px solid #cbd5df;border-radius:8px;padding:8px 12px;background:#fff;color:#17334d;font-weight:700;cursor:pointer}
      #matching40Panel .m41-btn.primary{background:#17334d;color:#fff}
      #matching40Panel .m41-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:14px 0}
      #matching40Panel .m41-card{border:1px solid #dce4eb;border-radius:10px;padding:13px;min-width:0;background:#fff}
      #matching40Panel .m41-card h3{margin:0 0 10px;color:#17334d;font-size:15px}
      #matching40Panel .m41-note{font-size:12px;line-height:1.55;color:#64748b}
      #matching40Panel .m41-table{width:100%;min-width:920px;border-collapse:collapse}
      #matching40Panel .m41-table th{background:#17334d;color:#fff;padding:10px;text-align:left;font-size:12px}
      #matching40Panel .m41-table td{padding:10px;border-bottom:1px solid #e7edf2;font-size:12px;vertical-align:top}
      #matching40Panel .m41-table tbody tr{cursor:pointer}
      #matching40Panel .m41-table tbody tr:hover{background:#eef6f7}
      #matching40Panel .m41-score{font-size:19px;font-weight:850;color:#17334d}
      #matching40Panel .m41-track{height:7px;min-width:75px;background:#edf2f6;border-radius:9px;overflow:hidden;margin-top:4px}
      #matching40Panel .m41-track span{display:block;height:100%;background:#137b78}
      #matching40Panel .m41-row{display:flex;justify-content:space-between;gap:10px;padding:8px 0;border-bottom:1px solid #e7edf2;font-size:12px}
      #matching40Panel .m41-breakdown{display:grid;grid-template-columns:190px 1fr 42px;gap:9px;align-items:center;margin:9px 0;font-size:12px}
      #matching40Panel .m41-pill{display:inline-block;padding:3px 7px;border-radius:99px;background:#e8f3f4;color:#245b61;font-size:11px}
      #matching40Panel .m41-detail{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
      #matching40Panel .m41-detail div{padding:9px;border-radius:8px;background:#f5f8fa;font-size:12px;overflow-wrap:anywhere}
      #matching40Panel .m41-detail b{display:block;color:#17334d;margin-bottom:4px}
      @media(max-width:800px){#matching40Panel .m41-controls,#matching40Panel .m41-grid{grid-template-columns:1fr 1fr}}
      @media(max-width:560px){#matching40Panel .m41-controls,#matching40Panel .m41-grid,#matching40Panel .m41-detail{grid-template-columns:1fr}}
    `;

    document.head.appendChild(style);
  }

  function panel() {
    const view = $('matchView');
    if (!view || $('matching40Panel')) return;

    const box = document.createElement('div');
    box.className = 'panel';
    box.id = 'matching40Panel';

    box.innerHTML = `
      <h2>GP–LP Matching Intelligence 4.1</h2>
      <p class="sub">GP·LP 디렉터리와 Fundraising Pipeline을 결합한 후보 선별. 평가 점수와 데이터 범위, 산출 근거를 함께 제공합니다.</p>
      <div class="m41-controls">
        <div><label for="m41Direction">매칭 방향</label><select id="m41Direction">
          <option value="gp">GP 선택 → 적합 LP 찾기</option>
          <option value="lp">LP 선택 → 적합 GP 찾기</option>
        </select></div>
        <div><label for="m41Primary">기준 GP / LP</label><select id="m41Primary"></select></div>
        <div><label for="m41Filter">후보 검색</label><input id="m41Filter" type="search" placeholder="이름, 전략, 지역 검색"></div>
      </div>
      <div class="m41-actions">
        <button type="button" class="m41-btn primary" id="m41Analyze">매칭 분석 실행</button>
        <button type="button" class="m41-btn" id="m41Export">결과 CSV 다운로드</button>
      </div>
      <div class="m41-grid">
        <div class="m41-card">
          <h3 id="m41TopTitle">상위 매칭 후보</h3>
          <div id="m41Top" class="m41-note">기준 기관을 선택하면 분석 결과가 표시됩니다.</div>
        </div>
        <div class="m41-card">
          <h3>평가 가중치</h3>
          <div class="m41-row"><span>투자 전략 적합성</span><b>40%</b></div>
          <div class="m41-row"><span>지역 적합성</span><b>20%</b></div>
          <div class="m41-row"><span>LP 기관 유형</span><b>10%</b></div>
          <div class="m41-row"><span>데이터 완성도</span><b>15%</b></div>
          <div class="m41-row"><span>Fundraising 진행 단계</span><b>15%</b></div>
          <p class="m41-note">미확인 항목은 0점이며 데이터 범위에 별도 반영됩니다. 높은 점수는 투자 가능성이나 LP의 투자 의사를 의미하지 않습니다.</p>
        </div>
      </div>
      <div class="m41-card">
        <div class="m41-actions" style="justify-content:space-between;align-items:center">
          <h3 id="m41ResultsTitle" style="margin:0">매칭 후보 순위</h3>
          <span id="m41Count" class="m41-note"></span>
        </div>
        <div class="table-wrap">
          <table class="m41-table">
            <thead><tr>
              <th>순위</th><th>후보</th><th>총점</th><th>전략</th>
              <th>지역</th><th>기관 유형</th><th>데이터 범위</th>
            </tr></thead>
            <tbody id="m41Rows">
              <tr><td colspan="7">분석 결과를 불러오는 중입니다.</td></tr>
            </tbody>
          </table>
        </div>
      </div>
      <div class="m41-card" id="m41Detail" style="margin-top:12px">
        <h3>후보별 평가 상세</h3>
        <p class="m41-note">결과 표의 후보를 선택하면 점수와 산출 근거를 확인할 수 있습니다.</p>
      </div>
      <p class="m41-note" style="margin-top:12px">
        실제 접촉 전에는 최신 투자 위임, 목표 티켓, 연간 투자 페이스, 미집행 약정,
        펀드 구조·빈티지, 지역·통화 제한, 기존 GP 관계, 의사결정자 및 IC 일정을 확인해야 합니다.
      </p>
    `;

    view.appendChild(box);
  }

  function populate() {
    direction = $('m41Direction').value;

    const records = direction === 'gp' ? DATA.gps : DATA.lps;
    const label = direction === 'gp' ? gpDisplayName : lpDisplayName;
    const prior = $('m41Primary').value;

    $('m41Primary').innerHTML = records.map((row, i) =>
      `<option value="${i}">${esc(label(row) || `Unnamed ${i + 1}`)}</option>`
    ).join('');

    if (prior && Number(prior) < records.length) {
      $('m41Primary').value = prior;
    }
  }

  function selected() {
    const records = direction === 'gp' ? DATA.gps : DATA.lps;
    return records[Number($('m41Primary').value)] || records[0];
  }

  // Clear old results when inputs change.
  // Scoring is performed only by the explicit analysis button.
  function resetResults() {
    results = [];
    primaryRecord = null;

    const kr = document.documentElement.lang === 'ko';

    $('m41Top').textContent = kr
      ? '매칭 분석 실행 버튼을 눌러 후보를 평가하세요.'
      : 'Click Run Matching Analysis to evaluate candidates.';

    $('m41Rows').innerHTML = '<tr><td colspan="7">' +
      (kr
        ? '분석 대기 중입니다. 매칭 분석 실행 버튼을 누르세요.'
        : 'Analysis pending. Click Run Matching Analysis.') +
      '</td></tr>';

    $('m41Count').textContent = '';

    $('m41Detail').innerHTML = '<h3>' +
      (kr ? '후보별 평가 상세' : 'Candidate Assessment Details') +
      '</h3><p class="m41-note">' +
      (kr
        ? '분석 후 후보 행을 선택하면 점수와 산출 근거를 확인할 수 있습니다.'
        : 'After analysis, select a candidate row to review its score and rationale.') +
      '</p>';
  }

  function analyze() {
    direction = $('m41Direction').value;
    primaryRecord = selected();

    if (!primaryRecord) return;

    const candidates = direction === 'gp' ? DATA.lps : DATA.gps;
    const query = norm($('m41Filter').value);

    results = candidates.map(candidate => {
      const gp = direction === 'gp' ? primaryRecord : candidate;
      const lp = direction === 'gp' ? candidate : primaryRecord;

      return {
        candidate,
        gp,
        lp,
        assessment: evaluate(gp, lp)
      };
    }).filter(item => {
      if (!query) return true;

      const record = item.candidate;
      const text = direction === 'gp'
        ? [
            lpName(record),
            lpDisplayName(record),
            get(record, ['LP Name (KR)', 'Institution Type']),
            lpStrategy(record),
            lpGeo(record)
          ].join(' ')
        : [
            gpName(record),
            gpDisplayName(record),
            gpStrategy(record),
            gpGeo(record)
          ].join(' ');

      return norm(text).includes(query);
    }).sort((a, b) =>
      b.assessment.score - a.assessment.score ||
      b.assessment.knownWeight - a.assessment.knownWeight
    );

    const kr = document.documentElement.lang === 'ko';
    const mainName = direction === 'gp' ? gpDisplayName(primaryRecord) : lpDisplayName(primaryRecord);
    const candidateType = direction === 'gp' ? 'LP' : 'GP';

    $('m41TopTitle').textContent = kr
      ? `${mainName} 기준 상위 ${candidateType} 후보`
      : `Top ${candidateType} Candidates for ${mainName}`;

    $('m41ResultsTitle').textContent = kr
      ? (direction === 'gp' ? 'LP 매칭 후보 순위' : 'GP 매칭 후보 순위')
      : (direction === 'gp' ? 'LP Candidate Ranking' : 'GP Candidate Ranking');

    $('m41Count').textContent = kr
      ? `${results.length}개 후보 평가`
      : `${results.length} candidates assessed`;

    $('m41Top').innerHTML = results.length
      ? results.slice(0, 5).map((item, i) => {
          const name = direction === 'gp'
            ? lpDisplayName(item.candidate)
            : gpDisplayName(item.candidate);

          return `<div class="m41-row">
            <span>${i + 1}. ${esc(name)}</span>
            <b>${item.assessment.score}/100</b>
          </div>`;
        }).join('')
      : (kr ? '검색 조건에 맞는 후보가 없습니다.' : 'No candidates match the search.');

    const headers = kr
      ? ['순위','후보','총점','전략','지역','기관 유형','데이터 범위']
      : ['Rank','Candidate','Total Score','Strategy','Geography','Institution Type','Data Coverage'];

    $('m41Rows').innerHTML = results.map((item, i) => {
      const a = item.assessment;
      const name = direction === 'gp'
        ? lpDisplayName(item.candidate)
        : gpDisplayName(item.candidate);

      const strategy = a.parts[0].result;
      const geo = a.parts[1].result;
      const type = a.parts[2].result;

      return `<tr data-m41-index="${i}">
        <td>${i + 1}</td>
        <td>
          <b>${esc(name)}</b><br>
          <span class="m41-note">${esc(
            direction === 'gp'
              ? get(item.candidate, ['Institution Type'])
              : get(item.candidate, ['HQ Country', 'HQ City'])
          )}</span>
        </td>
        <td>
          <span class="m41-score">${a.score}</span>/100
          <div class="m41-track"><span style="width:${a.score}%"></span></div>
        </td>
        <td>${strategy.score}/100</td>
        <td>${geo.score}/100</td>
        <td>${type.score}/100</td>
        <td><span class="m41-pill">${a.coverage} · ${a.knownWeight}%</span></td>
      </tr>`;
    }).join('') || `<tr><td colspan="7">${kr ? '후보가 없습니다.' : 'No candidates found.'}</td></tr>`;

    $('m41Detail').innerHTML = '<h3>' +
      (kr ? '후보별 평가 상세' : 'Candidate Assessment Details') +
      '</h3><p class="m41-note">' +
      (kr
        ? '결과 표에서 후보를 선택하면 점수와 산출 근거를 확인할 수 있습니다.'
        : 'Select a candidate row to review its score and assessment rationale.') +
      '</p>';
  }

  function detail(index) {
    const item = results[index];
    if (!item) return;

    const kr = document.documentElement.lang === 'ko';
    const a = item.assessment;

    const name = direction === 'gp'
      ? lpDisplayName(item.candidate)
      : gpDisplayName(item.candidate);

    const breakdown = a.parts.map(part => {
      const label = kr ? part.label : ({
        '투자 전략 적합성': 'Investment Strategy Fit',
        '지역 적합성': 'Geographic Fit',
        'LP 기관 유형': 'LP Institution Type',
        '데이터 완성도': 'Data Completeness',
        'Fundraising 진행 단계': 'Fundraising Stage'
      }[part.label] || part.label);

      return `
        <div class="m41-breakdown">
          <span>${esc(label)} (${part.weight}%)</span>
          <div class="m41-track"><span style="width:${part.result.score}%"></span></div>
          <b>${part.result.score}</b>
        </div>
        <p class="m41-note">${esc(part.result.note)}</p>
      `;
    }).join('');

    const gpSource = get(item.gp, ['Homepage', 'Website', 'Source']);
    const lpSource = get(item.lp, ['Homepage', 'Website', 'Source / Contact Page']);

    $('m41Detail').innerHTML = `
      <h3>${esc(name)} · ${a.score}/100</h3>
      <p class="m41-note">${kr ? '데이터 범위' : 'Data Coverage'}: ${a.coverage} (${a.knownWeight}% ${kr ? '가중치 항목 정보 확인' : 'of weighted fields available'})</p>
      ${breakdown}
      <div class="m41-detail">
        <div><b>${kr ? 'GP 전략' : 'GP Strategy'}</b>${esc(gpStrategy(item.gp) || (kr ? '미기록' : 'Not recorded'))}</div>
        <div><b>${kr ? 'GP 지역' : 'GP Geography'}</b>${esc(gpGeo(item.gp) || (kr ? '미기록' : 'Not recorded'))}</div>
        <div><b>${kr ? 'LP 투자 성향' : 'LP Investment Appetite'}</b>${esc(lpStrategy(item.lp) || (kr ? '미기록' : 'Not recorded'))}</div>
        <div><b>${kr ? 'LP 기관 유형' : 'LP Institution Type'}</b>${esc(get(item.lp, ['Institution Type']) || (kr ? '미기록' : 'Not recorded'))}</div>
        <div><b>LP AUM</b>${esc(get(item.lp, ['Institutional AUM', 'Total AUM / FUM', 'AUM (USD)']) || (kr ? '미기록' : 'Not recorded'))}</div>
        <div><b>${kr ? 'GP 출처' : 'GP Source'}</b>${gpSource ? `<a href="${esc(gpSource)}" target="_blank" rel="noopener noreferrer">${kr ? '출처 열기' : 'Open Source'}</a>` : (kr ? '미기록' : 'Not recorded')}</div>
        <div><b>${kr ? 'LP 출처' : 'LP Source'}</b>${lpSource ? `<a href="${esc(lpSource)}" target="_blank" rel="noopener noreferrer">${kr ? '출처 열기' : 'Open Source'}</a>` : (kr ? '미기록' : 'Not recorded')}</div>
      </div>
      <p class="m41-note">${kr
        ? '점수는 공개 기록의 텍스트 기반 선별 지표입니다. 투자 위임·티켓·페이스·의사결정 권한은 별도 검증이 필요합니다.'
        : 'Scores are text-based screening indicators from recorded information. Mandates, ticket size, pacing and decision authority require separate verification.'}</p>
    `;
  }

  function csv() {
    if (!results.length) {
      const kr = document.documentElement.lang === 'ko';
      return alert(kr
        ? '먼저 매칭 분석을 실행해 주세요.'
        : 'Please run the matching analysis first.');
    }

    const mainName = direction === 'gp'
      ? gpDisplayName(primaryRecord)
      : lpDisplayName(primaryRecord);

    const headers = [
      'Rank','Primary Entity','Candidate','Total Score',
      'Strategy Score','Geography Score','Institution Profile Score',      'Data Quality Score','Fundraising Readiness Score',
      'Data Coverage','Known Weight %','Assessment Notes'
    ];

    const rows = [headers];

    results.forEach((item, i) => {
      const a = item.assessment;
      const candidate = direction === 'gp'
        ? lpDisplayName(item.candidate)
        : gpDisplayName(item.candidate);

      rows.push([
        i + 1,
        mainName,
        candidate,
        a.score,
        ...a.parts.map(part => part.result.score),
        a.coverage,
        a.knownWeight,
        a.parts.map(part => `${part.label}: ${part.result.note}`).join(' | ')
      ]);
    });

    const quote = value => `"${String(value ?? '').replace(/"/g, '""')}"`;
    const content = '\ufeff' + rows.map(row => row.map(quote).join(',')).join('\r\n');
    const blob = new Blob([content], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');

    link.href = url;
    link.download = 'Daishin_GP_LP_Matching_4_1.csv';

    document.body.appendChild(link);
    link.click();
    link.remove();

    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function applyModuleLanguage() {
    const kr = document.documentElement.lang === 'ko';
    const selector = $('m41Primary');
    if (selector) {
      const selectedIndex = selector.value;
      const records = direction === 'gp' ? DATA.gps : DATA.lps;
      const label = direction === 'gp' ? gpDisplayName : lpDisplayName;
      selector.innerHTML = records.map((row, i) =>
        `<option value="${i}">${esc(label(row) || `Unnamed ${i + 1}`)}</option>`
      ).join('');
      if (selectedIndex !== '') selector.value = selectedIndex;
    }

    const box = $('matching40Panel');

    if (box) {
      const set = (id, value) => {
        const el = $(id);
        if (el) el.textContent = value;
      };

      set('m41Analyze', kr ? '매칭 분석 실행' : 'Run Matching Analysis');
      set('m41Export', kr ? '결과 CSV 다운로드' : 'Download Results CSV');
      set('m41TopTitle', kr ? '상위 매칭 후보' : 'Top Matching Candidates');

      set('m41ResultsTitle', kr
        ? (direction === 'gp' ? 'LP 매칭 후보 순위' : 'GP 매칭 후보 순위')
        : (direction === 'gp' ? 'LP Candidate Ranking' : 'GP Candidate Ranking'));

      const sub = box.querySelector(':scope > .sub');

      if (sub) sub.textContent = kr
        ? 'GP·LP 디렉터리와 Fundraising Pipeline을 결합한 후보 선별. 평가 점수와 데이터 범위, 산출 근거를 함께 제공합니다.'
        : 'Screens GP–LP candidates using the GP/LP directory and Fundraising Pipeline, with scores, data coverage and assessment rationale.';

      const labels = box.querySelectorAll('.m41-controls label');
      const labelsKo = ['매칭 방향','기준 GP / LP','후보 검색'];
      const labelsEn = ['Matching Direction','Primary GP / LP','Search Candidates'];

      labels.forEach((el, i) => {
        el.textContent = kr ? labelsKo[i] : labelsEn[i];
      });

      const dir = $('m41Direction');

      if (dir) {
        dir.options[0].textContent = kr
          ? 'GP 선택 → 적합 LP 찾기'
          : 'Select GP → Find Suitable LPs';

        dir.options[1].textContent = kr
          ? 'LP 선택 → 적합 GP 찾기'
          : 'Select LP → Find Suitable GPs';
      }

      const filter = $('m41Filter');

      if (filter) {
        filter.placeholder = kr
          ? '이름, 전략, 지역 검색'
          : 'Search by name, strategy or region';
      }

      const cards = box.querySelectorAll('.m41-card');
      const weight = cards[1];

      if (weight) {
        const heading = weight.querySelector('h3');

        if (heading) {
          heading.textContent = kr ? '평가 가중치' : 'Assessment Weights';
        }

        const ko = [
          '투자 전략 적합성',
          '지역 적합성',
          'LP 기관 유형',
          '데이터 완성도',
          'Fundraising 진행 단계'
        ];

        const en = [
          'Investment Strategy Fit',
          'Geographic Fit',
          'LP Institution Type',
          'Data Completeness',
          'Fundraising Stage'
        ];

        weight.querySelectorAll('.m41-row span').forEach((el, i) => {
          if (ko[i]) el.textContent = kr ? ko[i] : en[i];
        });

        const note = weight.querySelector('.m41-note');

        if (note) note.textContent = kr
          ? '미확인 항목은 0점이며 데이터 범위에 별도 반영됩니다. 높은 점수는 투자 가능성이나 LP의 투자 의사를 의미하지 않습니다.'
          : 'Unverified items receive zero points and are reflected separately in data coverage. A high score does not indicate investment capacity or LP intent.';
      }

      const heads = box.querySelectorAll('.m41-table thead th');
      const kh = ['순위','후보','총점','전략','지역','기관 유형','데이터 범위'];
      const eh = ['Rank','Candidate','Total Score','Strategy','Geography','Institution Type','Data Coverage'];

      heads.forEach((el, i) => {
        if (kh[i]) el.textContent = kr ? kh[i] : eh[i];
      });

      if (!results.length) resetResults();
    }

    // PA CRM translation. Does not modify CRM records or storage.
    const crm = $('crmView');
    if (!crm) return;

    const pairs = [
      ['PA Mandate & Relationship CRM','PA 위임 및 관계 CRM'],
      ['Track prospective and signed PA mandates. Records are saved in this browser using local storage; export a backup before changing devices or clearing browser data.','잠재 및 체결된 PA 위임을 관리합니다. 기록은 이 브라우저의 로컬 저장소에 저장되므로 기기를 변경하거나 브라우저 데이터를 삭제하기 전에 백업하세요.'],
      ['GP / Manager','GP / 운용사'],
      ['Pipeline stage','파이프라인 단계'],
      ['Primary contact / role','주요 연락처 / 직책'],
      ['Last interaction','최근 접촉일'],
      ['Next action / due date','다음 조치 / 기한'],
      ['Owner','담당자'],
      ['Evidence / notes','근거 / 메모'],
      ['Add CRM record','CRM 기록 추가'],
      ['Cancel edit','수정 취소'],
      ['Export CRM CSV','CRM CSV 내보내기'],
      ['Download CRM backup','CRM 백업 다운로드'],
      ['Import backup','백업 가져오기'],
      ['Stage','단계'],
      ['Contact','연락처'],
      ['Next action','다음 조치'],
      ['Actions','작업'],
      ['Select date','날짜 선택'],
      ['Name, title (public / verified information only)','이름, 직책 (공개·검증된 정보만)'],
      ['e.g. Confirm Korea mandate scope · 2027-01-15','예: 한국 위임 범위 확인 · 2027-01-15'],
      ['Internal owner','내부 담당자'],
      ['Record source, date, mandate evidence and follow-up context. Separate confirmed facts from hypotheses.','출처, 날짜, 위임 근거 및 후속 조치 내용을 기록하세요. 확인된 사실과 가설을 구분하세요.'],
      ['Target identified','타깃 확인'],
      ['Initial research','초기 조사'],
      ['Contact identified','연락처 확인'],
      ['Initial outreach','초기 접촉'],
      ['Meeting','미팅'],
      ['Due diligence','실사'],
      ['PA proposal','PA 제안'],
      ['Mandate negotiation','위임 협상'],
      ['Mandate signed','위임 계약 체결'],
      ['LP fundraising','LP 펀드레이징'],
      ['On hold','보류'],
      ['Closed - not proceeding','종료 - 진행 안 함']
    ];

    const toKo = new Map(pairs);
    const toEn = new Map(pairs.map(([en, ko]) => [ko, en]));

    const walker = document.createTreeWalker(crm, NodeFilter.SHOW_TEXT);
    const nodes = [];

    while (walker.nextNode()) nodes.push(walker.currentNode);

    nodes.forEach(node => {
      const raw = node.nodeValue;
      const trimmed = raw.trim();

      if (!trimmed) return;

      const mapped = kr ? toKo.get(trimmed) : toEn.get(trimmed);

      if (mapped) {
        node.nodeValue = raw.replace(trimmed, mapped);
      }
    });

    crm.querySelectorAll('input,textarea').forEach(el => {
      const placeholders = [
        ['Select date','날짜 선택'],
        ['Name, title (public / verified information only)','이름, 직책 (공개·검증된 정보만)'],
        ['e.g. Confirm Korea mandate scope · 2027-01-15','예: 한국 위임 범위 확인 · 2027-01-15'],
        ['Internal owner','내부 담당자'],
        ['Record source, date, mandate evidence and follow-up context. Separate confirmed facts from hypotheses.','출처, 날짜, 위임 근거 및 후속 조치 내용을 기록하세요. 확인된 사실과 가설을 구분하세요.']
      ];

      const found = placeholders.find(([en, ko]) =>
        el.placeholder === en || el.placeholder === ko
      );

      if (found) {
        el.placeholder = kr ? found[1] : found[0];
      }
    });

    const th = crm.querySelectorAll('table thead th');

    const khcrm = [
      'GP / 운용사','단계','연락처','최근 접촉일',
      '다음 조치','담당자','근거 / 메모','작업'
    ];

    const ehcrm = [
      'GP / Manager','Stage','Contact','Last interaction',
      'Next action','Owner','Evidence / notes','Actions'
    ];

    th.forEach((el, i) => {
      if (khcrm[i]) el.textContent = kr ? khcrm[i] : ehcrm[i];
    });

    const submit = $('crmSubmit');

    if (submit) {
      submit.textContent = kr
        ? (submit.dataset.editing === '1' ? '변경사항 저장' : 'CRM 기록 추가')
        : (submit.dataset.editing === '1' ? 'Save changes' : 'Add CRM record');
    }

    const cancel = $('crmCancel');

    if (cancel) {
      cancel.textContent = kr ? '수정 취소' : 'Cancel edit';
    }
  }

  function init() {
    if (
      typeof DATA === 'undefined' ||
      !DATA ||
      !Array.isArray(DATA.gps) ||
      !Array.isArray(DATA.lps)
    ) {
      console.error(`[GP-LP Matching ${VERSION}] DATA.gps / DATA.lps not found; verify script order.`);
      return;
    }

    if (!$('matchView')) {
      console.error(`[GP-LP Matching ${VERSION}] #matchView not found.`);
      return;
    }

    styles();
    panel();
    populate();
    applyModuleLanguage();

    // Observe the main dashboard language toggle.
    const languageObserver = new MutationObserver(() => {
      applyModuleLanguage();
    });

    languageObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['lang']
    });

    // Input changes clear stale results; they do not calculate scores.
    $('m41Direction').addEventListener('change', () => {
      populate();
      resetResults();
    });

    $('m41Primary').addEventListener('change', resetResults);
    $('m41Filter').addEventListener('input', resetResults);

    // The analysis button is always enabled and is the only scoring trigger.
    $('m41Analyze').disabled = false;
    $('m41Analyze').addEventListener('click', analyze);

    $('m41Export').addEventListener('click', csv);

    $('m41Rows').addEventListener('click', event => {
      const row = event.target.closest('[data-m41-index]');
      if (row) detail(Number(row.dataset.m41Index));
    });

    resetResults();

    console.info(
      `[GP-LP Matching ${VERSION}] Initialized: ${DATA.gps.length} GPs / ${DATA.lps.length} LPs`
    );
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
