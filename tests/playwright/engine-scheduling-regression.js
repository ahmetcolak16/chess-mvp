async page => {
    const assert = (condition, message) => { if (!condition) throw new Error(message); };
    // Use a unique legal fullmove clock per run so backend full-game result
    // caching from prior rounds never short-circuits the concurrency window.
    const startMove = 2 + (Date.now() % 9000);
    const movePairs = [
        ['a3', 'd5'], ['h3', 'e5'], ['b3', 'Nf6'], ['Bb2', 'Bd6'],
        ['e3', 'O-O'], ['d3', 'c5'], ['Nd2', 'Nc6'], ['g3', 'Re8'],
    ];
    const movetext = movePairs
        .map(([w, b], idx) => `${startMove + idx}. ${w} ${b}`)
        .join(' ');
    const pgn = `[SetUp "1"]\n[FEN "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 ${startMove}"]\n\n${movetext}`;
    const counterText = () => page.locator('#counter').textContent();
    const waitForLiveResult = async () => {
        await page.waitForFunction(() => {
            const evaluation = document.querySelector('#evaluation')?.textContent.trim();
            const depth = document.querySelector('#depth')?.textContent.trim();
            return evaluation && evaluation !== '…' && evaluation !== '—'
                && depth && depth !== 'depth=—';
        }, null, { timeout: 4000 });
    };

    if (await page.locator('#tools-panel').getAttribute('hidden') !== null) {
        await page.locator('.panel-tools-shortcut').click();
    }
    await page.locator('#pgn').fill(pgn);
    await page.locator('#load').click();
    await page.waitForFunction(() => document.querySelectorAll('.move-row').length === 8);
    await page.locator('.panel-tools-shortcut').click();
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '0 / 16');

    const rapidStarted = Date.now();
    for (let index = 0; index < 10; index++) await page.keyboard.press('ArrowRight');
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '10 / 16');
    await waitForLiveResult();
    const rapidElapsedMs = Date.now() - rapidStarted;
    await page.waitForTimeout(1200);
    const rapid = await page.evaluate(() => ({
        counter: document.querySelector('#counter').textContent.trim(),
        move: document.querySelector('#current-move-text').textContent.trim(),
        evaluation: document.querySelector('#evaluation').textContent.trim(),
        depth: document.querySelector('#depth').textContent.trim(),
    }));
    await page.waitForTimeout(600);
    const settled = await page.evaluate(() => ({
        counter: document.querySelector('#counter').textContent.trim(),
        move: document.querySelector('#current-move-text').textContent.trim(),
        evaluation: document.querySelector('#evaluation').textContent.trim(),
    }));

    assert(rapid.counter === '10 / 16', 'Rapid navigation did not reach the tenth ply');
    assert(rapid.move === 'O-O', 'The latest position was not kept after rapid navigation');
    assert(rapidElapsedMs < 4000, 'Latest live result took too long after rapid navigation');
    assert(settled.counter === rapid.counter && settled.move === rapid.move,
        'A stale request overwrote the latest selected position');
    assert(settled.evaluation === rapid.evaluation,
        'A stale live evaluation arrived after the latest result');

    await page.locator('#first').click();
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '0 / 16');
    await page.locator('.panel-tools-shortcut').click();
    const gameStarted = Date.now();
    await page.locator('#game').click({ noWaitAfter: true });
    await page.waitForFunction(() => document.querySelector('#game').disabled === true);
    await page.locator('.panel-tools-shortcut').click();
    for (let index = 0; index < 5; index++) await page.keyboard.press('ArrowRight');
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '5 / 16');
    await waitForLiveResult();
    const concurrentLiveElapsedMs = Date.now() - gameStarted;
    const gameWasStillRunning = await page.locator('#game').isDisabled();

    assert(concurrentLiveElapsedMs < 4000,
        'Live analysis waited for the full-game analysis engine');
    assert(gameWasStillRunning,
        'Full-game analysis finished before concurrency could be verified');

    await page.waitForFunction(() => document.querySelector('#analysis-status')?.textContent.includes('tamamlandı'), null, { timeout: 30000 });
    await page.keyboard.press('ArrowRight');
    await page.waitForFunction(() => document.querySelector('#counter')?.textContent.trim() === '6 / 16');
    await waitForLiveResult();

    const result = {
        rapidElapsedMs,
        concurrentLiveElapsedMs,
        gameAnalysisElapsedMs: Date.now() - gameStarted,
        rapid,
        settled,
        finalCounter: await counterText(),
        gameWasStillRunning,
    };
    await page.evaluate(value => { window.__engineSchedulingRegression = value; }, result);
    return result;
}
