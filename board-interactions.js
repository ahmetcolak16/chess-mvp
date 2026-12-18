(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const DRAG_THRESHOLD = 6;

  function svgElement(name, attributes) {
    const element = document.createElementNS(SVG_NS, name);
    Object.entries(attributes).forEach(([key, value]) =>
      element.setAttribute(key, value),
    );
    return element;
  }

  class BoardGeometry {
    constructor(board, isFlipped = () => false) {
      this.board = board;
      this.isFlipped = isFlipped;
    }
    squareAt(clientX, clientY) {
      const rect = this.board.getBoundingClientRect();
      if (
        clientX < rect.left ||
        clientX >= rect.right ||
        clientY < rect.top ||
        clientY >= rect.bottom
      )
        return null;
      const column = Math.floor(((clientX - rect.left) / rect.width) * 8);
      const row = Math.floor(((clientY - rect.top) / rect.height) * 8);
      const file = this.isFlipped() ? 7 - column : column;
      const rank = this.isFlipped() ? row + 1 : 8 - row;
      return String.fromCharCode(97 + file) + rank;
    }
    center(square) {
      const file = square.charCodeAt(0) - 97;
      const rank = Number(square[1]);
      return {
        x: this.isFlipped() ? 7 - file + 0.5 : file + 0.5,
        y: this.isFlipped() ? rank - 1 + 0.5 : 8 - rank + 0.5,
      };
    }
  }

  class AnnotationController {
    constructor(overlay, geometry, getSquares) {
      this.elements = overlay.querySelector("#annotation-elements");
      this.geometry = geometry;
      this.getSquares = getSquares;
      this.squares = new Set();
      this.arrows = new Set();
      this.gesture = null;
    }
    start(square, event) {
      this.gesture = { pointerId: event.pointerId, from: square, to: square };
      this.render();
    }
    move(square, event) {
      if (
        !this.gesture ||
        event.pointerId !== this.gesture.pointerId ||
        !square ||
        square === this.gesture.to
      )
        return;
      this.gesture.to = square;
      this.render();
    }
    finish(square, event) {
      if (!this.gesture || event.pointerId !== this.gesture.pointerId) return;
      const { from } = this.gesture;
      const to = square || this.gesture.to || from;
      this.gesture = null;
      if (to === from) this.toggle(this.squares, from);
      else this.toggle(this.arrows, from + "-" + to);
      this.render();
    }
    cancel(event) {
      if (
        !this.gesture ||
        (event && event.pointerId !== this.gesture.pointerId)
      )
        return;
      this.gesture = null;
      this.render();
    }
    toggle(collection, key) {
      if (collection.has(key)) collection.delete(key);
      else collection.add(key);
    }
    clear() {
      if (!this.squares.size && !this.arrows.size && !this.gesture) return;
      this.squares.clear();
      this.arrows.clear();
      this.gesture = null;
      this.render();
    }
    drawArrow(from, to, preview) {
      const start = this.geometry.center(from);
      const end = this.geometry.center(to);
      const dx = end.x - start.x;
      const dy = end.y - start.y;
      const isKnightMove =
        (Math.abs(dx) === 1 && Math.abs(dy) === 2) ||
        (Math.abs(dx) === 2 && Math.abs(dy) === 1);
      const length = Math.hypot(dx, dy);
      if (!length) return;
      const ux = dx / length;
      const uy = dy / length;
      const px = -uy;
      const py = ux;
      const lineStart = { x: start.x + ux * 0.16, y: start.y + uy * 0.16 };
      const lineEnd = { x: end.x - ux * 0.39, y: end.y - uy * 0.39 };
      const tip = { x: end.x - ux * 0.02, y: end.y - uy * 0.02 };
      const base = { x: end.x - ux * 0.42, y: end.y - uy * 0.42 };
      const group = svgElement("g", {
        class: preview ? "annotation-arrow is-preview" : "annotation-arrow",
        "data-annotation": preview ? "preview-arrow" : "arrow",
        "data-from": from,
        "data-to": to,
      });
      if (isKnightMove) {
        const dirX = Math.sign(dx);
        const dirY = Math.sign(dy);
        const horizontalFirst = Math.abs(dx) > Math.abs(dy);
        const elbow = horizontalFirst
          ? { x: end.x, y: start.y }
          : { x: start.x, y: end.y };
        const lineStart = horizontalFirst
          ? { x: start.x + dirX * 0.16, y: start.y }
          : { x: start.x, y: start.y + dirY * 0.16 };
        const finalX = horizontalFirst ? 0 : dirX;
        const finalY = horizontalFirst ? dirY : 0;
        const lineEnd = { x: end.x - finalX * 0.39, y: end.y - finalY * 0.39 };
        const tip = { x: end.x - finalX * 0.02, y: end.y - finalY * 0.02 };
        const base = { x: end.x - finalX * 0.42, y: end.y - finalY * 0.42 };
        const px = -finalY;
        const py = finalX;
        group.append(
          svgElement("path", {
            d: `M ${lineStart.x} ${lineStart.y} L ${elbow.x} ${elbow.y} L ${lineEnd.x} ${lineEnd.y}`,
          }),
          svgElement("polygon", {
            points: `${tip.x},${tip.y} ${base.x + px * 0.25},${base.y + py * 0.25} ${base.x - px * 0.25},${base.y - py * 0.25}`,
          }),
        );
        this.elements.append(group);
        return;
      }
      group.append(
        svgElement("line", {
          x1: lineStart.x,
          y1: lineStart.y,
          x2: lineEnd.x,
          y2: lineEnd.y,
        }),
        svgElement("polygon", {
          points: `${tip.x},${tip.y} ${base.x + px * 0.25},${base.y + py * 0.25} ${base.x - px * 0.25},${base.y - py * 0.25}`,
        }),
      );
      this.elements.append(group);
    }
    render() {
      this.elements.replaceChildren();
      Object.entries(this.getSquares()).forEach(([square, element]) =>
        element.classList.toggle("annotation-marked", this.squares.has(square)),
      );
      this.arrows.forEach((key) => {
        const [from, to] = key.split("-");
        this.drawArrow(from, to, false);
      });
    }
    getState() {
      return {
        squares: [...this.squares],
        arrows: [...this.arrows],
        active: Boolean(this.gesture),
      };
    }
  }

  class MoveAnimationController {
    constructor(getSquares, isDragActive, isFlipped = () => false) {
      this.getSquares = getSquares;
      this.isDragActive = isDragActive;
      this.isFlipped = isFlipped;
      this.timer = null;
      this.active = [];
    }
    cancel() {
      if (this.timer) clearTimeout(this.timer);
      this.timer = null;
      const squares = this.getSquares();
      this.active.forEach(({ to }) => {
        const square = squares[to];
        if (!square) return;
        square.classList.remove("sliding");
        square.style.removeProperty("--slide-x");
        square.style.removeProperty("--slide-y");
      });
      this.active = [];
    }
    play(transitions, { source = "programmatic" } = {}) {
      this.cancel();
      if (
        source === "drag" ||
        this.isDragActive() ||
        !transitions.length ||
        window.matchMedia("(prefers-reduced-motion: reduce)").matches
      )
        return;
      const squares = this.getSquares();
      this.active = transitions.filter(({ to }) => squares[to]);
      this.active.forEach(({ from, to }) => {
        const square = squares[to];
        const fromFile = from.charCodeAt(0) - 97;
        const fromRank = Number(from[1]);
        const toFile = to.charCodeAt(0) - 97;
        const toRank = Number(to[1]);
        const direction = this.isFlipped() ? -1 : 1;
        square.style.setProperty("--slide-x", (fromFile - toFile) * 100 * direction + "%");
        square.style.setProperty("--slide-y", (toRank - fromRank) * 100 * direction + "%");
        void square.offsetWidth;
      });
      requestAnimationFrame(() => {
        this.active.forEach(({ to }) => {
          const square = squares[to];
          if (!square) return;
          square.classList.add("sliding");
          square.style.setProperty("--slide-x", "0%");
          square.style.setProperty("--slide-y", "0%");
        });
      });
      this.timer = setTimeout(() => this.cancel(), 210);
    }
    getState() {
      return {
        active: this.active.map((move) => ({ ...move })),
        running: Boolean(this.timer),
      };
    }
  }

  class PieceDragController {
    constructor(board, geometry, getSquares, callbacks) {
      this.board = board;
      this.geometry = geometry;
      this.getSquares = getSquares;
      this.callbacks = callbacks;
      this.state = null;
    }
    start(square, event) {
      const piece = this.callbacks.getPiece(square);
      if (!piece || !this.callbacks.canDrag(piece)) return false;
      const element = this.getSquares()[square];
      const rect = element.getBoundingClientRect();
      const clone = element.cloneNode(true);
      clone.className = "square square-clone";
      clone.style.left = rect.left + "px";
      clone.style.top = rect.top + "px";
      clone.style.width = rect.width + "px";
      clone.style.height = rect.height + "px";
      clone.style.visibility = "visible";
      clone.style.transform = `translate(${event.clientX - (rect.left + rect.width / 2)}px, ${event.clientY - (rect.top + rect.height / 2)}px)`;
      clone.tabIndex = -1;
      clone.setAttribute("aria-hidden", "true");
      document.body.append(clone);
      this.state = {
        pointerId: event.pointerId,
        from: square,
        clone,
        startX: event.clientX,
        startY: event.clientY,
        originCenterX: rect.left + rect.width / 2,
        originCenterY: rect.top + rect.height / 2,
        dragging: false,
      };
      document.documentElement.classList.add("dragging-piece");
      element.classList.add("drag-holding");
      return true;
    }
    move(event) {
      if (!this.state || event.pointerId !== this.state.pointerId) return false;
      const dx = event.clientX - this.state.startX;
      const dy = event.clientY - this.state.startY;
      let started = false;
      if (!this.state.dragging && Math.hypot(dx, dy) >= DRAG_THRESHOLD) {
        this.state.dragging = true;
        started = true;
      }
      event.preventDefault();
      const centerX = event.clientX - this.state.originCenterX;
      const centerY = event.clientY - this.state.originCenterY;
      this.state.clone.style.transform = `translate(${centerX}px, ${centerY}px)`;
      if (this.state.dragging)
        this.setTarget(this.geometry.squareAt(event.clientX, event.clientY));
      return started;
    }
    finish(event) {
      if (!this.state || event.pointerId !== this.state.pointerId) return false;
      const { from, dragging } = this.state;
      const to = this.geometry.squareAt(event.clientX, event.clientY);
      const legal =
        dragging && to && to !== from && this.callbacks.canDrop(from, to);
      if (legal) this.commitVisualDrop(from, to);
      this.cleanup();
      if (legal) {
        Object.values(this.getSquares()).forEach((square) =>
          square.classList.remove("legal"),
        );
        this.callbacks.onDrop(from, to);
      }
      return dragging;
    }
    cancel(event) {
      if (!this.state || (event && event.pointerId !== this.state.pointerId))
        return;
      this.cleanup();
    }
    cleanup() {
      if (!this.state) return;
      const squares = this.getSquares();
      const source = squares[this.state.from];
      if (source) source.classList.remove("dragging", "drag-holding");
      Object.values(squares).forEach((square) =>
        square.classList.remove("drag-over"),
      );
      document.documentElement.classList.remove("dragging-piece");
      this.state.clone.remove();
      this.state = null;
    }
    setTarget(target) {
      const squares = this.getSquares();
      Object.values(squares).forEach((square) =>
        square.classList.remove("drag-over"),
      );
      if (target && squares[target]) squares[target].classList.add("drag-over");
    }
    commitVisualDrop(from, to) {
      const squares = this.getSquares();
      const source = squares[from];
      const target = squares[to];
      const piece = source?.dataset.piece;
      if (!piece || !target) return;
      delete source.dataset.piece;
      target.dataset.piece = piece;
    }
    isActive() {
      return Boolean(this.state);
    }
    getState() {
      return this.state
        ? { from: this.state.from, dragging: this.state.dragging }
        : null;
    }
  }

  class PieceSelectionController {
    constructor(callbacks) {
      this.callbacks = callbacks;
      this.selected = null;
    }
    handleSquare(square) {
      const legalMoves = this.callbacks.getLegalMoves();
      if (this.selected) {
        const from = this.selected;
        if (square === from) {
          this.selected = null;
          this.callbacks.onChange();
          return;
        }
        if (legalMoves.some((move) => move.startsWith(from + square))) {
          this.selected = null;
          this.callbacks.onChange();
          this.callbacks.onMove(from, square);
          return;
        }
      }
      const next = legalMoves.some((move) => move.startsWith(square))
        ? square
        : null;
      if (next === this.selected) return;
      this.selected = next;
      this.callbacks.onChange();
    }
    selectForDrag(square) {
      const next = this.callbacks.getLegalMoves().some((move) =>
        move.startsWith(square),
      )
        ? square
        : null;
      if (next === this.selected) return;
      this.selected = next;
      this.callbacks.onChange();
    }
    clear({ render = true } = {}) {
      if (!this.selected) return;
      this.selected = null;
      if (render) this.callbacks.onChange();
    }
    getSelected() {
      return this.selected;
    }
    getState() {
      const legalMoves = this.callbacks.getLegalMoves();
      return {
        selected: this.selected,
        destinations: this.selected
          ? legalMoves
              .filter((move) => move.startsWith(this.selected))
              .map((move) => move.slice(2, 4))
          : [],
      };
    }
  }

  class BoardInteractionController {
    constructor(options) {
      this.board = options.board;
      this.geometry = new BoardGeometry(this.board, options.isFlipped);
      this.drag = new PieceDragController(
        this.board,
        this.geometry,
        options.getSquares,
        options,
      );
      this.selection = new PieceSelectionController({
        getLegalMoves: options.getLegalMoves,
        onMove: options.onClickMove,
        onChange: options.onSelectionChange,
      });
      this.annotations = new AnnotationController(
        options.overlay,
        this.geometry,
        options.getSquares,
      );
      this.animation = new MoveAnimationController(
        options.getSquares,
        () => this.drag.isActive(),
        options.isFlipped,
      );
      this.owner = null;
      this.leftGesture = null;
      this.suppressNativeClick = false;
      this.initialized = false;
      this.handlers = {
        pointerdown: (event) => this.handlePointerDown(event),
        pointermove: (event) => this.handlePointerMove(event),
        pointerup: (event) => this.handlePointerUp(event),
        pointercancel: (event) => this.handlePointerCancel(event),
        lostpointercapture: (event) => this.handlePointerCancel(event),
        click: (event) => this.handleClick(event),
        contextmenu: (event) => event.preventDefault(),
      };
    }
    init() {
      if (this.initialized) return;
      this.initialized = true;
      Object.entries(this.handlers).forEach(([type, handler]) =>
        this.board.addEventListener(type, handler),
      );
    }
    squareFor(event) {
      return this.geometry.squareAt(event.clientX, event.clientY);
    }
    handlePointerDown(event) {
      const square = this.squareFor(event);
      if (!square) return;
      if (event.button === 2) {
        event.preventDefault();
        this.selection.clear();
        this.owner = "annotation";
        this.annotations.start(square, event);
        this.board.setPointerCapture(event.pointerId);
        return;
      }
      if (event.button !== 0) return;
      this.annotations.clear();
      this.animation.cancel();
      this.leftGesture = {
        pointerId: event.pointerId,
        square,
        startX: event.clientX,
        startY: event.clientY,
        dragged: false,
      };
      if (this.drag.start(square, event)) {
        this.owner = "piece";
      } else this.owner = "click";
      this.board.setPointerCapture(event.pointerId);
    }
    handlePointerMove(event) {
      if (this.owner === "piece") {
        if (this.drag.move(event)) {
          if (this.leftGesture) this.leftGesture.dragged = true;
          this.selection.selectForDrag(this.leftGesture?.square);
        }
      } else if (
        this.owner === "click" &&
        this.leftGesture?.pointerId === event.pointerId
      ) {
        const distance = Math.hypot(
          event.clientX - this.leftGesture.startX,
          event.clientY - this.leftGesture.startY,
        );
        if (distance >= DRAG_THRESHOLD) this.leftGesture.dragged = true;
      } else if (this.owner === "annotation") {
        event.preventDefault();
        this.annotations.move(this.squareFor(event), event);
      }
    }
    handlePointerUp(event) {
      const gesture =
        this.leftGesture?.pointerId === event.pointerId
          ? this.leftGesture
          : null;
      let dragged = false;
      try {
        if (this.owner === "piece") dragged = this.drag.finish(event);
        else if (this.owner === "annotation") {
          event.preventDefault();
          this.annotations.finish(this.squareFor(event), event);
        }
      } finally {
        this.release(event.pointerId);
      }
      if (gesture) {
        this.leftGesture = null;
        this.suppressNativeClick = true;
        if (dragged && this.squareFor(event) === gesture.square)
          this.selection.handleSquare(gesture.square);
        if (!dragged && !gesture.dragged)
          this.selection.handleSquare(this.squareFor(event) || gesture.square);
      }
    }
    handlePointerCancel(event) {
      try {
        if (this.owner === "piece") this.drag.cancel(event);
        else if (this.owner === "annotation") this.annotations.cancel(event);
      } finally {
        if (this.leftGesture?.pointerId === event.pointerId)
          this.leftGesture = null;
        this.release(event.pointerId);
      }
    }
    release(pointerId) {
      this.owner = null;
      if (this.board.hasPointerCapture(pointerId))
        this.board.releasePointerCapture(pointerId);
    }
    handleClick(event) {
      if (this.suppressNativeClick) {
        this.suppressNativeClick = false;
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      if (event.button !== 0) return;
      const square = event.target.closest("[data-square]")?.dataset.square;
      if (square) this.selection.handleSquare(square);
    }
    beforeBoardRender() {
      this.animation.cancel();
    }
    getState() {
      return {
        owner: this.owner,
        drag: this.drag.getState(),
        selection: this.selection.getState(),
        animation: this.animation.getState(),
        annotations: this.annotations.getState(),
      };
    }
  }

  window.createBoardInteractions = (options) => {
    const controller = new BoardInteractionController(options);
    controller.init();
    return controller;
  };
})();
