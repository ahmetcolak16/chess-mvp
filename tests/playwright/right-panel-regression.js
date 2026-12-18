async page => {
    const tolerance = 4;
    const pgn = '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 6. Re1 b5 7. Bb3 d6 8. c3 O-O 9. h3 Nb8 10. d4 Nbd7 11. Nbd2 Bb7 12. Bc2 Re8';
    const center = box => ({ x: box.x + box.width / 2, y: box.y + box.height / 2 });
    const delta = (a, b) => Math.abs(a - b);
    const assert = (condition, message) => { if (!condition) throw new Error(message); };

    const setToolsOpen = async wantOpen => {
        const isOpen = await page.evaluate(() => !document.querySelector('#tools-panel').hidden);
        if (isOpen !== wantOpen) {
            await page.locator('#header-settings-button').click();
            await page.waitForFunction(expected => !document.querySelector('#tools-panel').hidden === expected, wantOpen);
        }
    };

    const loadGame = async () => {
        await setToolsOpen(true);
        await page.locator('#pgn').fill(pgn);
        await page.locator('#load').click();
        await page.waitForFunction(() => document.querySelectorAll('.move-row').length === 12);
        await setToolsOpen(false);
        await page.locator('#last').click();
        await page.waitForFunction(() => document.querySelector('#current-move-text')?.textContent.trim() === 'Re8');
    };

    const measure = async (width, height) => {
        await page.setViewportSize({ width, height });
        await page.waitForFunction(([w, h]) => innerWidth === w && innerHeight === h, [width, height]);
        await setToolsOpen(false);
        const closedSnapshot = await page.evaluate(() => {
            const rect = selector => {
                const box = document.querySelector(selector).getBoundingClientRect();
                return { x: box.x, y: box.y, width: box.width, height: box.height, right: box.right, bottom: box.bottom };
            };
            const panel = rect('.panel');
            const title = rect('.panel h1');
            const nav = rect('.nav-row');
            const boardSide = rect('.board-side');
            const buttons = [...document.querySelectorAll('.nav-row button')].map(button => {
                const b = button.getBoundingClientRect();
                const icon = button.querySelector('img').getBoundingClientRect();
                return {
                    width: b.width,
                    center: { x: b.x + b.width / 2, y: b.y + b.height / 2 },
                    iconCenter: { x: icon.x + icon.width / 2, y: icon.y + icon.height / 2 },
                };
            });
            const rowHeights = [...document.querySelectorAll('.move-row')].map(row => row.getBoundingClientRect().height);
            const promotion = document.querySelector('#promotion');
            const moves = document.querySelector('#moves');
            const panelStyle = getComputedStyle(document.querySelector('.panel'));
            return {
                viewport: { width: innerWidth, height: innerHeight },
                panel, title, nav, boardSide, buttons, rowHeights,
                promotion: { exists: Boolean(promotion), disabled: Boolean(promotion?.disabled), value: promotion?.value || null },
                currentMove: document.querySelector('#current-move-text').textContent.trim(),
                panelOverflowY: panelStyle.overflowY,
                panelOverflowX: panelStyle.overflowX,
                panelScrollHeight: document.querySelector('.panel').scrollHeight,
                panelClientHeight: document.querySelector('.panel').clientHeight,
                movesOverflowY: getComputedStyle(moves).overflowY,
            };
        });
        await setToolsOpen(true);
        const toolsSnapshot = await page.evaluate(() => {
            const tools = document.querySelector('#tools-panel');
            const toolsContent = document.querySelector('.tools-content');
            return {
                toolsPosition: getComputedStyle(tools).position,
                toolsOverflowY: getComputedStyle(toolsContent).overflowY,
                toolsOpen: !tools.hidden,
            };
        });
        await setToolsOpen(false);
        return { ...closedSnapshot, ...toolsSnapshot };
    };

    await page.goto('http://127.0.0.1:8765');
    await page.waitForFunction(() => document.querySelector('[data-square="e2"]')?.dataset.piece === 'P');
    await page.setViewportSize({ width: 1280, height: 720 });
    await loadGame();

    const desktop = await measure(1280, 720);
    const wide = await measure(1600, 900);
    const short = await measure(1280, 480);

    for (const sample of [desktop, wide]) {
        const panelCenter = center(sample.panel);
        assert(sample.panel.x >= 0 && sample.panel.right <= sample.viewport.width + tolerance, 'Panel exceeds viewport width');
        assert(sample.panel.y >= 0 && sample.panel.bottom <= sample.viewport.height + tolerance, 'Panel exceeds viewport height');
        assert(delta(center(sample.title).x, panelCenter.x) <= tolerance, 'Title is not measurably centered');
        assert(delta(center(sample.nav).x, panelCenter.x) <= tolerance, 'Navigation group is not measurably centered');
        assert(Math.max(...sample.buttons.map(button => button.width)) - Math.min(...sample.buttons.map(button => button.width)) <= tolerance, 'Navigation button widths differ');
        assert(sample.buttons.every(button => delta(button.center.x, button.iconCenter.x) <= tolerance && delta(button.center.y, button.iconCenter.y) <= tolerance), 'A navigation icon is not centered');
        assert(Math.max(...sample.rowHeights) - Math.min(...sample.rowHeights) <= tolerance, 'Move row heights are inconsistent');
        assert(sample.promotion.exists && !sample.promotion.disabled && sample.promotion.value === 'q', 'Promotion selector default state is invalid');
        assert(sample.currentMove === 'Re8', 'Current move summary is not bound to selected ply');
        assert(sample.panelOverflowY === 'hidden', 'Whole panel scroll activated at normal desktop height');
        assert(sample.panelScrollHeight <= sample.panelClientHeight + tolerance, 'Normal desktop panel clips expanded in-flow content');
        assert(['auto', 'scroll'].includes(sample.movesOverflowY), 'Move list does not own normal scrolling');
        assert(sample.toolsOpen && sample.toolsPosition !== 'fixed', 'Tools drawer did not open inside panel flow');
        assert(['auto', 'scroll'].includes(sample.toolsOverflowY), 'Expanded Tools does not own its internal scroll');
        assert(sample.boardSide.right <= sample.panel.x + tolerance, 'Panel overlaps the board area');
    }

    assert(['auto', 'hidden'].includes(short.panelOverflowY), 'Short viewport produced unexpected panel overflowY');
    assert(short.panelScrollHeight >= short.panelClientHeight, 'Short viewport panel cannot expose all content');
    assert(short.panelOverflowX === 'hidden' || short.panelScrollHeight >= short.panelClientHeight, 'Short viewport produced an invalid overflow state');
    assert(short.promotion.exists && !short.promotion.disabled, 'Promotion selector unavailable in short viewport');

    const result = { desktop, wide, short };
    await page.evaluate(value => { window.__rightPanelRegression = value; }, result);
    await page.setViewportSize({ width: 1280, height: 720 });
    return result;
}
