async page => {
    const assert = (cond, msg) => {
        if (!cond) throw new Error('ASSERTION FAILED: ' + msg);
    };

    const samplePgn1 = '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 6. Re1 b5 7. Bb3 d6 8. c3 O-O 9. h3 Nb8 10. d4 Nbd7';
    const samplePgn2 = '1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 Be7 5. e3 O-O';

    // 1. Track startup HTTP requests before page load
    const startupRoutes = [];
    const onRequest = req => {
        const url = req.url();
        if (url.includes('/api/')) {
            startupRoutes.push(new URL(url).pathname);
        }
    };
    page.on('request', onRequest);

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto('http://127.0.0.1:8765');
    await page.waitForFunction(() => document.querySelector('[data-square="e2"]')?.dataset.piece === 'P');
    await page.waitForFunction(() => {
        const ev = document.querySelector('#evaluation')?.textContent.trim();
        return ev && ev !== '—';
    }, { timeout: 10000 });
    await page.waitForTimeout(200);

    const startupLiveCount = startupRoutes.filter(r => r === '/api/live').length;
    assert(startupLiveCount <= 1, `Expected <= 1 /api/live on startup, got ${startupLiveCount} (${JSON.stringify(startupRoutes)})`);
    page.off('request', onRequest);

    // 2. Load PGN 1 and verify cache invalidation counter
    const invBeforeLoad = await page.evaluate(() => window.__httpMetrics.cacheInvalidations);
    await page.locator('#header-settings-button').click();
    await page.locator('#pgn').fill(samplePgn1);
    await page.locator('#load').click();
    await page.waitForFunction(() => document.querySelectorAll('.move-cell').length === 20);
    await page.locator('#header-settings-button').click();
    await page.waitForFunction(() => document.querySelector('#tools-panel').hidden === true);

    const invAfterLoad = await page.evaluate(() => window.__httpMetrics.cacheInvalidations);
    assert(invAfterLoad > invBeforeLoad, `Expected cacheInvalidations to increment on PGN load (${invBeforeLoad} -> ${invAfterLoad})`);

    // 3. Paced cold navigation to ply 1 and ply 2, waiting for actual /api/live & /api/analyse completion
    const stepAndWaitAnalyzed = async (expectedCounter) => {
        let pendingAnalyse = 0;
        let pendingLive = 0;
        let sawLive = false;
        const onReq = req => {
            const p = new URL(req.url()).pathname;
            if (p === '/api/analyse') pendingAnalyse++;
            if (p === '/api/live') { pendingLive++; sawLive = true; }
        };
        const onDone = req => {
            const p = new URL(req.url()).pathname;
            if (p === '/api/analyse') pendingAnalyse = Math.max(0, pendingAnalyse - 1);
            if (p === '/api/live') pendingLive = Math.max(0, pendingLive - 1);
        };
        page.on('request', onReq);
        page.on('requestfinished', onDone);
        page.on('requestfailed', onDone);
        try {
            await page.locator('#next').click();
            await page.waitForFunction(exp => {
                const c = document.querySelector('#counter')?.textContent.trim();
                const ev = document.querySelector('#evaluation')?.textContent.trim();
                const detail = document.querySelector('#current-move-detail')?.textContent.trim();
                return c === exp && ev && ev !== '—' && detail && detail.length > 0;
            }, expectedCounter, { timeout: 10000 });
            const deadline = Date.now() + 10000;
            while (Date.now() < deadline) {
                if (sawLive && pendingLive === 0 && pendingAnalyse === 0) break;
                await page.waitForTimeout(40);
            }
        } finally {
            page.off('request', onReq);
            page.off('requestfinished', onDone);
            page.off('requestfailed', onDone);
        }
    };

    await stepAndWaitAnalyzed('1 / 20');
    await stepAndWaitAnalyzed('2 / 20');

    // 4. Warm revisit: step back to ply 1, then forward to ply 2 -> must hit caches with 0 network POSTs
    const warmRoutes = [];
    const onWarmReq = req => {
        const url = req.url();
        if (url.includes('/api/')) warmRoutes.push(new URL(url).pathname);
    };
    page.on('request', onWarmReq);
    const metricsBeforeWarm = await page.evaluate(() => ({ ...window.__httpMetrics }));

    await page.locator('#prev').click();
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '1 / 20');
    await page.waitForTimeout(120);

    await page.locator('#next').click();
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '2 / 20');
    await page.waitForTimeout(120);

    page.off('request', onWarmReq);
    const metricsAfterWarm = await page.evaluate(() => ({ ...window.__httpMetrics }));

    const posHits = metricsAfterWarm.positionCacheHits - metricsBeforeWarm.positionCacheHits;
    const clsHits = metricsAfterWarm.classifyCacheHits - metricsBeforeWarm.classifyCacheHits;
    const liveHits = metricsAfterWarm.liveCacheHits - metricsBeforeWarm.liveCacheHits;
    assert(posHits >= 2, `Expected >= 2 positionCacheHits on warm revisit, got ${posHits}`);
    assert(warmRoutes.filter(r => r === '/api/position').length === 0, `Expected 0 /api/position on warm revisit, got ${JSON.stringify(warmRoutes)}`);
    assert(warmRoutes.filter(r => r === '/api/classify').length === 0, `Expected 0 /api/classify on warm revisit, got ${JSON.stringify(warmRoutes)}`);
    assert(warmRoutes.filter(r => r === '/api/analyse').length === 0, `Expected 0 /api/analyse on warm revisit, got ${JSON.stringify(warmRoutes)}`);

    // 5. Rapid navigation (ply 2 -> ply 12) must debounce/abort and never show stale analysis
    const rapidRoutes = [];
    const onRapidReq = req => {
        const url = req.url();
        if (url.includes('/api/')) rapidRoutes.push(new URL(url).pathname);
    };
    page.on('request', onRapidReq);
    // Dispatch 10 rapid clicks in-page (12 ms apart) so Playwright IPC overhead
    // does not artificially exceed the 45 ms debounce window.
    await page.evaluate(async () => {
        const btn = document.querySelector('#next');
        for (let i = 0; i < 10; i++) {
            btn.click();
            if (i < 9) await new Promise(r => setTimeout(r, 12));
        }
    });
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '12 / 20');
    await page.waitForFunction(() => {
        const ev = document.querySelector('#evaluation')?.textContent.trim();
        return ev && ev !== '—';
    }, { timeout: 10000 });
    await page.waitForTimeout(250);
    page.off('request', onRapidReq);

    const rapidLiveCount = rapidRoutes.filter(r => r === '/api/live').length;
    assert(rapidLiveCount <= 3, `Expected debounced /api/live (<= 3) during 10-ply rapid burst, got ${rapidLiveCount}`);
    const finalMoveText = await page.locator('#current-move-text').textContent();
    assert(finalMoveText && finalMoveText.includes('b5'), `Expected ply 12 move 'b5' (no stale overwrite), got '${finalMoveText}'`);

    // 6. Load PGN 2 -> must invalidate position cache (ply 1 must be d4, not cached e4!)
    await page.locator('#header-settings-button').click();
    await page.locator('#pgn').fill(samplePgn2);
    await page.locator('#load').click();
    await page.waitForFunction(() => document.querySelectorAll('.move-cell').length === 10);
    await page.locator('#header-settings-button').click();
    await page.waitForFunction(() => document.querySelector('#tools-panel').hidden === true);

    await page.locator('#next').click();
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '1 / 10');
    const pgn2Move1 = await page.locator('#current-move-text').textContent();
    assert(pgn2Move1 && pgn2Move1.includes('d4'), `Expected fresh PGN 2 ply 1 'd4' (not stale 'e4'), got '${pgn2Move1}'`);
    const d4Piece = await page.locator('[data-square="d4"]').getAttribute('data-piece');
    assert(d4Piece === 'P', `Expected white pawn on d4 after PGN 2 ply 1, got '${d4Piece}'`);

    // 7. Engine switch cache invalidation (if >= 2 available engine buttons)
    await page.locator('#header-settings-button').click();
    await page.waitForFunction(() => document.querySelector('#tools-panel').hidden === false);
    const engineButtons = await page.evaluate(() => {
        return Array.from(document.querySelectorAll('#engine-options button'))
            .filter(b => !b.disabled)
            .map(b => ({ id: b.dataset.engineId || b.textContent.trim(), active: b.classList.contains('active') || b.getAttribute('aria-pressed') === 'true' }));
    });
    let engineSwitchTested = false;
    if (engineButtons.length >= 2) {
        const curIdx = engineButtons.findIndex(b => b.active);
        const otherIdx = engineButtons.findIndex((_, i) => i !== curIdx);
        const btns = page.locator('#engine-options button:not([disabled])');
        const invBeforeSwitch = await page.evaluate(() => window.__httpMetrics.cacheInvalidations);
        await btns.nth(otherIdx).click();
        await page.waitForFunction(prev => window.__httpMetrics.cacheInvalidations > prev, invBeforeSwitch, { timeout: 10000 });
        if (curIdx >= 0) {
            await btns.nth(curIdx).click();
            await page.waitForFunction(prev => window.__httpMetrics.cacheInvalidations > prev + 1, invBeforeSwitch, { timeout: 10000 });
        }
        engineSwitchTested = true;
    }
    await page.locator('#header-settings-button').click();
    await page.waitForFunction(() => document.querySelector('#tools-panel').hidden === true);

    // 8. Variation creation via click-to-move (after 1. d4, play 1... Nf6 instead of 1... d5)
    await page.locator('[data-square="g8"]').click();
    await page.locator('[data-square="f6"]').click();
    await page.waitForFunction(() => document.querySelector('[data-square="f6"]')?.dataset.piece === 'n');
    await page.waitForFunction(() => document.querySelector('#return')?.hidden === false, { timeout: 5000 });
    await page.locator('#prev').click();
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '1 / 10');
    await page.waitForFunction(() => document.querySelector('[data-square="g8"]')?.dataset.piece === 'n');

    return {
        status: 'PASS',
        startupLiveCount,
        warmCache: { posHits, clsHits, liveHits, warmRoutes },
        rapidBurst: { rapidLiveCount, finalMoveText: finalMoveText.trim() },
        pgnInvalidation: { pgn2Move1: pgn2Move1.trim(), d4Piece },
        engineSwitchTested,
        variationReturned: true,
    };
}
