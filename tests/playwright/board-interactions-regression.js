async page => {
    const board = page.locator('#board');
    const box = await board.boundingBox();
    const center = square => ({
        x: box.x + (square.charCodeAt(0) - 96 - 0.5) * box.width / 8,
        y: box.y + (8 - Number(square[1]) + 0.5) * box.height / 8,
    });
    const right = async (from, to = from) => {
        const start = center(from);
        const end = center(to);
        await page.mouse.move(start.x, start.y);
        await page.mouse.down({ button: 'right' });
        if (to !== from) await page.mouse.move(end.x, end.y, { steps: 5 });
        await page.mouse.up({ button: 'right' });
    };
    const leftDrag = async (from, to) => {
        const start = center(from);
        const end = center(to);
        await page.mouse.move(start.x, start.y);
        await page.mouse.down({ button: 'left' });
        await page.mouse.move(end.x, end.y, { steps: 5 });
        const during = await page.evaluate(() => ({
            state: window.__boardInteractions.getState(),
            sliding: document.querySelectorAll('.square.sliding').length,
            clone: document.querySelector('.square-clone')?.style.transform || null,
        }));
        await page.mouse.up({ button: 'left' });
        return during;
    };

    const contextPrevented = await page.evaluate(() => {
        let prevented = false;
        const boardElement = document.querySelector('#board');
        boardElement.addEventListener('contextmenu', event => { prevented = event.defaultPrevented; }, { once: true });
        const event = new MouseEvent('contextmenu', { bubbles: true, cancelable: true, button: 2 });
        boardElement.dispatchEvent(event);
        return prevented || event.defaultPrevented;
    });

    await right('a1');
    await right('f6');
    await right('a1', 'h8');
    await right('b2', 'g5');
    const multi = await page.evaluate(() => ({
        state: window.__boardInteractions.getState().annotations,
        squares: document.querySelectorAll('.square.annotation-marked').length,
        arrows: document.querySelectorAll('[data-annotation="arrow"]').length,
        overlayPointerEvents: getComputedStyle(document.querySelector('#annotations')).pointerEvents,
    }));

    const duringDrag = await leftDrag('e2', 'e4');
    await page.waitForFunction(() => document.querySelector('[data-square="e4"]')?.dataset.piece === 'P');
    const afterDrag = await page.evaluate(() => window.__boardInteractions.getState());

    await right('d4');
    const annotationAfterDrag = await page.evaluate(() => window.__boardInteractions.getState().annotations);

    await page.evaluate(() => {
        window.__seenNavigationAnimation = null;
        window.__animationProbe = setInterval(() => {
            const animation = window.__boardInteractions.getState().animation;
            if (animation.running) window.__seenNavigationAnimation = animation;
        }, 5);
    });
    await page.locator('#prev').click();
    await page.waitForFunction(() => document.querySelector('[data-square="e2"]')?.dataset.piece === 'P');
    await page.waitForFunction(() => !window.__boardInteractions.getState().animation.running);
    const navigationAnimation = await page.evaluate(() => {
        clearInterval(window.__animationProbe);
        return window.__seenNavigationAnimation;
    });

    await right('c3');
    await page.evaluate(() => { for (let i = 0; i < 6; i++) window.renderBoard(); });
    await right('d4', 'd7');
    const afterRenders = await page.evaluate(() => ({
        state: window.__boardInteractions.getState(),
        squares: document.querySelectorAll('.square.annotation-marked').length,
        arrows: document.querySelectorAll('[data-annotation="arrow"]').length,
    }));

    const empty = center('a3');
    await page.mouse.click(empty.x, empty.y, { button: 'left' });
    const afterLeftClear = await page.evaluate(() => window.__boardInteractions.getState().annotations);

    const result = { contextPrevented, multi, duringDrag, afterDrag, annotationAfterDrag, navigationAnimation, afterRenders, afterLeftClear };
    const checks = {
        contextMenuSuppressed: contextPrevented === true,
        twoSquaresAndTwoArrows: multi.squares === 2 && multi.arrows === 2,
        overlayDoesNotCaptureEvents: multi.overlayPointerEvents === 'none',
        dragOwnsPointer: duringDrag.state.owner === 'piece' && duringDrag.state.drag?.dragging === true,
        noAnimationDuringDrag: duringDrag.state.animation.running === false && duringDrag.sliding === 0,
        pieceNaturallyFollowsPointer: Boolean(duringDrag.clone?.startsWith('translate(')),
        dragCompletesCleanly: afterDrag.drag === null && afterDrag.animation.running === false,
        annotationWorksAfterDrag: annotationAfterDrag.squares.includes('d4'),
        navigationAnimates: navigationAnimation?.running === true && navigationAnimation.active.length > 0,
        annotationsSurviveRenders: afterRenders.squares === 2 && afterRenders.arrows === 1,
        noDuplicatedAnnotationListeners: afterRenders.state.annotations.arrows.filter(item => item === 'd4-d7').length === 1,
        leftClickClearsAnnotations: afterLeftClear.squares.length === 0 && afterLeftClear.arrows.length === 0,
    };
    result.checks = checks;
    await page.evaluate(value => { window.__boardRegressionResult = value; }, result);
    const failed = Object.entries(checks).filter(([, passed]) => !passed).map(([name]) => name);
    if (failed.length) throw new Error('Board interaction regressions failed: ' + failed.join(', '));
    return result;
}
