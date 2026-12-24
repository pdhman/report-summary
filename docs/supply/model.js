/* 매물+회전율 모델
 *   외국인·기관(기타법인 포함)·개인을 따로 계산하고, 전체는 세 집단의 합으로 둔다.
 *   오늘 남은 매물 = 어제 매물 − 오늘 판 물량 + 오늘 새로 산 물량 (+ 매매 외 증감)
 *   집단의 순매수·순매도는 전부 쓰고, 같은 날 집단 안에서 겹친 매수·매도는 β 만큼만 쓴다(나머지는 당일 단타로 봄).
 *   β 는 세 집단이 산 물량의 합 = 손바뀜비율 × (거래량 − 자사주) 가 되도록 매일 정한다(0~1).
 *   자사주로 팔린 물량은 새 매물이 되지 않는다.
 *   집단 안에서 누가 팔았나: 보유량 × exp(k × 수익률) 비율. k=0 비례, 1 이익 난 사람이 더 판다, −1 손해 본 사람이 더 판다
 *   산 가격은 그날 저가~고가에 흩되, 평균이 그 집단의 실제 평균 매수가와 같게 맞춘다.
 * 가격 칸은 0.5% 간격(로그). 2019-01-02 이전 보유자는 첫날 가격에 산 것으로 놓고 init 로 따로 센다.
 */
