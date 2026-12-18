async page => {
    await page.waitForFunction(() => document.querySelector('[data-square="e2"]')?.dataset.piece === 'P');
    const board = page.locator('#board');
    const results = {};

    const squareCenter = async square => {
        const box = await page.locator(`[data-square="${square}"]`).boundingBox();
        return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    };
    const leftClick = async (square, movement = { x: 0, y: 0 }) => {
        const point = await squareCenter(square);
        await page.mouse.move(point.x, point.y);
        await page.mouse.down({ button: 'left' });
        if (movement.x || movement.y) await page.mouse.move(point.x + movement.x, point.y + movement.y);
        await page.mouse.up({ button: 'left' });
    };
    const selectionSnapshot = () => page.evaluate(() => ({
        controller: window.__boardInteractions.getState().selection,
        selected: [...document.querySelectorAll('.square.selected')].map(element => element.dataset.square),
        legal: [...document.querySelectorAll('.square.legal')].map(element => element.dataset.square).sort(),
    }));
    const startAnimationProbe = () => page.evaluate(() => {
        window.__clickAnimationSamples = [];
        window.__clickAnimationObserved = false;
        window.__clickAnimationObserver = new MutationObserver(records => {
            if (records.some(record => record.target.classList.contains('sliding') || /(^|\s)sliding(\s|$)/.test(record.oldValue || ''))) {
                window.__clickAnimationObserved = true;
            }
        });
        window.__clickAnimationObserver.observe(document.querySelector('#board'), {
            subtree: true,
            attributes: true,
            attributeFilter: ['class'],
            attributeOldValue: true,
        });
        window.__clickAnimationProbe = setInterval(() => {
            const animation = window.__boardInteractions.getState().animation;
            window.__clickAnimationSamples.push({
                running: animation.running,
                active: animation.active,
                sliding: document.querySelectorAll('.square.sliding').length,
            });
        }, 2);
    });
    const stopAnimationProbe = () => page.evaluate(() => {
        clearInterval(window.__clickAnimationProbe);
        window.__clickAnimationObserver.disconnect();
        return { observed: window.__clickAnimationObserved, samples: window.__clickAnimationSamples };
    });

    await leftClick('e2', { x: 3, y: 2 });
    results.firstSelection = await selectionSnapshot();

    await leftClick('d2');
    results.changedSelection = await selectionSnapshot();

    await leftClick('d5');
    results.clearedSelection = await selectionSnapshot();

    await leftClick('e2');
    await startAnimationProbe();
    await leftClick('e4');
    results.immediateAfterClickMove = await selectionSnapshot();
    await page.waitForFunction(() => document.querySelector('[data-square="e4"]')?.dataset.piece === 'P');
    await page.waitForTimeout(240);
    results.clickMoveAnimation = await stopAnimationProbe();
    results.afterClickMove = await page.evaluate(() => ({
        e2: document.querySelector('[data-square="e2"]').dataset.piece || null,
        e4: document.querySelector('[data-square="e4"]').dataset.piece || null,
        selection: window.__boardInteractions.getState().selection,
        selectedCount: document.querySelectorAll('.square.selected').length,
        legalCount: document.querySelectorAll('.square.legal').length,
    }));

    await leftClick('e7');
    results.selectionBeforeRealDrag = await selectionSnapshot();
    const dragStart = await squareCenter('e7');
    const dragEnd = await squareCenter('e5');
    await page.mouse.move(dragStart.x, dragStart.y);
    await page.mouse.down({ button: 'left' });
    await page.mouse.move(dragEnd.x, dragEnd.y, { steps: 7 });
    await page.evaluate(() => {
        window.__postClickDragSamples = [];
        window.__postClickDragProbe = setInterval(() => {
            const animation = window.__boardInteractions.getState().animation;
            window.__postClickDragSamples.push({ running: animation.running, sliding: document.querySelectorAll('.square.sliding').length });
        }, 2);
    });
    await page.mouse.up({ button: 'left' });
    await page.waitForFunction(() => document.querySelector('[data-square="e5"]')?.dataset.piece === 'p');
    await page.waitForTimeout(240);
    results.afterRealDrag = await page.evaluate(() => {
        clearInterval(window.__postClickDragProbe);
        return {
            e7: document.querySelector('[data-square="e7"]').dataset.piece || null,
            e5: document.querySelector('[data-square="e5"]').dataset.piece || null,
            selection: window.__boardInteractions.getState().selection,
            samples: window.__postClickDragSamples,
            cloneExists: Boolean(document.querySelector('.square-clone')),
        };
    });

    await page.evaluate(() => { for (let i = 0; i < 6; i++) window.renderBoard(); });
    await leftClick('g1');
    results.selectionAfterRenders = await selectionSnapshot();
    await page.evaluate(() => { for (let i = 0; i < 6; i++) window.renderBoard(); });
    results.selectionSurvivesRenders = await selectionSnapshot();
    await startAnimationProbe();
    await leftClick('f3');
    await page.waitForFunction(() => document.querySelector('[data-square="f3"]')?.dataset.piece === 'N');
    await page.waitForTimeout(240);
    results.clickMoveAfterRendersAnimation = await stopAnimationProbe();
    results.positionAfterRenders = await page.evaluate(() => ({
        g1: document.querySelector('[data-square="g1"]').dataset.piece || null,
        f3: document.querySelector('[data-square="f3"]').dataset.piece || null,
        selection: window.__boardInteractions.getState().selection,
    }));

    const boardBox = await board.boundingBox();
    const boardPoint = square => ({
        x: boardBox.x + (square.charCodeAt(0) - 96 - 0.5) * boardBox.width / 8,
        y: boardBox.y + (8 - Number(square[1]) + 0.5) * boardBox.height / 8,
    });
    const rightGesture = async (from, to = from) => {
        const start = boardPoint(from);
        const end = boardPoint(to);
        await page.mouse.move(start.x, start.y);
        await page.mouse.down({ button: 'right' });
        if (from !== to) await page.mouse.move(end.x, end.y, { steps: 5 });
        await page.mouse.up({ button: 'right' });
    };
    await rightGesture('d4');
    await rightGesture('c3', 'f6');
    results.annotationsAfterClicks = await page.evaluate(() => ({
        annotations: window.__boardInteractions.getState().annotations,
        selection: window.__boardInteractions.getState().selection,
    }));

    const hasAnimation = observation => observation.observed;
    const checks = {
        singleClickSelectsPiece: results.firstSelection.controller.selected === 'e2' && results.firstSelection.selected.join() === 'e2',
        legalDestinationsAreCorrect: results.firstSelection.legal.join() === 'e3,e4' && results.firstSelection.controller.destinations.sort().join() === 'e3,e4',
        smallMovementStillClicks: results.firstSelection.controller.selected === 'e2',
        clickingAnotherPieceChangesSelection: results.changedSelection.controller.selected === 'd2' && results.changedSelection.legal.join() === 'd3,d4',
        invalidSquareClearsSelection: results.clearedSelection.controller.selected === null && results.clearedSelection.selected.length === 0 && results.clearedSelection.legal.length === 0,
        clickMoveClearsSelectionImmediately: results.immediateAfterClickMove.controller.selected === null && results.immediateAfterClickMove.selected.length === 0 && results.immediateAfterClickMove.legal.length === 0,
        clickMoveUpdatesBoardPosition: results.afterClickMove.e2 === null && results.afterClickMove.e4 === 'P' && results.afterClickMove.selection.selected === null,
        clickMoveAnimates: hasAnimation(results.clickMoveAnimation),
        realDragCancelsActiveSelection: results.selectionBeforeRealDrag.controller.selected === 'e7' && results.afterRealDrag.selection.selected === null,
        realDragDoesNotBecomeClick: results.afterRealDrag.e7 === null && results.afterRealDrag.e5 === 'p' && results.afterRealDrag.selection.selected === null && !results.afterRealDrag.cloneExists,
        realDragStillNeverAnimates: results.afterRealDrag.samples.every(sample => !sample.running && sample.sliding === 0),
        selectionWorksAfterRenders: results.selectionAfterRenders.controller.selected === 'g1' && results.selectionAfterRenders.legal.join() === 'e2,f3,h3',
        selectionSurvivesRenders: results.selectionSurvivesRenders.controller.selected === 'g1' && results.selectionSurvivesRenders.legal.join() === 'e2,f3,h3',
        clickMoveWorksAfterRenders: results.positionAfterRenders.g1 === null && results.positionAfterRenders.f3 === 'N' && hasAnimation(results.clickMoveAfterRendersAnimation),
        annotationsWorkAfterClicks: results.annotationsAfterClicks.annotations.squares.includes('d4') && results.annotationsAfterClicks.annotations.arrows.includes('c3-f6') && results.annotationsAfterClicks.selection.selected === null,
    };
    results.checks = checks;
    await page.evaluate(value => { window.__clickSelectionRegression = value; }, results);
    const failed = Object.entries(checks).filter(([, passed]) => !passed).map(([name]) => name);
    if (failed.length) throw new Error('Click selection regressions failed: ' + failed.join(', '));
    return results;
}
