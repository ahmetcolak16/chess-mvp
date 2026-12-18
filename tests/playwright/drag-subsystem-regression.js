async page => {
    await page.waitForFunction(() => document.querySelector('[data-square="e2"]')?.dataset.piece === 'P');
    const board = page.locator('#board');
    const tolerance = 1;
    const results = { geometry: [], legalDrops: [], illegalDrop: null, navigation: null, annotations: null };

    const squareBox = square => page.locator(`[data-square="${square}"]`).boundingBox();
    const pointInSquare = async (square, xFactor = 0.5, yFactor = 0.5) => {
        const box = await squareBox(square);
        return { x: box.x + box.width * xFactor, y: box.y + box.height * yFactor };
    };
    const dragGeometry = async (label, xFactor, yFactor) => {
        const start = await pointInSquare('e2', xFactor, yFactor);
        const sourceCenter = await pointInSquare('e2');
        const waypoints = [
            { x: start.x + 10, y: start.y + 9 },
            await pointInSquare('d4'),
            await pointInSquare('f5'),
        ];
        const samples = [];
        await page.mouse.move(start.x, start.y);
        await page.mouse.down({ button: 'left' });
        for (const pointer of waypoints) {
            await page.mouse.move(pointer.x, pointer.y, { steps: 3 });
            const clone = await page.locator('.square-clone').boundingBox();
            const center = { x: clone.x + clone.width / 2, y: clone.y + clone.height / 2 };
            samples.push({
                pointer,
                center,
                errorX: Math.abs(center.x - pointer.x),
                errorY: Math.abs(center.y - pointer.y),
            });
        }
        await page.mouse.move(sourceCenter.x, sourceCenter.y, { steps: 3 });
        await page.mouse.up({ button: 'left' });
        results.geometry.push({ label, samples });
    };

    await dragGeometry('center', 0.5, 0.5);
    await dragGeometry('top-left', 0.08, 0.08);
    await dragGeometry('bottom-right', 0.92, 0.92);

    const dragMove = async (from, to, xFactor = 0.5, yFactor = 0.5) => {
        const piece = await page.locator(`[data-square="${from}"]`).getAttribute('data-piece');
        const start = await pointInSquare(from, xFactor, yFactor);
        const end = await pointInSquare(to);
        await page.evaluate(() => {
            window.__lastDragPointerId = null;
            document.querySelector('#board').addEventListener('pointerdown', event => {
                window.__lastDragPointerId = event.pointerId;
            }, { once: true, capture: true });
        });
        await page.mouse.move(start.x, start.y);
        await page.mouse.down({ button: 'left' });
        await page.mouse.move(end.x, end.y, { steps: 7 });
        await page.evaluate(() => {
            window.__dragAnimationSamples = [];
            window.__dragAnimationProbe = setInterval(() => {
                const state = window.__boardInteractions.getState();
                window.__dragAnimationSamples.push({
                    controller: state.animation.running,
                    sliding: document.querySelectorAll('.square.sliding').length,
                });
            }, 2);
        });
        await page.mouse.up({ button: 'left' });
        const immediate = await page.evaluate(({ fromSquare, toSquare }) => {
            const source = document.querySelector(`[data-square="${fromSquare}"]`);
            const target = document.querySelector(`[data-square="${toSquare}"]`);
            return {
                sourcePiece: source.dataset.piece || null,
                targetPiece: target.dataset.piece || null,
                cloneExists: Boolean(document.querySelector('.square-clone')),
                dragState: window.__boardInteractions.getState().drag,
                sliding: document.querySelectorAll('.square.sliding').length,
                pointerCaptured: document.querySelector('#board').hasPointerCapture(window.__lastDragPointerId),
                targetTransform: getComputedStyle(target, '::before').transform,
                targetTransitionDuration: getComputedStyle(target, '::before').transitionDuration,
            };
        }, { fromSquare: from, toSquare: to });
        await page.waitForFunction(({ square, expected }) => document.querySelector(`[data-square="${square}"]`)?.dataset.piece === expected, { square: to, expected: piece });
        await page.waitForTimeout(260);
        const settled = await page.evaluate(({ fromSquare, toSquare }) => {
            clearInterval(window.__dragAnimationProbe);
            const source = document.querySelector(`[data-square="${fromSquare}"]`);
            const target = document.querySelector(`[data-square="${toSquare}"]`);
            const transientClasses = ['dragging', 'drag-holding', 'drag-over', 'sliding'];
            const hasTransientClass = transientClasses.some(name => source.classList.contains(name) || target.classList.contains(name));
            const hasTemporaryStyle = [source, target].some(element =>
                ['--slide-x', '--slide-y', '--drag-x', '--drag-y', 'transform', 'left', 'top']
                    .some(name => element.style.getPropertyValue(name))
            );
            return {
                sourcePiece: source.dataset.piece || null,
                targetPiece: target.dataset.piece || null,
                cloneExists: Boolean(document.querySelector('.square-clone')),
                interaction: window.__boardInteractions.getState(),
                hasTransientClass,
                hasTemporaryStyle,
                animationSamples: window.__dragAnimationSamples,
                targetTransitionDuration: getComputedStyle(target, '::before').transitionDuration,
            };
        }, { fromSquare: from, toSquare: to });
        const result = { from, to, piece, immediate, settled };
        results.legalDrops.push(result);
        return result;
    };

    await dragMove('e2', 'e4', 0.08, 0.08);
    await dragMove('e7', 'e5', 0.92, 0.92);
    await dragMove('g1', 'f3');
    await dragMove('b8', 'c6', 0.15, 0.85);

    const illegalStart = await pointInSquare('f3', 0.2, 0.8);
    const illegalEnd = await pointInSquare('f5');
    await page.evaluate(() => {
        window.__lastDragPointerId = null;
        document.querySelector('#board').addEventListener('pointerdown', event => {
            window.__lastDragPointerId = event.pointerId;
        }, { once: true, capture: true });
    });
    await page.mouse.move(illegalStart.x, illegalStart.y);
    await page.mouse.down({ button: 'left' });
    await page.mouse.move(illegalEnd.x, illegalEnd.y, { steps: 6 });
    await page.mouse.up({ button: 'left' });
    await page.waitForTimeout(80);
    results.illegalDrop = await page.evaluate(() => ({
        sourcePiece: document.querySelector('[data-square="f3"]').dataset.piece || null,
        targetPiece: document.querySelector('[data-square="f5"]').dataset.piece || null,
        cloneExists: Boolean(document.querySelector('.square-clone')),
        interaction: window.__boardInteractions.getState(),
        transientSquares: document.querySelectorAll('.dragging,.drag-holding,.drag-over,.sliding').length,
        pointerCaptured: document.querySelector('#board').hasPointerCapture(window.__lastDragPointerId),
    }));

    await page.evaluate(() => {
        window.__seenPostDragNavigationAnimation = null;
        window.__postDragNavigationProbe = setInterval(() => {
            const animation = window.__boardInteractions.getState().animation;
            if (animation.running) window.__seenPostDragNavigationAnimation = animation;
        }, 2);
    });
    await page.locator('#prev').click();
    await page.waitForFunction(() => document.querySelector('[data-square="b8"]')?.dataset.piece === 'n');
    await page.waitForTimeout(240);
    results.navigation = await page.evaluate(() => {
        clearInterval(window.__postDragNavigationProbe);
        return window.__seenPostDragNavigationAnimation;
    });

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
    results.annotations = await page.evaluate(() => window.__boardInteractions.getState().annotations);

    const checks = {
        centerGrabAligns: results.geometry[0].samples.every(sample => sample.errorX <= tolerance && sample.errorY <= tolerance),
        topLeftGrabSnapsCenter: results.geometry[1].samples.every(sample => sample.errorX <= tolerance && sample.errorY <= tolerance),
        bottomRightGrabSnapsCenter: results.geometry[2].samples.every(sample => sample.errorX <= tolerance && sample.errorY <= tolerance),
        centerTracksEveryWaypoint: results.geometry.every(probe => probe.samples.every(sample => sample.errorX <= tolerance && sample.errorY <= tolerance)),
        legalDropsRenderImmediately: results.legalDrops.every(drop => drop.immediate.sourcePiece === null && drop.immediate.targetPiece === drop.piece && ['none', 'matrix(1, 0, 0, 1, 0, 0)'].includes(drop.immediate.targetTransform) && drop.immediate.targetTransitionDuration === '0s'),
        legalDropsNeverAnimate: results.legalDrops.every(drop => drop.immediate.sliding === 0 && drop.settled.animationSamples.every(sample => !sample.controller && sample.sliding === 0)),
        legalDropsCleanTemporaryState: results.legalDrops.every(drop => !drop.immediate.cloneExists && drop.immediate.dragState === null && !drop.immediate.pointerCaptured && !drop.settled.cloneExists && !drop.settled.hasTransientClass && !drop.settled.hasTemporaryStyle && drop.settled.targetTransitionDuration === '0s'),
        repeatedLegalDropsStayStable: results.legalDrops.length === 4 && results.legalDrops.every(drop => drop.settled.targetPiece === drop.piece && drop.settled.sourcePiece === null),
        illegalDropReturnsToSource: results.illegalDrop.sourcePiece === 'N' && results.illegalDrop.targetPiece === null && !results.illegalDrop.cloneExists && !results.illegalDrop.pointerCaptured && results.illegalDrop.interaction.drag === null && results.illegalDrop.transientSquares === 0,
        navigationAnimationSurvivesDrags: results.navigation?.running === true && results.navigation.active.length > 0,
        annotationsSurviveDrags: results.annotations.squares.includes('d4') && results.annotations.arrows.includes('c3-f6'),
    };
    results.checks = checks;
    await page.evaluate(value => { window.__dragSubsystemRegression = value; }, results);
    const failed = Object.entries(checks).filter(([, passed]) => !passed).map(([name]) => name);
    if (failed.length) throw new Error('Drag subsystem regressions failed: ' + failed.join(', '));
    return results;
}