(function (root) {
  const STEP = 0.005, LS = Math.log(1 + STEP);
  const D = 0, C = 4, V = 5, VW = 6, XL = 7, XH = 8, BB = 9, BE = 10, F = 12, G0 = 13, GN = 5;   // 집단마다 매수·매도·매수가·매도가·매매 외 증감

  function grid(rows) {
    let lo = Infinity, hi = 0;
    for (const r of rows) { lo = Math.min(lo, r[XL]); hi = Math.max(hi, r[XH]); }
    const i0 = Math.floor(Math.log(lo) / LS) - 1, n = Math.ceil(Math.log(hi) / LS) - i0 + 2;
    const edge = new Float64Array(n + 1), mid = new Float64Array(n);
    for (let i = 0; i <= n; i++) edge[i] = Math.exp((i + i0) * LS);
    for (let i = 0; i < n; i++) mid[i] = (edge[i] + edge[i + 1]) / 2;
    return { n, i0, edge, mid, at: p => Math.max(0, Math.min(n - 1, Math.floor(Math.log(p) / LS) - i0)) };
  }

  // [a,b] 에 q 를 고르게 더한다
  function uniform(g, arr, a, b, q) {
    if (q <= 0) return;
    if (b - a < 1e-6) { arr[g.at(a)] += q; return; }
    for (let i = g.at(a), e = g.at(b); i <= e; i++) {
      const w = Math.min(b, g.edge[i + 1]) - Math.max(a, g.edge[i]);
      if (w > 0) arr[i] += q * w / (b - a);
    }
  }
  function addDay(g, arr, r, q, M = r[VW]) {  // 저가~평균, 평균~고가 두 덩어리 → 평균이 M 과 같다
    const L = r[XL], H = r[XH];
    if (H - L < 1e-6) { arr[g.at(M)] += q; return; }
    const wl = (H - M) / (H - L);
    uniform(g, arr, L, M, q * wl); uniform(g, arr, M, H, q * (1 - wl));
  }

  // 하루 동안 세 집단이 판 물량(need)·산 물량(buy)
  function flows(r, alpha) {
    const need = [0, 0, 0], buy = [0, 0, 0]; let up = 0, both = 0;
    for (let j = 0; j < 3; j++) {
      const b = r[G0 + j * GN], s = r[G0 + j * GN + 1];
      buy[j] = Math.max(0, b - s); need[j] = Math.max(0, s - b); up += buy[j]; both += Math.min(b, s);
    }
    const beta = both > 0 ? Math.max(0, Math.min(1, (alpha * Math.max(0, r[V] - r[BB]) - up) / both)) : 0;
    for (let j = 0; j < 3; j++) { const c = beta * Math.min(r[G0 + j * GN], r[G0 + j * GN + 1]); buy[j] += c; need[j] += c; }
    return { need, buy, out: need[0] + need[1] + need[2] };
  }

  /* opt: {alpha, k, buyback(true/false), from(이 위치부터 매일 저장), keep(저장 여부)}
   * 돌려주는 값: h 지금 분포 · osr 주가 위 매물 비율 · avg 평균 단가 · eff 하루 손바뀜 · snaps 날마다의 분포 · absorbed 자사주가 흡수한 누적 · who[집단] */
  function run(data, opt) {
    const rows = data.rows, g = opt.grid || grid(rows), n = g.n, N = rows.length, from = opt.from || 0;
    const F8 = () => new Float64Array(N), who = data.who.f0.map(q => ({ h: new Float64Array(n), osr: F8(), avg: F8(), qty: F8(), init: q }));
    const h = new Float64Array(n), ab = new Float64Array(n), sold = new Float64Array(n), w = new Float64Array(n), osr = F8(), avg = F8(), eff = F8();
    const snaps = opt.keep ? new Float32Array((N - from) * n) : null, absorbed = opt.keep ? new Float32Array((N - from) * n) : null;
    const i0 = g.at(rows[0][VW]); who.forEach(x => { x.h[i0] = x.init; });
    for (let t = 0; t < N; t++) {
      const r = rows[t], fl = t ? flows(r, opt.alpha) : null, p = r[C], ip = g.at(p), part = (g.edge[ip + 1] - p) / (g.edge[ip + 1] - g.edge[ip]);
      if (t && opt.k) for (let i = 0; i < n; i++) w[i] = Math.exp(opt.k * Math.max(-0.7, Math.min(1, r[VW] / g.mid[i] - 1)));
      else if (t === 1) w.fill(1);
      const share = fl && opt.buyback && fl.out > 0 ? r[BB] / fl.out : 0;
      let S = 0, U = 0, A = 0;
      who.forEach((x, j) => {
        const q = x.h, o = G0 + j * GN;
        if (t) {
          let tot = 0, sw = 0;
          for (let i = 0; i < n; i++) { tot += q[i]; sw += q[i] * w[i]; sold[i] = 0; }
          let left = Math.min(fl.need[j], tot);
          for (let pass = 0; pass < 20 && left > 1e-6 && sw > 0; pass++) {   // 칸이 바닥나면 남은 칸에 다시 나눔
            const lam = left / sw; left = 0; sw = 0;
            for (let i = 0; i < n; i++) {
              const room = q[i] - sold[i]; if (room <= 0) continue;
              const want = lam * q[i] * w[i], got = Math.min(room, want);
              sold[i] += got; left += want - got;
              if (got < room) sw += q[i] * w[i];
            }
          }
          if (q[i0] > 0) x.init *= 1 - sold[i0] / q[i0];
          for (let i = 0; i < n; i++) { q[i] -= sold[i]; ab[i] += sold[i] * share; }
          addDay(g, q, r, fl.buy[j], r[o + 2]);
          if (j === 1 && !opt.buyback) addDay(g, q, r, r[BB]);               // 자사주를 무시하면 평범한 매수로 남는다
          const adj = r[o + 4];
          if (adj > 0) addDay(g, q, r, adj);
          else if (adj < 0) { const s = 1 + adj / tot; for (let i = 0; i < n; i++) q[i] *= s; x.init *= s; }
        }
        let sum = 0, up = 0, cost = 0;
        for (let i = 0; i < n; i++) { sum += q[i]; cost += q[i] * g.mid[i]; if (i > ip) up += q[i]; else if (i === ip) up += q[i] * part; }
        x.qty[t] = sum; x.osr[t] = up / sum; x.avg[t] = cost / sum; S += sum; U += up; A += cost;
      });
      if (t) eff[t] = fl.out / (who[0].qty[t - 1] + who[1].qty[t - 1] + who[2].qty[t - 1]);
      osr[t] = U / S; avg[t] = A / S;
      if (snaps && t >= from) {
        const z = (t - from) * n;
        for (let i = 0; i < n; i++) { snaps[z + i] = who[0].h[i] + who[1].h[i] + who[2].h[i]; absorbed[z + i] = ab[i]; }
      }
    }
    for (let i = 0; i < n; i++) h[i] = who[0].h[i] + who[1].h[i] + who[2].h[i];
    return { g, h, osr, avg, eff, init: who[0].init + who[1].init + who[2].init, snaps, absorbed, from, n, who };
  }

  // 기존 매물대: 보이는 기간의 거래량을 그대로 쌓기만 한 것
  function profile(data, g, from) {
    const a = new Float64Array(g.n);
    for (let t = from; t < data.rows.length; t++) addDay(g, a, data.rows[t], data.rows[t][V]);
    return a;
  }
  // 칸 배열에서 [a,b) 가격 구간의 합
  function between(g, arr, a, b, off = 0) {
    let s = 0;
    for (let i = g.at(a), e = g.at(b); i <= e; i++) {
      const w = Math.min(b, g.edge[i + 1]) - Math.max(a, g.edge[i]);
      if (w > 0) s += arr[off + i] * w / (g.edge[i + 1] - g.edge[i]);
    }
    return s;
  }
  root.SupplyModel = { grid, run, profile, between, col: { D, C, V, VW, XL, XH, BB, BE, F, G0, GN } };
})(typeof window === "undefined" ? globalThis : window);
