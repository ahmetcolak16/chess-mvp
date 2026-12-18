async page => {
    const pgn80 = '1. Nf3 e6 2. b3 c5 3. Bb2 a6 4. g3 b6 5. Bg2 Bb7 6. O-O Nc6 7. d4 cxd4 8. Nxd4 Qc7 9. c4 Nf6 10. e4 d6 11. Nc2 Be7 12. Nc3 O-O 13. Qd2 Rac8 14. Rfd1 Nd7 15. Rac1 Qb8 16. Ne3 Rfd8 17. h4 h5 18. Ncd5 Bf8 19. Nf4 g6 20. Nxh5 gxh5 21. Ng4 Nce5 22. Qg5+ Bg7 23. Nh6+ Kf8 24. f4 Ng6 25. f5 Bxb2 26. Nxf7 Bxc1 27. Rxc1 exf5 28. exf5 Nge5 29. Nxd8 Bxg2 30. Ne6+ Ke8 31. Qg8+ Ke7 32. Qg7+ Ke8 33. f6 Nxf6 34. Qxf6 Bh3 35. Nf4 Kd7 36. Rd1 Bg4 37. Qxe5 Bxd1 38. Qe6+ Kc7 39. Qf7+ Kc6 40. Qd5+ Kc7';

    const pct = (arr, p) => {
        if (!arr.length) return null;
        const s = [...arr].sort((a, b) => a - b);
        const k = (s.length - 1) * (p / 100);
        const f = Math.floor(k), c = Math.ceil(k);
        return Number((f === c ? s[k] : s[f] + (s[c] - s[f]) * (k - f)).toFixed(2));
    };
    const stats = arr => ({
        count: arr.length,
        mean_ms: Number((arr.reduce((a, b) => a + b, 0) / arr.length).toFixed(2)),
        median_ms: pct(arr, 50),
        p95_ms: pct(arr, 95),
        max_ms: Number(Math.max(...arr).toFixed(2)),
        min_ms: Number(Math.min(...arr).toFixed(2)),
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto('http://127.0.0.1:8765');
    await page.waitForFunction(() => document.querySelector('[data-square="e2"]')?.dataset.piece === 'P');

    // Load 80-ply PGN
    await page.locator('#header-settings-button').click();
    await page.locator('#pgn').fill(pgn80);
    await page.locator('#load').click();
    await page.waitForFunction(() => document.querySelectorAll('.move-cell').length === 80);
    await page.locator('#header-settings-button').click();
    await page.waitForFunction(() => document.querySelector('#tools-panel').hidden === true);

    // Instrument fetch in-page to count exact HTTP POSTs, aborts, completions, and main-thread JS time
    await page.evaluate(() => {
        window.__benchNet = { total: 0, completed: 0, aborted: 0, byRoute: {}, longTasks: 0, maxLongTaskMs: 0 };
        if (typeof PerformanceObserver !== 'undefined') {
            try {
                new PerformanceObserver(list => {
                    for (const e of list.getEntries()) {
                        window.__benchNet.longTasks++;
                        if (e.duration > window.__benchNet.maxLongTaskMs) window.__benchNet.maxLongTaskMs = e.duration;
                    }
                }).observe({ entryTypes: ['longtask'] });
            } catch (_) {}
        }
        const origFetch = window.fetch.bind(window);
        window.fetch = function(input, init) {
            const url = typeof input === 'string' ? input : (input && input.url) || '';
            const route = url.replace(/^https?:\/\/[^/]+/, '');
            if (route.startsWith('/api/')) {
                window.__benchNet.total++;
                window.__benchNet.byRoute[route] = (window.__benchNet.byRoute[route] || 0) + 1;
            }
            const p = origFetch(input, init);
            if (route.startsWith('/api/')) {
                p.then(() => { window.__benchNet.completed++; }).catch(err => {
                    if (err && err.name === 'AbortError') window.__benchNet.aborted++;
                });
            }
            return p;
        };
    });

    const resetNet = () => page.evaluate(() => {
        window.__benchNet.total = 0;
        window.__benchNet.completed = 0;
        window.__benchNet.aborted = 0;
        window.__benchNet.byRoute = {};
        if (window.__httpMetrics) {
            for (const k of Object.keys(window.__httpMetrics)) window.__httpMetrics[k] = 0;
        }
    });
    const readNet = () => page.evaluate(() => ({
        net: { ...window.__benchNet, byRoute: { ...window.__benchNet.byRoute } },
        clientMetrics: window.__httpMetrics ? { ...window.__httpMetrics } : null,
        heapMb: performance.memory ? Number((performance.memory.usedJSHeapSize / 1048576).toFixed(2)) : null,
    }));

    const stepAndMeasure = async (dir, expectedCounter) => {
        const btn = dir === 'next' ? '#next' : '#prev';
        const t0 = await page.evaluate(() => performance.now());
        await page.locator(btn).click();
        await page.waitForFunction(exp => {
            const c = document.querySelector('#counter')?.textContent.trim();
            const hasBoard = document.querySelectorAll('#board .square[data-piece]').length > 0;
            return c === exp && hasBoard;
        }, expectedCounter);
        // Wait for board piece state to reflect actual snap (not null)
        await page.waitForFunction(() => document.querySelector('#current-move-text') !== null);
        const visualMs = await page.evaluate(start => performance.now() - start, t0);
        return visualMs;
    };

    // 1. COLD 50 transitions (ply 0 -> 50)
    await resetNet();
    const coldVisual = [];
    for (let i = 1; i <= 50; i++) {
        coldVisual.push(await stepAndMeasure('next', `${i} / 80`));
    }
    // Wait briefly for in-flight analysis of ply 50 to arrive
    const tAna0 = Date.now();
    await page.waitForFunction(() => {
        const ev = document.querySelector('#evaluation')?.textContent.trim();
        return ev && ev !== '…' && ev !== '—';
    }, null, { timeout: 5000 }).catch(() => {});
    const coldAnalysisWaitMs = Date.now() - tAna0;
    const coldNet = await readNet();

    // 2. WARM 50 transitions (ply 50 -> 25 -> 50)
    await resetNet();
    const warmVisual = [];
    for (let i = 49; i >= 25; i--) {
        warmVisual.push(await stepAndMeasure('prev', `${i} / 80`));
    }
    for (let i = 26; i <= 50; i++) {
        warmVisual.push(await stepAndMeasure('next', `${i} / 80`));
    }
    const tWarmAna0 = Date.now();
    await page.waitForFunction(() => {
        const ev = document.querySelector('#evaluation')?.textContent.trim();
        return ev && ev !== '…' && ev !== '—';
    }, null, { timeout: 5000 }).catch(() => {});
    const warmAnalysisWaitMs = Date.now() - tWarmAna0;
    const warmNet = await readNet();

    // 3. RAPID 10-ply burst (ply 50 -> 60 via ArrowRight) & stale check
    await resetNet();
    const tBurst0 = Date.now();
    for (let i = 0; i < 10; i++) await page.keyboard.press('ArrowRight');
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '60 / 80');
    const burstVisualMs = Date.now() - tBurst0;
    await page.waitForFunction(() => {
        const ev = document.querySelector('#evaluation')?.textContent.trim();
        const dep = document.querySelector('#depth')?.textContent.trim();
        return ev && ev !== '…' && ev !== '—' && dep && dep !== 'depth=—';
    }, null, { timeout: 6000 });
    const burstAnalysisMs = Date.now() - tBurst0;
    const snap1 = await page.evaluate(() => ({
        counter: document.querySelector('#counter').textContent.trim(),
        move: document.querySelector('#current-move-text').textContent.trim(),
        evalText: document.querySelector('#evaluation').textContent.trim(),
    }));
    await page.waitForTimeout(700);
    const snap2 = await page.evaluate(() => ({
        counter: document.querySelector('#counter').textContent.trim(),
        move: document.querySelector('#current-move-text').textContent.trim(),
        evalText: document.querySelector('#evaluation').textContent.trim(),
    }));
    const burstNet = await readNet();

    return {
        cold_50_transitions: { visual: stats(coldVisual), analysis_tail_ms: coldAnalysisWaitMs, ...coldNet },
        warm_50_transitions: { visual: stats(warmVisual), analysis_tail_ms: warmAnalysisWaitMs, ...warmNet },
        rapid_10_burst: {
            visual_ms: burstVisualMs,
            analysis_ready_ms: burstAnalysisMs,
            stale_mismatch: snap1.counter !== snap2.counter || snap1.move !== snap2.move,
            final_state: snap2,
            ...burstNet,
        },
    };
}
